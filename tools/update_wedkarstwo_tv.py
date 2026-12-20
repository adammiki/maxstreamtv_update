#!/usr/bin/env python3
"""Update the Wędkarstwo TV metadata library in youtube_channels.json.

Only YouTube metadata is read. No media is downloaded or proxied. The Android
application continues to resolve an individual video ID immediately before
playback with its existing YoutubePlaylist247Resolver.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
BLOCKED_LIVE_STATES = {"is_live", "is_upcoming", "post_live"}
BLOCKED_AVAILABILITY = {
    "private",
    "premium_only",
    "subscriber_only",
    "needs_auth",
}
BLOCKED_TITLES = {"[private video]", "[deleted video]"}


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return value


def run_ytdlp(
    url: str,
    executable: str = "yt-dlp",
    *,
    optional_empty_tab: bool = False,
) -> dict[str, Any]:
    command = [
        executable,
        "--flat-playlist",
        "--dump-single-json",
        "--skip-download",
        "--ignore-errors",
        "--no-warnings",
        "--extractor-args",
        "youtubetab:approximate_date",
        url,
    ]
    result = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    value = json.loads(result.stdout)
    if value is None and optional_empty_tab:
        return {"entries": []}
    if result.returncode:
        message = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "unknown error"
        raise RuntimeError(f"yt-dlp failed for {url}: {message}")
    if not isinstance(value, dict):
        raise ValueError(f"Unexpected yt-dlp response for {url}")
    return value


def tab_url(base_url: str, tab: str) -> str:
    return f"{base_url.rstrip('/')}/{tab}"


def entry_ids(payload: dict[str, Any]) -> set[str]:
    result: set[str] = set()
    for entry in payload.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        video_id = str(entry.get("id") or "").strip()
        if VIDEO_ID_RE.fullmatch(video_id):
            result.add(video_id)
    return result


def iso_publication_date(entry: dict[str, Any]) -> str | None:
    raw_timestamp = entry.get("timestamp") or entry.get("release_timestamp")
    if isinstance(raw_timestamp, (int, float)) and raw_timestamp > 0:
        return datetime.fromtimestamp(raw_timestamp, timezone.utc).date().isoformat()

    raw_date = str(entry.get("upload_date") or "").strip()
    if re.fullmatch(r"\d{8}", raw_date):
        return f"{raw_date[0:4]}-{raw_date[4:6]}-{raw_date[6:8]}"
    return None


def normalize_entry(
    entry: dict[str, Any],
    source: dict[str, str],
    playlist_payload: dict[str, Any],
    shorts_ids: set[str],
) -> dict[str, Any] | None:
    video_id = str(entry.get("id") or "").strip()
    if not VIDEO_ID_RE.fullmatch(video_id) or video_id in shorts_ids:
        return None

    title = str(entry.get("title") or "").strip()
    if not title or title.casefold() in BLOCKED_TITLES:
        return None

    live_status = str(entry.get("live_status") or "").strip().casefold()
    if live_status in BLOCKED_LIVE_STATES or entry.get("is_live") is True:
        return None

    availability = str(entry.get("availability") or "").strip().casefold()
    if availability in BLOCKED_AVAILABILITY:
        return None

    duration = entry.get("duration")
    if not isinstance(duration, (int, float)) or duration <= 0:
        # Missing duration is also how unavailable videos and many scheduled
        # premieres appear in a flat channel listing.
        return None

    author = str(
        entry.get("channel")
        or entry.get("uploader")
        or playlist_payload.get("channel")
        or playlist_payload.get("uploader")
        or source["name"]
    ).strip()

    normalized: dict[str, Any] = {
        "id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "title": title,
        "author": author,
        "duration": int(duration),
    }
    published_at = iso_publication_date(entry)
    if published_at:
        normalized["published_at"] = published_at
    return normalized


def collect_source(source: dict[str, str], executable: str) -> list[dict[str, Any]]:
    videos_payload = run_ytdlp(tab_url(source["url"], "videos"), executable)
    shorts_payload = run_ytdlp(
        tab_url(source["url"], "shorts"),
        executable,
        optional_empty_tab=True,
    )
    shorts_ids = entry_ids(shorts_payload)

    result: list[dict[str, Any]] = []
    for entry in videos_payload.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        normalized = normalize_entry(entry, source, videos_payload, shorts_ids)
        if normalized:
            result.append(normalized)
    return result


def deduplicate(videos: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    unique: dict[str, dict[str, Any]] = {}
    for video in videos:
        video_id = video["id"]
        if video_id not in unique:
            unique[video_id] = video
    return unique


def stable_cycle_order(
    videos_by_id: dict[str, dict[str, Any]],
    previous_videos: Iterable[dict[str, Any]],
    channel_name: str,
) -> list[dict[str, Any]]:
    """Keep the active cycle stable and append newly discovered videos shuffled.

    Re-shuffling the whole list every 30 minutes would cause clients already in
    the cycle to repeat videos. Existing order is therefore retained; a new
    installation starts at a random index (the app already does this), while
    new IDs are shuffled before being appended to the current cycle.
    """
    previous_ids = [
        str(item.get("id") or "")
        for item in previous_videos
        if isinstance(item, dict)
    ]
    retained = [video_id for video_id in previous_ids if video_id in videos_by_id]
    retained_set = set(retained)
    new_ids = [video_id for video_id in videos_by_id if video_id not in retained_set]

    if new_ids:
        fingerprint = "\n".join(sorted(new_ids))
        seed_bytes = hashlib.sha256(f"{channel_name}\n{fingerprint}".encode("utf-8")).digest()
        random.Random(int.from_bytes(seed_bytes[:8], "big")).shuffle(new_ids)

    return [videos_by_id[video_id] for video_id in retained + new_ids]


def build_channel(
    channel_name: str,
    sources: list[dict[str, str]],
    videos: list[dict[str, Any]],
    previous_channel: dict[str, Any] | None,
) -> dict[str, Any]:
    unique = deduplicate(videos)
    previous_videos = (previous_channel or {}).get("videos") or []
    previous_by_id = {
        str(item.get("id") or ""): item
        for item in previous_videos
        if isinstance(item, dict)
    }
    # The flat channel endpoint exposes an approximate date for older videos.
    # Once stored, keep that value stable instead of moving it forward every
    # day as YouTube's relative "N years ago" label changes.
    for video_id, video in unique.items():
        previous_date = previous_by_id.get(video_id, {}).get("published_at")
        if previous_date:
            video["published_at"] = previous_date
    ordered = stable_cycle_order(unique, previous_videos, channel_name)
    return {
        "name": channel_name,
        "source_channels": sources,
        "videos": ordered,
    }


def replace_channel(catalog: dict[str, Any], channel: dict[str, Any]) -> bool:
    channels = catalog.setdefault("channels", [])
    if not isinstance(channels, list):
        raise ValueError("youtube_channels.json field 'channels' must be an array")

    for index, existing in enumerate(channels):
        if isinstance(existing, dict) and existing.get("name") == channel["name"]:
            if existing == channel:
                return False
            channels[index] = channel
            return True
    channels.append(channel)
    return True


def find_json_object(text: str, marker_position: int) -> tuple[int, int]:
    start = text.rfind("{", 0, marker_position)
    if start < 0:
        raise ValueError("Could not find the start of the existing channel object")
    depth = 0
    in_string = False
    escaped = False
    for position in range(start, len(text)):
        character = text[position]
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                return start, position + 1
    raise ValueError("Could not find the end of the existing channel object")


def render_channel(channel: dict[str, Any], indentation: str, newline: str) -> str:
    rendered = json.dumps(channel, ensure_ascii=False, indent=2)
    return newline.join(indentation + line for line in rendered.splitlines())


def update_catalog_text(
    original: str,
    channel: dict[str, Any],
    channel_already_exists: bool,
) -> str:
    """Change only one channel block and preserve the large catalog verbatim."""
    newline = "\r\n" if "\r\n" in original else "\n"
    if channel_already_exists:
        marker = re.search(
            rf'"name"\s*:\s*"{re.escape(channel["name"])}"',
            original,
        )
        if not marker:
            raise ValueError("Existing channel was parsed but not found in catalog text")
        start, end = find_json_object(original, marker.start())
        line_start = original.rfind("\n", 0, start) + 1
        indentation = original[line_start:start]
        return original[:line_start] + render_channel(channel, indentation, newline) + original[end:]

    array_close = original.rfind("]")
    if array_close < 0:
        raise ValueError("Could not find the channels array closing bracket")
    prefix = original[:array_close].rstrip()
    close_line_start = max(original.rfind("\n", 0, array_close), original.rfind("\r", 0, array_close)) + 1
    close_indentation = original[close_line_start:array_close]
    object_indent_matches = re.findall(r"(?m)^([ \t]*)\{[ \t]*\r?$", original)
    indentation = object_indent_matches[1] if len(object_indent_matches) > 1 else "    "
    separator = newline if prefix.endswith("[") else "," + newline
    return (
        prefix
        + separator
        + render_channel(channel, indentation, newline)
        + newline
        + close_indentation
        + original[array_close:]
    )


def remove_channel_text(original: str, channel_name: str) -> str:
    """Remove one channel block while preserving the rest of the catalog."""
    marker = re.search(
        rf'"name"\s*:\s*"{re.escape(channel_name)}"',
        original,
    )
    if not marker:
        return original
    start, end = find_json_object(original, marker.start())
    line_start = original.rfind("\n", 0, start) + 1
    after = end
    while after < len(original) and original[after] in " \t\r\n":
        after += 1
    if after < len(original) and original[after] == ",":
        after += 1
        if after < len(original) and original[after] == "\r":
            after += 1
        if after < len(original) and original[after] == "\n":
            after += 1
        return original[:line_start] + original[after:]

    prefix = original[:line_start].rstrip()
    if prefix.endswith("["):
        return prefix + original[end:]
    if not prefix.endswith(","):
        raise ValueError("Could not remove the last channel cleanly")
    return prefix[:-1] + original[end:]


def parse_args() -> argparse.Namespace:
    repository = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, default=repository / "youtube_channels.json")
    parser.add_argument(
        "--sources",
        type=Path,
        default=repository / "config" / "wedkarstwo_tv_sources.json",
    )
    parser.add_argument("--yt-dlp", default="yt-dlp")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_json(args.sources)
    # newline="" preserves the catalog's historical CRLF formatting so an
    # update does not rewrite thousands of unrelated lines.
    with args.catalog.open("r", encoding="utf-8", newline="") as handle:
        original_catalog_text = handle.read()
    catalog = load_json(args.catalog)
    channel_configs = config.get("channels") or []
    if not channel_configs:
        raise ValueError("At least one YouTube channel is required")
    names = [str(item.get("name") or "") for item in channel_configs]
    if any(not name for name in names) or len(names) != len(set(names)):
        raise ValueError("Channel names must be present and unique")

    existing = {
        str(item.get("name")): item
        for item in catalog.get("channels", [])
        if isinstance(item, dict) and item.get("name")
    }
    legacy_name = str(config.get("legacy_channel_name") or "")
    legacy_channel = existing.get(legacy_name)
    generated: list[dict[str, Any]] = []
    failures: list[str] = []
    for channel_config in channel_configs:
        channel_name = str(channel_config["name"])
        source = {"name": channel_name, "url": str(channel_config["url"])}
        try:
            source_videos = collect_source(source, args.yt_dlp)
            if not source_videos:
                raise RuntimeError("no eligible videos returned")
            print(f"{source['name']}: {len(source_videos)} eligible videos", file=sys.stderr)
            channel = build_channel(
                channel_name,
                [source],
                source_videos,
                existing.get(channel_name) or legacy_channel,
            )
            hls = str(channel_config.get("hls") or "").strip()
            if hls:
                channel["hls"] = hls
            generated.append(channel)
        except Exception as error:  # Keep a healthy previous library on partial outage.
            failures.append(f"{source.get('name', source.get('url'))}: {error}")

    if failures:
        raise RuntimeError("YouTube metadata refresh failed; catalog unchanged: " + "; ".join(failures))

    updated_text = original_catalog_text
    if legacy_name:
        updated_text = remove_channel_text(updated_text, legacy_name)
    for channel in generated:
        already_exists = channel["name"] in existing and channel["name"] != legacy_name
        updated_text = update_catalog_text(updated_text, channel, already_exists)
        print(
            f"{channel['name']}: {len(channel['videos'])} unique eligible videos",
            file=sys.stderr,
        )

    if updated_text == original_catalog_text:
        print("Catalog already up to date", file=sys.stderr)
        return 0
    if args.dry_run:
        print("Dry run: catalog would change", file=sys.stderr)
        return 0

    temporary = args.catalog.with_suffix(args.catalog.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        handle.write(updated_text)
    temporary.replace(args.catalog)
    print(f"Updated {args.catalog}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

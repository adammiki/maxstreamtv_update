import importlib.util
import json
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "update_wedkarstwo_tv.py"
SPEC = importlib.util.spec_from_file_location("update_wedkarstwo_tv", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


class UpdateWedkarstwoTvTests(unittest.TestCase):
    def setUp(self):
        self.source = {"name": "Kanał", "url": "https://youtube.example/@kanal"}
        self.playlist = {"channel": "Autor"}

    def entry(self, video_id="abcdefghijk", **overrides):
        value = {
            "id": video_id,
            "title": "Film",
            "duration": 123,
            "timestamp": 1797379200,
            "live_status": "not_live",
            "availability": "public",
        }
        value.update(overrides)
        return value

    def test_normalizes_required_metadata(self):
        result = MODULE.normalize_entry(self.entry(), self.source, self.playlist, set())
        self.assertEqual(
            result,
            {
                "id": "abcdefghijk",
                "url": "https://www.youtube.com/watch?v=abcdefghijk",
                "title": "Film",
                "author": "Autor",
                "duration": 123,
                "published_at": "2026-12-16",
            },
        )

    def test_rejects_shorts_live_upcoming_private_and_missing_duration(self):
        cases = [
            (self.entry(), {"abcdefghijk"}),
            (self.entry(live_status="is_live"), set()),
            (self.entry(live_status="is_upcoming"), set()),
            (self.entry(availability="private"), set()),
            (self.entry(duration=None), set()),
        ]
        for entry, shorts in cases:
            with self.subTest(entry=entry, shorts=shorts):
                self.assertIsNone(
                    MODULE.normalize_entry(entry, self.source, self.playlist, shorts)
                )

    def test_deduplicates_and_preserves_active_cycle_order(self):
        current = {
            "newvideo001": {"id": "newvideo001"},
            "abcdefghijk": {"id": "abcdefghijk", "title": "Nowy tytuł"},
            "lmnopqrstuv": {"id": "lmnopqrstuv"},
        }
        previous = [
            {"id": "abcdefghijk", "title": "Stary tytuł"},
            {"id": "removed0001"},
            {"id": "lmnopqrstuv"},
        ]
        result = MODULE.stable_cycle_order(current, previous, "Wędkarstwo TV")
        self.assertEqual([item["id"] for item in result[:2]], ["abcdefghijk", "lmnopqrstuv"])
        self.assertEqual(result[0]["title"], "Nowy tytuł")
        self.assertEqual(result[-1]["id"], "newvideo001")

    def test_build_channel_keeps_previously_stored_publication_date(self):
        current = [{"id": "abcdefghijk", "published_at": "2026-12-19"}]
        previous = {
            "name": "Wędkarstwo TV",
            "videos": [{"id": "abcdefghijk", "published_at": "2020-03-04"}],
        }
        channel = MODULE.build_channel(
            "Wędkarstwo TV", [self.source], current, previous
        )
        self.assertEqual(channel["videos"][0]["published_at"], "2020-03-04")

    def test_replace_channel_is_idempotent(self):
        channel = {"name": "Wędkarstwo TV", "videos": [{"id": "abcdefghijk"}]}
        catalog = {"channels": [{"name": "Inny"}]}
        self.assertTrue(MODULE.replace_channel(catalog, channel))
        self.assertFalse(MODULE.replace_channel(catalog, channel.copy()))
        self.assertEqual(len(catalog["channels"]), 2)

    def test_hls_can_be_kept_in_generated_channel(self):
        channel = MODULE.build_channel(
            "Wędkarstwo TV",
            [self.source],
            [{"id": "abcdefghijk"}],
            None,
        )
        channel["hls"] = "https://resolver.example/wedkarstwo-tv/master.m3u8"
        self.assertEqual(
            channel["hls"],
            "https://resolver.example/wedkarstwo-tv/master.m3u8",
        )

    def test_catalog_text_update_preserves_other_channels_verbatim(self):
        original = '{\n    "channels":  [\n                     {\n                         "name":  "Inny",\n                         "videos":  []\n                     }\n                 ]\n}\n'
        channel = {"name": "Wędkarstwo TV", "videos": [{"id": "abcdefghijk"}]}
        updated = MODULE.update_catalog_text(original, channel, False)
        self.assertIn('"name":  "Inny"', updated)
        self.assertEqual(json.loads(updated)["channels"][-1], channel)
        changed = {"name": "Wędkarstwo TV", "videos": [{"id": "lmnopqrstuv"}]}
        replaced = MODULE.update_catalog_text(updated, changed, True)
        self.assertIn('"name":  "Inny"', replaced)
        self.assertNotIn("abcdefghijk", replaced)
        self.assertEqual(json.loads(replaced)["channels"][-1], changed)

    def test_removes_legacy_combined_channel_without_touching_others(self):
        original = json.dumps(
            {
                "channels": [
                    {"name": "Inny", "videos": []},
                    {"name": "Wędkarstwo TV", "videos": [{"id": "abcdefghijk"}]},
                ]
            },
            ensure_ascii=False,
            indent=2,
        )
        updated = MODULE.remove_channel_text(original, "Wędkarstwo TV")
        self.assertEqual(
            [item["name"] for item in json.loads(updated)["channels"]],
            ["Inny"],
        )

    def test_four_author_channels_can_replace_legacy_channel(self):
        original = json.dumps(
            {"channels": [{"name": "Wędkarstwo TV", "videos": []}]},
            ensure_ascii=False,
            indent=2,
        )
        updated = MODULE.remove_channel_text(original, "Wędkarstwo TV")
        names = ["Marcin Kostera", "Marcin Kurzepa", "Górek TV", "Wędkarska Pasja"]
        for name in names:
            updated = MODULE.update_catalog_text(
                updated,
                {"name": name, "videos": [{"id": "abcdefghijk"}]},
                False,
            )
        self.assertEqual(
            [item["name"] for item in json.loads(updated)["channels"]],
            names,
        )

    @patch.object(MODULE.subprocess, "run")
    def test_missing_optional_shorts_tab_is_empty(self, run):
        run.return_value.returncode = 1
        run.return_value.stdout = json.dumps(None)
        run.return_value.stderr = "ERROR: This channel does not have a shorts tab"
        self.assertEqual(
            MODULE.run_ytdlp("https://example/shorts", optional_empty_tab=True),
            {"entries": []},
        )


if __name__ == "__main__":
    unittest.main()

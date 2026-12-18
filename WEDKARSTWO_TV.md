# Wędkarstwo TV

Kanał korzysta z istniejącego mechanizmu `YouTube 24/7` aplikacji. GitHub
przechowuje wyłącznie metadane. Aplikacja wybiera `id` filmu i bezpośrednio
przed odtworzeniem wywołuje swój obecny `YoutubePlaylist247Resolver`. Pliki
wideo i audio nie przechodzą przez ten projekt ani przez VPS.

## Automatyczna aktualizacja

Workflow `.github/workflows/update-wedkarstwo-tv.yml` uruchamia skrypt co 30
minut. Skrypt czyta zakładki `videos` i `shorts` czterech kanałów, usuwa Shorts,
transmisje trwające, zaplanowane premiery, niedostępne wpisy i duplikaty, po
czym aktualizuje `youtube_channels.json`.

Każdy wpis przechowuje: `id`, `url`, `title`, `author`, `duration` (sekundy) i
— gdy YouTube udostępnia ją w widoku listy — `published_at`.

Ręczne uruchomienie:

```bash
python -m pip install --upgrade yt-dlp
python -m unittest discover -s tests -v
python tools/update_wedkarstwo_tv.py
```

Źródła można zmienić w `config/wedkarstwo_tv_sources.json`. Repozytorium musi
mieć włączone uprawnienie GitHub Actions `Read and write permissions`, aby
workflow mógł zapisać zaktualizowany JSON.

## Ograniczenia istniejącej aplikacji

Pierwszy film jest wybierany z losowego indeksu, a kolejne są odtwarzane po
kolei. Generator utrzymuje bieżącą losową kolejność i dopisuje nowe filmy w
losowej kolejności na końcu, aby aktualizacja co 30 minut nie powodowała
powtórek w rozpoczętym cyklu. Po dojściu do końca obecna aplikacja zaczyna tę
samą kolejność od początku; utworzenie nowego losowania dokładnie na granicy
cyklu wymagałoby przechowywania stanu klienta, czyli aktualizacji aplikacji.

Obecny format klienta odczytuje z filmu tylko pole `id`. Metadane tytułu i
autora są zachowane w JSON, ale klient nie ma widoku nakładki, dlatego overlay
nie jest włączany.

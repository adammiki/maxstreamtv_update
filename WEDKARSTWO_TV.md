# Kanały wędkarskie

Cztery osobne kanały — `Marcin Kostera`, `Marcin Kurzepa`, `Górek TV` i
`Wędkarska Pasja` — korzystają z istniejącego mechanizmu `YouTube 24/7`
aplikacji oraz tej samej usługi HLS co pozostałe kanały 24/7. GitHub
przechowuje oddzielną bibliotekę metadanych i publiczny adres HLS każdego
kanału.

## Automatyczna aktualizacja

Workflow `.github/workflows/update-wedkarstwo-tv.yml` uruchamia skrypt co 30
minut. Skrypt czyta zakładki `videos` i `shorts`, usuwa Shorts, transmisje
trwające, zaplanowane premiery, niedostępne wpisy i duplikaty, po czym
aktualizuje cztery niezależne wpisy w `youtube_channels.json`. Dawny wspólny
wpis `Wędkarstwo TV` jest podczas migracji usuwany.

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

## Losowe odtwarzanie

Serwer utrzymuje dla każdego z czterech kanałów osobną losową kolejkę. Film nie
powtarza się, dopóki wszystkie pozycje danego autora nie zostaną wykorzystane.
Po zakończeniu cyklu powstaje nowa losowa kolejność. Nowo wykryte filmy są
dodawane do bieżącej puli bez przerywania odtwarzania.

Obecny format klienta odczytuje z filmu tylko pole `id`. Metadane tytułu i
autora są zachowane w JSON, ale klient nie ma widoku nakładki, dlatego overlay
nie jest włączany.

# Music Sorter

![Music Sorter GUI](assets/screenshot.png)

A desktop utility that automatically organizes a local music library: it sorts tracks into artist folders, separates FLAC and DSD zones, detects duplicates and handles multi-artist tracks (featuring / collaborations) correctly. GUI with two interface languages (English / Русский).

> 🤖 **Transparency note:** this project was developed with heavy assistance from AI (Kimi coding agent) — architecture, implementation, debugging, tests, docs and release tooling. The author reviewed, tested and owns all of the code. We state this openly rather than let it be "discovered": judge the project by its code and usefulness.

> ⚠️ **Back up your library before the first real run.** The sorter *moves* files. Start with a dry run and check the plan it prints.

## Features

- **Artist folder resolution by content, not just by folder name** — if your folder is called `2r2r` but the tags say `2rbina 2rista`, the track still finds its home, because the sorter remembers which artists live in which folders.
- **Shared folders** — several artists with lots of collabs can share one folder (e.g. `Noize MC & Atlantida Project`); both are routed there.
- **Multi-artist tags** — `A feat. B`, `A & B`, `A, B`, `A / B`, ID3 multi-value `A/B` are split; the track goes to the folder of the first artist who has one. Single-word names like `AC/DC` are not split.
- **Zone split by format** — FLAC → FLAC zone, DSD (.dsf/.dff) → DSD zone, everything else → common area / `Music_NEW` / `Other`.
- **Threshold** — an artist with ≥ N tracks (default 3) gets a personal folder; smaller artists land in `Other`.
- **Duplicates** — detected by artist + title against the whole library and the current batch; duplicates go to `Duplicates` (`_копияN` suffix on collisions).
- **No tags? No problem** — file names are parsed (`Artist - Title`, track numbers `02. `, any dash style).
- **Tag cache** — a `.music_sorter_cache.json` is stored in the library root, so re-scans are fast. Manual "Cache library" button included; the cache is invalidated automatically by file mtime/size.
- **Localized system folders** — `Other`/`Duplicates` follow the interface language, and folders from the other language are still recognized.

## Requirements

- Python 3.10+
- [uv](https://docs.astral.sh/uv/)

## Install & run

```powershell
uv sync                                # create .venv and install dependencies
uv run python -m music_sorter          # GUI
uv run python -m music_sorter --dry-run    # print the full plan, move nothing
uv run python -m music_sorter --self-test  # synthetic test in a temp folder
```

In VS Code: open the project folder and press F5 → "Music Sorter (GUI)".

## How sorting decisions are made

1. The target **zone** is chosen by file extension (FLAC / DSD / common).
2. Inside the zone, the **artist folder** is resolved: exact folder name match first, then any feat. participant, then the folder where the artist already has the most tracks.
3. If no folder exists and the artist (counting solo + feats) reaches the **threshold**, a new personal folder is created; otherwise the track goes to the zone root or `Other`.
4. The track is checked for **duplicates** by artist + title in the target folder.
5. Empty folders in the source directory can be cleaned up automatically (`clean_source`).

## Building a portable Windows exe

```powershell
uv sync
uv run pyinstaller packaging/music-sorter.spec
```

Produces `dist/music-sorter.exe` — a single windowed executable with the icon and
`lang/` embedded. On first run it creates `lang/` and `config.json` next to itself
(so users can edit translations and settings), then works out of the box.

## Adding a language

1. Copy `lang/en.json` to `lang/<code>.json`.
2. Set `"_name"` to the language name shown in the menu and translate the values.
3. Restart the app — the language appears in the menu automatically.

If `lang/` is missing, the built-in fallback (English + Русский) is used.

## Project layout

- `music_sorter/core.py` — sorting engine: library analysis, artist folder resolution, tag cache, moves. No GUI dependencies.
- `music_sorter/gui.py` — customtkinter interface.
- `music_sorter/config.py` — config, translations loading, constants.
- `music_sorter/main.py` — entry point: GUI, `--dry-run`, `--self-test`.
- `lang/` — language packs (JSON, override the built-in fallback).

## License

MIT — see [LICENSE](LICENSE).

---

# Music Sorter (Русский)

Десктопная утилита для автоматической сортировки локальной аудиотеки: раскладывает треки по папкам исполнителей, разделяет FLAC- и DSD-зоны, отсеивает дубликаты и корректно работает с фитами и совместными папками. Два языка интерфейса: Русский / English.

> ⚠️ **Сделайте бэкап перед первым боевым прогоном.** Программа *перемещает* файлы. Начните с пробного прогона.

## Возможности

- **Поиск папки по содержимому, а не только по имени** — папка `2r2r` будет найдена для тега `2rbina 2rista`, потому что сортировщик помнит, кто где лежит.
- **Общие папки** — несколько исполнителей с кучей фитов могут жить в одной папке; оба маршрутизируются туда.
- **Мульти-артист теги** — `A feat. B`, `A & B`, `A, B`, `A / B`, ID3-мультизначение `A/B` разбираются; трек идёт к первому исполнителю, у которого есть папка. `AC/DC` не разбивается.
- **Зоны по формату** — FLAC → FLAC-зона, DSD (.dsf/.dff) → DSD-зона, остальное → общая зона / `Music_NEW` / `Прочее`.
- **Порог треков** — исполнитель с ≥ N треками (по умолчанию 3, соло и фиты считаются вместе) получает личную папку.
- **Дубликаты** — по паре «исполнитель + название» против всей библиотеки и текущего батча.
- **Нет тегов** — парсинг имён файлов (`Исполнитель - Трек`, номера треков, любые виды тире).
- **Кэш тегов** — `.music_sorter_cache.json` в корне библиотеки, инвалидация по mtime/размеру, кнопка «Кэшировать библиотеку».
- **Локализованные служебные папки** — `Прочее`/`Дубликаты` следуют за языком интерфейса.

## Запуск

```powershell
uv sync
uv run python -m music_sorter            # GUI
uv run python -m music_sorter --dry-run  # пробный прогон (ничего не перемещает)
uv run python -m music_sorter --self-test
```

## Как добавить язык

1. Скопируйте `lang/en.json` → `lang/<код>.json`.
2. Впишите `"_name"` — имя языка в меню — и переведите значения.
3. Перезапустите: язык появится в меню сам.

## Лицензия

MIT — см. [LICENSE](LICENSE).

> 🤖 Проект разработан при активной помощи ИИ (агент Kimi): архитектура, код, отладка, тесты, документация и сборка релиза. Автор ревьюил, тестировал и отвечает за весь код. Пишем об этом открыто, а не ждём, пока «вскроют»: оценивайте проект по коду и пользе.

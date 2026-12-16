"""Точка входа: GUI по умолчанию, CLI-режимы --dry-run и --self-test."""
from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
import wave
from pathlib import Path

from .config import VERSION, ensure_local_files, load_config, load_translations


def _make_wav(path: Path) -> None:
    """Генерирует минимальный валидный .wav (без тегов — ядро умеет парсить имена)."""
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b'\x00\x00' * 800)  # 0.1 сек тишины


def run_self_test() -> int:
    """Синтетическая аудиотека во временной папке -> прогон сортировщика -> проверки."""
    from . import core

    languages = load_translations()
    tr = languages.get("Русский", next(iter(languages.values())))

    tmp = Path(tempfile.mkdtemp(prefix="music_sorter_test_"))
    try:
        lib = tmp / "library"
        src = tmp / "incoming"
        (lib / "MyMusic" / "ExistingArtist").mkdir(parents=True)
        (lib / "MyMusic" / "SharedDir").mkdir(parents=True)
        _make_wav(lib / "MyMusic" / "SharedDir" / "SharedArtist - Old.wav")
        (lib / "MyMusic" / "SlashDir").mkdir(parents=True)
        _make_wav(lib / "MyMusic" / "SlashDir" / "SlashArtist - Old.wav")
        (lib / "Music_NEW").mkdir()
        (lib / "Прочее").mkdir()
        (lib / "Дубликаты").mkdir()
        src.mkdir()

        _make_wav(lib / "MyMusic" / "ExistingArtist" / "ExistingArtist - OldSong.wav")
        _make_wav(src / "NewArtist - SongA.wav")
        _make_wav(src / "NewArtist - SongB.wav")
        _make_wav(src / "ExistingArtist - OldSong.wav")   # дубликат библиотечного
        _make_wav(src / "OneHit - SongC.wav")             # одиночный трек
        _make_wav(src / "ExistingArtist feat. Guest - Collab.wav")  # фит -> папка существующего
        _make_wav(src / "02. NewArtist - SongE.wav")       # номер трека в имени
        _make_wav(src / "SharedArtist - New.wav")          # папка находится по содержимому

        logs: list = []
        stats = core.run_sort(src, lib, threshold=2, clean_source=False,
                              tr=tr, languages=languages,
                              log=logs.append, progress=lambda v: None, dry_run=False)

        new_artist_dir = lib / "Music_NEW" / "NewArtist"
        feat_path = lib / "MyMusic" / "ExistingArtist" / "ExistingArtist feat. Guest - Collab.wav"
        checks = [
            (new_artist_dir.is_dir() and len(list(new_artist_dir.iterdir())) == 3,
             "NewArtist -> Music_NEW с 3 треками (включая файл с номером трека)"),
            (feat_path.is_file(),
             "фит -> в папку существующего исполнителя"),
            ((lib / "MyMusic" / "SharedDir" / "SharedArtist - New.wav").is_file(),
             "папка найдена по содержимому (имя папки != исполнитель)"),
            (len(list((lib / "Дубликаты").iterdir())) == 1,
             "дубликат -> Дубликаты"),
            (len(list((lib / "Прочее").iterdir())) == 1,
             "одиночный трек -> Прочее"),
            (stats["duplicates"] == 1 and stats["other_tracks"] == 1
             and stats["existing_catalog_tracks"] == 2,
             "статистика совпадает"),
            (len(list(src.iterdir())) == 0,
             "исходная папка опустошена"),
        ]

        failed = [name for ok, name in checks if not ok]

        # --- нормализация многозначных тегов исполнителя ---
        norm = core.TagCache._normalize_artist_raw
        norm_checks = [
            (norm("2rbina 2rista/The Starkillers") == "2rbina 2rista, The Starkillers",
             "тег «A/B» с многословной стороной делится"),
            (norm("AC/DC") == "AC/DC",
             "«AC/DC» не делится"),
            (norm("A; B") == "A, B" and norm("A / B") == "A, B",
             "«;» и « / » делятся"),
            (norm("Ben Caplan") == "Ben Caplan",
             "одиночный исполнитель не трогается"),
        ]
        failed += [name for ok, name in norm_checks if not ok]

        # --- дисковый кэш и повторный прогон ---
        cache_checks = [
            ((lib / ".music_sorter_cache.json").is_file(),
             "кэш-файл создан после сортировки"),
        ]
        tc = core.TagCache(lib)
        cache_checks.append((
            tc.get_artist(lib / "MyMusic" / "ExistingArtist" / "ExistingArtist - OldSong.wav") == "ExistingArtist",
            "теги восстанавливаются из кэша"))
        cache_checks.append((
            core.read_cache_date(lib) is not None,
            "дата кэширования читается"))

        src2 = tmp / "incoming2"
        src2.mkdir()
        _make_wav(src2 / "NewArtist - SongA.wav")   # уже есть в Music_NEW/NewArtist
        stats2 = core.run_sort(src2, lib, threshold=2, clean_source=False,
                               tr=tr, languages=languages,
                               log=logs.append, progress=lambda v: None)
        cache_checks.append((
            (lib / "Дубликаты" / "NewArtist - SongA.wav").is_file() and stats2["duplicates"] == 1,
            "повторный прогон по кэшу ловит дубликат"))

        failed += [name for ok, name in cache_checks if not ok]
        if failed:
            print("SELF-TEST FAILED:")
            for name in failed:
                print(f"  - {name}")
            print("\n--- лог сортировки ---")
            print("".join(logs))
            return 1

        print("SELF-TEST OK: все проверки пройдены")
        print(f"  треков: {stats['flac_files'] + stats['dsd_files'] + stats['other_tracks'] + stats['existing_catalog_tracks']}, "
              f"дубликатов: {stats['duplicates']}, новых папок Music_NEW: {stats['new_music_new_folders']}")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_cli_dry_run() -> int:
    """Headless dry-run по путям из config.json."""
    from . import core

    config = load_config()
    src, dst = Path(config["src_dir"]), Path(config["dst_dir"])
    if not config["src_dir"] or not src.exists() or not dst.exists():
        languages = load_translations()
        tr = languages.get(config.get("lang", "Русский"), next(iter(languages.values())))
        print(tr.get("cli_err_config",
                     "Error: set src_dir and dst_dir in config.json (run the GUI at least once)."))
        return 2

    languages = load_translations()
    tr = languages.get(config.get("lang", "Русский"), next(iter(languages.values())))

    stats = core.run_sort(src, dst, int(config["threshold"]), bool(config["clean_source"]),
                          tr, languages, print, lambda v: None, dry_run=True)
    core.log_stats(stats, tr, print)
    return 0


def main(argv=None) -> int:
    # Кириллица в логах падает на консолях с узкой кодировкой (cp1252 и т.п.)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(prog="music-sorter",
                                     description="Утилита сортировки аудиотеки (GUI по умолчанию)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    parser.add_argument("--dry-run", action="store_true",
                        help="пробный прогон из консоли по путям из config.json (без GUI, без перемещений)")
    parser.add_argument("--self-test", action="store_true",
                        help="синтетический тест сортировщика во временной папке")
    args = parser.parse_args(argv)

    ensure_local_files()  # портабл: lang/ и config.json рядом с exe при первом запуске

    if args.self_test:
        return run_self_test()
    if args.dry_run:
        return run_cli_dry_run()

    from .gui import run_gui
    run_gui()
    return 0


if __name__ == "__main__":
    sys.exit(main())

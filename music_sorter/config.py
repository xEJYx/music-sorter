"""Конфигурация, переводы и константы приложения."""
from __future__ import annotations

import json
import sys
from pathlib import Path

VERSION = "1.0.0"
EXTENSIONS = {'.mp3', '.flac', '.dsf', '.dff', '.m4a', '.wav'}

# Динамическое определение рабочей директории (рядом с exe или с пакетом)
if getattr(sys, 'frozen', False):
    EXE_DIR = Path(sys.executable).parent
else:
    EXE_DIR = Path(__file__).resolve().parent.parent

CONFIG_FILE = EXE_DIR / "config.json"
TRANSLATIONS_FILE = EXE_DIR / "translations.json"
LANG_DIR = EXE_DIR / "lang"

DEFAULT_CONFIG = {
    "src_dir": "",
    "dst_dir": "",
    "threshold": 3,
    "clean_source": False,
    "dry_run": False,
    "theme": "auto",
    "lang": "Русский",
}

# Старые значения темы (до перехода на ключи) -> новые ключи
THEME_KEY_ALIASES = {"авто": "auto", "тёмная": "dark", "светлая": "light",
                     "auto": "auto", "dark": "dark", "light": "light"}

FALLBACK_TRANSLATIONS = {
    "Русский": {
        "app_title": "Аудио-Сортировщик", "theme_lbl": "Тема:", "lang_lbl": "Язык:",
        "src_lbl": "Исходная папка (откуда):", "dst_lbl": "Корневая папка вашей аудиотеки:",
        "browse_btn": "Обзор", "thresh_lbl": "Порог треков для создания папки исполнителя:",
        "clean_chk": "Удалять пустые папки в исходной папке после завершения",
        "dry_chk": "Пробный прогон (ничего не перемещать)",
        "start_btn": "Запустить сортировку", "unpack_btn": "Распаковать служебную папку",
        "log_lbl": "Прогресс работы и отчёт:", "error_title": "Ошибка", "info_title": "Информация",
        "success_title": "Успех", "err_thresh": "Порог должен быть целым числом!",
        "err_exist": "Указанные папки не существуют!", "confirm_title": "Подтверждение сортировки",
        "confirm_text": "Запустить автоматическую сортировку треков?",
        "confirm_dry": "Запустить ПРОБНЫЙ прогон? Файлы НЕ будут перемещены.",
        "start_log": "Старт сортировки (Порог: {})...\n",
        "start_dry_log": "Старт ПРОБНОГО прогона (Порог: {})...\n",
        "success_msg": "Сортировка успешна!", "dir_new": "Music_NEW", "dir_other": "Прочее", "dir_dupes": "Дубликаты",
        "theme_auto": "Авто", "theme_dark": "Тёмная", "theme_light": "Светлая",
        "cache_btn": "Кэшировать библиотеку",
        "cache_date": "Последнее кэширование: {}",
        "cache_none": "Кэш не найден",
        "cache_done": "Кэширование завершено: {} треков за {:.1f} с.\n",
        "cache_err": "Ошибка записи кэша в папку библиотеки (только чтение?). Кэш сохранён в папке программы.",
    },
    "English": {
        "app_title": "Audio Sorter", "theme_lbl": "Theme:", "lang_lbl": "Language:",
        "src_lbl": "Source folder (from):", "dst_lbl": "Root folder of your music library:",
        "browse_btn": "Browse", "thresh_lbl": "Track threshold for creating an artist folder:",
        "clean_chk": "Delete empty folders in the source folder upon completion",
        "dry_chk": "Dry run (do not move anything)",
        "start_btn": "Start Sorting", "unpack_btn": "Unpack Music_NEW",
        "log_lbl": "Work progress and report:", "error_title": "Error", "info_title": "Information",
        "success_title": "Success", "err_thresh": "Threshold must be an integer!",
        "err_exist": "Specified folders do not exist!", "confirm_title": "Confirm Sorting",
        "confirm_text": "Start automatic track sorting?",
        "confirm_dry": "Start DRY RUN? Files will NOT be moved.",
        "start_log": "Starting sorting (Threshold: {})...\n",
        "start_dry_log": "Starting DRY RUN (Threshold: {})...\n",
        "success_msg": "Sorting successful!", "dir_new": "Music_NEW", "dir_other": "Other", "dir_dupes": "Duplicates",
        "theme_auto": "Auto", "theme_dark": "Dark", "theme_light": "Light",
        "cache_btn": "Cache library",
        "cache_date": "Last cached: {}",
        "cache_none": "No cache found",
        "cache_done": "Caching finished: {} tracks in {:.1f} s.\n",
        "cache_err": "Cannot write cache into the library folder (read-only?). Cache saved to the app folder.",
    }
}


def _bundled_lang_dir() -> Path | None:
    """Папка lang/, вшитая в exe PyInstaller (sys._MEIPASS), если есть."""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidate = Path(meipass) / "lang"
            if candidate.is_dir():
                return candidate
    return None


def ensure_local_files() -> None:
    """При первом запуске портабл-версии раскладывает файлы рядом с exe:
    lang/ru.json и lang/en.json — чтобы пользователь мог их править,
    и config.json с настройками по умолчанию.
    """
    try:
        if not LANG_DIR.exists():
            src = _bundled_lang_dir()
            if src is not None:
                LANG_DIR.mkdir(parents=True, exist_ok=True)
                for f in src.glob("*.json"):
                    (LANG_DIR / f.name).write_bytes(f.read_bytes())
            else:
                # Разработческий запуск без папки lang — создаём из встроенного fallback
                LANG_DIR.mkdir(parents=True, exist_ok=True)
                for name, pack in FALLBACK_TRANSLATIONS.items():
                    (LANG_DIR / f"{name}.json").write_text(
                        json.dumps({"_name": name, **pack}, ensure_ascii=False, indent=4),
                        encoding="utf-8")
        if not CONFIG_FILE.exists():
            CONFIG_FILE.write_text(json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=4),
                                   encoding="utf-8")
    except Exception:
        pass  # read-only расположение — программа всё равно работает на fallback


def _load_lang_dir() -> dict:
    """Читает языковые пакеты из папки lang/ (каждый *.json — один язык).

    Приоритет: lang/ рядом с программой -> lang/ внутри exe -> встроенный fallback.
    Имя языка берётся из поля "_name" файла, при его отсутствии — из имени файла.
    Битые файлы пропускаются.
    """
    langs = {}
    search_dirs = [LANG_DIR, _bundled_lang_dir()]
    for directory in search_dirs:
        if directory is None or not directory.is_dir():
            continue
        for f in sorted(directory.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data = dict(data)
                    name = str(data.pop("_name", "") or f.stem)
                    langs[name] = data
            except Exception:
                continue
    return langs


def load_translations() -> dict:
    """Языковые пакеты: файлы из lang/ имеют приоритет над встроенным fallback.

    Работает и без папки lang — тогда используется только встроенный словарь.
    Также поддерживается устаревший translations.json в корне проекта.
    """
    merged = {name: dict(pack) for name, pack in FALLBACK_TRANSLATIONS.items()}

    legacy = {}
    if TRANSLATIONS_FILE.exists():
        try:
            legacy = json.loads(TRANSLATIONS_FILE.read_text(encoding="utf-8"))
        except Exception:
            legacy = {}
    if isinstance(legacy, dict):
        for name, pack in legacy.items():
            if isinstance(pack, dict):
                merged.setdefault(name, {}).update(pack)

    for name, pack in _load_lang_dir().items():
        merged.setdefault(name, {}).update(pack)

    return merged


def get_system_folders_set(languages: dict) -> set:
    """Все локализованные имена служебных папок в нижнем регистре."""
    folders = set()
    for lang_pack in languages.values():
        for key in ("dir_new", "dir_other", "dir_dupes"):
            if key in lang_pack:
                folders.add(lang_pack[key].lower())
    if not folders:
        folders = {'music_new', 'прочее', 'дубликаты', 'other', 'duplicates'}
    return folders


def normalize_theme_key(value) -> str:
    """Приводит значение темы из конфига к ключу auto/dark/light."""
    return THEME_KEY_ALIASES.get(str(value).strip().lower(), "auto")


def load_config() -> dict:
    """Загружает config.json с подстановкой значений по умолчанию."""
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                config = {**DEFAULT_CONFIG, **json.load(f)}
        except Exception:
            config = dict(DEFAULT_CONFIG)
    else:
        config = dict(DEFAULT_CONFIG)
    config["theme"] = normalize_theme_key(config.get("theme"))
    return config


def save_config(src: str, dst: str, threshold: int, clean_source: bool,
                dry_run: bool, theme: str, lang: str) -> None:
    """Сохраняет конфигурацию в config.json (прочие ключи файла сохраняются)."""
    existing = {}
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    existing = loaded
        except Exception:
            pass
    config = {
        **existing,
        "src_dir": src,
        "dst_dir": dst,
        "threshold": int(threshold),
        "clean_source": bool(clean_source),
        "dry_run": bool(dry_run),
        "theme": normalize_theme_key(theme),
        "lang": lang
    }
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(config, f, ensure_ascii=False, indent=4)
    except Exception:
        pass

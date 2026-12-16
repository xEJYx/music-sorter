"""Ядро сортировки: анализ библиотеки, построение плана операций, исполнение.

Чистый слой — ничего не знает про tkinter. Все обратные вызовы (log, progress)
передаются снаружи, поэтому ядро можно гонять из GUI, из CLI и из self-test.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from mutagen import File as MutagenFile

from .config import EXTENSIONS, get_system_folders_set

LogFn = Callable[[str], None]
ProgressFn = Callable[[float], None]


def clean_filename(name: str) -> str:
    """Убирает запрещённые ОС символы из имени файла."""
    for char in r'<>:"/\\|?*':
        name = name.replace(char, '')
    return name.strip()


def normalize_string(s) -> str:
    """Нормализация для строгого сравнения: нижний регистр, только буквы/цифры."""
    if not s:
        return ""
    return "".join(c.lower() for c in str(s) if c.isalnum())


# Разделители совместных исполнений: "A feat. B", "A ft B", "A & B", "A, B",
# "A + B", "A x B", "A | B". Слэш обрабатывается отдельно (см. split_artists):
# делим "A / B", "A/ B", "A /B", но не трогаем AC/DC.
_FEAT_RE = re.compile(
    r"\s*(?:\s+(?:feat|ft|featuring|with|prod)\.?\s+"
    r"|\s*&\s*|\s*[;,]\s*|\s+[+|×]\s+|\s+x\s+)",
    re.IGNORECASE,
)

# Слэш-соединения с пробелом хотя бы с одной стороны: "A / B", "A/ B", "A /B".
_SLASH_RE = re.compile(r"(?:\s+/|/\s+)")


def split_artists(artist: str | None) -> list:
    """Разбивает строку исполнителей на отдельных участников (оригинальный регистр)."""
    if not artist:
        return []
    result = []
    for chunk in _SLASH_RE.split(str(artist)):
        for part in _FEAT_RE.split(chunk):
            part = clean_filename(part).strip()
            if part:
                result.append(part)
    return result


def resolve_artist_folder(artist: str | None, artist_map: dict, scores: dict):
    """Определяет папку исполнителя: по имени папки, затем по содержимому.

    Возвращает (key, folder) или (None, None). Содержимое: папка, в которой
    у любого из участников (включая участников фита) больше всего треков —
    так работают общие папки нескольких исполнителей.
    """
    if not artist:
        return None, None
    candidates = [artist.lower()] + [p.lower() for p in split_artists(artist)]
    for key in candidates:
        if key in artist_map:
            return key, artist_map[key]
    best = None  # (key, folder, count)
    for key in candidates:
        for folder, count in scores.get(key, {}).items():
            if not folder.exists():
                continue
            if best is None or count > best[2]:
                best = (key, folder, count)
    if best:
        return best[0], best[1]
    return None, None


def max_artist_count(artist: str | None, artist_counts: dict) -> int:
    """Максимум треков среди всех участников (учитывает соло и фиты вместе)."""
    if not artist:
        return 0
    counts = [artist_counts.get(artist.lower(), 0)]
    counts += [artist_counts.get(p.lower(), 0) for p in split_artists(artist)]
    return max(counts)


def display_artist_for_key(key: str, artist: str | None) -> str:
    """Человекочитаемое имя для ключа карты: исходный регистр участника из строки."""
    if artist and artist.lower() == key:
        return artist
    for part in split_artists(artist):
        if part.lower() == key:
            return part
    return key


def first_artist_name(artist: str | None) -> str:
    """Основной исполнитель строки (первый участник, оригинальный регистр)."""
    parts = split_artists(artist)
    return parts[0] if parts else (artist or "")


_TRACK_NUM_RE = re.compile(r"^\s*\d{1,3}\s*[.)\]]?\s*[-–—]?\s*")


def parse_stem(stem: str) -> tuple[str, str] | None:
    """Парсит имя файла без расширения в (исполнитель, название).

    Понимает: "Исполнитель - Трек", номера треков ("01. ", "03 - "), тире
    других видов (–, —). Возвращает None, если разделитель не найден.
    """
    s = _TRACK_NUM_RE.sub("", stem.replace("–", "-").replace("—", "-"))
    if " - " in s:
        artist, title = s.split(" - ", 1)
    elif "-" in s and not s.startswith("-") and not s.endswith("-"):
        artist, title = s.split("-", 1)
    else:
        return None
    artist, title = artist.strip(), title.strip()
    if not artist or not title:
        return None
    return artist, title


CACHE_FILE_NAME = ".music_sorter_cache.json"
CACHE_VERSION = 2


def _default_cache_file(base_dst: Path) -> Path:
    """Файл кэша рядом с библиотекой; если она только для чтения — в папке программы."""
    candidate = base_dst / CACHE_FILE_NAME
    try:
        with open(candidate, "a", encoding="utf-8"):
            pass
        return candidate
    except OSError:
        import hashlib
        digest = hashlib.md5(str(base_dst.resolve()).encode("utf-8")).hexdigest()[:12]
        from .config import EXE_DIR
        return EXE_DIR / f".music_sorter_cache_{digest}.json"


def read_cache_date(base_dst: Path) -> str | None:
    """Дата последнего кэширования из кэш-файла библиотеки (или None)."""
    try:
        for candidate in (base_dst / CACHE_FILE_NAME, _default_cache_file(base_dst)):
            if candidate.exists():
                data = json.loads(candidate.read_text(encoding="utf-8"))
                cached_at = data.get("cached_at")
                if cached_at:
                    return str(cached_at)
    except Exception:
        pass
    return None


class TagCache:
    """Читает метаданные файла ровно один раз за сессию и кэширует на диск.

    Кэш хранит artist/title по относительным путям с mtime и размером файла:
    изменившиеся или новые файлы перечитываются, исчезнувшие выбрасываются.
    """

    def __init__(self, base_dst: Path | None = None, force: bool = False) -> None:
        self._entries: dict[Path, dict] = {}
        self._base_dst = base_dst
        self._force = force
        self._dirty = False
        self.cached_at: str | None = None
        self.cache_file: Path | None = None
        self.cache_fallback: bool = False
        if base_dst is not None and base_dst.exists():
            preferred = base_dst / CACHE_FILE_NAME
            self.cache_file = _default_cache_file(base_dst)
            self.cache_fallback = self.cache_file != preferred
            if preferred.exists() and self.cache_file == preferred:
                self._load_disk()

    # ---------- дисковый кэш ----------

    def _load_disk(self) -> None:
        try:
            data = json.loads(self.cache_file.read_text(encoding="utf-8"))
        except Exception:
            return
        if data.get("version") != CACHE_VERSION:
            return
        self.cached_at = data.get("cached_at")
        files = data.get("files")
        if not isinstance(files, dict):
            return
        for rel, entry in files.items():
            try:
                path = self._base_dst / rel
                st = path.stat()
            except (OSError, ValueError):
                continue  # файл удалён или путь битый
            if not isinstance(entry, dict):
                continue
            if entry.get("mtime") != st.st_mtime or entry.get("size") != st.st_size:
                continue  # файл изменился — перечитаем
            self._entries[path] = {"artist": entry.get("artist"), "title": entry.get("title") or ""}

    def save(self) -> bool:
        """Сохраняет кэш на диск. Возвращает True, если файл записан."""
        if self.cache_file is None or self._base_dst is None:
            return False
        files = {}
        for path, entry in self._entries.items():
            try:
                st = path.stat()
                rel = str(path.relative_to(self._base_dst))
            except (OSError, ValueError):
                continue  # в кэш библиотеки попадают только файлы внутри неё
            files[rel] = {"mtime": st.st_mtime, "size": st.st_size,
                          "artist": entry.get("artist"), "title": entry.get("title")}
        import datetime
        payload = {"version": CACHE_VERSION,
                   "cached_at": datetime.datetime.now().isoformat(timespec="seconds"),
                   "files": files}
        try:
            self.cache_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except OSError:
            return False
        self.cached_at = payload["cached_at"]
        self.cache_fallback = self.cache_file.name != CACHE_FILE_NAME
        self._dirty = False
        return True

    # ---------- чтение тегов ----------

    @staticmethod
    def _normalize_artist_raw(raw: str) -> str:
        """Приводит сырой тег исполнителя к разделителю-запятой.

        ID3 хранит несколько исполнителей через «/»; clean_filename потом
        вырезает его и склеивает строки («A/B» -> «AB»). Поэтому сначала:
        «;» и « / » -> «, »; склеенный «A/B» делим, только если одна из
        сторон многословная — иначе «AC/DC» превратилось бы в двоих.
        """
        raw = raw.replace(";", ",")
        raw = re.sub(r"\s+/\s+", ", ", raw)
        chunks = []
        for chunk in raw.split(", "):
            if "/" in chunk:
                subs = [s.strip() for s in chunk.split("/")]
                if any(" " in s for s in subs):
                    chunk = ", ".join(s for s in subs if s)
            chunks.append(chunk)
        return ", ".join(c for c in chunks if c)

    def _read_tags(self, path: Path, entry: dict) -> None:
        artist = None
        title = ""
        try:
            audio = MutagenFile(str(path))
        except Exception:
            audio = None
        if audio is not None:
            # Отдельный try: чтение отдельных тегов тоже может падать
            # (например, битые Vorbis-комментарии у FLAC/OGG -> ValueError).
            try:
                for tag in ('artist', 'TPE1', 'ARTIST', '©ART'):
                    if tag in audio:
                        raw = self._normalize_artist_raw(str(audio[tag][0]))
                        artist = clean_filename(raw)
                        if artist and artist.lower() == 'unknown':
                            artist = None
                        if artist:
                            break
                for tag in ('title', 'TIT2', 'TITLE', '©nam'):
                    if tag in audio:
                        title = str(audio[tag][0])
                        break
            except Exception:
                pass
        if not artist:
            parsed = parse_stem(path.stem)
            if parsed:
                artist = clean_filename(parsed[0])
        if not title:
            parsed = parse_stem(path.stem)
            title = parsed[1] if parsed else path.stem
        entry["artist"] = artist
        entry["title"] = title

    def _entry(self, path: Path) -> dict:
        entry = self._entries.get(path)
        if entry is None or self._force:
            entry = {}
            self._read_tags(path, entry)
            self._entries[path] = entry
            self._dirty = True
        return entry

    def get_artist(self, path: Path) -> str | None:
        return self._entry(path)["artist"]

    def get_title(self, path: Path) -> str:
        return self._entry(path)["title"]

    def get_track_key(self, path: Path, artist: str | None) -> str:
        return f"{normalize_string(artist)}_{normalize_string(self.get_title(path))}"

    def size(self) -> int:
        """Число треков в кэше (прочитанных из кэша или с диска)."""
        return len(self._entries)


def cache_library(base_dst: Path, log: LogFn, progress: ProgressFn,
                  force: bool = True) -> TagCache:
    """Полное (пере)кэширование библиотеки. Возвращает заполненный TagCache."""
    tag_cache = TagCache(base_dst, force=force)
    files = [p for p in base_dst.rglob('*')
             if p.is_file() and p.suffix.lower() in EXTENSIONS]
    total = len(files)
    for i, p in enumerate(files):
        tag_cache.get_artist(p)
        tag_cache.get_title(p)
        if total:
            progress((i + 1) / total)
    tag_cache.save()
    return tag_cache


@dataclass
class FolderIndex:
    """Предвычисленные ключи треков папки для O(1) проверки дубликатов."""
    track_keys: set = field(default_factory=set)      # глубоко, для папок исполнителей
    norm_stems: set = field(default_factory=set)      # глубоко (запасной вариант)
    shallow_stems: set = field(default_factory=set)   # только прямые дочерние файлы


@dataclass
class LibraryLayout:
    """Структура аудиотеки: зоны FLAC/DSD и карты папок исполнителей."""
    flac_dir_name: str = "FLAC"
    dsd_dir_name: str = "DSD"
    flac_artist_map: dict = field(default_factory=dict)
    dsd_artist_map: dict = field(default_factory=dict)
    common_artist_map: dict = field(default_factory=dict)
    index: dict = field(default_factory=dict)  # Path -> FolderIndex (лениво)
    # Сколько треков каждого исполнителя лежит в каждой папке (по содержимому):
    # artist_key -> {folder: count}. Позволяет находить папку по трекам внутри,
    # а не только по её имени (важно для общих папок нескольких исполнителей).
    flac_scores: dict = field(default_factory=dict)
    dsd_scores: dict = field(default_factory=dict)
    common_scores: dict = field(default_factory=dict)


def _add_score(scores: dict, artist_key: str, folder: Path) -> None:
    folders = scores.setdefault(artist_key, {})
    folders[folder] = folders.get(folder, 0) + 1


def build_folder_index(folder: Path, tag_cache: TagCache) -> FolderIndex:
    """Один проход по папке: ключи всех треков внутри."""
    idx = FolderIndex()
    if not folder.exists():
        return idx
    for p in folder.iterdir():
        if p.is_file() and p.suffix.lower() in EXTENSIONS:
            idx.shallow_stems.add(normalize_string(p.stem))
    for p in folder.rglob('*'):
        if p.is_file() and p.suffix.lower() in EXTENSIONS:
            p_artist = tag_cache.get_artist(p)
            idx.track_keys.add(tag_cache.get_track_key(p, p_artist))
            idx.norm_stems.add(normalize_string(p.stem))
    return idx


def analyze_library(base_dst: Path, languages: dict, tag_cache: TagCache) -> LibraryLayout:
    """Фаза 0–1: определяет зоны FLAC/DSD и карты существующих исполнителей."""
    layout = LibraryLayout()
    system_folders_lower = get_system_folders_set(languages)
    # «Вёдра» для свободных треків: домами не считаются никогда
    loose_folders_lower = set()
    for lang_val in languages.values():
        loose_folders_lower.add(str(lang_val.get("dir_other", "Прочее")).lower())
        loose_folders_lower.add(str(lang_val.get("dir_dupes", "Дубликаты")).lower())

    for d in base_dst.iterdir():
        if not (d.is_dir() and d.name.lower() not in system_folders_lower):
            continue
        try:
            if next(d.rglob('*.flac'), None) is not None:
                layout.flac_dir_name = d.name
            if next(d.rglob('*.dsf'), None) is not None or next(d.rglob('*.dff'), None) is not None:
                layout.dsd_dir_name = d.name
        except Exception:
            pass

    flac_root = base_dst / layout.flac_dir_name
    dsd_root = base_dst / layout.dsd_dir_name

    if flac_root.exists():
        for d in flac_root.iterdir():
            if d.is_dir():
                layout.flac_artist_map[d.name.lower()] = d
    if dsd_root.exists():
        for d in dsd_root.iterdir():
            if d.is_dir():
                layout.dsd_artist_map[d.name.lower()] = d

    ignored = {layout.flac_dir_name.lower(), layout.dsd_dir_name.lower()} | system_folders_lower
    for d in base_dst.iterdir():
        if d.is_dir() and d.name.lower() not in ignored:
            # Сама верхняя папка — тоже кандидат в папки исполнителей
            # (например, D:/Music/2r2r): треки лежат в ней напрямую.
            layout.common_artist_map.setdefault(d.name.lower(), d)
            for sub in d.iterdir():
                if sub.is_dir():
                    layout.common_artist_map[sub.name.lower()] = sub

    # Дозаполнение карт и счётчиков содержимого вглубь библиотеки.
    # Служебные папки здесь НЕ пропускаем: в Music_NEW/<исполнитель> лежат
    # вполне себе папки исполнителей, созданные порогом треков. Файлы в
    # корнях Прочее/Дубликаты безвредны: для них rel.parts слишком короткий.
    for root_dir, dirs, files in os.walk(base_dst):
        root_path = Path(root_dir)
        try:
            rel_parts = root_path.relative_to(base_dst).parts
        except ValueError:
            continue

        is_flac_zone = layout.flac_dir_name.lower() in [p.lower() for p in rel_parts]
        is_dsd_zone = layout.dsd_dir_name.lower() in [p.lower() for p in rel_parts]

        for file in files:
            if not any(file.lower().endswith(ext) for ext in EXTENSIONS):
                continue
            file_path = root_path / file

            # Счётчики содержимого: у какого исполнителя сколько треков в какой папке
            file_artist = tag_cache.get_artist(file_path)
            if file_artist:
                if is_flac_zone and flac_root.exists():
                    try:
                        rel = root_path.relative_to(flac_root)
                        if rel.parts:
                            for part in split_artists(file_artist):
                                _add_score(layout.flac_scores, part.lower(), flac_root / rel.parts[0])
                    except ValueError:
                        pass
                elif is_dsd_zone and dsd_root.exists():
                    try:
                        rel = root_path.relative_to(dsd_root)
                        if rel.parts:
                            for part in split_artists(file_artist):
                                _add_score(layout.dsd_scores, part.lower(), dsd_root / rel.parts[0])
                    except ValueError:
                        pass
                else:
                    if rel_parts and rel_parts[0].lower() in loose_folders_lower:
                        pass  # Прочее/Дубликаты — вёдра, не дома
                    else:
                        try:
                            rel = root_path.relative_to(base_dst)
                            # Дом: папка первого уровня для россыпи
                            # (Music/EBASHIT/t.mp3 -> EBASHIT) или вложенная
                            # папка исполнителя (Music/EBASHIT/Artist/t.mp3 -> Artist)
                            if len(rel.parts) == 1:
                                folder = base_dst / rel.parts[0]
                            elif len(rel.parts) >= 2:
                                folder = base_dst / rel.parts[0] / rel.parts[1]
                            else:
                                folder = None
                            if folder is not None:
                                for part in split_artists(file_artist):
                                    _add_score(layout.common_scores, part.lower(), folder)
                        except ValueError:
                            pass

            parsed = parse_stem(Path(file).stem)
            if not parsed:
                continue
            art = parsed[0].strip().lower()
            if not art:
                continue
                if is_flac_zone:
                    if art not in layout.flac_artist_map and flac_root.exists():
                        try:
                            rel = root_path.relative_to(flac_root)
                            if rel.parts:
                                layout.flac_artist_map[art] = flac_root / rel.parts[0]
                        except ValueError:
                            pass
                elif is_dsd_zone:
                    if art not in layout.dsd_artist_map and dsd_root.exists():
                        try:
                            rel = root_path.relative_to(dsd_root)
                            if rel.parts:
                                layout.dsd_artist_map[art] = dsd_root / rel.parts[0]
                        except ValueError:
                            pass
                else:
                    if art not in layout.common_artist_map:
                        try:
                            rel = root_path.relative_to(base_dst)
                            if len(rel.parts) >= 2:
                                layout.common_artist_map[art] = base_dst / rel.parts[0] / rel.parts[1]
                        except ValueError:
                            pass

    return layout


def _index_for(folder: Path, layout: LibraryLayout, tag_cache: TagCache) -> FolderIndex:
    idx = layout.index.get(folder)
    if idx is None:
        idx = build_folder_index(folder, tag_cache)
        layout.index[folder] = idx
    return idx


def run_sort(src: Path, base_dst: Path, threshold: int, clean_source: bool,
             tr: dict, languages: dict,
             log: LogFn, progress: ProgressFn,
             dry_run: bool = False, tag_cache: "TagCache | None" = None) -> dict:
    """Полный цикл: анализ -> решения -> перемещения. Возвращает статистику.

    tag_cache: переиспользуемый кэш тегов сессии (чтобы не перечитывать
    библиотеку при повторных прогонах). Создаётся автоматически при None.
    """
    system_folders_lower = get_system_folders_set(languages)
    if tag_cache is None:
        had_cache = (base_dst / CACHE_FILE_NAME).exists()
        tag_cache = TagCache(base_dst)
    else:
        had_cache = True

    log(tr.get("step0", "Step 0: Structural analysis...\n"))
    layout = analyze_library(base_dst, languages, tag_cache)
    if layout.flac_dir_name != "FLAC":
        log(tr.get("flac_zone", "-> FLAC zone: \"{}\"\n").format(layout.flac_dir_name))
    if layout.dsd_dir_name != "DSD":
        log(tr.get("dsd_zone", "-> DSD zone: \"{}\"\n").format(layout.dsd_dir_name))

    def lib_duplicate(item: Path, artist, ext, folder: Path, is_artist_folder: bool) -> bool:
        if not folder.exists():
            return False
        idx = _index_for(folder, layout, tag_cache)
        if is_artist_folder:
            return tag_cache.get_track_key(item, artist) in idx.track_keys
        return normalize_string(item.stem) in idx.shallow_stems

    log(tr.get("step2", "Step 2: Processing input files...\n"))
    dir_new_name = tr.get("dir_new", "Music_NEW")
    dir_other_name = tr.get("dir_other", "Прочее")
    dir_dupes_name = tr.get("dir_dupes", "Дубликаты")

    music_new_dir = base_dst / dir_new_name
    other_dir = base_dst / dir_other_name
    dupes_dir = base_dst / dir_dupes_name
    flac_zone = base_dst / layout.flac_dir_name
    dsd_zone = base_dst / layout.dsd_dir_name

    files_to_process = []
    artist_counts: dict = {}
    batch_seen_keys: set = set()

    for item in src.rglob('*'):
        if not (item.is_file() and item.suffix.lower() in EXTENSIONS):
            continue
        ext = item.suffix.lower()
        artist = tag_cache.get_artist(item)
        files_to_process.append((item, artist, ext))

        if not artist:
            continue

        track_key = tag_cache.get_track_key(item, artist)
        is_batch_dup = track_key in batch_seen_keys
        if ext == '.flac':
            art_key, art_folder = resolve_artist_folder(artist, layout.flac_artist_map, layout.flac_scores)
        elif ext in ('.dsf', '.dff'):
            art_key, art_folder = resolve_artist_folder(artist, layout.dsd_artist_map, layout.dsd_scores)
        else:
            art_key, art_folder = resolve_artist_folder(artist, layout.common_artist_map, layout.common_scores)
        is_lib_dup = False

        if ext == '.flac':
            if art_folder:
                is_lib_dup = lib_duplicate(item, artist, ext, art_folder, True)
            else:
                is_lib_dup = lib_duplicate(item, artist, ext, flac_zone, False)
        elif ext in ('.dsf', '.dff'):
            if art_folder:
                is_lib_dup = lib_duplicate(item, artist, ext, art_folder, True)
            else:
                is_lib_dup = lib_duplicate(item, artist, ext, dsd_zone, False)
        else:
            if art_folder:
                is_lib_dup = lib_duplicate(item, artist, ext, art_folder, True)
            else:
                found_other = False
                for lang_val in languages.values():
                    test_other = base_dst / lang_val.get("dir_other", "Прочее")
                    if test_other.exists() and lib_duplicate(item, artist, ext, test_other, False):
                        found_other = True
                        break
                if not found_other:
                    is_lib_dup = lib_duplicate(item, artist, ext, other_dir, False)

        if not is_batch_dup and not is_lib_dup:
            # Считаем трек каждому участнику: соло и фиты суммируются
            keys = {artist.lower()} | {p.lower() for p in split_artists(artist)}
            for k in keys:
                artist_counts[k] = artist_counts.get(k, 0) + 1
        batch_seen_keys.add(track_key)

    total_files = len(files_to_process)
    log(tr.get("found_files", "Files found: {} pcs.\n\n").format(total_files))

    stats = {
        "existing_catalog_tracks": 0, "flac_files": 0, "dsd_files": 0,
        "other_tracks": 0, "duplicates": 0,
    }
    planned_new_folders: set = set()

    def note_new_folder(folder: Path) -> None:
        if not folder.exists():
            planned_new_folders.add(folder)

    for idx, (item, artist, ext) in enumerate(files_to_process):
        is_artist_folder = False
        is_existing_catalog = False
        key_artist = artist  # канонический исполнитель для ключей дубликатов

        if ext == '.flac':
            art_key, art_folder = resolve_artist_folder(artist, layout.flac_artist_map, layout.flac_scores)
            if art_folder:
                target_folder = art_folder
                key_artist = display_artist_for_key(art_key, artist)
                is_artist_folder = True
            elif artist and max_artist_count(artist, artist_counts) >= threshold:
                key_artist = first_artist_name(artist)
                target_folder = flac_zone / key_artist
                is_artist_folder = True
                note_new_folder(target_folder)
            else:
                target_folder = flac_zone
        elif ext in ('.dsf', '.dff'):
            art_key, art_folder = resolve_artist_folder(artist, layout.dsd_artist_map, layout.dsd_scores)
            if art_folder:
                target_folder = art_folder
                key_artist = display_artist_for_key(art_key, artist)
                is_artist_folder = True
            elif artist and max_artist_count(artist, artist_counts) >= threshold:
                key_artist = first_artist_name(artist)
                target_folder = dsd_zone / key_artist
                is_artist_folder = True
                note_new_folder(target_folder)
            else:
                target_folder = dsd_zone
        else:
            art_key, art_folder = resolve_artist_folder(artist, layout.common_artist_map, layout.common_scores)
            if art_folder:
                target_folder = art_folder
                key_artist = display_artist_for_key(art_key, artist)
                is_artist_folder = True
                is_existing_catalog = True
            elif artist and max_artist_count(artist, artist_counts) >= threshold:
                key_artist = first_artist_name(artist)
                target_folder = music_new_dir / key_artist
                is_artist_folder = True
                note_new_folder(target_folder)
            else:
                target_folder = other_dir

        is_duplicate = lib_duplicate(item, key_artist, ext, target_folder, is_artist_folder)

        if is_duplicate:
            target_folder = dupes_dir
            dest_path = target_folder / item.name
            counter = 1
            while dest_path.exists():
                dest_path = target_folder / f"{item.stem}_копия{counter}{item.suffix}"
                counter += 1
            stats["duplicates"] += 1
            log_prefix = tr.get("dup_prefix", "[DUPLICATE]")
        else:
            dest_path = target_folder / item.name
            if ext == '.flac':
                stats["flac_files"] += 1
            elif ext in ('.dsf', '.dff'):
                stats["dsd_files"] += 1
            elif is_existing_catalog:
                stats["existing_catalog_tracks"] += 1
            elif target_folder == other_dir:
                stats["other_tracks"] += 1
            log_prefix = f"[{target_folder.relative_to(base_dst)}]"

        try:
            if dry_run:
                log(f"[DRY-RUN] -> {log_prefix} {item.name}  ==>  {dest_path}\n")
            else:
                target_folder.mkdir(parents=True, exist_ok=True)
                shutil.move(str(item), str(dest_path))
                log(f"-> {log_prefix} {item.name}\n")
        except Exception as e:
            log(tr.get("err_move", "Error moving {}: {}\n").format(item.name, e))
            if total_files > 0:
                progress((idx + 1) / total_files)
            continue

        # Симулируем/фиксируем перемещение в индексе: последующие файлы видят
        # уже перемещённые треки так же, как в оригинале видели живой диск.
        if target_folder != dupes_dir:
            fidx = _index_for(target_folder, layout, tag_cache)
            fidx.track_keys.add(tag_cache.get_track_key(item, key_artist))
            fidx.norm_stems.add(normalize_string(item.stem))

        if total_files > 0:
            progress((idx + 1) / total_files)

    def _count_under(root: Path) -> int:
        return sum(1 for f in planned_new_folders if root in f.parents)

    stats["new_music_new_folders"] = _count_under(music_new_dir)
    stats["new_flac_folders"] = _count_under(flac_zone)
    stats["new_dsd_folders"] = _count_under(dsd_zone)

    if clean_source:
        log(tr.get("step3", "\nStep 3: Post-sorting cleanup...\n"))
        if dry_run:
            log(tr.get("dry_skip_clean", "[DRY-RUN] Очистка пустых папок пропущена.\n"))
        else:
            deleted_src_folders = 0
            for root_dir, dirs, files in os.walk(str(src), topdown=False):
                root_path = Path(root_dir)
                if root_path == src:
                    continue
                try:
                    if not os.listdir(root_dir):
                        root_path.rmdir()
                        deleted_src_folders += 1
                except Exception:
                    pass
            if deleted_src_folders > 0:
                log(tr.get("del_folder_log", "-> Deleted directories: {}\n").format(deleted_src_folders))

    # Кэш на диск: после реальной сортировки — всегда (файлы переехали);
    # после dry-run — только если кэша ещё не было (первое кэширование).
    if not dry_run or not had_cache:
        if tag_cache.save() and tag_cache.cache_fallback:
            log(tr.get("cache_err", "") + "\n")

    return stats


def log_stats(stats: dict, tr: dict, log: LogFn) -> None:
    """Печать итоговой статистики (общая для GUI и CLI)."""
    log(tr.get("done_log", "\n=== COMPLETED ===\n"))
    log(tr.get("stat_exist", "Existing catalogs: {}\n").format(stats['existing_catalog_tracks']))
    log(tr.get("stat_new", "Music_NEW folders: {}\n").format(stats.get('new_music_new_folders', 0)))
    log(tr.get("stat_new_flac", "New FLAC folders: {}\n").format(stats.get('new_flac_folders', 0)))
    log(tr.get("stat_new_dsd", "New DSD folders: {}\n").format(stats.get('new_dsd_folders', 0)))
    log(tr.get("stat_flac", "FLAC files: {}\n").format(stats['flac_files']))
    log(tr.get("stat_dsd", "DSD tracks: {}\n").format(stats['dsd_files']))
    log(tr.get("stat_other", "Other category: {}\n").format(stats['other_tracks']))
    log(tr.get("stat_dupes", "Duplicates processed: {}\n").format(stats['duplicates']))


def unpack_music_new(base_dst: Path, languages: dict, tr: dict,
                     log: LogFn, dry_run: bool = False) -> int:
    """Вытаскивает треки из подпапок Music_NEW в её корень. Возвращает число перемещённых."""
    music_new_dir = None
    for lang_val in languages.values():
        test_dir = base_dst / lang_val.get("dir_new", "Music_NEW")
        if test_dir.exists():
            music_new_dir = test_dir
            break

    if not music_new_dir:
        raise FileNotFoundError(tr.get("unpack_info", "No folder found."))

    moved_files = 0
    for p in list(music_new_dir.rglob('*')):
        if p.is_file() and p.suffix.lower() in EXTENSIONS and p.parent != music_new_dir:
            dest_path = music_new_dir / p.name
            counter = 1
            while dest_path.exists():
                dest_path = music_new_dir / f"{p.stem}_копия{counter}{p.suffix}"
                counter += 1
            try:
                if dry_run:
                    log(f"[DRY-RUN] {tr.get('unpack_extracted', 'Extracted: {}').format(p.name)} ==> {dest_path}\n")
                else:
                    shutil.move(str(p), str(dest_path))
                    log(tr.get("unpack_extracted", "Extracted: {}\n").format(p.name))
                moved_files += 1
            except Exception as e:
                log(tr.get("unpack_err", "Error: {}\n").format(e))

    if not dry_run:
        for root_dir, dirs, files in os.walk(str(music_new_dir), topdown=False):
            root_path = Path(root_dir)
            if root_path != music_new_dir:
                try:
                    if not os.listdir(root_dir):
                        root_path.rmdir()
                except Exception:
                    pass

    return moved_files

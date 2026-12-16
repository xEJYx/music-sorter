"""GUI-слой на customtkinter. Не содержит логики сортировки — только вызовы core."""
from __future__ import annotations

import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from . import core
from .config import VERSION, load_config, load_translations, normalize_theme_key, save_config


def get_windows_accent_color() -> str:
    """Системный акцентный цвет из реестра Windows, fallback — фирменный синий."""
    try:
        import winreg
        registry = winreg.ConnectRegistry(None, winreg.HKEY_CURRENT_USER)
        key = winreg.OpenKey(registry, r"Software\Microsoft\Windows\DWM")
        value, _ = winreg.QueryValueEx(key, "AccentColor")
        bgr = value & 0x00ffffff
        r = bgr & 0xff
        g = (bgr >> 8) & 0xff
        b = (bgr >> 16) & 0xff
        return f"#{r:02x}{g:02x}{b:02x}"
    except Exception:
        return "#1f538d"


def adjust_color(hex_str: str, factor: float) -> str:
    """Осветление/затемнение HEX-цвета для hover/border оттенков."""
    try:
        hex_str = hex_str.lstrip('#')
        r = int(hex_str[0:2], 16)
        g = int(hex_str[2:4], 16)
        b = int(hex_str[4:6], 16)
        return f"#{max(0, min(255, int(r * factor))):02x}{max(0, min(255, int(g * factor))):02x}{max(0, min(255, int(b * factor))):02x}"
    except Exception:
        return hex_str


class MusicSorterApp:
    def __init__(self) -> None:
        self.languages = load_translations()
        self.config = load_config()

        self.accent = get_windows_accent_color()
        self.hover = adjust_color(self.accent, 0.8)
        self.border = adjust_color(self.accent, 1.2)
        self.pulse = adjust_color(self.accent, 1.4)

        self.theme_key = normalize_theme_key(self.config.get("theme", "auto"))
        # Кэш тегов текущей сессии: один на библиотеку, переживает прогоны
        # до перезапуска приложения.
        self._tag_cache: core.TagCache | None = None
        self._tag_cache_dst: str = ""

        self.root = ctk.CTk()
        self.root.geometry("640x790")
        self.root.minsize(600, 720)

        self._build_ui()
        self.apply_language(self.config.get("lang", "Русский"))

    # ---------- интерфейс ----------

    def _build_ui(self) -> None:
        self.set_appearance(self.theme_key)

        header = ctk.CTkFrame(self.root, fg_color="transparent")
        header.pack(fill="x", padx=20, pady=(20, 5))

        self.theme_label = ctk.CTkLabel(header, text="Тема:", font=ctk.CTkFont(weight="bold"))
        self.theme_label.pack(side="left", padx=(0, 8))

        self.theme_btn = ctk.CTkButton(header, text="", width=90, height=28,
                                       fg_color=self.accent, hover_color=self.hover,
                                       border_width=1, border_color=self.border, command=self.cycle_theme)
        self.theme_btn.pack(side="left")

        self.lang_menu = ctk.CTkOptionMenu(header, values=list(self.languages.keys()), width=110, height=28,
                                           fg_color=self.accent, button_color=self.accent,
                                           button_hover_color=self.hover, command=self.apply_language)
        self.lang_menu.pack(side="right")
        self.lang_menu.set(self.config.get("lang", "Русский"))

        self.lang_label = ctk.CTkLabel(header, text="Язык:", font=ctk.CTkFont(weight="bold"))
        self.lang_label.pack(side="right", padx=8)

        main = ctk.CTkFrame(self.root)
        main.pack(fill="both", expand=True, padx=20, pady=(5, 20))

        self.label_src = ctk.CTkLabel(main, text="Исходная папка:")
        self.label_src.pack(anchor='w', padx=15, pady=(15, 2))
        src_box = ctk.CTkFrame(main, fg_color="transparent")
        src_box.pack(fill="x", padx=15, pady=2)
        self.entry_src = ctk.CTkEntry(src_box)
        self.entry_src.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.entry_src.insert(0, self.config.get("src_dir", ""))
        self.btn_browse_src = ctk.CTkButton(src_box, text="Обзор", width=90,
                                            fg_color=self.accent, hover_color=self.hover,
                                            border_width=1, border_color=self.border,
                                            command=lambda: self.browse(self.entry_src))
        self.btn_browse_src.pack(side="right")

        self.label_dst = ctk.CTkLabel(main, text="Целевая папка:")
        self.label_dst.pack(anchor='w', padx=15, pady=(10, 2))
        dst_box = ctk.CTkFrame(main, fg_color="transparent")
        dst_box.pack(fill="x", padx=15, pady=2)
        self.entry_dst = ctk.CTkEntry(dst_box)
        self.entry_dst.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.entry_dst.insert(0, self.config.get("dst_dir", ""))
        self.btn_browse_dst = ctk.CTkButton(dst_box, text="Обзор", width=90,
                                            fg_color=self.accent, hover_color=self.hover,
                                            border_width=1, border_color=self.border,
                                            command=lambda: self.browse(self.entry_dst))
        self.btn_browse_dst.pack(side="right")

        cache_row = ctk.CTkFrame(main, fg_color="transparent")
        cache_row.pack(fill="x", padx=15, pady=(4, 0))
        self.btn_cache = ctk.CTkButton(cache_row, text="", width=170, height=26,
                                       fg_color="transparent", hover_color=self.hover,
                                       border_width=1, border_color=self.border,
                                       command=self.cache_now)
        self.btn_cache.pack(side="left")
        self.label_cache = ctk.CTkLabel(cache_row, text="", font=ctk.CTkFont(size=12))
        self.label_cache.pack(side="left", padx=(10, 0))
        self.entry_dst.bind("<FocusOut>", lambda _e: self.update_cache_label())

        config_frame = ctk.CTkFrame(main, border_width=1, border_color="#555555")
        config_frame.pack(fill="x", padx=15, pady=15)
        inner = ctk.CTkFrame(config_frame, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=12, pady=12)

        self.label_thresh = ctk.CTkLabel(inner, text="Порог треков:")
        self.label_thresh.pack(side="left", anchor='w', pady=4)
        self.entry_threshold = ctk.CTkEntry(inner, width=50)
        self.entry_threshold.pack(side="left", padx=10, pady=4)
        self.entry_threshold.insert(0, str(self.config.get("threshold", 3)))

        checks = ctk.CTkFrame(main, fg_color="transparent")
        checks.pack(fill="x", padx=15, pady=(0, 10))
        self.chk_clean_var = tk.BooleanVar(value=self.config.get("clean_source", False))
        self.chk_clean = ctk.CTkCheckBox(checks, text="Очищать пустые папки", variable=self.chk_clean_var,
                                         fg_color=self.accent, hover_color=self.hover)
        self.chk_clean.pack(anchor='w')
        self.chk_dry_var = tk.BooleanVar(value=self.config.get("dry_run", False))
        self.chk_dry = ctk.CTkCheckBox(checks, text="Пробный прогон", variable=self.chk_dry_var,
                                       fg_color=self.accent, hover_color=self.hover)
        self.chk_dry.pack(anchor='w', pady=(6, 0))

        self.btn_start = ctk.CTkButton(main, text="Запустить сортировку", height=40,
                                       font=ctk.CTkFont(size=14, weight="bold"),
                                       fg_color=self.accent, hover_color=self.hover,
                                       border_width=1, border_color=self.border,
                                       command=self.start_sorting)
        self.btn_start.pack(fill="x", padx=15, pady=(10, 5))

        self.btn_unpack = ctk.CTkButton(main, text="Распаковать Music_NEW", height=32,
                                        fg_color="transparent", hover_color=self.hover,
                                        border_width=1, border_color=self.border,
                                        command=self.unpack)
        self.btn_unpack.pack(fill="x", padx=15, pady=(0, 12))

        self.progress_bar = ctk.CTkProgressBar(main, progress_color=self.accent, mode="determinate")
        self.progress_bar.pack(fill="x", padx=15, pady=(10, 2))
        self.progress_bar.set(0.0)

        self.activity_bar = ctk.CTkProgressBar(main, height=4, progress_color=self.pulse, mode="indeterminate")
        self.activity_bar.pack(fill="x", padx=15, pady=(0, 12))
        self.activity_bar.set(0.5)

        self.label_log = ctk.CTkLabel(main, text="Лог:")
        self.label_log.pack(anchor='w', padx=15, pady=(5, 2))

        self.text_log = ctk.CTkTextbox(main, height=160, wrap="word")
        self.text_log.pack(fill="both", expand=True, padx=15, pady=(0, 15))

    # ---------- утилиты GUI ----------

    def tr(self) -> dict:
        lang = self.lang_menu.get()
        return self.languages.get(lang, list(self.languages.values())[0])

    def log(self, message: str) -> None:
        self.root.after(0, lambda m=message: (self.text_log.insert("end", m), self.text_log.see("end")))

    def progress(self, value: float) -> None:
        self.root.after(0, lambda v=value: self.progress_bar.set(v))

    def theme_text(self, key: str) -> str:
        tr = self.tr()
        return tr.get(f"theme_{key}", key)

    def set_appearance(self, mode_key: str) -> None:
        theme_map = {"light": "light", "dark": "dark", "auto": "system"}
        ctk.set_appearance_mode(theme_map.get(mode_key, "system"))

    def cycle_theme(self) -> None:
        keys = ["auto", "dark", "light"]
        self.theme_key = keys[(keys.index(self.theme_key) + 1) % len(keys)]
        self.theme_btn.configure(text=self.theme_text(self.theme_key))
        self.set_appearance(self.theme_key)

    def apply_language(self, lang_name: str) -> None:
        tr = self.languages.get(lang_name, list(self.languages.values())[0])
        self.root.title(f"{tr.get('app_title', 'Аудио-Сортировщик')} {VERSION}")
        self.theme_label.configure(text=tr.get("theme_lbl", "Тема:"))
        self.lang_label.configure(text=tr.get("lang_lbl", "Язык:"))
        self.label_src.configure(text=tr.get("src_lbl", "Исходная папка:"))
        self.label_dst.configure(text=tr.get("dst_lbl", "Целевая папка:"))
        self.btn_browse_src.configure(text=tr.get("browse_btn", "Обзор"))
        self.btn_browse_dst.configure(text=tr.get("browse_btn", "Обзор"))
        self.label_thresh.configure(text=tr.get("thresh_lbl", "Порог треков:"))
        self.chk_clean.configure(text=tr.get("clean_chk", "Удалять пустые папки"))
        self.chk_dry.configure(text=tr.get("dry_chk", "Пробный прогон (ничего не перемещать)"))
        self.btn_start.configure(text=tr.get("start_btn", "Запустить сортировку"))
        self.btn_unpack.configure(text=tr.get("unpack_btn", "Распаковать Music_NEW"))
        self.label_log.configure(text=tr.get("log_lbl", "Лог:"))
        self.theme_btn.configure(text=self.theme_text(self.theme_key))
        self.btn_cache.configure(text=tr.get("cache_btn", "Cache library"))
        self.update_cache_label()
        self.save_current_config(lang_name)

    def save_current_config(self, lang: str) -> None:
        try:
            thresh = int(self.entry_threshold.get())
        except ValueError:
            thresh = 3
        save_config(
            self.entry_src.get().strip(), self.entry_dst.get().strip(), thresh,
            self.chk_clean_var.get(), self.chk_dry_var.get(),
            self.theme_key, lang
        )

    def browse(self, entry_field) -> None:
        folder = filedialog.askdirectory()
        if folder:
            entry_field.delete(0, "end")
            entry_field.insert(0, folder)
            if entry_field is self.entry_dst:
                self.update_cache_label()

    def update_cache_label(self) -> None:
        """Подпись с датой кэша под выбранной библиотекой."""
        tr = self.tr()
        base_dst = Path(self.entry_dst.get().strip())
        cached_at = core.read_cache_date(base_dst) if base_dst.exists() else None
        if cached_at:
            text = tr.get("cache_date", "Last cached: {}").format(cached_at)
        else:
            text = tr.get("cache_none", "No cache found")
        self.label_cache.configure(text=text)

    def _session_tag_cache(self, base_dst: Path) -> core.TagCache:
        """Кэш тегов сессии: переиспользуется, пока не сменилась библиотека."""
        key = str(base_dst)
        if self._tag_cache is None or self._tag_cache_dst != key:
            self._tag_cache = core.TagCache(base_dst)
            self._tag_cache_dst = key
        return self._tag_cache

    def cache_now(self) -> None:
        tr = self.tr()
        base_dst = Path(self.entry_dst.get().strip())
        if not base_dst.exists():
            messagebox.showerror(tr.get("error_title", "Error"), tr.get("err_exist", "Directories do not exist!"))
            return

        self.save_current_config(self.lang_menu.get())
        self.btn_cache.configure(state="disabled")
        self.activity_bar.configure(mode="indeterminate")
        self.activity_bar.start()
        self.log(tr.get("cache_start", "Caching the library...\n"))
        threading.Thread(target=self._cache_worker,
                         args=(base_dst, tr), daemon=True).start()

    def _cache_worker(self, base_dst: Path, tr: dict) -> None:
        try:
            started = time.monotonic()
            tag_cache = core.cache_library(base_dst, self.log, self.progress)
            elapsed = time.monotonic() - started
            self._tag_cache = tag_cache
            self._tag_cache_dst = str(base_dst)
            self.log(tr.get("cache_done", "Caching finished: {} tracks in {:.1f} s.\n").format(
                tag_cache.size(), elapsed))
            self.root.after(0, self.update_cache_label)
        except Exception as e:
            self.log(tr.get("crit_err", "\n[CRITICAL ERROR]: {}\n").format(str(e)))
        finally:
            self.root.after(0, self._unlock_ui)

    # ---------- действия ----------

    def start_sorting(self) -> None:
        tr = self.tr()
        src = Path(self.entry_src.get().strip())
        base_dst = Path(self.entry_dst.get().strip())
        dry = self.chk_dry_var.get()

        try:
            threshold = int(self.entry_threshold.get())
        except ValueError:
            messagebox.showerror(tr.get("error_title", "Error"), tr.get("err_thresh", "Invalid threshold!"))
            return

        if not src.exists() or not base_dst.exists():
            messagebox.showerror(tr.get("error_title", "Error"), tr.get("err_exist", "Directories do not exist!"))
            return

        self.save_current_config(self.lang_menu.get())

        confirm_text = tr.get("confirm_dry") if dry else tr.get("confirm_text")
        if not messagebox.askyesno(tr.get("confirm_title", "Confirm"), confirm_text or "Proceed?"):
            return

        self.btn_start.configure(state="disabled")
        self.btn_cache.configure(state="disabled")
        self.progress_bar.configure(progress_color=self.accent)
        self.progress_bar.set(0.0)
        self.activity_bar.configure(mode="indeterminate")
        self.activity_bar.start()

        self.text_log.delete("1.0", "end")
        start_msg = tr.get("start_dry_log" if dry else "start_log", "Starting...\n")
        self.text_log.insert("end", start_msg.format(threshold))

        threading.Thread(target=self._sort_worker,
                         args=(src, base_dst, threshold, tr, dry), daemon=True).start()

    def _sort_worker(self, src: Path, base_dst: Path, threshold: int, tr: dict, dry: bool) -> None:
        try:
            stats = core.run_sort(src, base_dst, threshold, self.chk_clean_var.get(),
                                  tr, self.languages, self.log, self.progress, dry_run=dry,
                                  tag_cache=self._session_tag_cache(base_dst))
            self.root.after(0, self.update_cache_label)
            self.root.after(0, lambda: self._finish(stats, tr))
        except Exception as e:
            self.log(tr.get("crit_err", "\n[CRITICAL ERROR]: {}\n").format(str(e)))
            self.root.after(0, self._unlock_ui)

    def _finish(self, stats: dict, tr: dict) -> None:
        self.activity_bar.stop()
        self.activity_bar.configure(mode="determinate")
        self.activity_bar.set(0.5)
        self._unlock_ui()
        core.log_stats(stats, tr, self.log)
        messagebox.showinfo(tr.get("success_title", "Success"), tr.get("success_msg", "Done!"))

    def _unlock_ui(self) -> None:
        self.btn_start.configure(state="normal")
        self.btn_cache.configure(state="normal")
        self.activity_bar.stop()

    def unpack(self) -> None:
        tr = self.tr()
        base_dst = Path(self.entry_dst.get().strip())
        if not base_dst.exists():
            messagebox.showerror(tr.get("error_title", "Error"), tr.get("err_exist", "Directories do not exist!"))
            return

        self.text_log.delete("1.0", "end")
        self.text_log.insert("end", tr.get("unpack_start", "Unpacking initialization...\n"))

        try:
            moved = core.unpack_music_new(base_dst, self.languages, tr, self.log,
                                          dry_run=self.chk_dry_var.get())
        except FileNotFoundError as e:
            messagebox.showinfo(tr.get("info_title", "Info"), str(e))
            return

        self.text_log.insert("end", tr.get("unpack_done", "Completed.\n").format(moved, 0))
        messagebox.showinfo(tr.get("success_title", "Success"),
                            tr.get("unpack_success", "Extracted {}").format(moved))

    def run(self) -> None:
        self.root.mainloop()


def run_gui() -> None:
    MusicSorterApp().run()

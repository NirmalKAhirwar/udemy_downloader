"""Tkinter desktop GUI for the Udemy Business downloader (dark theme)."""

from __future__ import annotations

import json
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font as tkfont, ttk
from typing import Optional
from urllib.parse import urlparse

from .api import UdemyClient
from .cli import load_config, project_path
from .cookies import CookieStore
from .downloader import Downloader
from .models import EnrolledCourse
from .utils import (
    UdemyDownloaderError,
    add_log_handler,
    add_progress_handler,
    clean_course_title,
    human_size,
    log,
    parse_udemy_url,
    remove_log_handler,
    remove_progress_handler,
)

SETTINGS_FILE = "gui_settings.json"
DEFAULT_SETTINGS = {
    "url": (
        "https://ltm.udemy.com/course/building-a-processor-with-verilog-hdl-from-scratch/"
        "learn/lecture/35747662#overview"
    ),
    "portal_domain": "ltm.udemy.com",
    "cookies_path": "cookies.json",
    "output_dir": "downloads",
    "quality": "best",
    "prefer": "mp4",
    "subtitles": True,
    "embed_subtitles": False,
    "resume": True,
    "force": False,
    "dry_run": False,
    "workers": 5,
    "chapter": "",
    "lecture": "",
}

BG = "#10121a"
CARD = "#1a1d29"
ROW = "#222636"
ENTRY_BG = "#262b3d"
BORDER = "#343a52"
FG = "#e9ebf7"
MUTED = "#9aa2bd"
ACCENT = "#7c6cff"
ACCENT_HOVER = "#8f81ff"
ACCENT_PRESSED = "#6353d6"
OK = "#43d9a3"
ERROR = "#ff6b81"
INFO = "#6cc7ff"
FONT = ("TkDefaultFont", 10)
FONT_SMALL = ("TkDefaultFont", 9)
FONT_BOLD = ("TkDefaultFont", 10, "bold")
FONT_TITLE = ("TkDefaultFont", 16, "bold")
FONT_SUBTITLE = ("TkDefaultFont", 9)
MAX_ROWS = 5


def _make_fonts() -> tuple[tkfont.Font, ...]:
    base = tkfont.nametofont("TkDefaultFont")
    fonts = []
    for size, weight in ((10, "normal"), (9, "normal"), (10, "bold"), (16, "bold"), (9, "normal")):
        font = base.copy()
        font.configure(size=size, weight=weight)
        fonts.append(font)
    return tuple(fonts)


def load_settings() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    path = Path(SETTINGS_FILE)
    if path.is_file():
        try:
            settings.update(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, ValueError):
            pass
    return settings


def resolve_cookie_path(raw: str) -> Path:
    """Accept a cookies.json file or a folder containing cookies*.json."""
    path = project_path(raw, "cookies.json")
    if path.is_dir():
        candidates = sorted(path.glob("cookies*.json"), key=lambda item: item.stat().st_mtime, reverse=True)
        if not candidates:
            raise UdemyDownloaderError(f"No cookies*.json file found in folder: {path}")
        return candidates[0]
    return path


def enrolled_course_url(course: EnrolledCourse, domain: str) -> str:
    """Build a course link for the selected enrolled course on the chosen portal."""
    host = domain.strip().lower() or "ltm.udemy.com"
    return f"https://{host}/course/{course.slug}/"


def apply_dark_theme(root: tk.Tk) -> None:
    global FONT, FONT_SMALL, FONT_BOLD, FONT_TITLE, FONT_SUBTITLE
    FONT, FONT_SMALL, FONT_BOLD, FONT_TITLE, FONT_SUBTITLE = _make_fonts()

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    root.configure(bg=BG)
    root.option_add("*Background", BG)
    root.option_add("*Foreground", FG)
    root.option_add("*Font", FONT)
    root.option_add("*TCombobox*Listbox.background", ENTRY_BG)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
    root.option_add("*Listbox.background", ENTRY_BG)
    root.option_add("*Listbox.foreground", FG)
    root.option_add("*Listbox.selectBackground", ACCENT)
    root.option_add("*Listbox.selectForeground", "#ffffff")

    style.configure(".", font=FONT, background=BG, foreground=FG)
    style.configure("TFrame", background=BG)
    style.configure("Header.TFrame", background=BG)
    style.configure("Card.TFrame", background=CARD)
    style.configure("Row.TFrame", background=ROW)
    style.configure("TLabelframe", background=CARD, foreground=FG, bordercolor=BORDER, relief="flat")
    style.configure("Card.TLabelframe", background=CARD, foreground=FG, bordercolor=BORDER, relief="flat")
    style.configure("TLabelframe.Label", background=CARD, foreground=ACCENT, font=FONT_BOLD)
    style.configure("Card.TLabelframe.Label", background=CARD, foreground=ACCENT, font=FONT_BOLD)

    style.configure("TLabel", background=BG, foreground=FG, font=FONT)
    style.configure("Card.TLabel", background=CARD, foreground=FG, font=FONT)
    style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=FONT_SMALL)
    style.configure("MutedCard.TLabel", background=CARD, foreground=MUTED, font=FONT_SMALL)
    style.configure("Header.TLabel", background=BG, foreground=FG, font=FONT_TITLE)
    style.configure("SubHeader.TLabel", background=BG, foreground=MUTED, font=FONT_SUBTITLE)
    style.configure("Badge.TLabel", background=ACCENT, foreground="#ffffff", font=FONT_BOLD, padding=(10, 4))
    style.configure("Size.TLabel", background=ROW, foreground=INFO, font=FONT_BOLD)
    style.configure("Row.TLabel", background=ROW, foreground=FG, font=FONT_SMALL)
    style.configure("RowDetail.TLabel", background=ROW, foreground=MUTED, font=FONT_SMALL)

    style.configure(
        "TButton", background=ENTRY_BG, foreground=FG, bordercolor=BORDER,
        padding=(10, 6), font=FONT_BOLD,
    )
    style.map(
        "TButton",
        background=[("active", BORDER), ("pressed", ACCENT_PRESSED), ("disabled", ROW)],
        foreground=[("disabled", MUTED)],
    )
    style.configure(
        "Accent.TButton", background=ACCENT, foreground="#ffffff", bordercolor=ACCENT,
        padding=(14, 7), font=FONT_BOLD,
    )
    style.map(
        "Accent.TButton",
        background=[("active", ACCENT_HOVER), ("pressed", ACCENT_PRESSED), ("disabled", ROW)],
        foreground=[("disabled", MUTED)],
    )
    style.configure("Danger.TButton", background="#3a2130", foreground=ERROR, bordercolor=ERROR, padding=(10, 6))
    style.map("Danger.TButton", background=[("active", "#4a2837"), ("disabled", ROW)])

    style.configure(
        "TEntry", fieldbackground=ENTRY_BG, foreground=FG, insertcolor=FG,
        bordercolor=BORDER, padding=5,
    )
    style.configure(
        "TCombobox", fieldbackground=ENTRY_BG, background=ENTRY_BG, foreground=FG,
        arrowcolor=FG, bordercolor=BORDER, padding=4,
        selectbackground=ACCENT, selectforeground="#ffffff",
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", ENTRY_BG), ("disabled", ROW)],
        background=[("readonly", ENTRY_BG), ("disabled", ROW)],
        foreground=[("readonly", FG), ("disabled", MUTED)],
        selectbackground=[("readonly", ACCENT), ("disabled", ROW)],
        selectforeground=[("readonly", "#ffffff"), ("disabled", MUTED)],
        arrowcolor=[("disabled", MUTED)],
    )
    style.configure(
        "TSpinbox", fieldbackground=ENTRY_BG, foreground=FG, arrowcolor=FG,
        bordercolor=BORDER, padding=4,
    )
    style.configure("TCheckbutton", background=CARD, foreground=FG, indicatorsize=14, padding=2)
    style.map("TCheckbutton", background=[("active", CARD)])

    style.configure(
        "TProgressbar", troughcolor=ENTRY_BG, background=ACCENT,
        bordercolor=CARD, lightcolor=ACCENT, darkcolor=ACCENT, thickness=8,
    )
    style.configure(
        "Success.Horizontal.TProgressbar", troughcolor=ENTRY_BG, background=OK,
        bordercolor=ROW, lightcolor=OK, darkcolor=OK, thickness=8,
    )
    style.configure(
        "Danger.Horizontal.TProgressbar", troughcolor=ENTRY_BG, background=ERROR,
        bordercolor=ROW, lightcolor=ERROR, darkcolor=ERROR, thickness=8,
    )
    style.configure("TScrollbar", background=ENTRY_BG, troughcolor=BG, arrowcolor=FG, bordercolor=BG)


class ProgressRow:
    """One live per-lecture progress bar."""

    def __init__(self, parent: ttk.Frame, index: int):
        self.frame = ttk.Frame(parent, style="Row.TFrame")
        self.label = ttk.Label(self.frame, text=f"Slot {index} — idle", style="Row.TLabel", anchor=tk.W)
        self.bar = ttk.Progressbar(self.frame, mode="determinate", maximum=100, value=0)
        self.detail = ttk.Label(self.frame, text="", style="RowDetail.TLabel", anchor=tk.E, width=16)
        self.label.grid(row=0, column=0, sticky=tk.EW, padx=(8, 6), pady=3)
        self.bar.grid(row=0, column=1, sticky=tk.EW, padx=6, pady=3)
        self.detail.grid(row=0, column=2, sticky=tk.E, padx=(6, 8), pady=3)
        self.frame.columnconfigure(1, weight=1)
        self.frame.pack(fill=tk.X, pady=2)

    def reset(self, index: int) -> None:
        self.bar.stop()
        self.bar.configure(mode="determinate", style="TProgressbar", value=0)
        self.label.configure(text=f"Slot {index} — idle")
        self.detail.configure(text="")


class DownloaderGui:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings = load_settings()
        self.queue: queue.Queue = queue.Queue()
        self.cancel_event = threading.Event()
        self.busy = False
        self.current_action = "Ready"
        self.size_cache: dict = {}
        self.slot_by_key: dict[str, int] = {}
        self.active_slots: set[int] = set()
        self.next_slot = 0
        self.enrolled_courses: list[EnrolledCourse] = []
        self.course_by_label: dict[str, EnrolledCourse] = {}
        self.selected_course_id: Optional[int] = None
        self.updating_courses = False

        self.url_var = tk.StringVar(value=str(self.settings["url"]))
        self.course_var = tk.StringVar(value="Loading enrolled courses…")
        self.domain_var = tk.StringVar(value=str(self.settings["portal_domain"]))
        self.cookies_var = tk.StringVar(value=str(self.settings["cookies_path"]))
        self.output_var = tk.StringVar(value=str(self.settings["output_dir"]))
        self.quality_var = tk.StringVar(value=str(self.settings["quality"]))
        self.prefer_var = tk.StringVar(value=str(self.settings["prefer"]))
        self.subtitles_var = tk.BooleanVar(value=bool(self.settings["subtitles"]))
        self.embed_var = tk.BooleanVar(value=bool(self.settings["embed_subtitles"]))
        self.resume_var = tk.BooleanVar(value=bool(self.settings["resume"]))
        self.force_var = tk.BooleanVar(value=bool(self.settings["force"]))
        self.dry_run_var = tk.BooleanVar(value=bool(self.settings["dry_run"]))
        self.workers_var = tk.StringVar(value=str(self.settings["workers"]))
        self.chapter_var = tk.StringVar(value=str(self.settings["chapter"]))
        self.lecture_var = tk.StringVar(value=str(self.settings["lecture"]))
        self.status_var = tk.StringVar(value="Ready")
        self.overall_var = tk.StringVar(value="Overall: waiting")
        self.overall_pct_var = tk.StringVar(value="0%")
        self.activity_var = tk.StringVar(value="Idle")
        self.size_var = tk.StringVar(value="Full course: not estimated yet")

        saved_domain = self.domain_var.get().strip().lower()
        try:
            link_host = parse_udemy_url(self.url_var.get()).host
        except UdemyDownloaderError:
            link_host = ""
        # Keep a manually chosen portal, but follow the link when they match.
        self.domain_manual = bool(saved_domain) and saved_domain != link_host

        apply_dark_theme(root)
        self._build_widgets()
        self._auto_domain()
        self.url_var.trace_add("write", lambda *_: self._auto_domain())
        add_log_handler(self._log_handler)
        add_progress_handler(self._progress_handler)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(120, self._drain_queue)
        self._start_courses()

    # ------------------------------------------------------------------ UI

    def _build_widgets(self) -> None:
        root = self.root
        root.title("Udemy Downloader")
        root.geometry("1120x860")
        root.minsize(920, 700)

        main = ttk.Frame(root, padding=14)
        main.pack(fill=tk.BOTH, expand=True)
        main.columnconfigure(0, weight=1)

        header = ttk.Frame(main, style="Header.TFrame")
        header.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(header, text="UDEMY DOWNLOADER", style="Header.TLabel").pack(side=tk.LEFT)
        ttk.Label(
            header,
            text="   Paste a link · edit the portal · download with live progress",
            style="SubHeader.TLabel",
        ).pack(side=tk.LEFT, pady=(6, 0))
        self.badge = ttk.Label(header, textvariable=self.status_var, style="Badge.TLabel")
        self.badge.pack(side=tk.RIGHT)

        top = ttk.LabelFrame(main, text="Course & portal", style="Card.TLabelframe", padding=10)
        top.pack(fill=tk.X)
        top.columnconfigure(1, weight=1)

        ttk.Label(top, text="Enrolled course:", style="Card.TLabel").grid(row=0, column=0, sticky=tk.W)
        self.courses_combo = ttk.Combobox(
            top, textvariable=self.course_var, state="readonly", width=88
        )
        self.courses_combo.grid(row=0, column=1, columnspan=3, sticky=tk.EW, padx=6, pady=3)
        self.courses_combo.bind("<<ComboboxSelected>>", self._on_course_selected)
        self.courses_button = ttk.Button(
            top, text="Refresh courses", command=self._start_courses, width=16
        )
        self.courses_button.grid(row=0, column=4, padx=3)

        ttk.Label(top, text="Course / lecture link:", style="Card.TLabel").grid(row=1, column=0, sticky=tk.W)
        ttk.Entry(top, textvariable=self.url_var, width=90).grid(
            row=1, column=1, columnspan=3, sticky=tk.EW, padx=6, pady=3
        )
        ttk.Button(top, text="Paste", command=self._paste_url, width=9).grid(row=1, column=4, padx=3)

        ttk.Label(top, text="Portal domain:", style="Card.TLabel").grid(row=2, column=0, sticky=tk.W)
        domain_entry = ttk.Entry(top, textvariable=self.domain_var, width=32)
        domain_entry.grid(row=2, column=1, sticky=tk.W, padx=6, pady=3)
        domain_entry.bind("<KeyPress>", lambda *_: setattr(self, "domain_manual", True))
        ttk.Label(
            top,
            text="Choose an enrolled course above, paste a link, or edit the portal for another site",
            style="MutedCard.TLabel",
        ).grid(row=2, column=2, columnspan=3, sticky=tk.W)

        files = ttk.LabelFrame(main, text="Cookies & output", style="Card.TLabelframe", padding=10)
        files.pack(fill=tk.X, pady=(10, 0))
        files.columnconfigure(1, weight=1)

        ttk.Label(files, text="Cookies file / folder:", style="Card.TLabel").grid(row=0, column=0, sticky=tk.W)
        ttk.Entry(files, textvariable=self.cookies_var).grid(row=0, column=1, sticky=tk.EW, padx=6, pady=3)
        ttk.Button(files, text="File…", command=self._browse_cookies_file).grid(row=0, column=2, padx=2)
        ttk.Button(files, text="Folder…", command=self._browse_cookies_folder).grid(row=0, column=3, padx=2)
        ttk.Button(files, text="Refresh cookies", command=self._refresh_cookies_status).grid(row=0, column=4, padx=2)

        ttk.Label(files, text="Output folder:", style="Card.TLabel").grid(row=1, column=0, sticky=tk.W)
        ttk.Entry(files, textvariable=self.output_var).grid(row=1, column=1, sticky=tk.EW, padx=6, pady=3)
        ttk.Button(files, text="Browse…", command=self._browse_output).grid(row=1, column=2, padx=2)

        options = ttk.LabelFrame(main, text="Download options", style="Card.TLabelframe", padding=10)
        options.pack(fill=tk.X, pady=(10, 0))

        ttk.Label(options, text="Quality:", style="Card.TLabel").grid(row=0, column=0, sticky=tk.W)
        ttk.Combobox(
            options, textvariable=self.quality_var,
            values=["best", "1080", "720", "480", "worst"], width=9, state="readonly",
        ).grid(row=0, column=1, sticky=tk.W, padx=(5, 14))
        ttk.Label(options, text="Prefer:", style="Card.TLabel").grid(row=0, column=2, sticky=tk.W)
        ttk.Combobox(
            options, textvariable=self.prefer_var, values=["mp4", "hls"], width=8, state="readonly",
        ).grid(row=0, column=3, sticky=tk.W, padx=(5, 14))
        ttk.Label(options, text="Workers:", style="Card.TLabel").grid(row=0, column=4, sticky=tk.W)
        ttk.Spinbox(options, textvariable=self.workers_var, from_=1, to=8, width=5).grid(
            row=0, column=5, sticky=tk.W, padx=(5, 14)
        )
        ttk.Label(options, text="Chapters:", style="Card.TLabel").grid(row=0, column=6, sticky=tk.W)
        ttk.Entry(options, textvariable=self.chapter_var, width=12).grid(row=0, column=7, sticky=tk.W, padx=5)
        ttk.Label(options, text="Lectures:", style="Card.TLabel").grid(row=0, column=8, sticky=tk.W)
        ttk.Entry(options, textvariable=self.lecture_var, width=22).grid(row=0, column=9, sticky=tk.W, padx=5)

        ttk.Checkbutton(options, text="Subtitles", variable=self.subtitles_var).grid(row=1, column=0, sticky=tk.W)
        ttk.Checkbutton(options, text="Embed subtitles", variable=self.embed_var).grid(row=1, column=1, sticky=tk.W)
        ttk.Checkbutton(options, text="Resume", variable=self.resume_var).grid(row=1, column=2, sticky=tk.W)
        ttk.Checkbutton(options, text="Force", variable=self.force_var).grid(row=1, column=3, sticky=tk.W)
        ttk.Checkbutton(options, text="Dry run", variable=self.dry_run_var).grid(row=1, column=4, sticky=tk.W)

        actions = ttk.Frame(main)
        actions.pack(fill=tk.X, pady=(12, 4))
        self.estimate_button = ttk.Button(actions, text="Estimate size", command=self._start_estimate)
        self.estimate_button.pack(side=tk.LEFT, padx=(0, 6))
        self.check_button = ttk.Button(actions, text="Check cookies", command=self._start_check)
        self.check_button.pack(side=tk.LEFT, padx=6)
        self.list_button = ttk.Button(actions, text="List lectures", command=self._start_list)
        self.list_button.pack(side=tk.LEFT, padx=6)
        self.download_button = ttk.Button(
            actions, text="Download whole course", command=self._start_download, style="Accent.TButton"
        )
        self.download_button.pack(side=tk.LEFT, padx=6)
        self.stop_button = ttk.Button(
            actions, text="Stop", command=self._stop, state=tk.DISABLED, style="Danger.TButton"
        )
        self.stop_button.pack(side=tk.LEFT, padx=6)
        ttk.Button(actions, text="Clear log", command=self._clear_log).pack(side=tk.RIGHT)

        progress = ttk.LabelFrame(main, text="Live progress", style="Card.TLabelframe", padding=10)
        progress.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

        overall = ttk.Frame(progress, style="Row.TFrame")
        overall.pack(fill=tk.X, pady=(0, 6))
        self.overall_label = ttk.Label(overall, textvariable=self.overall_var, style="Row.TLabel")
        self.overall_label.pack(side=tk.LEFT, padx=(8, 6))
        self.overall_bar = ttk.Progressbar(overall, mode="determinate", maximum=1, value=0)
        self.overall_bar.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)
        self.overall_pct = ttk.Label(overall, textvariable=self.overall_pct_var, style="RowDetail.TLabel", width=6)
        self.overall_pct.pack(side=tk.RIGHT, padx=(6, 8))

        self.activity_bar = ttk.Progressbar(progress, mode="indeterminate")
        self.activity_bar.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(progress, textvariable=self.activity_var, style="MutedCard.TLabel").pack(anchor=tk.W)

        size_frame = ttk.Frame(progress, style="Row.TFrame")
        size_frame.pack(fill=tk.X, pady=(6, 8))
        ttk.Label(size_frame, textvariable=self.size_var, style="Size.TLabel").pack(
            side=tk.LEFT, padx=10, pady=6
        )

        ttk.Label(progress, text="Per-lecture bars", style="MutedCard.TLabel").pack(anchor=tk.W)
        rows_frame = ttk.Frame(progress, style="Card.TFrame")
        rows_frame.pack(fill=tk.X, pady=(4, 8))
        self.rows = [ProgressRow(rows_frame, index) for index in range(MAX_ROWS)]

        log_header = ttk.Frame(progress, style="Card.TFrame")
        log_header.pack(fill=tk.X)
        ttk.Label(log_header, text="Event log", style="MutedCard.TLabel").pack(side=tk.LEFT, anchor=tk.W)
        ttk.Label(
            log_header,
            text="Cookie values are never printed",
            style="MutedCard.TLabel",
        ).pack(side=tk.RIGHT)

        log_frame = ttk.Frame(progress, style="Row.TFrame")
        log_frame.pack(fill=tk.BOTH, expand=True)
        self.log_text = tk.Text(
            log_frame, wrap=tk.WORD, height=8, state=tk.DISABLED,
            bg=ENTRY_BG, fg=FG, insertbackground=FG,
            selectbackground=ACCENT, selectforeground="#ffffff",
            relief=tk.FLAT, font=FONT_SMALL, padx=8, pady=6,
        )
        scrollbar = ttk.Scrollbar(log_frame, orient=tk.VERTICAL, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        ttk.Label(
            root,
            text="Files: downloads/<course name>/<chapter>/<video>.mp4   ·   Resume is on by default",
            style="Muted.TLabel",
            anchor=tk.W,
            padding=(14, 5),
        ).pack(fill=tk.X)

    # ------------------------------------------------------------ utilities

    def _auto_domain(self) -> None:
        if self.domain_manual:
            return
        try:
            parsed = parse_udemy_url(self.url_var.get())
            self.domain_var.set(parsed.host)
        except UdemyDownloaderError:
            pass

    def _paste_url(self) -> None:
        try:
            text = self.root.clipboard_get().strip().strip('"\'')
        except tk.TclError:
            self.queue.put(("log", "Clipboard is empty or unavailable"))
            return
        self.url_var.set(text)
        self.domain_manual = False
        self._auto_domain()

    def _set_courses(self, courses: list[EnrolledCourse]) -> None:
        """Populate the enrolled-course dropdown on the Tk main thread."""
        unique = {course.id: course for course in courses if course.id and course.slug}
        self.enrolled_courses = sorted(unique.values(), key=lambda course: course.title.casefold())
        self.course_by_label = {course.label: course for course in self.enrolled_courses}
        placeholder = "Select an enrolled course…"
        labels = [placeholder] + list(self.course_by_label)
        self.courses_combo.configure(values=labels)

        selected: Optional[EnrolledCourse] = None
        try:
            parsed = parse_udemy_url(self.url_var.get())
            selected = next(
                (course for course in self.enrolled_courses if course.slug == parsed.course_slug),
                None,
            )
        except UdemyDownloaderError:
            pass
        if selected is None and self.selected_course_id is not None:
            selected = next(
                (course for course in self.enrolled_courses if course.id == self.selected_course_id),
                None,
            )

        self.updating_courses = True
        try:
            if selected:
                self.course_var.set(selected.label)
            elif self.enrolled_courses:
                self.course_var.set(placeholder)
            else:
                self.course_var.set("No enrolled courses found")
            self.selected_course_id = selected.id if selected else None
        finally:
            self.updating_courses = False

        if selected:
            log(f"Selected enrolled course: {selected.title} [{selected.id}]")
        log(f"Loaded {len(self.enrolled_courses)} enrolled course(s).")
        if not self.enrolled_courses:
            log("No enrolled courses found. Check the portal domain and cookies.")

    def _on_course_selected(self, *_args) -> None:
        if self.updating_courses:
            return
        course = self.course_by_label.get(self.course_var.get())
        if not course:
            return
        changed = self.selected_course_id != course.id
        self.selected_course_id = course.id
        if changed:
            self.chapter_var.set("")
            self.lecture_var.set("")
        self.url_var.set(enrolled_course_url(course, self.domain_var.get()))
        log(f"Selected course: {course.title} [{course.id}]")

    def _browse_cookies_file(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Select cookies.json",
            filetypes=[("JSON cookies", "*.json"), ("All files", "*.*")],
        )
        if chosen:
            self.cookies_var.set(chosen)
            self._refresh_cookies_status()

    def _browse_cookies_folder(self) -> None:
        chosen = filedialog.askdirectory(title="Folder containing cookies*.json")
        if chosen:
            self.cookies_var.set(chosen)
            self._refresh_cookies_status()

    def _browse_output(self) -> None:
        chosen = filedialog.askdirectory(title="Output folder")
        if chosen:
            self.output_var.set(chosen)

    def _snapshot(self) -> dict:
        """Read Tk variables on the main thread; workers must never touch them."""
        return {
            "url": self.url_var.get(),
            "domain": self.domain_var.get(),
            "cookies_path": self.cookies_var.get(),
            "output_dir": self.output_var.get(),
            "quality": self.quality_var.get(),
            "prefer": self.prefer_var.get(),
            "subtitles": bool(self.subtitles_var.get()),
            "embed_subtitles": bool(self.embed_var.get()),
            "resume": bool(self.resume_var.get()),
            "force": bool(self.force_var.get()),
            "dry_run": bool(self.dry_run_var.get()),
            "workers": self.workers_var.get(),
            "chapter": self.chapter_var.get(),
            "lecture": self.lecture_var.get(),
        }

    def _parsed(self, values: dict | None = None):
        values = values or self._snapshot()
        parsed = parse_udemy_url(values["url"].strip().strip('"\''))
        domain = values["domain"].strip().lower()
        if domain and domain != parsed.host:
            replaced = urlparse(parsed.url)._replace(netloc=domain).geturl()
            parsed.host = domain
            parsed.url = replaced
        return parsed

    def _config(self, values: dict | None = None) -> dict:
        values = values or self._snapshot()
        config = load_config("config.json")
        config.update(
            {
                "output_dir": (
                    str(project_path(values["output_dir"], "downloads"))
                    if values["output_dir"].strip()
                    else config["output_dir"]
                ),
                "quality": values["quality"],
                "prefer": values["prefer"],
                "subtitles": bool(values["subtitles"]),
                "embed_subtitles": bool(values["embed_subtitles"]),
                "resume": bool(values["resume"]),
                "force": bool(values["force"]),
                "concurrent_lectures": int(values["workers"] or 5),
            }
        )
        return config

    def _save_settings(self, values: dict | None = None) -> None:
        values = values or self._snapshot()
        settings = {
            "url": values["url"],
            "portal_domain": values["domain"],
            "cookies_path": values["cookies_path"],
            "output_dir": values["output_dir"],
            "quality": values["quality"],
            "prefer": values["prefer"],
            "subtitles": bool(values["subtitles"]),
            "embed_subtitles": bool(values["embed_subtitles"]),
            "resume": bool(values["resume"]),
            "force": bool(values["force"]),
            "dry_run": bool(values["dry_run"]),
            "workers": values["workers"],
            "chapter": values["chapter"],
            "lecture": values["lecture"],
        }
        Path(SETTINGS_FILE).write_text(json.dumps(settings, indent=2), encoding="utf-8")

    def _setup_course(self, values: dict, config: dict | None = None):
        parsed = self._parsed(values)
        cfg = config or self._config(values)
        store = CookieStore.load(resolve_cookie_path(values["cookies_path"]))
        store.validate()
        client = UdemyClient(
            parsed.host,
            store,
            timeout=int(cfg["timeout"]),
            retries=int(cfg["retries"]),
        )
        try:
            course_id, title = client.resolve_course_id(parsed)
            chapters = client.get_curriculum(course_id)
        except Exception:
            client.close()
            raise
        return parsed, cfg, store, client, course_id, title, chapters

    # ---------------------------------------------------------- progress UI

    def _log_handler(self, message: str) -> None:
        self.queue.put(("log", message))

    def _progress_handler(self, event: dict) -> None:
        self.queue.put(("progress", event))

    def _clear_log(self) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _reset_progress(self) -> None:
        self.slot_by_key.clear()
        self.active_slots.clear()
        self.next_slot = 0
        self.overall_var.set("Overall: waiting")
        self.overall_pct_var.set("0%")
        self.overall_bar.configure(maximum=1, value=0)
        for index, row in enumerate(self.rows):
            row.reset(index + 1)

    def _update_overall(self, event: dict) -> None:
        try:
            total = max(0, int(event.get("total") or 0))
            current = max(0, int(event.get("current") or 0))
        except (TypeError, ValueError):
            return
        label = str(event.get("label") or "Overall")
        self.overall_bar.configure(maximum=total or 1, value=current)
        self.overall_var.set(f"{label}: {current}/{total}")
        self.overall_pct_var.set(f"{min(100, round(current / total * 100)) if total else 0}%")

    def _slot_for(self, key: str) -> int:
        if key in self.slot_by_key:
            return self.slot_by_key[key]
        free = [index for index in range(MAX_ROWS) if index not in self.active_slots]
        if free:
            slot = free[0]
        else:
            slot = self.next_slot
            old_key = next((k for k, value in self.slot_by_key.items() if value == slot), None)
            if old_key:
                self.slot_by_key.pop(old_key, None)
            self.next_slot = (self.next_slot + 1) % MAX_ROWS
        self.slot_by_key[key] = slot
        self.active_slots.add(slot)
        return slot

    def _update_lecture(self, event: dict) -> None:
        key = str(event.get("key") or "")
        if not key:
            return
        slot = self._slot_for(key)
        row = self.rows[slot]
        label = str(event.get("label") or key)
        row.label.configure(text=label[:52] if len(label) > 52 else label)
        state = str(event.get("state") or "")
        detail = str(event.get("detail") or "")

        if state in ("done", "failed", "cancelled"):
            row.bar.stop()
            row.bar.configure(mode="determinate")
            style = "Success.Horizontal.TProgressbar" if state == "done" else "Danger.Horizontal.TProgressbar"
            row.bar.configure(style=style, value=100 if state == "done" else row.bar["value"])
            row.detail.configure(text=detail or state.title())
            self.active_slots.discard(slot)
            if state == "done":
                self.slot_by_key.pop(key, None)
            return

        if state in ("queued", "fetching", "ready", "subtitles", "remuxing", "hls"):
            row.bar.configure(mode="indeterminate")
            row.bar.start(14)
            row.detail.configure(text=state.title())
            return

        row.bar.stop()
        try:
            current = max(0, int(event.get("current") or 0))
            total = int(event.get("total") or 0)
        except (TypeError, ValueError):
            return
        percent = min(100, round(current / total * 100)) if total > 0 else 0
        row.bar.configure(mode="determinate", style="TProgressbar", value=percent)
        row.detail.configure(text=detail or f"{percent}%")

    def _update_size(self, event: dict) -> None:
        try:
            total = int(event.get("total_bytes") or 0)
            known = int(event.get("known") or 0)
            lectures = int(event.get("total") or 0)
            unknown = int(event.get("unknown") or 0)
        except (TypeError, ValueError):
            return
        scope = str(event.get("scope") or "Course")
        value = human_size(total) + ("+" if unknown else "")
        suffix = "" if not unknown else f" · {unknown} unknown"
        self.size_var.set(f"{scope}: {value} ({known}/{lectures} videos{suffix})")

    def _drain_queue(self) -> None:
        while True:
            try:
                kind, payload = self.queue.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self.log_text.configure(state=tk.NORMAL)
                self.log_text.insert(tk.END, str(payload) + "\n")
                if int(self.log_text.index("end-1c").split(".")[0]) > 2000:
                    self.log_text.delete("1.0", "300.0")
                self.log_text.see(tk.END)
                self.log_text.configure(state=tk.DISABLED)
            elif kind == "status":
                self.status_var.set(str(payload))
            elif kind == "courses":
                self._set_courses(list(payload or []))
            elif kind == "progress":
                event = payload or {}
                event_kind = event.get("kind")
                if event_kind == "overall":
                    self._update_overall(event)
                elif event_kind == "lecture":
                    self._update_lecture(event)
                elif event_kind == "size":
                    self._update_size(event)
            elif kind == "done":
                self._set_busy(False)
        self.root.after(120, self._drain_queue)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        state = tk.DISABLED if busy else tk.NORMAL
        for button in (
            self.courses_button,
            self.check_button,
            self.list_button,
            self.download_button,
            self.estimate_button,
        ):
            button.configure(state=state)
        self.courses_combo.configure(state=tk.DISABLED if busy else "readonly")
        self.stop_button.configure(state=tk.NORMAL if busy else tk.DISABLED)
        if busy:
            self.status_var.set(self.current_action + "…")
            self.activity_var.set(self.current_action + "…")
            self.activity_bar.start(12)
        else:
            self.status_var.set("Ready")
            self.activity_var.set("Idle")
            self.activity_bar.stop()

    def _start_thread(self, target, action: str = "Working") -> None:
        if self.busy:
            return
        values = self._snapshot()
        self._save_settings(values)
        self.cancel_event.clear()
        self.current_action = action
        self._reset_progress()
        self._set_busy(True)

        def runner():
            try:
                target(values)
            except Exception as exc:
                log(f"Error: {exc}")
            finally:
                self.queue.put(("done", None))

        threading.Thread(target=runner, daemon=True).start()

    def _stop(self) -> None:
        self.cancel_event.set()
        self.status_var.set("Stopping after the current lecture…")
        self.activity_var.set("Stopping after the current lecture…")

    # --------------------------------------------------------------- actions

    def _refresh_cookies_status(self) -> None:
        self._start_courses("Refreshing cookies and courses")

    def _start_courses(self, action_label: str = "Loading enrolled courses") -> None:
        def action(values):
            client = None
            try:
                path = resolve_cookie_path(values["cookies_path"])
                store = CookieStore.load(path)
                store.validate()
                domains = sorted({record.domain for record in store.udemy_records()})
                log(
                    f"Cookies OK: {path} "
                    f"({len(store.udemy_records())} Udemy cookies; {', '.join(domains)})"
                )
                config = load_config("config.json")
                host = values["domain"].strip().lower() or "ltm.udemy.com"
                client = UdemyClient(
                    host,
                    store,
                    timeout=int(config["timeout"]),
                    retries=int(config["retries"]),
                )
                courses = client.list_enrolled_courses()
                log(f"Found {len(courses)} enrolled course(s) on {host}.")
                self.queue.put(("courses", courses))
            except Exception as exc:
                log(f"Could not load enrolled courses: {exc}")
                self.queue.put(("courses", []))
            finally:
                if client is not None:
                    client.close()

        self._start_thread(action, action_label)

    def _start_check(self) -> None:
        def action(values):
            path = resolve_cookie_path(values["cookies_path"])
            store = CookieStore.load(path)
            for line in store.describe():
                log(line)
            store.validate()
            log("Cookie validation passed.")
        self._start_thread(action, "Checking cookies")

    def _start_list(self) -> None:
        def action(values):
            parsed, _, _, client, course_id, title, chapters = self._setup_course(values)
            try:
                log(f"Course {course_id} on {parsed.host}: {title}")
                for chapter in chapters:
                    log(f"Chapter {chapter.index:02d}: {chapter.title}")
                    for lecture in chapter.lectures:
                        kind = lecture.asset_type or "Video"
                        log(f"   {lecture.index:>3}. [{lecture.id}] {kind:<10} {lecture.title}")
            finally:
                client.close()
        self._start_thread(action, "Listing lectures")

    def _start_estimate(self) -> None:
        def action(values):
            parsed, config, store, client, course_id, title, chapters = self._setup_course(values)
            try:
                videos = [lecture for chapter in chapters for lecture in chapter.lectures if lecture.is_video]
                downloader = Downloader(
                    client, store, config, parsed, course_id, clean_course_title(title, parsed.course_slug), chapters
                )
                summary = downloader.estimate_size(
                    videos, self.size_cache, label="Estimating full course", scope="Full course"
                )
                suffix = f"; {summary.unknown} unknown" if summary.unknown else ""
                log(
                    f"Estimated full course: {human_size(summary.total_bytes)} across "
                    f"{summary.known}/{summary.total} videos{suffix}"
                )
            finally:
                client.close()
        self._start_thread(action, "Estimating full course size")

    def _start_download(self) -> None:
        def action(values):
            parsed, config, store, client, course_id, title, chapters = self._setup_course(values)
            try:
                if not chapters:
                    log("No lectures found. Check enrollment and portal domain.")
                    return
                course_folder = clean_course_title(title, parsed.course_slug)
                downloader = Downloader(
                    client,
                    store,
                    config,
                    parsed,
                    course_id,
                    course_folder,
                    chapters,
                    cancel_event=self.cancel_event,
                )
                tasks, skipped = downloader.build_tasks(
                    values["chapter"].strip() or None,
                    values["lecture"].strip() or None,
                )
                videos = [lecture for chapter in chapters for lecture in chapter.lectures if lecture.is_video]
                if videos:
                    full = downloader.estimate_size(
                        videos, self.size_cache, label="Estimating full course", scope="Full course"
                    )
                    log(
                        f"Estimated full course: {human_size(full.total_bytes)} across "
                        f"{full.known}/{full.total} videos"
                        + (f" ({full.unknown} unknown)" if full.unknown else "")
                    )
                if tasks:
                    run_summary = downloader.estimate_size(
                        [task.lecture for task in tasks],
                        self.size_cache,
                        label="Estimating this run",
                        scope="This run",
                    )
                    log(
                        f"Estimated this run: {human_size(run_summary.total_bytes)} for {len(tasks)} lectures"
                        + (f" ({run_summary.unknown} unknown)" if run_summary.unknown else "")
                    )
                log(f"Course: {title} | {len(tasks)} to download, {skipped} skipped")
                if values["dry_run"]:
                    downloader.preview(tasks, skipped)
                else:
                    downloader.run(tasks)
            finally:
                client.close()
        self._start_thread(action, "Preparing download")

    def on_close(self) -> None:
        self.cancel_event.set()
        remove_log_handler(self._log_handler)
        remove_progress_handler(self._progress_handler)
        self._save_settings()
        self.root.destroy()


def run_gui() -> None:
    root = tk.Tk()
    DownloaderGui(root)
    root.mainloop()

"""URL parsing, filename hygiene, filtering helpers and console output."""

from __future__ import annotations

import re
import sys
import threading
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import parse_qs, urlparse


class UdemyDownloaderError(Exception):
    """Base error for expected, user-facing failures."""


PRINT_LOCK = threading.Lock()
_LOG_HANDLERS: list = []
_PROGRESS_HANDLERS: list = []
_PROGRESS_LOCK = threading.Lock()


def add_log_handler(handler) -> None:
    """Allow GUIs to mirror console progress without polling stdout."""
    if handler not in _LOG_HANDLERS:
        _LOG_HANDLERS.append(handler)


def remove_log_handler(handler) -> None:
    if handler in _LOG_HANDLERS:
        _LOG_HANDLERS.remove(handler)


def add_progress_handler(handler) -> None:
    """Receive structured progress events (used by the GUI progress bars)."""
    with _PROGRESS_LOCK:
        if handler not in _PROGRESS_HANDLERS:
            _PROGRESS_HANDLERS.append(handler)


def remove_progress_handler(handler) -> None:
    with _PROGRESS_LOCK:
        if handler in _PROGRESS_HANDLERS:
            _PROGRESS_HANDLERS.remove(handler)


def emit_progress(kind: str, **fields) -> None:
    """Publish a progress event without ever blocking on the UI thread."""
    event = {"kind": kind, **fields}
    with _PROGRESS_LOCK:
        handlers = list(_PROGRESS_HANDLERS)
    for handler in handlers:
        try:
            handler(event)
        except Exception:
            pass


def emit_lecture(
    key: str,
    label: str,
    current: int,
    total: Optional[int],
    state: str,
    detail: str = "",
) -> None:
    emit_progress(
        "lecture",
        key=str(key),
        label=label,
        current=current,
        total=total,
        state=state,
        detail=detail,
    )


def emit_overall(current: int, total: int, label: str = "") -> None:
    emit_progress("overall", current=current, total=total, label=label)


def emit_size(total_bytes: int, known: int, total: int, unknown: int, scope: str = "") -> None:
    emit_progress(
        "size", total_bytes=total_bytes, known=known, total=total, unknown=unknown, scope=scope
    )


def log(message: str) -> None:
    with PRINT_LOCK:
        stamp = time.strftime("%H:%M:%S")
        print(f"[{stamp}] {message}", flush=True)
    for handler in list(_LOG_HANDLERS):
        try:
            handler(message)
        except Exception:
            pass


@dataclass
class ParsedUrl:
    host: str
    course_slug: str
    lecture_id: Optional[int]
    url: str


def parse_udemy_url(raw: str) -> ParsedUrl:
    """Parse a course or lecture URL, including custom Udemy Business portals."""
    raw = raw.strip()
    if not raw:
        raise UdemyDownloaderError("Empty URL")
    if not re.match(r"^https?://", raw, re.I):
        raw = "https://" + raw

    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if not (host == "udemy.com" or host.endswith(".udemy.com")):
        raise UdemyDownloaderError(
            f"Not a Udemy URL: {host or raw}. Expected e.g. https://ltm.udemy.com/course/.../"
        )

    lecture_id: Optional[int] = None
    match = re.search(r"/learn/lecture/(\d+)", parsed.path)
    if match:
        lecture_id = int(match.group(1))
    else:
        query = parse_qs(parsed.query)
        if query.get("lectureId"):
            try:
                lecture_id = int(query["lectureId"][0])
            except (TypeError, ValueError):
                pass

    segments = [segment for segment in parsed.path.split("/") if segment]
    if not segments:
        raise UdemyDownloaderError(f"No course slug in URL: {raw}")
    if segments[0].lower() == "course":
        if len(segments) < 2:
            raise UdemyDownloaderError(f"No course slug in URL: {raw}")
        slug = segments[1]
    else:
        slug = segments[0]

    return ParsedUrl(host=host, course_slug=slug, lecture_id=lecture_id, url=raw)


_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_filename(name: object, max_len: int = 110, fallback: str = "untitled") -> str:
    text = _INVALID_FILENAME_CHARS.sub(" ", str(name))
    text = re.sub(r"\s+", " ", text).strip(" .")
    if not text:
        text = fallback
    return text[:max_len].strip(" .") or fallback


def clean_course_title(raw: object, slug: str = "") -> str:
    """Turn a page title into a short, filesystem-safe course folder name."""
    text = re.sub(r"^\s*Course\s*:\s*", "", str(raw or ""), flags=re.I)
    text = re.sub(r"\s*\|\s*Udemy\s+Business\s*$", "", text, flags=re.I)
    return safe_filename(text or (slug.replace("-", " ").title() if slug else "course"), max_len=80)


def parse_ranges(spec: Optional[str]) -> set[int]:
    """Expand specs such as "1-3,5,7-9" into a set of integers."""
    if not spec:
        return set()
    result: set[int] = set()
    for token in spec.split(","):
        token = token.strip()
        if not token:
            continue
        if "-" in token:
            left, _, right = token.partition("-")
            try:
                start, end = int(left), int(right)
            except ValueError:
                raise UdemyDownloaderError(f"Invalid range: {token!r}") from None
            if start > end:
                start, end = end, start
            result.update(range(start, end + 1))
        else:
            try:
                result.add(int(token))
            except ValueError:
                raise UdemyDownloaderError(f"Invalid number: {token!r}") from None
    return result


def human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024 or unit == "TB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} TB"


class Progress:
    """Minimal single-line progress reporter safe enough for one download at a time."""

    def __init__(self, label: str, total: Optional[int] = None):
        self.label = label[:58]
        self.total = total
        self.start = time.monotonic()
        self.last = 0.0
        self.current = 0

    def update(self, current: int, total: Optional[int] = None) -> None:
        self.current = current
        if total is not None:
            self.total = total
        now = time.monotonic()
        if now - self.last < 0.15:
            return
        self.last = now
        self._render(done=False)

    def finish(self) -> None:
        self._render(done=True)
        with PRINT_LOCK:
            print(flush=True)

    def _render(self, done: bool) -> None:
        elapsed = max(time.monotonic() - self.start, 0.001)
        speed = self.current / elapsed
        if self.total and self.total > 0:
            pct = min(100.0, self.current / self.total * 100)
            text = (
                f"\r  {self.label}: {pct:5.1f}% "
                f"{human_size(self.current)}/{human_size(self.total)} "
                f"{human_size(speed)}/s"
            )
        else:
            text = f"\r  {self.label}: {human_size(self.current)} {human_size(speed)}/s"
        with PRINT_LOCK:
            sys.stdout.write(text.ljust(96))
            sys.stdout.flush()

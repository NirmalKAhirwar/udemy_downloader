"""Course-level orchestration: selection, concurrency, archive and reporting."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional
from dataclasses import dataclass
from pathlib import Path

from .api import ApiError, UdemyClient
from .cookies import CookieStore
from .media import (
    build_ffmpeg_args,
    choose_source,
    download_caption,
    download_hls_resumable,
    download_progressive,
    estimate_source_size,
    ffmpeg_binary,
    prepare_hls_input,
    run_ffmpeg,
)
from .models import Chapter, Lecture, LectureAsset
from .utils import (
    ParsedUrl,
    UdemyDownloaderError,
    emit_lecture,
    emit_overall,
    emit_size,
    human_size,
    log,
    parse_ranges,
    safe_filename,
)


@dataclass
class Task:
    lecture: Lecture
    output: Path


@dataclass
class SizeSummary:
    total_bytes: int
    known: int
    total: int
    unknown: int

    @property
    def complete(self) -> bool:
        return self.unknown == 0


class Downloader:
    def __init__(
        self,
        client: UdemyClient,
        cookies: CookieStore,
        config: dict,
        parsed: ParsedUrl,
        course_id: int,
        course_title: str,
        chapters: list[Chapter],
        cancel_event: Optional[threading.Event] = None,
    ):
        self.client = client
        self.cookies = cookies
        self.config = config
        self.parsed = parsed
        self.course_id = course_id
        self.course_title = course_title
        self.chapters = chapters
        self.cancel_event = cancel_event
        self.referer = f"https://{parsed.host}/course/{parsed.course_slug}/"
        self._archive_lock = threading.Lock()

    # ------------------------------------------------------------- selection

    def _archive_ids(self) -> set[str]:
        path = Path(self.config["archive_file"])
        if not path.is_file():
            return set()
        return {
            line.strip()
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip()
        }

    def _path_for(self, lecture: Lecture) -> Path:
        template = self.config.get("template") or (
            "{course_title}/{chapter_index:02d} - {chapter_title}/{lecture_index:03d} - {title}"
        )
        rendered = template.format(
            course_title=safe_filename(self.course_title),
            chapter_index=lecture.chapter_index,
            chapter_title=safe_filename(lecture.chapter_title),
            lecture_index=lecture.index,
            lecture_id=lecture.id,
            title=safe_filename(lecture.title),
        )
        parts = [safe_filename(part) for part in str(rendered).split("/") if part.strip()]
        return Path(self.config["output_dir"]).joinpath(*parts).with_suffix(".mp4")

    def build_tasks(
        self,
        chapter_spec: str | None = None,
        lecture_spec: str | None = None,
    ) -> tuple[list[Task], int]:
        chapter_numbers = parse_ranges(chapter_spec)
        all_lectures = [lecture for chapter in self.chapters for lecture in chapter.lectures]
        known_ids = {lecture.id for lecture in all_lectures}

        selected_ids: set[int] = set()
        selected_indices: set[int] = set()
        if lecture_spec:
            for token in lecture_spec.split(","):
                token = token.strip()
                if not token:
                    continue
                if "-" in token:
                    selected_indices |= parse_ranges(token)
                elif token.isdigit():
                    number = int(token)
                    if number in known_ids:
                        selected_ids.add(number)
                    else:
                        selected_indices.add(number)
                else:
                    raise UdemyDownloaderError(f"Invalid --lecture value: {token!r}")

        archived = self._archive_ids()
        force = bool(self.config.get("force"))
        resume = bool(self.config.get("resume", True))
        skip_existing = bool(self.config.get("skip_existing", True))
        tasks: list[Task] = []
        skipped = 0

        for lecture in all_lectures:
            if chapter_numbers and lecture.chapter_index not in chapter_numbers:
                continue
            if selected_ids or selected_indices:
                if lecture.id not in selected_ids and lecture.index not in selected_indices:
                    continue
            if not lecture.is_video:
                skipped += 1
                continue
            output = self._path_for(lecture)
            if not force:
                if skip_existing and output.exists():
                    skipped += 1
                    continue
                if not resume and str(lecture.id) in archived:
                    skipped += 1
                    continue
            tasks.append(Task(lecture=lecture, output=output))
        return tasks, skipped

    def preview(self, tasks: list[Task], skipped: int) -> None:
        log(f"Dry run: {len(tasks)} lecture(s) would be downloaded, {skipped} skipped.")
        for number, task in enumerate(tasks, 1):
            log(
                f"  {number:>3}. Ch {task.lecture.chapter_index:02d} | "
                f"{task.lecture.id} | {task.lecture.title} -> {task.output}"
            )

    def estimate_size(
        self,
        lectures: list[Lecture],
        cache: Optional[dict] = None,
        label: str = "Estimating size",
        scope: str = "Course",
    ) -> SizeSummary:
        """Estimate bytes for the chosen quality across the given lectures."""
        lectures = list(lectures)
        if not lectures:
            emit_size(0, 0, 0, 0, scope=scope)
            return SizeSummary(0, 0, 0, 0)

        quality = str(self.config["quality"])
        prefer = str(self.config.get("prefer", "mp4"))
        emit_overall(0, len(lectures), label)

        def measure(lecture: Lecture) -> int:
            cache_key = (lecture.id, quality, prefer, self.parsed.host)
            if cache is not None and cache_key in cache:
                return int(cache[cache_key] or 0)
            worker = self.client.clone()
            size = 0
            try:
                asset = worker.get_lecture_asset(self.course_id, lecture.id)
                if not asset.asset_type or asset.asset_type.lower() == "video":
                    source = choose_source(asset.sources, quality, prefer)
                    if source:
                        size = int(
                            estimate_source_size(
                                worker.session, source, quality, self.cookies, self.referer
                            )
                            or 0
                        )
            except Exception:
                size = 0
            finally:
                worker.close()
            if cache is not None:
                cache[cache_key] = size
            return size

        workers = max(1, int(self.config.get("concurrent_lectures", 5)))
        sizes: list[int] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(measure, lecture) for lecture in lectures]
            for number, future in enumerate(as_completed(futures), 1):
                try:
                    sizes.append(int(future.result() or 0))
                except Exception:
                    sizes.append(0)
                emit_overall(number, len(lectures), label)

        total = sum(sizes)
        known = sum(1 for size in sizes if size > 0)
        unknown = len(sizes) - known
        emit_size(total, known, len(sizes), unknown, scope=scope)
        return SizeSummary(total, known, len(sizes), unknown)

    # -------------------------------------------------------------- download

    def _asset_info(self, asset: LectureAsset) -> str:
        detail = ", ".join(source.describe() for source in asset.sources[:6])
        return f"{len(asset.sources)} source(s)" + (f" [{detail}]" if detail else "")

    def download_one(self, task: Task) -> tuple[bool, str]:
        lecture = task.lecture
        key = str(lecture.id)
        label = lecture.title

        def fail(reason: str) -> tuple[bool, str]:
            emit_lecture(key, label, 0, None, "failed", reason)
            return False, f"{lecture.title}: {reason}"

        emit_lecture(key, label, 0, None, "queued")
        if self.cancel_event and self.cancel_event.is_set():
            emit_lecture(key, label, 0, None, "cancelled")
            return False, f"{lecture.title}: cancelled"

        worker = self.client.clone()
        temp_output: Optional[Path] = None
        try:
            emit_lecture(key, label, 0, None, "fetching")
            try:
                asset = worker.get_lecture_asset(self.course_id, lecture.id)
            except ApiError as exc:
                return fail(str(exc))

            if asset.drm and not asset.sources:
                return fail("DRM-protected lecture; no downloadable stream available")
            if asset.asset_type and asset.asset_type.lower() != "video":
                return fail(f"not a video asset ({asset.asset_type})")

            quality = str(self.config["quality"])
            source = choose_source(asset.sources, quality, str(self.config.get("prefer", "mp4")))
            if not source:
                return fail("no playable video source found")
            emit_lecture(key, label, 0, None, "ready", source.describe())

            task.output.parent.mkdir(parents=True, exist_ok=True)
            subtitle_file = None
            if self.config.get("subtitles", True) and asset.captions:
                emit_lecture(key, label, 0, None, "subtitles")
                captions = sorted(asset.captions, key=lambda caption: 0 if caption.locale.lower().startswith("en") else 1)
                subtitle_file = task.output.with_suffix(".vtt")
                for caption in captions:
                    if download_caption(worker.session, caption.url, subtitle_file, self.referer):
                        log(f"  Saved subtitles: {subtitle_file.name}")
                        break
                else:
                    log(f"  Subtitles unavailable for {lecture.title}")
                    subtitle_file = None

            if source.kind == "mp4":
                download_progressive(
                    worker.session,
                    source.url,
                    task.output,
                    self.cookies,
                    self.referer,
                    progress_key=key,
                    progress_label=label,
                )
            else:
                temp_output = task.output.with_name(task.output.name + ".part")
                work_dir = task.output.parent / ".playlists"
                resumed = False
                if self.config.get("resume", True):
                    embed = subtitle_file if self.config.get("embed_subtitles") else None
                    resumed = download_hls_resumable(
                        worker.session,
                        source,
                        quality,
                        temp_output,
                        work_dir,
                        embed,
                        self.config.get("ffmpeg_path"),
                        progress_key=key,
                        progress_label=label,
                    )
                if not resumed:
                    emit_lecture(key, label, 0, None, "remuxing")
                    input_arg = prepare_hls_input(
                        worker.session, source, quality, work_dir, f"lecture_{lecture.id}"
                    )
                    executable = ffmpeg_binary(self.config.get("ffmpeg_path"))
                    embed = subtitle_file if self.config.get("embed_subtitles") else None
                    args = build_ffmpeg_args(executable, input_arg, temp_output, self.cookies, self.referer, embed)
                    run_ffmpeg(args)

            if temp_output is not None:
                temp_output.replace(task.output)
            self._record(lecture.id)
            size = task.output.stat().st_size if task.output.exists() else 0
            emit_lecture(key, label, size, size or None, "done", human_size(size))
            return True, f"{lecture.title} -> {task.output.name} ({human_size(size)})"
        except (UdemyDownloaderError, OSError) as exc:
            return fail(str(exc))
        finally:
            worker.close()

    def _record(self, lecture_id: int) -> None:
        path = Path(self.config["archive_file"])
        with self._archive_lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(f"{lecture_id}\n")

    def run(self, tasks: list[Task]) -> tuple[int, int]:
        if not tasks:
            log("Nothing to download")
            return 0, 0
        workers = max(1, int(self.config.get("concurrent_lectures", 5)))
        log(f"Downloading {len(tasks)} lecture(s) with {workers} worker(s)")
        emit_overall(0, len(tasks), "Downloading")
        succeeded = failed = 0
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(self.download_one, task): task for task in tasks}
            for future in as_completed(futures):
                ok, message = future.result()
                if ok:
                    succeeded += 1
                    log("OK   " + message)
                else:
                    failed += 1
                    log("FAIL " + message)
                emit_overall(succeeded + failed, len(tasks), "Downloading")
        emit_overall(succeeded + failed, len(tasks), "Finished")
        log(f"Finished: {succeeded} succeeded, {failed} failed")
        return succeeded, failed

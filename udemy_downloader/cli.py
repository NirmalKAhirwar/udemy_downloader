"""Command line interface for the Udemy Business downloader."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .api import UdemyClient
from .cookies import CookieStore
from .downloader import Downloader
from .utils import UdemyDownloaderError, clean_course_title, log, parse_udemy_url

PROJECT_DIR = Path(__file__).resolve().parent.parent

DEFAULT_CONFIG = {
    "cookies_file": "cookies.json",
    "output_dir": "downloads",
    "quality": "best",
    "prefer": "mp4",
    "template": "{course_title}/{chapter_index:02d} - {chapter_title}/{lecture_index:03d} - {title}",
    "concurrent_lectures": 5,
    "subtitles": True,
    "embed_subtitles": False,
    "force": False,
    "resume": True,
    "skip_existing": True,
    "archive_file": "downloaded.txt",
    "ffmpeg_path": None,
    "timeout": 30,
    "retries": 3,
}


def project_path(value: object, fallback: str = "") -> Path:
    """Resolve a relative path against this project, never the current folder."""
    raw = str(value or "").strip().strip('"\'')
    path = Path(raw or fallback).expanduser()
    if not path.is_absolute():
        path = PROJECT_DIR / path
    return path.resolve()


def load_config(path: str | Path) -> dict:
    config = dict(DEFAULT_CONFIG)
    file_path = Path(path)
    if file_path.is_file():
        try:
            user_config = json.loads(file_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise UdemyDownloaderError(f"Invalid JSON in {file_path}: {exc}") from None
        if not isinstance(user_config, dict):
            raise UdemyDownloaderError(f"{file_path} must contain a JSON object")
        config.update(user_config)

    for key, fallback in (
        ("output_dir", "downloads"),
        ("cookies_file", "cookies.json"),
        ("archive_file", "downloaded.txt"),
    ):
        config[key] = str(project_path(config.get(key), fallback))
    return config


def _client(parsed, config: dict) -> UdemyClient:
    store = CookieStore.load(config["cookies_file"])
    store.validate()
    return UdemyClient(
        parsed.host,
        store,
        timeout=int(config["timeout"]),
        retries=int(config["retries"]),
    )


def _course(parsed, config: dict):
    client = _client(parsed, config)
    try:
        course_id, title = client.resolve_course_id(parsed)
        chapters = client.get_curriculum(course_id)
        return client, course_id, title, chapters
    except Exception:
        client.close()
        raise


def cmd_check_cookies(args: argparse.Namespace, config: dict) -> int:
    store = CookieStore.load(config["cookies_file"])
    print("\n".join(store.describe()))
    store.validate()
    print("\nCookie validation passed. Ready to download.")
    return 0


def cmd_info(args: argparse.Namespace, config: dict) -> int:
    parsed = parse_udemy_url(args.url)
    client, course_id, title, chapters = _course(parsed, config)
    try:
        lectures = [lecture for chapter in chapters for lecture in chapter.lectures]
        if args.json:
            payload = {
                "course_id": course_id,
                "title": title,
                "host": parsed.host,
                "lecture_id": parsed.lecture_id,
                "chapters": [
                    {
                        "index": chapter.index,
                        "title": chapter.title,
                        "lectures": [
                            {"id": lecture.id, "index": lecture.index, "title": lecture.title,
                             "asset_type": lecture.asset_type}
                            for lecture in chapter.lectures
                        ],
                    }
                    for chapter in chapters
                ],
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"\nCourse {course_id}: {title}")
            print(f"Portal: {parsed.host}    Lectures: {len(lectures)}\n")
            for chapter in chapters:
                print(f"  Chapter {chapter.index:02d}: {chapter.title}")
                for lecture in chapter.lectures:
                    marker = " *" if parsed.lecture_id == lecture.id else ""
                    kind = lecture.asset_type or "Video"
                    print(f"    {lecture.index:>3}. [{lecture.id}] {kind:<10} {lecture.title}{marker}")
            print("\n* lecture from the supplied URL\n")
    finally:
        client.close()
    return 0


def cmd_download(args: argparse.Namespace, config: dict) -> int:
    parsed = parse_udemy_url(args.url)
    client, course_id, title, chapters = _course(parsed, config)
    try:
        log(f"Course {course_id}: {title}")
        if not chapters:
            log("No lectures were found. Check that your account is enrolled in this course.")
            return 1
        if args.all:
            args.subtitles = True
        config.update(
            {
                "output_dir": str(project_path(args.output, "downloads")),
                "quality": args.quality,
                "prefer": args.prefer,
                "concurrent_lectures": args.workers,
                "subtitles": args.subtitles,
                "embed_subtitles": args.embed_subtitles,
                "force": args.force,
                "resume": args.resume,
                "skip_existing": args.skip_existing,
                "archive_file": str(project_path(args.archive, "downloaded.txt")),
                "ffmpeg_path": args.ffmpeg,
                "timeout": args.timeout,
                "retries": args.retries,
            }
        )
        course_folder = clean_course_title(title, parsed.course_slug)
        downloader = Downloader(
            client,
            CookieStore.load(config["cookies_file"]),
            config,
            parsed,
            course_id,
            course_folder,
            chapters,
        )
        tasks, skipped = downloader.build_tasks(args.chapter, args.lecture)
        if args.dry_run:
            downloader.preview(tasks, skipped)
            return 0
        succeeded, failed = downloader.run(tasks)
        return 1 if failed else 0
    finally:
        client.close()


def cmd_gui(args: argparse.Namespace, config: dict) -> int:
    from .gui import run_gui

    run_gui()
    return 0


def build_parser(config: dict) -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default="config.json", help="Path to config JSON (default: config.json)")
    common.add_argument("--cookies", default=None, help="Override cookies.json path")
    common.add_argument("-v", "--verbose", action="store_true", help="Show tracebacks for unexpected errors")

    parser = argparse.ArgumentParser(
        description="Download Udemy Business courses you have access to, using your own cookies.json.",
        parents=[common],
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("check-cookies", help="Validate cookies.json without printing cookie values")
    subparsers.add_parser("gui", help="Open the desktop GUI")

    info = subparsers.add_parser("info", help="List course chapters and lectures")
    info.add_argument("url", help="Course or lecture URL")
    info.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    download = subparsers.add_parser("download", help="Download a whole course or selected lectures")
    download.add_argument("url", help="Course or lecture URL")
    download.add_argument("--output", default=config["output_dir"], help="Output directory")
    download.add_argument("--quality", default=str(config["quality"]), help="best, worst or a height such as 720")
    download.add_argument("--prefer", choices=("mp4", "hls"), default=config.get("prefer", "mp4"),
                          help="Preferred source type when quality is equal")
    download.add_argument("--chapter", default=None, help="Chapter filter, e.g. 1-3,5")
    download.add_argument("--lecture", default=None, help="Lecture IDs or indices, e.g. 35747662,1-4")
    download.add_argument("--workers", type=int, default=int(config["concurrent_lectures"]), help="Concurrent lectures")
    download.add_argument("--subtitles", action="store_true", dest="subtitles", default=bool(config["subtitles"]))
    download.add_argument("--no-subtitles", action="store_false", dest="subtitles")
    download.add_argument("--embed-subtitles", action="store_true", dest="embed_subtitles",
                          default=bool(config["embed_subtitles"]))
    download.add_argument("--no-embed-subtitles", action="store_false", dest="embed_subtitles")
    download.add_argument("--force", action="store_true", dest="force", default=bool(config["force"]))
    download.add_argument("--all", action="store_true", help="Download every video in the course, with subtitles")
    download.add_argument("--resume", action="store_true", dest="resume", default=bool(config.get("resume", True)),
                          help="Resume partial downloads and skip finished lectures (default)")
    download.add_argument("--no-resume", action="store_false", dest="resume")
    download.add_argument("--skip-existing", action="store_true", dest="skip_existing",
                          default=bool(config["skip_existing"]))
    download.add_argument("--no-skip-existing", action="store_false", dest="skip_existing")
    download.add_argument("--archive", default=config["archive_file"], help="File recording downloaded lecture IDs")
    download.add_argument("--ffmpeg", default=config.get("ffmpeg_path"), help="Path to ffmpeg executable")
    download.add_argument("--timeout", type=int, default=int(config["timeout"]))
    download.add_argument("--retries", type=int, default=int(config["retries"]))
    download.add_argument("--dry-run", action="store_true", help="Show the download plan without writing media")

    download.set_defaults(func=cmd_download)
    info.set_defaults(func=cmd_info)
    subparsers.choices["check-cookies"].set_defaults(func=cmd_check_cookies)
    subparsers.choices["gui"].set_defaults(func=cmd_gui)
    return parser


def _looks_like_pasted_url(value: str) -> bool:
    candidate = value.strip().strip("\"'")
    return "udemy.com" in candidate.lower()


def main(argv: list[str] | None = None) -> int:
    argv = list(argv if argv is not None else sys.argv[1:])
    # Allow "python udemy_dl.py <pasted-course-link>" as a one-command download.
    if argv and _looks_like_pasted_url(argv[0]):
        argv = ["download", argv[0].strip().strip("\"'")] + argv[1:]

    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--config", default="config.json")
    pre.add_argument("--cookies", default=None)
    pre.add_argument("-v", "--verbose", action="store_true")
    early, _ = pre.parse_known_args(argv)
    try:
        config = load_config(early.config)
    except UdemyDownloaderError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if early.cookies:
        config["cookies_file"] = early.cookies

    parser = build_parser(config)
    args = parser.parse_args(argv)
    try:
        return args.func(args, config)
    except UdemyDownloaderError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted", file=sys.stderr)
        return 130
    except Exception as exc:  # pragma: no cover - unexpected failures
        if args.verbose:
            raise
        print(f"Unexpected error: {exc} (run with --verbose for details)", file=sys.stderr)
        return 2

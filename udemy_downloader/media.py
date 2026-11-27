"""Format selection, HLS manifest handling and the actual media downloads."""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin, urlparse

import requests

from .cookies import CookieStore
from .models import VideoSource
from .utils import Progress, UdemyDownloaderError, emit_lecture, human_size


def choose_source(sources: list[VideoSource], quality: str, prefer: str = "mp4") -> Optional[VideoSource]:
    if not sources:
        return None
    if prefer == "hls":
        hls_sources = [source for source in sources if source.kind == "hls"]
        if hls_sources:
            sources = hls_sources

    def rank(source: VideoSource) -> tuple[int, int, int]:
        return (source.height or 0, source.bitrate or 0, int(source.kind == prefer))

    if quality == "best":
        return max(sources, key=rank)
    if quality == "worst":
        return min(sources, key=lambda source: (source.height or 0, source.bitrate or 0))

    try:
        target = int(quality)
    except (TypeError, ValueError):
        raise UdemyDownloaderError(f"Invalid quality {quality!r}; use best, worst or a number") from None

    candidates = [source for source in sources if source.height and source.height <= target]
    if not candidates:
        candidates = sources
    return max(candidates, key=rank)


@dataclass
class Variant:
    url: str
    height: Optional[int]
    bandwidth: int
    audio: Optional[str]
    codecs: Optional[str]
    attr_text: str


def _attributes(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in re.findall(r"([A-Za-z0-9-]+)=(\"[^\"]*\"|[^,]*)", text):
        result[key.upper()] = value.strip().strip('"')
    return result


def parse_master(text: str, base_url: str) -> tuple[list[Variant], list[str]]:
    """Return stream variants and EXT-X-MEDIA lines from an HLS master playlist."""
    variants: list[Variant] = []
    media_lines: list[str] = []
    pending: Optional[str] = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#EXT-X-STREAM-INF:"):
            pending = line.split(":", 1)[1]
        elif line.startswith("#EXT-X-MEDIA:"):
            media_lines.append(line)
        elif line and not line.startswith("#") and pending is not None:
            attrs = _attributes(pending)
            resolution = attrs.get("RESOLUTION", "")
            match = re.search(r"(\d{3,4})\s*$", resolution)
            variants.append(
                Variant(
                    url=urljoin(base_url, line),
                    height=int(match.group(1)) if match else None,
                    bandwidth=int(attrs.get("BANDWIDTH", "0") or 0),
                    audio=attrs.get("AUDIO"),
                    codecs=attrs.get("CODECS"),
                    attr_text=pending,
                )
            )
            pending = None
    return variants, media_lines


def choose_variant(variants: list[Variant], quality: str) -> Variant:
    if quality == "best":
        return max(variants, key=lambda variant: (variant.height or 0, variant.bandwidth))
    if quality == "worst":
        return min(variants, key=lambda variant: (variant.height or 0, variant.bandwidth))
    try:
        target = int(quality)
    except (TypeError, ValueError):
        target = 0
    candidates = [variant for variant in variants if variant.height and variant.height <= target]
    if not candidates:
        candidates = variants
    return max(candidates, key=lambda variant: (variant.height or 0, variant.bandwidth))


def prepare_hls_input(
    session: requests.Session,
    source: VideoSource,
    quality: str,
    work_dir: Path,
    label: str,
) -> str:
    """Build a minimal local master playlist containing only the chosen rendition.

    Falls back to the original master URL when filtering is not possible.
    """
    try:
        response = session.get(source.url, timeout=30)
        response.raise_for_status()
        text = response.text
    except requests.RequestException:
        return source.url

    if "#EXT-X-STREAM-INF" not in text:
        return source.url

    variants, media_lines = parse_master(text, source.url)
    if not variants:
        return source.url

    chosen = choose_variant(variants, quality)
    needed_groups = {chosen.audio} if chosen.audio else set()
    lines = ["#EXTM3U"]
    for media_line in media_lines:
        attrs = _attributes(media_line.split(":", 1)[1])
        if needed_groups and attrs.get("GROUP-ID") not in needed_groups:
            continue
        uri = attrs.get("URI")
        if uri:
            line = re.sub(r'URI="[^"]*"', f'URI="{urljoin(source.url, uri)}"', media_line)
        else:
            line = media_line
        lines.append(line)
    attr_text = re.sub(r',?URI="[^"]*"', "", chosen.attr_text)
    lines.append(f"#EXT-X-STREAM-INF:{attr_text}")
    lines.append(chosen.url)

    work_dir.mkdir(parents=True, exist_ok=True)
    playlist = work_dir / f"{label}.m3u8"
    playlist.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(playlist)


def ffmpeg_binary(configured: Optional[str] = None) -> str:
    if configured:
        return configured
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover - environment dependent
        raise UdemyDownloaderError(
            "ffmpeg was not found. Install ffmpeg on PATH or run: pip install imageio-ffmpeg"
        ) from exc


def _request_headers(url: str, cookies: CookieStore, referer: str) -> dict[str, str]:
    headers = {"Referer": referer, "User-Agent": "Mozilla/5.0"}
    host = (urlparse(url).hostname or "").lower()
    if host.endswith("udemy.com"):
        header = cookies.cookie_header(url)
        if header:
            headers["Cookie"] = header
    return headers


def build_ffmpeg_args(
    executable: str,
    input_arg: str,
    output: Path,
    cookies: CookieStore,
    referer: str,
    subtitle: Optional[Path] = None,
) -> list[str]:
    args = [
        executable,
        "-hide_banner",
        "-loglevel", "warning",
        "-stats",
        "-nostdin",
        "-y",
        "-protocol_whitelist", "file,http,https,tcp,tls,crypto,data",
    ]
    headers = _request_headers(input_arg, cookies, referer)
    if input_arg.startswith("http"):
        header_text = "".join(f"{key}: {value}\r\n" for key, value in headers.items())
        args += ["-headers", header_text]
    args += ["-i", input_arg]
    has_subtitle = bool(subtitle and subtitle.exists())
    if has_subtitle:
        args += ["-i", str(subtitle)]
    args += ["-map", "0:v:0", "-map", "0:a:0?"]
    if has_subtitle:
        args += ["-map", "1:s:0?", "-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text"]
    else:
        args += ["-c", "copy"]
    args += ["-movflags", "+faststart", "-f", "mp4", str(output)]
    return args


def run_ffmpeg(args: list[str]) -> str:
    result = subprocess.run(args, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        tail = (result.stderr or "").strip()[-700:]
        raise UdemyDownloaderError(f"ffmpeg failed (exit {result.returncode}):\n{tail}")
    return result.stderr or ""


def _get_stream(session: requests.Session, url: str, headers: dict[str, str]) -> requests.Response:
    try:
        return session.get(url, headers=headers, stream=True, timeout=(15, 60))
    except requests.RequestException as exc:
        raise UdemyDownloaderError(f"Network error while downloading: {exc}") from None


def download_progressive(
    session: requests.Session,
    url: str,
    destination: Path,
    cookies: CookieStore,
    referer: str,
    progress_key: Optional[str] = None,
    progress_label: str = "",
) -> None:
    """HTTP download with .part file and Range resume support."""
    part = destination.with_name(destination.name + ".part")
    headers = _request_headers(url, cookies, referer)
    offset = part.stat().st_size if part.exists() else 0
    if offset:
        headers["Range"] = f"bytes={offset}-"

    response = _get_stream(session, url, headers)
    if response.status_code == 416 and offset:
        part.unlink(missing_ok=True)
        offset = 0
        headers.pop("Range", None)
        response = _get_stream(session, url, headers)

    if not response.ok and response.status_code != 206:
        response.close()
        raise UdemyDownloaderError(f"HTTP {response.status_code} while downloading {url}")

    if response.status_code == 206 and offset:
        mode = "ab"
    else:
        offset = 0
        mode = "wb"

    total = offset + int(response.headers.get("Content-Length", "0") or 0)
    label = destination.name[:58]
    display_label = progress_label or label
    progress = Progress(label, total or None)
    progress.update(offset)
    started = time.monotonic()
    last_emit = 0.0

    def publish(state: str = "downloading") -> None:
        if not progress_key:
            return
        elapsed = max(time.monotonic() - started, 0.001)
        emit_lecture(
            progress_key,
            display_label,
            offset,
            total or None,
            state,
            human_size(offset / elapsed) + "/s",
        )

    publish()
    try:
        with part.open(mode) as handle:
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                handle.write(chunk)
                offset += len(chunk)
                progress.update(offset)
                if time.monotonic() - last_emit >= 0.12:
                    publish()
                    last_emit = time.monotonic()
    except requests.RequestException as exc:
        raise UdemyDownloaderError(f"Download interrupted: {exc}") from None
    finally:
        response.close()
    publish("downloading")
    progress.finish()
    if part.stat().st_size == 0:
        raise UdemyDownloaderError(f"Downloaded file is empty: {destination.name}")
    part.replace(destination)


def download_caption(session: requests.Session, url: str, destination: Path, referer: str) -> bool:
    if url.startswith("//"):
        url = "https:" + url
    headers = {"Referer": referer, "User-Agent": "Mozilla/5.0"}
    for attempt in range(3):
        try:
            response = session.get(url, headers=headers, timeout=30)
            response.raise_for_status()
            text = response.text.strip()
            if not text:
                return False
            if not text.lstrip("\ufeff").startswith("WEBVTT"):
                text = "WEBVTT\n\n" + text.replace("\r\n", "\n")
            destination.write_text(text.lstrip("\ufeff") + "\n", encoding="utf-8")
            return True
        except (requests.RequestException, OSError):
            if attempt < 2:
                time.sleep(1 + attempt)
    return False


# --------------------------------------------------------- resumable HLS

@dataclass
class HlsSelection:
    video_url: str
    audio_url: Optional[str]


def _fetch_text(session: requests.Session, url: str) -> str:
    last: Optional[Exception] = None
    for attempt in range(3):
        try:
            response = session.get(url, timeout=30)
            response.raise_for_status()
            return response.text
        except requests.RequestException as exc:
            last = exc
            if attempt < 2:
                time.sleep(1 + attempt)
    raise UdemyDownloaderError(f"Could not fetch HLS playlist: {last}")


def select_hls(session: requests.Session, source: VideoSource, quality: str) -> HlsSelection:
    text = _fetch_text(session, source.url)
    if "#EXT-X-STREAM-INF" not in text:
        return HlsSelection(source.url, None)
    variants, media_lines = parse_master(text, source.url)
    if not variants:
        return HlsSelection(source.url, None)
    chosen = choose_variant(variants, quality)
    audio_url: Optional[str] = None
    if chosen.audio:
        candidates: list[tuple[int, str]] = []
        for line in media_lines:
            attrs = _attributes(line.split(":", 1)[1])
            if (
                attrs.get("TYPE") == "AUDIO"
                and attrs.get("GROUP-ID") == chosen.audio
                and attrs.get("URI")
            ):
                candidates.append((0 if attrs.get("DEFAULT") == "YES" else 1, urljoin(source.url, attrs["URI"])))
        if candidates:
            audio_url = sorted(candidates, key=lambda item: item[0])[0][1]
    return HlsSelection(chosen.url, audio_url)


def parse_media_playlist(text: str, base_url: str) -> tuple[list[str], int, bool, bool]:
    """Return segments, media sequence, has ENDLIST, and whether resuming is safe."""
    segments: list[str] = []
    sequence = 0
    ended = False
    unsupported = "#EXT-X-KEY:" in text or "#EXT-X-BYTERANGE:" in text
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            try:
                sequence = int(line.split(":", 1)[1])
            except ValueError:
                pass
        elif line.startswith("#EXT-X-KEY:"):
            unsupported = True
        elif line.startswith("#EXT-X-BYTERANGE:"):
            unsupported = True
        elif line == "#EXT-X-ENDLIST":
            ended = True
        elif line and not line.startswith("#"):
            segments.append(urljoin(base_url, line))
    return segments, sequence, ended, unsupported


def _playlist_duration(text: str) -> float:
    """Sum EXTINF durations from a media playlist."""
    total = 0.0
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("#EXTINF:"):
            continue
        value = line.split(":", 1)[1].split(",", 1)[0].strip()
        try:
            total += float(value)
        except ValueError:
            pass
    return total


def estimate_source_size(
    session: requests.Session,
    source: VideoSource,
    quality: str,
    cookies: Optional[CookieStore] = None,
    referer: str = "",
) -> Optional[int]:
    """Best-effort byte estimate for one lecture without downloading the media."""
    if source.filesize:
        return int(source.filesize)

    if source.kind == "hls":
        try:
            text = _fetch_text(session, source.url)
        except UdemyDownloaderError:
            return None
        variants, _ = parse_master(text, source.url)
        if variants:
            chosen = choose_variant(variants, quality)
            try:
                media_text = _fetch_text(session, chosen.url)
            except UdemyDownloaderError:
                return None
            duration = _playlist_duration(media_text)
            if duration and chosen.bandwidth:
                return int(chosen.bandwidth * duration / 8)
        duration = _playlist_duration(text)
        if duration and source.bitrate:
            return int(source.bitrate * duration / 8)
        return None

    headers = {"User-Agent": "Mozilla/5.0"}
    if referer:
        headers["Referer"] = referer
    if cookies:
        headers.update(_request_headers(source.url, cookies, referer))
    try:
        response = session.head(source.url, headers=headers, timeout=(10, 20), allow_redirects=True)
        content_range = response.headers.get("Content-Range")
        if content_range and "/" in content_range:
            return int(content_range.rsplit("/", 1)[1].strip())
        content_length = response.headers.get("Content-Length")
        if response.ok and content_length:
            return int(content_length)
    except (requests.RequestException, ValueError):
        pass
    try:
        response = session.get(
            source.url,
            headers={**headers, "Range": "bytes=0-0"},
            timeout=(10, 20),
            stream=True,
            allow_redirects=True,
        )
        content_range = response.headers.get("Content-Range")
        content_length = response.headers.get("Content-Length")
        response.close()
        if content_range and "/" in content_range:
            return int(content_range.rsplit("/", 1)[1].strip())
        if content_length:
            return int(content_length)
    except (requests.RequestException, ValueError):
        pass
    return None


def download_segments(
    session: requests.Session,
    urls: list[str],
    cache_dir: Path,
    prefix: str,
    sequence: int,
    on_progress=None,
    progress_offset: int = 0,
    progress_total: Optional[int] = None,
) -> list[Path]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    total = progress_total if progress_total is not None else len(urls)
    for offset, url in enumerate(urls):
        target = cache_dir / f"{prefix}_{sequence + offset:06d}.ts"
        if target.exists() and target.stat().st_size > 0:
            paths.append(target)
            continue
        part = target.with_name(target.name + ".part")
        for attempt in range(3):
            try:
                response = session.get(url, timeout=(15, 60))
                response.raise_for_status()
                part.write_bytes(response.content)
                part.replace(target)
                break
            except (requests.RequestException, OSError) as exc:
                if attempt == 2:
                    raise UdemyDownloaderError(f"Could not download HLS segment: {exc}") from None
                time.sleep(1 + attempt)
        paths.append(target)
        if on_progress:
            on_progress(progress_offset + offset + 1, total)
    return paths


def write_concat_list(path: Path, segments: list[Path]) -> None:
    lines = ["ffconcat version 1.0"]
    for segment in segments:
        escaped = str(segment.resolve()).replace("\\", "/").replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def remux_hls(
    executable: str,
    video_list: Path,
    audio_list: Optional[Path],
    output: Path,
    subtitle: Optional[Path] = None,
) -> None:
    args = [
        executable, "-hide_banner", "-loglevel", "warning", "-y",
        "-f", "concat", "-safe", "0", "-i", str(video_list),
    ]
    if audio_list:
        args += ["-f", "concat", "-safe", "0", "-i", str(audio_list)]
    has_subtitle = bool(subtitle and subtitle.exists())
    if has_subtitle:
        args += ["-i", str(subtitle)]
    args += ["-map", "0:v:0", "-map", "1:a:0?" if audio_list else "0:a:0?"]
    if has_subtitle:
        subtitle_input = 2 if audio_list else 1
        args += [f"-map", f"{subtitle_input}:s:0?", "-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text"]
    else:
        args += ["-c", "copy"]
    args += ["-movflags", "+faststart", "-f", "mp4", str(output)]
    run_ffmpeg(args)


def download_hls_resumable(
    session: requests.Session,
    source: VideoSource,
    quality: str,
    destination: Path,
    work_dir: Path,
    subtitle: Optional[Path] = None,
    ffmpeg_path: Optional[str] = None,
    progress_key: Optional[str] = None,
    progress_label: str = "",
) -> bool:
    """Download HLS segments into a cache and remux. Returns False if unsupported.

    Cached segments survive interruption, so rerunning resumes without re-downloading.
    """
    selection = select_hls(session, source, quality)
    video_text = _fetch_text(session, selection.video_url)
    video_segments, video_sequence, video_ended, unsupported = parse_media_playlist(
        video_text, selection.video_url
    )

    audio_segments: list[str] = []
    audio_sequence = 0
    audio_ended = True
    if selection.audio_url:
        audio_text = _fetch_text(session, selection.audio_url)
        audio_segments, audio_sequence, audio_ended, audio_unsupported = parse_media_playlist(
            audio_text, selection.audio_url
        )
        unsupported = unsupported or audio_unsupported

    stable_url = urlparse(selection.video_url)._replace(query="", fragment="").geturl()
    cache_dir = work_dir / hashlib.sha1(stable_url.encode("utf-8")).hexdigest()[:16]

    def cleanup() -> None:
        for _ in range(3):
            shutil.rmtree(cache_dir, ignore_errors=True)
            if not cache_dir.exists():
                break
            time.sleep(0.2)

    if not video_segments or not video_ended or unsupported:
        cleanup()
        return False

    total_segments = len(video_segments) + len(audio_segments)
    display_label = progress_label or destination.name

    def publish(current: int, state: str) -> None:
        if progress_key:
            emit_lecture(progress_key, display_label, current, total_segments, state)

    def on_progress(current: int, total: int) -> None:
        publish(current, "downloading")

    publish(0, "downloading")
    video_paths = download_segments(
        session,
        video_segments,
        cache_dir,
        "v",
        video_sequence,
        on_progress=on_progress,
        progress_total=total_segments,
    )
    video_list = cache_dir / "video.ffconcat"
    write_concat_list(video_list, video_paths)

    audio_list: Optional[Path] = None
    if audio_segments:
        if not audio_ended:
            cleanup()
            return False
        audio_paths = download_segments(
            session,
            audio_segments,
            cache_dir,
            "a",
            audio_sequence,
            on_progress=on_progress,
            progress_offset=len(video_segments),
            progress_total=total_segments,
        )
        audio_list = cache_dir / "audio.ffconcat"
        write_concat_list(audio_list, audio_paths)

    publish(total_segments, "remuxing")
    remux_hls(ffmpeg_binary(ffmpeg_path), video_list, audio_list, destination, subtitle)
    publish(total_segments, "downloaded")
    cleanup()
    return True

"""Udemy API client: authentication, curriculum discovery and lecture assets."""

from __future__ import annotations

import html
import json
import re
import time
from typing import Any, Optional

import requests

from .cookies import CookieStore
from .models import Caption, Chapter, EnrolledCourse, Lecture, LectureAsset, VideoSource
from .utils import ParsedUrl, UdemyDownloaderError, log

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class ApiError(UdemyDownloaderError):
    def __init__(self, message: str, status: Optional[int] = None, kind: Optional[str] = None):
        super().__init__(message)
        self.status = status
        self.kind = kind


def pick(data: Any, *keys: str, default: Any = None) -> Any:
    for key in keys:
        if isinstance(data, dict) and data.get(key) is not None:
            return data[key]
    return default


def _as_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class UdemyClient:
    def __init__(
        self,
        host: str,
        cookies: CookieStore,
        timeout: int = 30,
        retries: int = 3,
    ):
        self.host = host
        self.base = f"https://{host}"
        self.api_base = f"{self.base}/api-2.0"
        self.cookies = cookies
        self.timeout = timeout
        self.retries = retries
        self.session = self._new_session()

    def _new_session(self) -> requests.Session:
        session = requests.Session()
        session.cookies = self.cookies.new_jar()
        session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "en-US,en;q=0.9",
                "X-Requested-With": "XMLHttpRequest",
                "X-Udemy-Snail-Case": "true",
                "Referer": f"{self.base}/",
                "Origin": self.base,
            }
        )
        session.headers.update(self.cookies.auth_headers(self.host))
        return session

    def clone(self) -> "UdemyClient":
        """Independent session for a worker thread."""
        return UdemyClient(self.host, self.cookies, self.timeout, self.retries)

    def close(self) -> None:
        self.session.close()

    def _request(
        self,
        url: str,
        params: Optional[dict[str, Any]] = None,
        expect: str = "json",
    ) -> Any:
        last_error: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            try:
                response = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                last_error = exc
                if attempt < self.retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise ApiError(f"Network error: {exc}", kind="network") from None

            if response.status_code in (401, 403):
                raise ApiError(
                    f"HTTP {response.status_code}: access denied. "
                    "Check that your cookies are current and your account has access to this course.",
                    status=response.status_code,
                    kind="auth",
                )
            if response.status_code == 429 or response.status_code >= 500:
                last_error = ApiError(f"HTTP {response.status_code} from Udemy", status=response.status_code)
                if attempt < self.retries:
                    wait = int(response.headers.get("Retry-After", "0")) or 2 * (attempt + 1)
                    time.sleep(min(wait, 15))
                    continue
                raise last_error
            if not response.ok:
                raise ApiError(
                    f"HTTP {response.status_code} for {url}",
                    status=response.status_code,
                )
            if expect == "text":
                return response.text
            try:
                payload = response.json()
            except ValueError:
                raise ApiError(f"Expected JSON but got a different response from {url}", kind="format") from None
            if isinstance(payload, dict) and payload.get("error"):
                error = payload["error"]
                raise ApiError(
                    f"Udemy error {error.get('code', '?')}: {error.get('message', 'unknown error')}",
                    kind="api",
                )
            return payload

        raise ApiError(f"Request failed: {last_error}", kind="network")

    def get_page(self, url: str) -> str:
        page = self._request(url, expect="text")
        lowered = page.lower()
        if "please verify you are a human" in lowered or "_pxcaptcha" in lowered:
            raise ApiError(
                "Udemy is asking for a CAPTCHA. Log in in your browser, solve it, "
                "re-export cookies.json and retry.",
                kind="captcha",
            )
        return page

    def _get_json(self, path: str, params: Optional[dict[str, Any]] = None) -> Any:
        return self._request(f"{self.api_base}{path}", params=params)

    # ----------------------------------------------------------------- course

    def resolve_course_id(self, parsed: ParsedUrl) -> tuple[int, str]:
        page = self.get_page(parsed.url)
        unescaped = html.unescape(page)

        for pattern in (
            r'"courseId"\s*:\s*"?(\d{4,})"?',
            r'"course_id"\s*:\s*"?(\d{4,})"?',
            r'data-course-id=["\'](\d{4,})',
        ):
            match = re.search(pattern, unescaped)
            if match:
                course_id = int(match.group(1))
                return course_id, self._course_title(unescaped, parsed.course_slug)

        next_match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S | re.I)
        if next_match:
            try:
                data = json.loads(next_match.group(1))
            except json.JSONDecodeError:
                data = None
            found = self._find_course(data, parsed.course_slug)
            if found:
                return found

        ng_match = re.search(r"\bcourse\s*=\s*(\{.+?\})[;\"']", unescaped, re.S)
        if ng_match:
            try:
                course, _ = json.JSONDecoder().raw_decode(ng_match.group(1))
            except json.JSONDecodeError:
                course = None
            if isinstance(course, dict):
                course_id = _as_int(pick(course, "id", "courseId"))
                if course_id:
                    return course_id, str(pick(course, "title", default=""))

        try:
            info = self._get_json(
                f"/courses/{parsed.course_slug}/",
                {"fields[course]": "id,title"},
            )
            course_id = _as_int(pick(info, "id", "course_id"))
            if course_id:
                return course_id, str(pick(info, "title", default=""))
        except ApiError:
            pass

        raise ApiError(
            f"Could not determine the numeric course ID for {parsed.course_slug}. "
            "Open the course in your browser and check that you are enrolled.",
            kind="format",
        )

    def list_enrolled_courses(self) -> list[EnrolledCourse]:
        """Return every course the current account is subscribed to."""
        courses: list[EnrolledCourse] = []
        seen: set[int] = set()
        page = 1
        while page <= 100:
            data = self._get_json(
                "/users/me/subscribed-courses/",
                {
                    "fields[course]": "id,title,url,slug",
                    "page_size": "100",
                    "page": page,
                },
            )
            results = pick(data, "results", default=[]) or []
            if not isinstance(results, list):
                break
            for result in results:
                if not isinstance(result, dict):
                    continue
                course_id = _as_int(pick(result, "id", "course_id"))
                if not course_id or course_id in seen:
                    continue
                raw_url = str(pick(result, "url", "course_url", default="") or "")
                slug = str(pick(result, "slug", default="") or "")
                if not slug:
                    match = re.search(r"/course/([^/?#]+)", raw_url)
                    slug = match.group(1) if match else ""
                if not slug and "/" in raw_url:
                    slug = raw_url.strip("/").split("/")[-1]
                if not slug:
                    continue
                seen.add(course_id)
                courses.append(
                    EnrolledCourse(
                        id=course_id,
                        title=str(pick(result, "title", default=f"Course {course_id}") or f"Course {course_id}"),
                        slug=slug,
                        url=raw_url,
                    )
                )
            if not pick(data, "next"):
                break
            page += 1
        return courses

    @staticmethod
    def _course_title(page: str, slug: str) -> str:
        title_match = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
        if title_match:
            return html.unescape(re.sub(r"\s+", " ", title_match.group(1))).strip()
        return slug.replace("-", " ").title()

    def _find_course(self, node: Any, slug: str) -> Optional[tuple[int, str]]:
        if isinstance(node, dict):
            for key in ("courseId", "course_id"):
                if key in node:
                    course_id = _as_int(node[key])
                    if course_id:
                        return course_id, str(pick(node, "title", default=""))
            identifier = _as_int(pick(node, "id", "pk"))
            hint = pick(node, "slug", "url", "seoTitle", "headline", "title")
            if identifier and identifier > 1000 and slug.lower() in str(hint or "").lower():
                return identifier, str(pick(node, "title", default=""))
            for value in node.values():
                found = self._find_course(value, slug)
                if found:
                    return found
        elif isinstance(node, list):
            for value in node:
                found = self._find_course(value, slug)
                if found:
                    return found
        return None

    # -------------------------------------------------------------- curriculum

    def get_curriculum(self, course_id: int) -> list[Chapter]:
        items: list[dict[str, Any]] = []
        page = 1
        while page <= 100:
            data = self._get_json(
                f"/courses/{course_id}/cached-subscriber-curriculum-items/",
                {
                    "fields[chapter]": "title,object_index",
                    "fields[lecture]": "title,asset,object_index",
                    "page_size": "1000",
                    "page": page,
                },
            )
            results = pick(data, "results", default=[]) or []
            if not isinstance(results, list):
                break
            items.extend(result for result in results if isinstance(result, dict))
            if not pick(data, "next"):
                break
            page += 1

        if not items:
            log("Curriculum endpoint returned nothing; trying subscribed-courses endpoint")
            items = self._fallback_curriculum(course_id)

        chapters: list[Chapter] = []
        current = Chapter(index=1, title="Lectures")
        chapter_seen = False
        for item in items:
            kind = pick(item, "_class", "class", "type")
            if kind == "chapter":
                index = _as_int(pick(item, "object_index", "index")) or (
                    chapters[-1].index + 1 if chapters else 1
                )
                if chapter_seen or chapters:
                    current = Chapter(index=index, title=str(pick(item, "title", default="Chapter")))
                    chapters.append(current)
                else:
                    current = Chapter(index=index, title=str(pick(item, "title", default="Chapter")))
                    chapters.append(current)
                chapter_seen = True
                continue

            if kind not in ("lecture", None, ""):
                continue
            lecture_id = _as_int(pick(item, "id", "lecture_id"))
            if not lecture_id:
                continue
            asset = pick(item, "asset", default={}) or {}
            if not chapters:
                chapters.append(current)
            lecture = Lecture(
                id=lecture_id,
                title=str(pick(item, "title", default=f"Lecture {lecture_id}")),
                chapter_index=current.index,
                chapter_title=current.title,
                index=len(current.lectures) + 1,
                asset_type=str(pick(asset, "asset_type", "assetType", default="")),
            )
            current.lectures.append(lecture)

        return [chapter for chapter in chapters if chapter.lectures]

    def _fallback_curriculum(self, course_id: int) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page = 1
        while page <= 100:
            data = self._get_json(
                f"/users/me/subscribed-courses/{course_id}/lectures/",
                {
                    "fields[lecture]": "title,asset,object_index",
                    "page_size": "1000",
                    "page": page,
                },
            )
            results = pick(data, "results", default=[]) or []
            if not isinstance(results, list) or not results:
                break
            for result in results:
                if isinstance(result, dict):
                    result.setdefault("_class", "lecture")
                    items.append(result)
            if not pick(data, "next"):
                break
            page += 1
        return items

    # ------------------------------------------------------------------ asset

    def get_lecture_asset(self, course_id: int, lecture_id: int) -> LectureAsset:
        data = self._get_json(
            f"/users/me/subscribed-courses/{course_id}/lectures/{lecture_id}/",
            {
                "fields[lecture]": "title,description,view_html,asset",
                "fields[asset]": (
                    "asset_type,stream_url,thumbnail_url,download_urls,stream_urls,"
                    "captions,data,course_is_drmed"
                ),
            },
        )
        asset = pick(data, "asset", default={}) or {}
        asset_type = str(pick(asset, "asset_type", "assetType", default=""))
        sources: list[VideoSource] = []
        seen: set[str] = set()

        def add_source(raw: Any) -> None:
            if not isinstance(raw, dict):
                return
            url = pick(raw, "file", "src", "url", "download_url", "downloadUrl")
            if not isinstance(url, str) or not url.strip():
                return
            url = url.strip()
            if url.startswith("//"):
                url = "https:" + url
            if url in seen:
                return
            seen.add(url)
            label = pick(raw, "label", "quality", "name")
            height = _as_int(pick(raw, "height", "resolution")) or self._height_from(label)
            if not height:
                match = re.search(r"/hls_(\d{3,4})_", url)
                height = int(match.group(1)) if match else None
            bitrate = _as_int(pick(raw, "video_bitrate_in_kbps", "videoBitrateInKbps", "bitrate"))
            if bitrate and bitrate < 10000:
                bitrate *= 1000
            kind = "hls" if ".m3u8" in url.lower() or "mpegurl" in str(pick(raw, "type", default="")).lower() else "mp4"
            sources.append(
                VideoSource(
                    url=url,
                    kind=kind,
                    height=height,
                    width=_as_int(pick(raw, "width")),
                    label=str(label) if label else None,
                    bitrate=bitrate,
                    codec=pick(raw, "video_codec", "videoCodec"),
                    audio_codec=pick(raw, "audio_codec", "audioCodec"),
                    filesize=_as_int(pick(raw, "file_size_in_bytes", "fileSizeInBytes")),
                )
            )

        for key in ("download_urls", "stream_urls", "downloadUrls", "streamUrls"):
            mapping = pick(asset, key, default={})
            if isinstance(mapping, dict):
                for value in mapping.values():
                    if isinstance(value, list):
                        for entry in value:
                            add_source(entry)
                    elif isinstance(value, dict):
                        add_source(value)
                    elif isinstance(value, str):
                        add_source({"url": value})

        view_html = str(pick(data, "view_html", "viewHtml", default="") or "")
        for tag in re.findall(r"<source\b[^>]*>", view_html, re.I):
            attrs = {
                key.lower(): html.unescape(value)
                for key, _, value in re.findall(r'([\w-]+)\s*=\s*(["\'])(.*?)\2', tag)
            }
            add_source(
                {
                    "src": attrs.get("src"),
                    "type": attrs.get("type"),
                    "height": attrs.get("data-res"),
                }
            )

        setup = re.search(r"videojs-setup-data=([\"'])(.*?)\1", view_html, re.S)
        if setup:
            try:
                setup_data = json.loads(html.unescape(setup.group(2)))
                sources_raw = pick(setup_data, "sources", default=[])
                if isinstance(sources_raw, list):
                    for source in sources_raw:
                        add_source(source)
            except json.JSONDecodeError:
                pass

        asset_data = pick(asset, "data", default={}) or {}
        outputs = pick(asset_data, "outputs", default={}) or {}
        if isinstance(outputs, dict):
            for label, output in outputs.items():
                if isinstance(output, dict) and output.get("url"):
                    add_source(
                        {
                            "url": output["url"],
                            "height": pick(output, "height") or label,
                            "video_bitrate_in_kbps": pick(output, "video_bitrate_in_kbps"),
                            "video_codec": pick(output, "video_codec"),
                            "audio_codec": pick(output, "audio_codec"),
                            "file_size_in_bytes": pick(output, "file_size_in_bytes"),
                        }
                    )

        captions: list[Caption] = []
        caption_seen: set[str] = set()
        for caption in pick(asset, "captions", default=[]) or []:
            if not isinstance(caption, dict):
                continue
            url = pick(caption, "url", "src")
            if not isinstance(url, str) or url in caption_seen:
                continue
            caption_seen.add(url)
            locale_data = pick(caption, "locale", default={})
            locale = pick(locale_data, "locale", "language_tag", "language", default="en") if isinstance(locale_data, dict) else locale_data
            captions.append(Caption(url=url, locale=str(locale or "en")))

        if not captions:
            tracks = re.search(r"text-tracks=([\"'])(.*?)\1", view_html, re.S)
            if tracks:
                try:
                    parsed_tracks = json.loads(tracks.group(2).replace("'", '"'))
                    if isinstance(parsed_tracks, list):
                        for track in parsed_tracks:
                            if isinstance(track, dict) and track.get("src"):
                                captions.append(
                                    Caption(url=track["src"], locale=str(pick(track, "language", default="en")))
                                )
                except json.JSONDecodeError:
                    pass

        drm = bool(pick(asset, "course_is_drmed", "courseIsDrmed", default=False))
        duration = _as_int(pick(asset_data, "duration")) or _as_int(pick(data, "duration"))

        return LectureAsset(
            title=str(pick(data, "title", default=f"Lecture {lecture_id}")),
            asset_type=asset_type,
            sources=sources,
            captions=captions,
            duration=float(duration) if duration else None,
            drm=drm,
            description=str(pick(data, "description", default="") or ""),
        )

    @staticmethod
    def _height_from(label: Any) -> Optional[int]:
        if label is None:
            return None
        match = re.search(r"\b(\d{3,4})\s*p?\b", str(label), re.I)
        return int(match.group(1)) if match else None

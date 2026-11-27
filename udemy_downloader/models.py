"""Small data containers shared by the API client and downloader."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class VideoSource:
    url: str
    kind: str = "mp4"  # "mp4" (progressive) or "hls" (m3u8 manifest)
    height: Optional[int] = None
    width: Optional[int] = None
    label: Optional[str] = None
    bitrate: Optional[int] = None
    codec: Optional[str] = None
    audio_codec: Optional[str] = None
    filesize: Optional[int] = None

    def describe(self) -> str:
        size = f" {self.height}p" if self.height else ""
        rate = f" {self.bitrate // 1000}k" if self.bitrate else ""
        return f"{self.kind.upper()}{size}{rate}"


@dataclass
class Caption:
    url: str
    locale: str = "en"


@dataclass
class Lecture:
    id: int
    title: str
    chapter_index: int = 1
    chapter_title: str = ""
    index: int = 1
    asset_type: str = ""

    @property
    def is_video(self) -> bool:
        return not self.asset_type or self.asset_type.lower() == "video"


@dataclass
class EnrolledCourse:
    id: int
    title: str
    slug: str
    url: str = ""

    @property
    def label(self) -> str:
        return f"{self.title}  [{self.id}]"


@dataclass
class Chapter:
    index: int
    title: str
    lectures: list[Lecture] = field(default_factory=list)


@dataclass
class LectureAsset:
    title: str
    asset_type: str
    sources: list[VideoSource] = field(default_factory=list)
    captions: list[Caption] = field(default_factory=list)
    duration: Optional[float] = None
    drm: bool = False
    description: str = ""

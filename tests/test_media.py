import tempfile
import unittest
from pathlib import Path

from udemy_downloader.media import (
    _playlist_duration,
    choose_source,
    choose_variant,
    download_segments,
    estimate_source_size,
    parse_master,
    parse_media_playlist,
)
from udemy_downloader.models import VideoSource


MASTER = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",NAME="en",DEFAULT=YES,URI="audio/en.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360,AUDIO="audio"
video/360.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1280x720,AUDIO="audio"
video/720.m3u8
"""


class MediaTests(unittest.TestCase):
    def test_choose_source_best_and_quality_cap(self):
        sources = [
            VideoSource(url="a", kind="mp4", height=360),
            VideoSource(url="b", kind="hls", height=720, bitrate=3000000),
        ]
        self.assertEqual(choose_source(sources, "best").height, 720)
        self.assertEqual(choose_source(sources, "480").height, 360)
        self.assertEqual(choose_source(sources, "worst").height, 360)

    def test_prefer_hls(self):
        sources = [VideoSource(url="a", kind="mp4", height=720), VideoSource(url="b", kind="hls", height=720)]
        self.assertEqual(choose_source(sources, "best", "hls").kind, "hls")

    def test_parse_master(self):
        variants, media = parse_master(MASTER, "https://cdn.example.com/master.m3u8")
        self.assertEqual([variant.height for variant in variants], [360, 720])
        self.assertEqual(variants[1].url, "https://cdn.example.com/video/720.m3u8")
        self.assertEqual(len(media), 1)

    def test_choose_variant(self):
        variants, _ = parse_master(MASTER, "https://cdn.example.com/master.m3u8")
        self.assertEqual(choose_variant(variants, "720").height, 720)
        self.assertEqual(choose_variant(variants, "best").height, 720)

    def test_media_playlist_resume_metadata(self):
        playlist = """#EXTM3U
#EXT-X-MEDIA-SEQUENCE:100
#EXTINF:4.0,
seg100.ts
#EXTINF:4.0,
seg101.ts
#EXT-X-ENDLIST
"""
        segments, sequence, ended, unsupported = parse_media_playlist(
            playlist, "https://cdn.example.com/v/playlist.m3u8"
        )
        self.assertEqual(sequence, 100)
        self.assertEqual(ended, True)
        self.assertEqual(unsupported, False)
        self.assertEqual(segments, [
            "https://cdn.example.com/v/seg100.ts",
            "https://cdn.example.com/v/seg101.ts",
        ])

    def test_segment_cache_is_reused(self):
        class Response:
            content = b"segment"

            def raise_for_status(self):
                pass

        class Session:
            def __init__(self):
                self.calls = 0

            def get(self, url, timeout=None):
                self.calls += 1
                return Response()

        with tempfile.TemporaryDirectory() as directory:
            session = Session()
            urls = ["https://cdn.example.com/a.ts", "https://cdn.example.com/b.ts"]
            first = download_segments(session, urls, Path(directory), "v", 0)
            self.assertEqual(session.calls, 2)
            second = download_segments(session, urls, Path(directory), "v", 0)
            self.assertEqual(session.calls, 2)
            self.assertEqual(first, second)

    def test_segment_progress_callback(self):
        class Response:
            content = b"segment"

            def raise_for_status(self):
                pass

        class Session:
            def get(self, url, timeout=None):
                return Response()

        with tempfile.TemporaryDirectory() as directory:
            seen = []
            download_segments(
                Session(),
                ["https://cdn.example.com/a.ts", "https://cdn.example.com/b.ts"],
                Path(directory),
                "v",
                0,
                on_progress=lambda current, total: seen.append((current, total)),
                progress_offset=2,
                progress_total=4,
            )
            self.assertEqual(seen, [(3, 4), (4, 4)])

    def test_playlist_duration(self):
        self.assertEqual(
            _playlist_duration("#EXTINF:4.0,\na.ts\n#EXTINF:6.5,\nb.ts\n#EXT-X-ENDLIST\n"),
            10.5,
        )

    def test_estimate_mp4_size_from_content_range(self):
        class Response:
            headers = {"Content-Range": "bytes 0-0/1234567"}
            ok = True

        class Session:
            def head(self, url, headers=None, timeout=None, allow_redirects=True):
                return Response()

        size = estimate_source_size(Session(), VideoSource(url="https://cdn.example.com/v.mp4"), "best")
        self.assertEqual(size, 1234567)

    def test_estimate_hls_size_from_bandwidth(self):
        media = "#EXTM3U\n#EXTINF:30,\nseg0.ts\n#EXTINF:30,\nseg1.ts\n#EXT-X-ENDLIST\n"

        class Response:
            def __init__(self, text):
                self.text = text

            def raise_for_status(self):
                pass

        class Session:
            def get(self, url, timeout=None):
                return Response(MASTER if url.endswith("master.m3u8") else media)

        source = VideoSource(url="https://cdn.example.com/master.m3u8", kind="hls")
        self.assertEqual(estimate_source_size(Session(), source, "720"), 22500000)


if __name__ == "__main__":
    unittest.main()

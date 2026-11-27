import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from udemy_downloader.downloader import Downloader
from udemy_downloader.models import Lecture
from udemy_downloader.utils import clean_course_title


class TitleTests(unittest.TestCase):
    def test_clean_course_title(self):
        self.assertEqual(
            clean_course_title(
                "Course: Building a Processor with Verilog HDL from Scratch | Udemy Business"
            ),
            "Building a Processor with Verilog HDL from Scratch",
        )


class PathTests(unittest.TestCase):
    def test_course_chapter_video_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {
                "output_dir": directory,
                "archive_file": str(Path(directory) / "downloaded.txt"),
                "template": "{course_title}/{chapter_index:02d} - {chapter_title}/{lecture_index:03d} - {title}",
                "skip_existing": True,
                "force": False,
            }
            parsed = SimpleNamespace(host="ltm.udemy.com", course_slug="building-a-processor")
            downloader = Downloader(
                client=None,
                cookies=None,
                config=config,
                parsed=parsed,
                course_id=5021808,
                course_title="Building a Processor with Verilog HDL from Scratch",
                chapters=[],
            )
            lecture = Lecture(
                id=35747662,
                title="Understanding Processor architecture",
                chapter_index=1,
                chapter_title="Adding Arithmetic Unit",
                index=1,
            )
            path = downloader._path_for(lecture)
            self.assertEqual(
                path.parts[-3:],
                (
                    "Building a Processor with Verilog HDL from Scratch",
                    "01 - Adding Arithmetic Unit",
                    "001 - Understanding Processor architecture.mp4",
                ),
            )


if __name__ == "__main__":
    unittest.main()

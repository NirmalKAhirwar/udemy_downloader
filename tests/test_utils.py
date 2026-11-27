import unittest
from pathlib import Path

from udemy_downloader.cli import (
    DEFAULT_CONFIG,
    PROJECT_DIR,
    _looks_like_pasted_url,
    load_config,
    project_path,
)
from udemy_downloader.utils import parse_ranges, parse_udemy_url, safe_filename


class UrlTests(unittest.TestCase):
    def test_custom_portal_lecture_url(self):
        parsed = parse_udemy_url(
            "https://ltm.udemy.com/course/building-a-processor-with-verilog-hdl-from-scratch/"
            "learn/lecture/35747662#overview"
        )
        self.assertEqual(parsed.host, "ltm.udemy.com")
        self.assertEqual(parsed.course_slug, "building-a-processor-with-verilog-hdl-from-scratch")
        self.assertEqual(parsed.lecture_id, 35747662)

    def test_course_root_without_scheme(self):
        parsed = parse_udemy_url("www.udemy.com/course/some-course/")
        self.assertEqual(parsed.host, "www.udemy.com")
        self.assertEqual(parsed.course_slug, "some-course")
        self.assertIsNone(parsed.lecture_id)

    def test_lecture_query_parameter(self):
        parsed = parse_udemy_url("https://ltm.udemy.com/course/x/?lectureId=12345")
        self.assertEqual(parsed.lecture_id, 12345)

    def test_rejects_other_domains(self):
        with self.assertRaises(Exception):
            parse_udemy_url("https://example.com/course/x/learn/lecture/1")


class HelperTests(unittest.TestCase):
    def test_safe_filename(self):
        self.assertEqual(safe_filename('A: B / C? "D"'), "A B C D")
        self.assertEqual(safe_filename("   "), "untitled")

    def test_parse_ranges(self):
        self.assertEqual(parse_ranges("1-3,5,7-8"), {1, 2, 3, 5, 7, 8})
        self.assertEqual(parse_ranges(None), set())
        with self.assertRaises(Exception):
            parse_ranges("abc")

    def test_workers_default_to_five(self):
        self.assertEqual(DEFAULT_CONFIG["concurrent_lectures"], 5)

    def test_relative_paths_resolve_inside_project(self):
        self.assertEqual(project_path("downloads"), PROJECT_DIR / "downloads")
        self.assertTrue(project_path("downloads").is_absolute())
        self.assertEqual(project_path(""), PROJECT_DIR)

    def test_load_config_defaults_to_project_downloads(self):
        config = load_config("missing-config-for-tests.json")
        self.assertEqual(Path(config["output_dir"]), PROJECT_DIR / "downloads")
        self.assertEqual(Path(config["cookies_file"]), PROJECT_DIR / "cookies.json")

    def test_pasted_url_detection(self):
        self.assertTrue(_looks_like_pasted_url(
            "https://ltm.udemy.com/course/x/learn/lecture/1#overview"
        ))
        self.assertFalse(_looks_like_pasted_url("download"))


if __name__ == "__main__":
    unittest.main()

import unittest

from udemy_downloader.gui import enrolled_course_url
from udemy_downloader.models import EnrolledCourse


class EnrolledCourseUrlTests(unittest.TestCase):
    def test_uses_selected_portal(self):
        course = EnrolledCourse(id=5021808, title="Processor", slug="building-a-processor")
        self.assertEqual(
            enrolled_course_url(course, "acme.udemy.com"),
            "https://acme.udemy.com/course/building-a-processor/",
        )


if __name__ == "__main__":
    unittest.main()

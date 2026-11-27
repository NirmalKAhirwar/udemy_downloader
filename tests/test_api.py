import unittest

from udemy_downloader.api import UdemyClient
from udemy_downloader.models import EnrolledCourse


class FakeClient(UdemyClient):
    def __init__(self, pages):
        self.host = "ltm.udemy.com"
        self.pages = pages
        self.calls = []

    def _get_json(self, path, params=None):
        params = params or {}
        self.calls.append(params.get("page", 1))
        return self.pages[int(params.get("page", 1)) - 1]


class EnrolledCoursesTests(unittest.TestCase):
    def test_lists_courses_across_pages_and_extracts_slugs(self):
        client = FakeClient(
            [
                {
                    "next": "https://ltm.udemy.com/api-2.0/users/me/subscribed-courses/?page=2",
                    "results": [
                        {
                            "id": 111,
                            "title": "First Course",
                            "url": "/course/first-course/learn/",
                        },
                    ],
                },
                {
                    "next": None,
                    "results": [
                        {
                            "id": 111,
                            "title": "Duplicate",
                            "url": "/course/duplicate/learn/",
                        },
                        {
                            "id": 222,
                            "title": "Second Course",
                            "slug": "second-course",
                            "url": "/course/ignored/learn/",
                        },
                    ],
                },
            ]
        )

        courses = client.list_enrolled_courses()

        self.assertEqual(client.calls, [1, 2])
        self.assertEqual([course.id for course in courses], [111, 222])
        self.assertEqual([course.slug for course in courses], ["first-course", "second-course"])
        self.assertEqual(courses[0].title, "First Course")
        self.assertTrue(all(isinstance(course, EnrolledCourse) for course in courses))
        self.assertEqual(courses[0].label, "First Course  [111]")


if __name__ == "__main__":
    unittest.main()

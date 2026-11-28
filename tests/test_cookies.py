import json
import tempfile
import time
import unittest
from pathlib import Path

from udemy_downloader.cookies import CookieStore
from udemy_downloader.gui import resolve_cookie_path
from udemy_downloader.utils import UdemyDownloaderError


COOKIES = [
    {"name": "client_id", "value": "SECRET_CLIENT", "domain": "ltm.udemy.com", "path": "/",
     "hostOnly": True, "secure": True, "session": True},
    {"name": "access_token", "value": "SECRET_TOKEN", "domain": "ltm.udemy.com", "path": "/",
     "hostOnly": True, "secure": True, "session": True},
    {"name": "csrftoken", "value": "SECRET_CSRF", "domain": ".udemy.com", "path": "/",
     "expirationDate": time.time() + 86400},
    {"name": "VISITOR_INFO1_LIVE", "value": "SECRET_YT", "domain": ".youtube.com", "path": "/"},
]


class CookieTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "cookies.json"
        self.path.write_text(json.dumps(COOKIES), encoding="utf-8")
        self.store = CookieStore.load(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_validation(self):
        self.store.validate()
        self.assertEqual(self.store.missing_required(), [])

    def test_missing_required(self):
        self.path.write_text(json.dumps([COOKIES[3]]), encoding="utf-8")
        store = CookieStore.load(self.path)
        with self.assertRaises(UdemyDownloaderError):
            store.validate()

    def test_auth_headers(self):
        headers = self.store.auth_headers("ltm.udemy.com")
        self.assertEqual(headers["X-Udemy-Client-Id"], "SECRET_CLIENT")
        self.assertEqual(headers["X-Udemy-Authorization"], "Bearer SECRET_TOKEN")

    def test_describe_never_prints_values(self):
        text = "\n".join(self.store.describe())
        for secret in ("SECRET_CLIENT", "SECRET_TOKEN", "SECRET_CSRF", "SECRET_YT"):
            self.assertNotIn(secret, text)
        self.assertIn("client_id", text)

    def test_resolve_cookie_path_from_folder(self):
        self.assertEqual(resolve_cookie_path(str(self.path)), self.path.resolve())
        resolved = resolve_cookie_path(self.temp.name)
        self.assertEqual(resolved, self.path.resolve())

    def test_empty_cookie_folder_is_rejected(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(UdemyDownloaderError):
                resolve_cookie_path(empty)


if __name__ == "__main__":
    unittest.main()

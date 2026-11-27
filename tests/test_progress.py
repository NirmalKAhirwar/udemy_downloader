import unittest

from udemy_downloader.utils import (
    add_progress_handler,
    emit_lecture,
    emit_overall,
    emit_size,
    remove_progress_handler,
)


class ProgressEventTests(unittest.TestCase):
    def test_handlers_receive_structured_events(self):
        received = []

        def handler(event):
            received.append(event)

        add_progress_handler(handler)
        try:
            emit_overall(2, 5, "Downloading")
            emit_lecture("123", "Lecture title", 40, 100, "downloading", "1.2 MB/s")
            emit_size(2048, 1, 2, 1, scope="Full course")
        finally:
            remove_progress_handler(handler)

        self.assertEqual(received[0]["kind"], "overall")
        self.assertEqual(received[0]["current"], 2)
        self.assertEqual(received[1]["kind"], "lecture")
        self.assertEqual(received[1]["key"], "123")
        self.assertEqual(received[1]["state"], "downloading")
        self.assertEqual(received[2]["kind"], "size")
        self.assertEqual(received[2]["scope"], "Full course")
        self.assertEqual(received[2]["total_bytes"], 2048)


if __name__ == "__main__":
    unittest.main()

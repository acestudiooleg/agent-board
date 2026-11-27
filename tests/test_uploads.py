import os
import tempfile
import time
import unittest
from pathlib import Path

from agent_board import uploads


class UploadsTest(unittest.TestCase):
    def test_safe_name(self):
        self.assertEqual(uploads.safe_name("../../etc/passwd"), "passwd")
        self.assertEqual(uploads.safe_name("C:\\\\x\\\\photo.JPEG"), "photo.jpeg")
        self.assertEqual(uploads.safe_name("a b;$(id).png"), "a-b-id.png")
        self.assertEqual(uploads.safe_name(".."), "file")
        self.assertEqual(uploads.safe_name(""), "file")

    def test_save_and_prune(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "up"
            old = uploads.save(folder, "old.png", b"1")
            os.utime(old, (time.time() - 40 * 86400,) * 2)
            new = uploads.save(folder, "new.png", b"2")
            self.assertFalse(old.exists())
            self.assertEqual(new.read_bytes(), b"2")
            self.assertEqual(new.stat().st_mode & 0o777, 0o600)
            self.assertNotEqual(uploads.save(folder, "new.png", b"3"), new)


if __name__ == "__main__":
    unittest.main()

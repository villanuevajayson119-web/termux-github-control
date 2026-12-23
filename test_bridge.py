import tempfile
import unittest
from pathlib import Path

from bridge import BridgeError, list_directory, read_text_file, resolve_path


class WorkspaceSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name).resolve()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_reads_allowed_text_file(self):
        (self.root / "notes.md").write_text("hello", encoding="utf-8")
        self.assertEqual(read_text_file(self.root, "notes.md"), "hello")

    def test_rejects_path_traversal(self):
        with self.assertRaises(BridgeError):
            resolve_path(self.root, "../outside.txt")

    def test_rejects_hidden_files(self):
        (self.root / ".env").write_text("secret", encoding="utf-8")
        with self.assertRaises(BridgeError):
            read_text_file(self.root, ".env")

    def test_rejects_non_text_files(self):
        (self.root / "archive.zip").write_bytes(b"data")
        with self.assertRaises(BridgeError):
            read_text_file(self.root, "archive.zip")

    def test_listing_omits_hidden_files(self):
        (self.root / "visible.txt").write_text("ok", encoding="utf-8")
        (self.root / ".hidden").write_text("not shown", encoding="utf-8")
        listing = list_directory(self.root, ".")
        self.assertIn("visible.txt", listing)
        self.assertNotIn(".hidden", listing)

    def test_rejects_symlink_escape(self):
        with tempfile.TemporaryDirectory() as outside_dir:
            outside = Path(outside_dir) / "outside.txt"
            outside.write_text("outside", encoding="utf-8")
            link = self.root / "escape.txt"
            link.symlink_to(outside)
            with self.assertRaises(BridgeError):
                resolve_path(self.root, "escape.txt")


if __name__ == "__main__":
    unittest.main()

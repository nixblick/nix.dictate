"""llama.cpp runtime download: python -m unittest discover -s tests (from the repo root)."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import polish  # noqa: E402


class RuntimeChecksums(unittest.TestCase):
    def test_every_asset_has_a_pinned_sha256(self):
        assets = {a for names in polish._ASSETS.values() for a in names}
        self.assertEqual(assets, set(polish._SHA256))
        for digest in polish._SHA256.values():
            self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_matching_archive_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "a.zip"
            archive.write_bytes(b"llama")
            polish._verify(archive, hashlib.sha256(b"llama").hexdigest())
            self.assertTrue(archive.exists())

    def test_mismatch_deletes_and_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "a.zip"
            archive.write_bytes(b"something else")
            with self.assertRaises(RuntimeError):
                polish._verify(archive, hashlib.sha256(b"llama").hexdigest())
            self.assertFalse(archive.exists())


if __name__ == "__main__":
    unittest.main()

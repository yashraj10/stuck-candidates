"""The page files in frontend/: found from the package, read once, and a missing one is named in plain words."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stuck_candidates.render import assets

ROOT = Path(__file__).resolve().parents[3]  # the repository root


class AssetsTest(unittest.TestCase):
    def tearDown(self):
        assets.asset.cache_clear()

    def test_frontend_is_found_from_the_package(self):
        self.assertEqual(assets.FRONTEND, ROOT / "frontend")
        self.assertIn(":root{", assets.asset("styles/base.css"))

    def test_each_file_is_read_once(self):
        assets.asset.cache_clear()
        with mock.patch.object(Path, "read_text", return_value="x") as read:
            assets.asset("styles/base.css")
            assets.asset("styles/base.css")
        self.assertEqual(read.call_count, 1)

    def test_a_missing_file_is_named(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(assets, "FRONTEND", Path(tmp)):
            assets.asset.cache_clear()
            with self.assertRaises(assets.AssetError) as caught:
                assets.asset("styles/base.css")
        self.assertIn("could not run", str(caught.exception))
        self.assertIn("frontend/styles/base.css", str(caught.exception))

    def test_the_command_says_which_file_is_missing_without_a_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "repo"
            for part in ("backend", "frontend", "data"):
                shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("__pycache__", "tests"))
            shutil.copy(ROOT / "stuck.py", copy / "stuck.py")
            (copy / "frontend" / "scripts" / "summary.js").unlink()
            result = subprocess.run([sys.executable, "stuck.py", "data/sample_export.csv", "--as-of", "2026-11-30"],
                                    cwd=copy, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)  # the code for every plain failure
        self.assertIn("frontend/scripts/summary.js is missing", result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

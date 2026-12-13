"""A 10,000-row export runs through the whole pipeline quickly and loses nobody (phase 4)."""
from __future__ import annotations

import filecmp
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests.support.pipeline_check import assert_accounted, assert_told, run_pipeline

ROOT = Path(__file__).resolve().parents[3]  # the repository root
GENERATOR = ROOT / "backend" / "tools" / "make_big_export.py"
ROWS = 10_000
TIME_LIMIT = 5  # seconds; measured times are in evidence/large-file.txt


def generate(path: Path, rows: int, seed: int) -> None:
    subprocess.run([sys.executable, str(GENERATOR), "--rows", str(rows), "--seed", str(seed), "--out", str(path)],
                   check=True)


class LargeFileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_ten_thousand_rows_accounted_for_in_time(self):
        export = self.tmp / "big.csv"
        generate(export, ROWS, seed=7)
        start = time.perf_counter()
        run = run_pipeline(export, self.tmp / "out")
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, TIME_LIMIT)
        assert_accounted(self, export, run)
        assert_told(self, run, "blank_manager", "blank_date", "bad_date", "duplicate_row", "status_conflict",
                    "unknown_status", "no_identity", "blank_row", "future_date")
        self.assertGreater(len(run.drafts), 1)

    def test_same_seed_same_file(self):
        generate(self.tmp / "a.csv", 500, seed=3)
        generate(self.tmp / "b.csv", 500, seed=3)
        generate(self.tmp / "c.csv", 500, seed=4)
        self.assertTrue(filecmp.cmp(self.tmp / "a.csv", self.tmp / "b.csv", shallow=False))
        self.assertFalse(filecmp.cmp(self.tmp / "a.csv", self.tmp / "c.csv", shallow=False))


if __name__ == "__main__":
    unittest.main()

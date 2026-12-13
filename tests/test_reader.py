"""Tests for reading and cleaning the export (phase 1)."""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from datetime import date
from pathlib import Path

from stuck_candidates.config import ConfigError, load_config
from stuck_candidates.reader import ExportError, Issue, Row, read_export

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
SAMPLE = ROOT / "data" / "sample_export.csv"
CONFIG = load_config(None)


def read(name: str):
    return read_export(FIXTURES / name, CONFIG)


def codes(issues: list[Issue]) -> list[tuple]:
    return [(i.line, i.code) for i in issues]


class TempFileMixin:
    def write_bytes(self, data: bytes) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "export.csv"
        path.write_bytes(data)
        return path


class SampleExportTest(unittest.TestCase):
    def setUp(self):
        self.rows, self.issues = read_export(SAMPLE, CONFIG)

    def test_row_and_issue_counts(self):
        self.assertEqual(len(self.rows), 47)
        self.assertEqual(Counter(i.code for i in self.issues), {"blank_manager": 10, "blank_date": 5})

    def test_issue_lines(self):
        lines = lambda code: [i.line for i in self.issues if i.code == code]
        self.assertEqual(lines("blank_manager"), [8, 10, 18, 21, 22, 28, 32, 35, 40, 45])
        self.assertEqual(lines("blank_date"), [3, 4, 20, 45, 46])

    def test_date_formats_and_scores(self):
        dated = [r for r in self.rows if r.status_date]
        self.assertEqual(len(dated), 42)
        shapes = Counter(
            "iso" if re.fullmatch(r"\d{4}-\d\d-\d\d", r.raw_date)
            else "day mon" if re.fullmatch(r"\d\d? [A-Z][a-z]{2} \d{4}", r.raw_date)
            else "slash" if re.fullmatch(r"\d\d?/\d\d?/\d{4}", r.raw_date)
            else "other"
            for r in dated
        )
        self.assertEqual(shapes, {"iso": 20, "day mon": 13, "slash": 9})
        self.assertEqual(sum(r.score is not None for r in self.rows), 36)

    def test_slash_date_is_month_first(self):
        nia = next(r for r in self.rows if r.line == 9)
        self.assertEqual((nia.name, nia.raw_date, nia.status_date), ("Nia Brown", "11/12/2026", date(2026, 11, 12)))

    def test_duplicates_kept_and_last_line_read(self):
        self.assertEqual([r.line for r in self.rows if r.name == "Hana Lee"], [5, 47])
        last = self.rows[-1]
        self.assertEqual((last.line, last.name, last.status), (48, "Rosa Lopez", "New candidate"))


class ColumnTest(unittest.TestCase):
    def setUp(self):
        self.ordered, self.ordered_issues = read("ordered.csv")

    def test_ordered_values(self):
        self.assertEqual(self.ordered_issues, [])
        self.assertEqual(self.ordered[0], Row(
            line=2, name="Amy Fox", email="amy.fox@example.com", job_title="Plumber",
            hiring_manager="Jo Park", status="New candidate", status_date=date(2026, 11, 20),
            score=80, raw_date="2026-11-20",
        ))
        self.assertEqual(self.ordered[1].name, "Ben Ray")  # trimmed
        self.assertIsNone(self.ordered[2].score)

    def test_reordered_columns_give_same_rows(self):
        rows, issues = read("reordered.csv")
        self.assertEqual(rows, self.ordered)
        self.assertEqual(issues, [])

    def test_unknown_column_is_reported_and_ignored(self):
        rows, issues = read("unknown_column.csv")
        self.assertEqual(rows, self.ordered)
        self.assertEqual(issues, [Issue(
            None, "unknown_column", "Column 'Recruiter Notes' is not one the tool knows, so it was ignored."
        )])

    def test_header_variants(self):
        rows, issues = read("header_variants.csv")
        self.assertEqual(rows, self.ordered)
        self.assertEqual(issues, [])

    def test_missing_status_column_raises(self):
        with self.assertRaises(ExportError) as ctx:
            read("missing_status.csv")
        self.assertIn("'Status'", str(ctx.exception))
        self.assertIn("Columns found: Candidate Name, Email", str(ctx.exception))

    def test_missing_name_and_email_columns_raises(self):
        with self.assertRaises(ExportError):
            read("missing_identity.csv")

    def test_missing_score_column_is_an_issue_only(self):
        rows, issues = read("missing_score.csv")
        self.assertEqual(len(rows), 2)
        self.assertEqual(codes(issues), [(None, "missing_column")])
        self.assertIn("Assessment Score", issues[0].message)
        self.assertTrue(all(r.score is None for r in rows))


class DateTest(unittest.TestCase):
    def test_each_format_and_bad_dates(self):
        rows, issues = read("dates.csv")
        nov5 = date(2026, 11, 5)
        self.assertEqual([r.status_date for r in rows[:7]], [nov5] * 7)
        self.assertEqual([r.status_date for r in rows[7:]], [None] * 3)
        self.assertEqual([r.raw_date for r in rows[7:]], ["13/45/2026", "soon", "2026-02-30"])
        self.assertEqual(codes(issues), [(9, "bad_date"), (10, "bad_date"), (11, "bad_date")])
        self.assertIn("'soon'", issues[1].message)


class MessyRowTest(unittest.TestCase):
    def setUp(self):
        self.rows, self.issues = read("messy_rows.csv")
        self.by_line = {r.line: r for r in self.rows}

    def test_issue_per_problem(self):
        self.assertEqual(codes(self.issues), [
            (2, "blank_manager"), (3, "blank_date"), (4, "blank_status"), (5, "no_identity"),
            (6, "blank_row"), (7, "blank_date"), (8, "extra_fields"), (9, "bad_score"), (10, "bad_score"),
        ])

    def test_only_blank_and_no_identity_rows_are_skipped(self):
        self.assertEqual(sorted(self.by_line), [2, 3, 4, 7, 8, 9, 10, 11])

    def test_kept_row_values(self):
        self.assertEqual(self.by_line[2].hiring_manager, "")
        self.assertIsNone(self.by_line[3].status_date)
        self.assertEqual(self.by_line[4].status, "")
        self.assertEqual((self.by_line[7].raw_date, self.by_line[7].score), ("", None))  # short row padded
        self.assertEqual(self.by_line[8].score, 70)  # surplus ignored
        self.assertEqual((self.by_line[9].name, self.by_line[9].score), ("", None))
        self.assertIsNone(self.by_line[10].score)
        self.assertEqual(self.by_line[11].score, 85)

    def test_messages_name_the_candidate(self):
        messages = {i.line: i.message for i in self.issues}
        self.assertIn("Gus Hale", messages[2])
        self.assertIn("lee.moe@example.com", messages[9])
        self.assertIn("'85%'", messages[10])


class EmptyFileTest(TempFileMixin, unittest.TestCase):
    def assert_empty(self, path):
        rows, issues = read_export(path, CONFIG)
        self.assertEqual(rows, [])
        self.assertEqual(codes(issues), [(None, "empty_file")])

    def test_zero_byte_file(self):
        self.assert_empty(self.write_bytes(b""))

    def test_header_only(self):
        self.assert_empty(FIXTURES / "header_only.csv")

    def test_only_blank_lines(self):
        self.assert_empty(FIXTURES / "blank_lines.csv")


class EncodingTest(TempFileMixin, unittest.TestCase):
    def test_utf8_with_byte_order_mark(self):
        data = b"\xef\xbb\xbf" + (FIXTURES / "ordered.csv").read_bytes()
        rows, issues = read_export(self.write_bytes(data), CONFIG)
        self.assertEqual(rows, read("ordered.csv")[0])
        self.assertEqual(issues, [])

    def test_cp1252_file_with_accented_name(self):
        data = (
            b"Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score\r\n"
            b"Jos\xe9 D\xedaz,jose.diaz@example.com,Plumber,Jo Park,New candidate,2026-11-20,80\r\n"
        )
        rows, issues = read_export(self.write_bytes(data), CONFIG)
        self.assertEqual(rows[0].name, "José Díaz")
        self.assertEqual(codes(issues), [(None, "encoding")])


class QuotedFieldTest(unittest.TestCase):
    def test_comma_and_newline_inside_quotes(self):
        rows, issues = read("quoted.csv")
        self.assertEqual([r.line for r in rows], [2, 3, 5])
        self.assertEqual(rows[0].name, "Fox, Amy")
        self.assertEqual(rows[1].job_title, "HVAC\nTechnician")
        self.assertEqual(codes(issues), [(5, "blank_manager")])


class ConfigTest(TempFileMixin, unittest.TestCase):
    def test_missing_config_file(self):
        with self.assertRaises(ConfigError):
            load_config("no-such-config.json")

    def test_invalid_config_file(self):
        with self.assertRaises(ConfigError):
            load_config(str(self.write_bytes(b"{not json")))

    def test_config_with_wrong_shape(self):
        with self.assertRaises(ConfigError):
            load_config(str(self.write_bytes(b'{"columns": []}')))


class CliTest(TempFileMixin, unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "stuck.py"), *args], capture_output=True, text=True, cwd=ROOT
        )

    def assert_could_not_run(self, result):
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1)

    def test_sample_runs(self):
        result = self.run_cli("data/sample_export.csv")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Candidate rows read:  47", result.stdout)
        self.assertIn("Rows skipped:         0", result.stdout)
        self.assertIn("Candidates with no hiring manager (10)", result.stdout)
        self.assertIn("Candidates with no status date (5)", result.stdout)

    def test_missing_file(self):
        self.assert_could_not_run(self.run_cli("does-not-exist.csv"))

    def test_directory(self):
        self.assert_could_not_run(self.run_cli("data"))

    def test_missing_status_column(self):
        self.assert_could_not_run(self.run_cli(str(FIXTURES / "missing_status.csv")))

    def test_bad_config(self):
        bad = self.write_bytes(b"{not json")
        self.assert_could_not_run(self.run_cli("data/sample_export.csv", "--config", str(bad)))

    def test_long_groups_are_capped(self):
        result = self.run_cli("data/sample_export.csv")
        self.assertIn("Lines 8, 10, 18, 21, 22, 28, 32, 35, 40, 45\n", result.stdout)
        rows = "\n".join(
            ["Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score"]
            + [f"P{n},p{n}@example.com,Plumber,,New candidate,2026-11-20,70" for n in range(12)]
        )
        result = self.run_cli(str(self.write_bytes(rows.encode())))
        self.assertIn("Lines 2, 3, 4, 5, 6, 7, 8, 9, 10, 11 and 2 more", result.stdout)


if __name__ == "__main__":
    unittest.main()

"""Tests for reading and cleaning the export (phase 1)."""
from __future__ import annotations

import codecs
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from datetime import date
from pathlib import Path

from stuck_candidates.core.config import ConfigError, load_config
from stuck_candidates.core.reader import ExportError, Issue, Row, read_export, read_export_bytes

ROOT = Path(__file__).resolve().parents[3]  # the repository root
FIXTURES = ROOT / "backend" / "tests" / "fixtures"
SAMPLE = ROOT / "data" / "sample_export.csv"
CONFIG = load_config(None)


def read(name: str):
    return read_export(FIXTURES / name, CONFIG)


def codes(issues: list[Issue]) -> list[tuple]:
    return [(i.line, i.code) for i in issues]


def read_csv_rows(*rows: str):
    """Read data rows (each a CSV line) under the usual headings (HEADER, below)."""
    return read_export_bytes(("\n".join([HEADER.rstrip("\n"), *rows]) + "\n").encode("utf-8"), CONFIG)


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

    def test_messages_say_row_and_are_true_for_every_blank_manager(self):
        # Prompt 06 items 4 and 6
        messages = {i.line: i.message for i in self.issues}
        self.assertEqual(messages[2], "Gus Hale has no hiring manager on row 2; the summary page shows where "
                                      "they were listed.")
        self.assertEqual(messages[5], "Row 5 has no name or email, so it was left out.")
        self.assertEqual(messages[6], "Row 6 is empty, so it was skipped.")
        self.assertFalse(any("line" in m.lower() for m in messages.values()))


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
        self.assertEqual([r.line for r in rows], [2, 3, 4])
        self.assertEqual(rows[0].name, "Fox, Amy")
        self.assertEqual(rows[1].job_title, "HVAC\nTechnician")
        self.assertEqual(codes(issues), [(4, "blank_manager")])

    def test_line_break_in_cell_does_not_shift_later_rows(self):
        # Row 2's job title spans two lines in the file but is one spreadsheet row.
        rows, issues = read("line_break_cell.csv")
        self.assertEqual([(r.line, r.name) for r in rows], [(2, "Amy Fox"), (3, "Ben Ray"), (4, "Cal Ng")])
        self.assertEqual(rows[0].job_title, "HVAC\nTechnician")
        self.assertEqual(codes(issues), [(4, "blank_manager")])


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


def run_cli(*args):
    """Run stuck.py from the project folder, writing its files to a throwaway folder."""
    with tempfile.TemporaryDirectory() as out:
        return subprocess.run(
            [sys.executable, str(ROOT / "stuck.py"), *args, "--out", out], capture_output=True, text=True, cwd=ROOT
        )


class CliTest(TempFileMixin, unittest.TestCase):
    def run_cli(self, *args):
        return run_cli(*args)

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
        self.assertIn("Rows 8, 10, 18, 21, 22, 28, 32, 35, 40, 45\n", result.stdout)
        rows = "\n".join(
            ["Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score"]
            + [f"P{n},p{n}@example.com,Plumber,,New candidate,2026-11-20,70" for n in range(12)]
        )
        result = self.run_cli(str(self.write_bytes(rows.encode())))
        self.assertIn("Rows 2, 3, 4, 5, 6, 7, 8, 9, 10, 11 and 2 more", result.stdout)


# --- Prompt 02: reader gaps found in review (F1-F5) ---

HEADER = "Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score\n"


def person(name: str, date_text: str = "2026-11-20", job: str = "Plumber") -> str:
    return f"{name},{name.lower()}@example.com,{job},Jo,New candidate,{date_text},70\n"


class UnclosedQuoteTest(TempFileMixin, unittest.TestCase):
    """F1: an unclosed quote must not swallow the rows after it."""

    def read_text(self, text: str):
        return read_export(self.write_bytes(text.encode()), CONFIG)

    def test_blank_row_counts_and_reread_span_carries_on(self):
        # header 1, Amy (two file lines) 2, blank 3, Ben 4, then an unmatched quote re-read as rows 5 and 6
        text = HEADER + '"Amy\nFox",amy@example.com,Plumber,Jo,New candidate,2026-11-20,70\n' + "\n" \
            + person("Ben") + '"' + person("Cy") + person("Dee")
        rows, issues = self.read_text(text)
        self.assertEqual([(r.line, r.name) for r in rows], [(2, "Amy\nFox"), (4, "Ben"), (5, "Cy"), (6, "Dee")])
        self.assertEqual(codes(issues), [(5, "unclosed_quote"), (3, "blank_row")])  # quote issues come first
        self.assertIn("rows 5 to 6", issues[0].message)

    def test_unclosed_quote_rows_recovered(self):
        rows, issues = read("unclosed_quote.csv")
        self.assertEqual([(r.line, r.name) for r in rows],
                         [(2, "Amy"), (3, "Ben"), (4, "Cy"), (5, "Dee"), (6, "Ed")])
        self.assertEqual(rows[1].status, "New candidate")
        self.assertEqual(rows[3].job_title, "Plumber, Senior")
        self.assertEqual(codes(issues), [(3, "unclosed_quote")])
        self.assertIn("rows 3 to 5", issues[0].message)

    def test_unclosed_quote_on_last_row_runs_to_end_of_file(self):
        rows, issues = self.read_text(HEADER + person("Amy") + '"' + person("Ed"))
        self.assertEqual([(r.line, r.name, r.score) for r in rows], [(2, "Amy", 70), (3, "Ed", 70)])
        self.assertEqual(codes(issues), [(3, "unclosed_quote")])

    def test_unclosed_quote_without_final_newline(self):
        rows, issues = self.read_text(HEADER + person("Amy") + '"' + person("Ed").rstrip("\n"))
        self.assertEqual([(r.line, r.name) for r in rows], [(2, "Amy"), (3, "Ed")])
        self.assertEqual(codes(issues), [(3, "unclosed_quote")])

    def test_unclosed_quote_mid_file_runs_to_end_of_file(self):
        rows, issues = self.read_text(HEADER + person("Amy") + '"' + person("Ben") + person("Cy") + person("Ed"))
        self.assertEqual([(r.line, r.name) for r in rows], [(2, "Amy"), (3, "Ben"), (4, "Cy"), (5, "Ed")])
        self.assertEqual(codes(issues), [(3, "unclosed_quote")])
        self.assertIn("rows 3 to 5", issues[0].message)

    def test_unclosed_quote_closed_by_a_stray_quote_later(self):
        # The span's last line has ONE quote (odd), so a last-line parity rule misses this.
        text = HEADER + person("Amy") + '"' + person("Ben") + 'Cy,cy@example.com,Plumber,Jo,New candidate,2026-11-20,"70\n' + person("Ed")
        rows, issues = self.read_text(text)
        self.assertEqual([(r.line, r.name, r.score) for r in rows],
                         [(2, "Amy", 70), (3, "Ben", 70), (4, "Cy", 70), (5, "Ed", 70)])
        self.assertEqual(codes(issues), [(3, "unclosed_quote")])

    def test_doubled_quotes_in_multiline_value_not_flagged(self):
        text = HEADER + 'Amy,amy@example.com,"He said ""hi""\nagain",Jo,New candidate,2026-11-20,70\n' + person("Ed")
        rows, issues = self.read_text(text)
        self.assertEqual([(r.line, r.job_title) for r in rows], [(2, 'He said "hi"\nagain'), (3, "Plumber")])
        self.assertEqual(issues, [])

    def test_multiline_value_then_literal_quote_not_flagged(self):
        # The span's last line has TWO quotes (even), so a last-line parity rule wrongly flags this.
        text = HEADER + 'Amy,amy@example.com,"HVAC\nTechnician",5" Jo,New candidate,2026-11-20,70\n' + person("Ed")
        rows, issues = self.read_text(text)
        self.assertEqual([(r.line, r.job_title, r.hiring_manager) for r in rows],
                         [(2, "HVAC\nTechnician", '5" Jo'), (3, "Plumber", "Jo")])
        self.assertEqual(issues, [])

    def test_cli_has_heading_for_unclosed_quote(self):
        result = run_cli(str(FIXTURES / "unclosed_quote.csv"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Rows with an unmatched quotation mark (1)", result.stdout)


class Utf16Test(TempFileMixin, unittest.TestCase):
    """F2: UTF-16 files with a byte-order mark read like UTF-8 ones."""

    def test_utf16_little_and_big_endian(self):
        text = (FIXTURES / "ordered.csv").read_text(encoding="utf-8")
        expected = read("ordered.csv")[0]
        for data in (codecs.BOM_UTF16_LE + text.encode("utf-16-le"), codecs.BOM_UTF16_BE + text.encode("utf-16-be")):
            with self.subTest(bom=data[:2]):
                rows, issues = read_export(self.write_bytes(data), CONFIG)
                self.assertEqual(rows, expected)
                self.assertEqual(issues, [])


class DateEdgeTest(TempFileMixin, unittest.TestCase):
    def read_dates(self, *date_texts: str):
        text = HEADER + "".join(person(f"P{i}", d) for i, d in enumerate(date_texts))
        return read_export(self.write_bytes(text.encode()), CONFIG)

    def test_dates_with_a_time_attached(self):
        # F3
        texts = ("2026-11-20 14:32:00", "2026-11-20T14:32:00Z", "11/20/2026 2:32 PM")
        rows, issues = self.read_dates(*texts)
        self.assertEqual([r.status_date for r in rows], [date(2026, 11, 20)] * 3)
        self.assertEqual([r.raw_date for r in rows], list(texts))
        self.assertEqual(issues, [])

    def test_year_before_2000_is_unreadable(self):
        # F4
        rows, issues = self.read_dates("11/20/0026")
        self.assertIsNone(rows[0].status_date)
        self.assertEqual(rows[0].raw_date, "11/20/0026")
        self.assertEqual(codes(issues), [(2, "bad_date")])
        self.assertIn("'11/20/0026'", issues[0].message)


class TrailingCommaTest(TempFileMixin, unittest.TestCase):
    def test_blank_surplus_values_are_not_a_problem(self):
        # F5
        text = HEADER + person("Amy").replace("\n", ",\n") + person("Ed").replace("\n", ",,\n")
        rows, issues = read_export(self.write_bytes(text.encode()), CONFIG)
        self.assertEqual([r.name for r in rows], ["Amy", "Ed"])
        self.assertEqual(issues, [])


if __name__ == "__main__":
    unittest.main()


class SuspectTextTest(unittest.TestCase):
    """Names and titles that look like code or a formula are flagged; the row is kept exactly as it was."""

    def flagged(self, name="Ann Bell", job="Plumber", manager="Jo Park"):
        line = ",".join(f'"{v.replace(chr(34), chr(34) * 2)}"' for v in
                        (name, "ann@example.com", job, manager, "New candidate", "2026-11-01"))
        rows, issues = read_csv_rows(line)
        self.assertEqual(len(rows), 1)  # never rejected
        self.assertEqual((rows[0].name, rows[0].job_title, rows[0].hiring_manager), (name, job, manager))  # nor altered
        return [i for i in issues if i.code == "suspect_text"]

    def test_code_and_formulas_are_flagged(self):
        cases = {
            "tag": ("<b>Ann</b>", "candidate name"),
            "script": ("<script>alert(1)</script>", "candidate name"),
            "tag with text after": ("Ann <img src=x onerror=alert(1)> Bell", "candidate name"),
            "formula": ('=HYPERLINK("http://x.example","Ann")', "candidate name"),
            "plus formula": ("+SUM(A1:A9)", "candidate name"),
            "at formula": ("@SUM(A1)", "candidate name"),
        }
        for label, (value, column) in cases.items():
            with self.subTest(label):
                issues = self.flagged(name=value)
                self.assertEqual(len(issues), 1)
                self.assertEqual(issues[0].line, 2)
                quoted = value if len(value) <= 60 else value[:60] + "..."
                self.assertEqual(issues[0].message, f"The {column} on row 2 looks like code or a formula ('{quoted}'), "
                                                    "so check it in Discovered. The row was kept.")

    def test_job_title_and_hiring_manager_are_checked_too(self):
        issues = self.flagged(job="=SUM(A1:A2)", manager="<i>Jo</i>")
        self.assertEqual([i.message for i in issues], [
            "The job title on row 2 looks like code or a formula ('=SUM(A1:A2)'), so check it in Discovered. "
            "The row was kept.",
            "The hiring manager on row 2 looks like code or a formula ('<i>Jo</i>'), so check it in Discovered. "
            "The row was kept.",
        ])

    def test_at_most_60_characters_are_quoted(self):
        value = "=" + "A" * 99
        (issue,) = self.flagged(name=value)
        self.assertIn(f"('{value[:60]}...')", issue.message)
        self.assertNotIn(value[:61], issue.message)

    def test_ordinary_names_are_not_flagged(self):
        for value in ("O'Neil", "Díaz-O'Neil", "Garza, Eli", "Smith (Jr.)", "A+ Plumbing", "R&D Lead", "3 < 5 rule",
                      "lou.moss@example.com", "=", "+44", "@", "=1+1", "Ann > Bell", "C++ Developer"):
            with self.subTest(value):
                self.assertEqual(self.flagged(name=value, job=value, manager=value), [])

    def test_sample_has_none(self):
        _, issues = read_export(SAMPLE, CONFIG)
        self.assertNotIn("suspect_text", {i.code for i in issues})

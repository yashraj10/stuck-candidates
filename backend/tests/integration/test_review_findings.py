"""One test class per finding of the independent review (report 08), built from its repro files.

Each class names the finding it covers. The repro files were copied into tests/fixtures/.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

from stuck_candidates.core.config import load_config
from stuck_candidates.core.reader import read_export
from tests.support.pipeline_check import Run, section
from tests.integration.test_end_to_end import plain_body
from tests.integration.test_messy_input import PipelineTestCase

ROOT = Path(__file__).resolve().parents[3]  # the repository root
FIXTURES = ROOT / "backend" / "tests" / "fixtures"
SAMPLE = ROOT / "data" / "sample_export.csv"
CONFIG = load_config(None)
HEADER = "Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score\n"
NAME_ONLY = "Matched by name only (no email), so check these are the same person."


def run_cli(*args):
    return subprocess.run([sys.executable, str(ROOT / "stuck.py"), *args], capture_output=True, text=True, cwd=ROOT)


class TempDirMixin:
    def tmp_dir(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def write_csv(self, text: str, name: str = "export.csv") -> Path:
        path = self.tmp_dir() / name
        path.write_text(text, encoding="utf-8")
        return path


def issues_of(run: Run, code: str) -> list:
    return [i for i in run.issues if i.code == code]


def names_listed(run: Run) -> dict[str, list[str]]:
    """Manager ("" = none) -> candidate names on that list, in order."""
    return {m: [i.row.name for i in items] for m, items in run.result.by_manager.items()}


# ---------- commit 1: people lost, merged or listed twice ----------

class S1OwnFilesOnlyTest(TempDirMixin, unittest.TestCase):
    """S1: never delete or overwrite a file the tool did not write."""

    def test_other_eml_files_survive_and_a_taken_name_moves_aside(self):
        out = self.tmp_dir()
        (out / "email-notes.eml").write_text("my notes")
        (out / "email-from-boss.eml").write_text("from the boss")
        (out / "email-dana-wu.eml").write_text("not a draft")
        result = run_cli(str(SAMPLE), "--as-of", "2026-11-30", "--out", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((out / "email-notes.eml").read_text(), "my notes")
        self.assertEqual((out / "email-from-boss.eml").read_text(), "from the boss")
        self.assertEqual((out / "email-dana-wu.eml").read_text(), "not a draft")
        self.assertIn("X-Stuck-Candidates: draft", (out / "email-dana-wu-2.eml").read_text())
        self.assertIn(f"Email draft:  {out / 'email-dana-wu-2.eml'}", result.stdout)

    def test_a_rerun_replaces_its_own_drafts_and_summary(self):
        out = self.tmp_dir()
        for _ in range(2):
            result = run_cli(str(SAMPLE), "--as-of", "2026-11-30", "--out", str(out))
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         ["email-dana-wu.eml", "email-mike-torres.eml", "list-dana-wu.html", "list-mike-torres.html",
                          "summary.html"])
        self.assertIn('<meta name="generator" content="stuck-candidates">',
                      (out / "summary.html").read_text(encoding="utf-8"))

    def test_old_own_draft_removed_when_its_manager_has_nobody_stuck(self):
        out = self.tmp_dir()
        run_cli(str(SAMPLE), "--as-of", "2026-11-30", "--out", str(out))
        (out / "email-dana-wu.eml").rename(out / "email-old-manager.eml")
        run_cli(str(SAMPLE), "--as-of", "2026-11-30", "--out", str(out))
        self.assertFalse((out / "email-old-manager.eml").exists())

    def test_someone_elses_summary_stops_the_run_and_nothing_is_written(self):
        out = self.tmp_dir()
        (out / "summary.html").write_text("<html>my own page</html>")
        (out / "email-notes.eml").write_text("my notes")
        result = run_cli(str(SAMPLE), "--as-of", "2026-11-30", "--out", str(out))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1)
        self.assertIn("choose another folder", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["email-notes.eml", "summary.html"])
        self.assertEqual((out / "summary.html").read_text(), "<html>my own page</html>")


class Finding1PlaceholderEmailTest(PipelineTestCase):
    """Finding 1: 'n/a' as an email must not merge three different people."""

    def test_three_walk_ins_are_three_people(self):
        run = self.run_fixture("placeholder_email.csv", "bad_email")
        self.assertEqual([r.email for r in run.rows], ["", "", ""])
        self.assertEqual(len(issues_of(run, "bad_email")), 3)
        self.assertIn("'n/a'", issues_of(run, "bad_email")[0].message)
        self.assertEqual(set(run.result.dispositions.values()), {"stuck"})
        self.assertEqual(names_listed(run), {"Dana Wu": ["Walk In One", "Walk In Two"], "Mike Torres": ["Walk In Three"]})
        self.assertNotIn("status_conflict", run.codes)
        self.assertFalse(any(i.also_applying for items in run.result.by_manager.values() for i in items))


class Finding2EmailAddedLaterTest(TempDirMixin, PipelineTestCase):
    """Finding 2: a row with no email and a row with one, same name and job, are one person."""

    def test_amy_fox_listed_once(self):
        run = self.run_fixture("email_added_later.csv", "matched_by_name", "status_conflict")
        self.assertEqual(run.result.dispositions, {2: "superseded", 3: "stuck"})
        self.assertEqual(run.drafts["email-dana-wu.eml"].count("- Amy Fox"), 1)
        (matched,) = issues_of(run, "matched_by_name")
        self.assertEqual((matched.line, matched.message),
                         (2, "Amy Fox has no email on row 2; matched to amy.fox@example.com by name. "
                             "Check it is the same person."))
        self.assertTrue(issues_of(run, "status_conflict")[0].message.endswith(NAME_ONLY))

    def test_name_shared_by_two_emailed_candidates_stays_separate(self):
        path = self.write_csv(HEADER + "Amy Fox,,Plumber,Dana Wu,Assessment Completed,2026-11-10,\n"
                                       "Amy Fox,amy1@example.com,Plumber,Dana Wu,Interview Requested,2026-11-20,\n"
                                       "Amy Fox,amy2@example.com,Electrician,Dana Wu,Interview Requested,2026-11-20,\n")
        run = self.run_file(path)
        self.assertEqual(set(run.result.dispositions.values()), {"stuck"})
        (matched,) = issues_of(run, "matched_by_name")
        self.assertEqual(matched.line, 2)
        self.assertIn("separate person", matched.message)
        self.assertNotIn("status_conflict", run.codes)


class Finding3ManagerAddedLaterTest(TempDirMixin, PipelineTestCase):
    """Finding 3: a blank manager on one row and a named one on another are the same application."""

    def test_ben_ray_once_on_dana_wus_list_only(self):
        run = self.run_fixture("manager_added_later.csv", "status_conflict")
        self.assertEqual(names_listed(run), {"Dana Wu": ["Ben Ray"]})
        self.assertEqual(run.result.dispositions, {2: "superseded", 3: "stuck"})
        (item,) = run.result.by_manager["Dana Wu"]
        self.assertEqual(item.also_applying, ())
        self.assertNotIn("ambiguous_job", run.codes)
        self.assertIn("taken from", issues_of(run, "status_conflict")[0].message)
        self.assertNotIn("a hiring manager</a>", run.summary)

    def test_latest_row_has_no_manager_still_listed_under_the_named_one(self):
        path = self.write_csv(HEADER + "Ben Ray,ben.ray@example.com,Plumber,Dana Wu,New candidate,2026-11-02,\n"
                                       "Ben Ray,ben.ray@example.com,Plumber,,Assessment Completed,2026-11-20,\n")
        run = self.run_file(path)
        self.assertEqual(names_listed(run), {"Dana Wu": ["Ben Ray"]})
        self.assertEqual(run.result.dispositions, {2: "superseded", 3: "stuck"})
        self.assertIn("taken from", issues_of(run, "status_conflict")[0].message)
        self.assertNotIn("Candidates with no hiring manager, by job", run.summary)  # the roll-up has nobody
        self.assertIn('data-q="nomgr" aria-pressed="false"><span class="v">0</span>with no hiring manager',
                      run.summary)  # and the summary number says 0
        # the reader cannot know the manager is filled in later, so its message must be true either way
        (blank,) = issues_of(run, "blank_manager")
        self.assertEqual(blank.message, "Ben Ray has no hiring manager on row 3; the summary page shows where "
                                        "they were listed.")

    def test_two_named_managers_keep_the_blank_row_apart(self):
        path = self.write_csv(HEADER + "Ben Ray,ben.ray@example.com,Plumber,,New candidate,2026-11-02,\n"
                                       "Ben Ray,ben.ray@example.com,Plumber,Dana Wu,Assessment Completed,2026-11-20,\n"
                                       "Ben Ray,ben.ray@example.com,Plumber,Mike Torres,Assessment Completed,2026-11-20,\n")
        run = self.run_file(path)
        self.assertEqual(set(run.result.dispositions.values()), {"stuck"})
        self.assertIn("ambiguous_job", run.codes)


class Finding4SameNameNoEmailTest(PipelineTestCase):
    """Finding 4: two rows with the same name and no email are merged, and the message says why."""

    def test_conflict_says_matched_by_name_only(self):
        run = self.run_fixture("same_name_no_email.csv", "status_conflict")
        (conflict,) = issues_of(run, "status_conflict")
        self.assertTrue(conflict.message.endswith(NAME_ONLY), conflict.message)

    def test_conflict_between_emailed_rows_does_not_say_it(self):
        run = self.run_fixture("duplicates.csv", "status_conflict")
        self.assertFalse(any(NAME_ONLY in i.message for i in run.issues))


class Finding6ClosedStatusesTest(PipelineTestCase):
    """Finding 6: hired or withdrawn candidates are finished, not chased."""

    def test_hired_and_withdrawn_are_finished(self):
        run = self.run_fixture("closed_statuses.csv")
        self.assertEqual(run.result.dispositions[2], "closed")
        self.assertEqual(run.result.dispositions[3], "closed")
        self.assertFalse(any(name in body for body in run.drafts.values() for name in ("Hal Hired", "Wes Gone")))

    def test_offer_answers_are_finished(self):
        closed = {s["status"] for s in CONFIG["stages"] if s.get("closed")}
        self.assertEqual(closed, {"Rejected", "Hired", "Withdrawn", "Offer Accepted", "Offer Declined"})



# ---------- commit 2: wrong or misleading numbers and wording ----------

class Finding5DayFirstDatesTest(TempDirMixin, PipelineTestCase):
    """Finding 5: the order of slash dates is decided once per file."""

    def test_a_day_first_only_date_makes_the_file_day_first(self):
        run = self.run_fixture("day_first_dates.csv", "date_order")
        self.assertEqual([r.status_date for r in run.rows], [date(2026, 11, 25), date(2026, 11, 5), date(2026, 11, 28)])
        self.assertNotIn("bad_date", run.codes)
        (order,) = issues_of(run, "date_order")
        self.assertIsNone(order.line)
        self.assertIn("row 2", order.message)

    def test_both_kinds_stay_month_first_with_a_warning(self):
        path = self.write_csv(HEADER + "Ann Bell,ann@example.com,Plumber,Dana Wu,Offer Sent,11/18/2026,\n"
                                       "Bo Chan,bo@example.com,Plumber,Dana Wu,Offer Sent,25/11/2026,\n"
                                       "Cy Dunn,cy@example.com,Plumber,Dana Wu,Offer Sent,05/11/2026,\n")
        run = self.run_file(path)
        self.assertEqual([r.status_date for r in run.rows], [date(2026, 11, 18), None, date(2026, 5, 11)])
        self.assertEqual([i.line for i in issues_of(run, "bad_date")], [3])
        (order,) = issues_of(run, "date_order")
        self.assertIn("05/11/2026 may be wrong", order.message)

    def test_month_first_files_have_no_warning(self):
        for path in (SAMPLE, FIXTURES / "kitchen_sink.csv", FIXTURES / "dates.csv"):
            with self.subTest(path.name):
                self.assertNotIn("date_order", {i.code for i in read_export(path, CONFIG)[1]})


class S2RepeatedHeaderTest(PipelineTestCase):
    """S2: a row that repeats the headings is skipped, not read as a candidate."""

    def test_repeated_header_row_is_skipped_and_reported(self):
        run = self.run_fixture("repeated_header.csv", "repeated_header")
        self.assertEqual(len(run.rows), 47)
        (repeat,) = issues_of(run, "repeated_header")
        self.assertEqual((repeat.line, repeat.message), (21, "Row 21 repeats the column headings, so it was skipped."))
        self.assertNotIn("unknown_status", run.codes)
        self.assertIn('<span class="tip" id="i-else">The file has 48 rows. ', run.summary)


class Finding7UnreadableDateTest(PipelineTestCase):
    """Finding 7: a date that is there but unreadable is not called missing."""

    def test_unreadable_date_is_quoted(self):
        run = self.run_fixture("unreadable_date.csv", "bad_date")
        (item,) = run.result.by_manager["Dana Wu"]
        self.assertTrue(item.reason.endswith("(status date unreadable: 31/11/2026)"), item.reason)
        draft = run.drafts["email-dana-wu.eml"]
        self.assertIn("Waiting: No date (status date unreadable: 31/11/2026)", draft)
        self.assertNotIn("date missing", draft + run.summary)
        result = run_cli(str(FIXTURES / "unreadable_date.csv"), "--as-of", "2026-11-30",
                         "--out", str(Path(tempfile.mkdtemp()) / "out"))
        self.assertIn("| status date unreadable: 31/11/2026 |", result.stdout)


class Finding8PeopleAndApplicationsTest(TempDirMixin, unittest.TestCase):
    """Finding 8: the draft counts people and applications truthfully."""

    def test_mike_torres_has_five_applications_from_four_people(self):
        out = self.tmp_dir()
        run_cli(str(SAMPLE), "--as-of", "2026-11-30", "--out", str(out))
        msg, plain = plain_body(out / "email-mike-torres.eml")
        self.assertEqual(msg["Subject"], "Stuck candidates: 5 applications from 4 candidates need your attention "
                                         "(as of 30 Nov 2026)")
        self.assertIn("5 applications from 4 of your candidates have been waiting", plain)
        msg, plain = plain_body(out / "email-dana-wu.eml")
        self.assertEqual(msg["Subject"], "Stuck candidates: 13 need your attention (as of 30 Nov 2026)")
        self.assertIn("13 of your candidates have been waiting", plain)

    def test_drafts_table_counts_applications(self):
        out = self.tmp_dir()
        run_cli(str(SAMPLE), "--as-of", "2026-11-30", "--out", str(out))
        page = (out / "summary.html").read_text(encoding="utf-8")
        drafts = page.split('<div class="drafts">')[1].split("</div></details></span></div>")[0]
        self.assertIn('<span class="nm">Mike Torres</span><span class="ct">5 applications from 4 candidates</span>'
                      '<a class="btn cta" href="email-mike-torres.eml">Download draft</a>', drafts)
        self.assertIn('<span class="nm">Dana Wu</span><span class="ct">13</span>', drafts)


class Finding9TotalsFromEveryRowTest(TempDirMixin, PipelineTestCase):
    """Finding 9: totals start from every data row in the file, skipped rows included."""

    def test_kitchen_sink_says_30_rows(self):  # 29 when the review ran; prompt 09 added row 31
        run = self.run_fixture("kitchen_sink.csv")
        others = section(run.summary, "else")
        about = others.split('<span class="tip" id="i-else">')[1].split("</span>")[0]
        self.assertEqual(about, "The file has 30 rows. Every row is on the stuck list or in one of these groups, and "
                                "skipped rows are under Data problems.")
        # prompt 12: the page counts each group in its tab; with the stuck and the 2 skipped rows they make 30
        stuck = int(re.search(r'href="#stuck">Stuck<span class="ct">(\d+)</span>', run.summary).group(1))
        tabs = [int(n) for n in re.findall(r'class="tab" data-g="\d+" aria-pressed="false">[^<]*<span class="k">(\d+)',
                                           others)]
        self.assertEqual(stuck + sum(tabs) + 2, 30)
        result = run_cli(str(FIXTURES / "kitchen_sink.csv"), "--as-of", "2026-11-30", "--out", str(self.tmp_dir()))
        self.assertIn("  Rows in the file:     30\n", result.stdout)
        self.assertIn("  Skipped (empty, no name or email, or a repeat of the headings): 2\n", result.stdout)


class Finding14NoJobIdTest(TempDirMixin, unittest.TestCase):
    """Finding 14: the page says two openings with the same title and manager are treated as one."""

    def test_rules_section_says_so(self):
        out = self.tmp_dir()
        run_cli(str(SAMPLE), "--as-of", "2026-11-30", "--out", str(out))
        rules = section((out / "summary.html").read_text(encoding="utf-8"), "rules")
        self.assertIn("The export has no job ID, so two openings with the same title and hiring manager "
                      "are treated as one.", rules)


# ---------- commit 3: files that are not quite a comma CSV ----------

class S3OtherSeparatorsTest(PipelineTestCase):
    """S3: semicolon- and tab-separated exports read the same as the comma sample, row numbers included."""

    def test_semicolon_and_tab_files_match_the_sample(self):
        sample_rows, sample_issues = read_export(SAMPLE, CONFIG)
        for name in ("semicolon.csv", "tab.tsv"):
            with self.subTest(name):
                rows, issues = read_export(FIXTURES / name, CONFIG)
                self.assertEqual(rows, sample_rows)
                self.assertEqual(issues, sample_issues)
                self.run_fixture(name)


class Finding13SepLineTest(PipelineTestCase):
    """Finding 13: a first line "sep=," (written by some Excel exports) is honoured and skipped."""

    def test_sep_line_is_skipped_and_rows_match_the_sample(self):
        self.assertEqual(read_export(FIXTURES / "sep_line.csv", CONFIG), read_export(SAMPLE, CONFIG))
        self.run_fixture("sep_line.csv")

    def test_sep_line_names_the_separator(self):
        path = Path(tempfile.mkdtemp()) / "export.csv"
        path.write_text("sep=;\n" + (FIXTURES / "semicolon.csv").read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(read_export(path, CONFIG), read_export(SAMPLE, CONFIG))


class Finding12ExcelWorkbookTest(unittest.TestCase):
    """Finding 12: an Excel workbook saved or renamed as .csv gets a message that says what to do."""

    def test_workbook_stops_with_save_as_advice(self):
        for name in ("excel_workbook.csv", "excel_one_line.csv"):
            with self.subTest(name):
                result = run_cli(str(FIXTURES / name), "--as-of", "2026-11-30",
                                 "--out", str(Path(tempfile.mkdtemp()) / "out"))
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stderr.strip(),
                                 "This looks like an Excel workbook, not a CSV file. "
                                 "In Excel choose Save As, then CSV (comma delimited).")


class Finding10SettingsWithBomTest(unittest.TestCase):
    """Finding 10: a settings file saved as "UTF-8 with BOM" (Windows Notepad) loads."""

    def test_settings_with_byte_order_mark_load(self):
        path = FIXTURES / "settings_with_bom.json"
        self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))
        config = load_config(str(path))
        self.assertEqual(config, json.loads(path.read_text(encoding="utf-8-sig")))

if __name__ == "__main__":
    unittest.main()

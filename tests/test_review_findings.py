"""One test class per finding of the independent review (report 08), built from its repro files.

Each class names the finding it covers. The repro files were copied into tests/fixtures/.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from stuck_candidates.config import load_config
from stuck_candidates.reader import read_export
from tests.pipeline_check import Run
from tests.test_messy_input import PipelineTestCase

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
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
                         ["email-dana-wu.eml", "email-mike-torres.eml", "summary.html"])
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
        no_manager = run.summary.split("<h2>No hiring manager</h2>")[1].split("<h2>")[0]
        self.assertIn("<p>None.</p>", no_manager)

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


if __name__ == "__main__":
    unittest.main()

"""One end-to-end test per messy case in the brief (phase 4).

Each runs reader -> rules -> output into a temp folder and checks: no crash, every row
accounted for, and the office manager is told (issue code present, message on the page).
"""
from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from tests.support.pipeline_check import AS_OF, Run, assert_accounted, assert_told, fold, list_rows, run_pipeline

ROOT = Path(__file__).resolve().parents[3]  # the repository root
FIXTURES = ROOT / "backend" / "tests" / "fixtures"


class PipelineTestCase(unittest.TestCase):
    def run_file(self, path: Path) -> Run:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = run_pipeline(path, Path(tmp.name))
        assert_accounted(self, path, run)
        return run

    def run_fixture(self, name: str, *codes: str) -> Run:
        run = self.run_file(FIXTURES / name)
        assert_told(self, run, *codes)
        return run


def drafts_from(run, file_name):
    """The drafts with the file's name (in "This list was made from ...") left out, to compare two files' drafts."""
    return {name: body.replace(file_name, "FILE") for name, body in run.drafts.items()}


class NoHiringManagerTest(PipelineTestCase):
    def test_blank_manager_goes_on_unassigned_list(self):
        run = self.run_fixture("messy_rows.csv", "blank_manager")
        self.assertIn("Gus Hale", [name for _, manager, name in list_rows(run.summary) if manager == ""])
        self.assertFalse(any("Gus Hale" in body for body in run.drafts.values()))


class NoStatusDateTest(PipelineTestCase):
    def test_named_cases_flagged_others_left_out_with_reason(self):
        run = self.run_fixture("no_status_date.csv", "blank_date", "bad_date")
        self.assertEqual(run.result.dispositions, {2: "stuck", 3: "stuck", 4: "no_date", 5: "stuck"})
        draft = run.drafts["email-jo-park.eml"]
        self.assertEqual(draft.count("Waiting: No date (date missing)"), 1)  # Ada Park: no date at all
        self.assertEqual(draft.count("Waiting: No date (status date unreadable: soon)"), 1)  # Bo Lind
        self.assertIn('<h2 class="gh">No status date<span class="n">1</span>', run.summary)


class MixedDateFormatsTest(PipelineTestCase):
    def test_every_format_gives_the_same_day_and_bad_ones_are_reported(self):
        run = self.run_fixture("dates.csv", "bad_date")
        days = {i.row.name: i.days for i in run.result.by_manager["Jo Park"]}
        self.assertEqual(len(days), 7)
        self.assertEqual(set(days.values()), {(AS_OF - run.rows[0].status_date).days})
        self.assertEqual(sum(1 for d in run.result.dispositions.values() if d == "no_date"), 3)


class DuplicateCandidatesTest(PipelineTestCase):
    def test_duplicates_counted_once_and_conflict_reported(self):
        run = self.run_fixture("duplicates.csv", "duplicate_row", "status_conflict")
        self.assertEqual(run.result.dispositions, {2: "stuck", 3: "duplicate", 4: "duplicate", 5: "superseded", 6: "on_track"})
        self.assertEqual(run.drafts["email-jo-park.eml"].count("- Amy Fox"), 1)

    def test_copies_shown_with_the_kept_rows_spelling(self):
        run = self.run_fixture("duplicates.csv")
        copies = fold(run.summary, "Exact copy")
        self.assertTrue(copies.startswith("2</span>"))
        self.assertIn('<tr><td class="r">Row 4</td><td>Amy Fox</td><td>Plumber</td><td>Offer Sent</td>', copies)
        self.assertNotIn("plumber", copies)

    def test_sample_names_on_track_candidates(self):
        run = self.run_file(ROOT / "data" / "sample_export.csv")
        on_track = fold(run.summary, "On track")
        self.assertTrue(on_track.startswith("14</span>"))
        self.assertIn('<tr><td class="r">Row 24</td><td>Tara Reyes</td><td>HVAC Technician</td><td>New candidate</td>'
                      "<td>0 days</td><td>Mike Torres</td></tr>", on_track)


class SamePersonTwoJobsTest(PipelineTestCase):
    """Not a data problem, so there is no issue code: each draft names the other job instead."""

    def test_each_manager_sees_the_other_job(self):
        run = self.run_fixture("two_jobs.csv")
        self.assertIn("Also applying for: Electrician (Interview Requested)", run.drafts["email-dana-wu.eml"])
        self.assertIn("Also applying for: Plumber (Offer Sent)", run.drafts["email-mike-torres.eml"])
        # the emails' text and the table "Write in Gmail" copies
        page = re.sub(r'<textarea class="gmtext".*?</textarea>|<template class="gmhtml">.*?</template>', "",
                      run.summary, flags=re.S)
        self.assertEqual(page.count("Electrician (Interview Requested)"), 1)  # Dana's list on the page


class ColumnOrderTest(PipelineTestCase):
    """Reordered columns are not a problem, so no issue: the output must match the ordered file."""

    def test_reordered_columns_give_the_same_drafts(self):
        ordered = self.run_fixture("ordered.csv")
        reordered = self.run_fixture("reordered.csv")
        self.assertEqual(reordered.result.dispositions, ordered.result.dispositions)
        self.assertEqual(drafts_from(reordered, "reordered.csv"), drafts_from(ordered, "ordered.csv"))
        self.assertEqual(set(ordered.drafts), {"email-jo-park.eml", "email-sue-ho.eml"})


class UnknownColumnTest(PipelineTestCase):
    def test_unknown_column_reported_and_ignored(self):
        ordered = self.run_fixture("ordered.csv")
        run = self.run_fixture("unknown_column.csv", "unknown_column")
        self.assertIn("Recruiter Notes", run.summary)
        self.assertEqual(drafts_from(run, "unknown_column.csv"), drafts_from(ordered, "ordered.csv"))
        self.assertFalse(any("call back" in body for body in run.drafts.values()))


class EmptyFileTest(PipelineTestCase):
    def test_zero_bytes_header_only_and_blank_lines(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        zero = Path(tmp.name) / "zero.csv"
        zero.write_bytes(b"")
        for path in (zero, FIXTURES / "header_only.csv", FIXTURES / "blank_lines.csv"):
            with self.subTest(path.name):
                run = self.run_file(path)
                assert_told(self, run, "empty_file")
                self.assertEqual(run.rows, [])
                self.assertEqual(run.drafts, {})
                self.assertIn("the file had no candidates", run.summary)


class KitchenSinkTest(PipelineTestCase):
    """Everything at once: reordered and unknown columns plus every row-level problem."""

    EXPECTED_CODES = {
        "unknown_column", "unclosed_quote", "bad_date", "blank_manager", "blank_date", "blank_status",
        "no_identity", "blank_row", "bad_score", "extra_fields", "duplicate_row", "status_conflict",
        "future_date", "unknown_status", "suspect_text",  # suspect_text: the name "Zed <b>Bold</b>, Jr"
    }

    def test_no_crash_full_accounting_every_problem_reported(self):
        run = self.run_fixture("kitchen_sink.csv", *self.EXPECTED_CODES)
        self.assertEqual(run.codes, self.EXPECTED_CODES)
        self.assertEqual(len(run.rows), 28)

    def test_dates_with_a_time_and_every_style_are_read(self):
        run = self.run_fixture("kitchen_sink.csv")
        days = {i.row.name: i.days for items in run.result.by_manager.values() for i in items}
        self.assertEqual(
            {k: days[k] for k in ("Kai Lopez", "Ana Kim", "Omar Patel", "Pia Lee")},
            {"Kai Lopez": 20, "Ana Kim": 18, "Omar Patel": 12, "Pia Lee": 10},
        )

    def test_person_on_two_jobs_and_unclosed_quote_row_kept(self):
        run = self.run_fixture("kitchen_sink.csv")
        self.assertIn("Also applying for: Office Assistant (Interview Requested)", run.drafts["email-mike-torres.eml"])
        self.assertIn("Tia Wu", run.drafts["email-dana-wu.eml"])

    def test_html_in_a_name_is_escaped(self):
        run = self.run_fixture("kitchen_sink.csv")
        self.assertNotIn("<b>Bold", run.summary)
        self.assertIn("Zed &lt;b&gt;Bold&lt;/b&gt;, Jr", run.summary)
        self.assertIn("Zed <b>Bold</b>, Jr", run.drafts["email-dana-wu.eml"])  # plain text shows it as written


if __name__ == "__main__":
    unittest.main()

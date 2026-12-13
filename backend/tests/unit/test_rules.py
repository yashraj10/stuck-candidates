"""Tests for grouping, de-duplicating and the stuck rules (phase 2)."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from stuck_candidates.core.config import RULES_SOURCE, ConfigError, apply_rules, load_config, open_reason, rules_of
from stuck_candidates.core.models import DISPOSITIONS
from stuck_candidates.core.reader import ExportError, Row, read_export
from stuck_candidates.core.rules import find_stuck

ROOT = Path(__file__).resolve().parents[3]  # the repository root
FIXTURES = ROOT / "backend" / "tests" / "fixtures"
SAMPLE = ROOT / "data" / "sample_export.csv"
CONFIG = load_config(None)
AS_OF = date(2026, 11, 30)


def row(
    line: int, name: str, status: str = "New candidate", days_ago: Optional[int] = 1, *,
    job: str = "Plumber", manager: str = "Jo Park", email: Optional[str] = None, score: Optional[int] = None,
) -> Row:
    """A cleaned row as the reader would give it; days_ago=None means no status date."""
    when = None if days_ago is None else AS_OF - timedelta(days=days_ago)
    return Row(
        line=line, name=name, email=name.lower().replace(" ", ".") + "@example.com" if email is None else email,
        job_title=job, hiring_manager=manager, status=status, status_date=when,
        score=score, raw_date=when.isoformat() if when else "",
    )


def run(*rows: Row):
    return find_stuck(list(rows), CONFIG, AS_OF)


def stuck_lines(result) -> list[int]:
    return [i.row.line for items in result.by_manager.values() for i in items]


class ThresholdTest(unittest.TestCase):
    def test_boundaries(self):
        result = run(
            row(2, "A", "Assessment Completed", 2), row(3, "B", "Assessment Completed", 3),
            row(4, "C", "New candidate", 7), row(5, "D", "New candidate", 8),
            row(6, "E", "Rejected", 100),
        )
        self.assertEqual(result.dispositions, {2: "on_track", 3: "stuck", 4: "on_track", 5: "stuck", 6: "closed"})
        self.assertEqual([(i.row.line, i.days) for i in result.by_manager["Jo Park"]], [(5, 8), (3, 3)])
        self.assertEqual(result.issues, [])

    def test_reason_and_action_come_from_config(self):
        item = run(row(2, "A", "Assessment Completed", 5)).by_manager["Jo Park"][0]
        self.assertEqual(item.reason, "Finished the assessment but nobody has called")
        self.assertEqual(item.action, "Call the candidate")


class MissingDateTest(unittest.TestCase):
    def test_named_case_is_stuck_without_a_date(self):
        result = run(row(2, "A", "Assessment Completed", None), row(3, "B", "Offer Sent", None))
        self.assertEqual(result.dispositions, {2: "stuck", 3: "no_date"})
        item = result.by_manager["Jo Park"][0]
        self.assertIsNone(item.days)
        self.assertEqual(item.reason, "Finished the assessment but nobody has called (status date missing)")


class DuplicateAndConflictTest(unittest.TestCase):
    def test_exact_duplicate_counted_once(self):
        result = run(row(5, "Hana Lee", days_ago=10), row(47, "Hana Lee", days_ago=10))
        self.assertEqual(result.dispositions, {5: "stuck", 47: "duplicate"})
        self.assertEqual(stuck_lines(result), [5])
        [issue] = result.issues
        self.assertEqual((issue.line, issue.code), (47, "duplicate_row"))
        self.assertIn("appears twice (rows 5 and 47); it was counted once", issue.message)

    def test_same_date_written_differently_is_a_duplicate(self):
        a = row(2, "A", days_ago=10)
        b = Row(**{**a.__dict__, "line": 3, "raw_date": "16 Nov 2026"})
        self.assertEqual(run(a, b).dispositions, {2: "stuck", 3: "duplicate"})

    def test_different_score_is_not_a_duplicate(self):
        result = run(row(2, "A", days_ago=10, score=70), row(3, "A", days_ago=10, score=80))
        self.assertEqual(result.dispositions, {2: "superseded", 3: "stuck"})

    def test_conflict_later_date_wins(self):
        result = run(row(6, "Rosa", "Interview Scheduled", 13), row(48, "Rosa", "New candidate", 2))
        self.assertEqual(result.dispositions, {6: "superseded", 48: "on_track"})
        [issue] = result.issues
        self.assertEqual((issue.line, issue.code), (6, "status_conflict"))
        for text in ("Interview Scheduled", "17 Nov 2026", "New candidate", "28 Nov 2026", "row 48", "later one"):
            self.assertIn(text, issue.message)

    def test_conflict_dated_beats_undated(self):
        result = run(row(2, "A", "Offer Sent", 20), row(3, "A", "Interview Requested", None))
        self.assertEqual(result.dispositions, {2: "stuck", 3: "superseded"})
        self.assertIn("the one with a date was used", result.issues[0].message)
        self.assertIn("'Interview Requested' with no date (row 3)", result.issues[0].message)
        self.assertNotIn("on no date", result.issues[0].message)

    def test_conflict_tie_goes_to_later_line(self):
        result = run(row(2, "A", "Offer Sent", 20), row(3, "A", "Interview Scheduled", 20))
        self.assertEqual(result.dispositions, {2: "superseded", 3: "stuck"})
        self.assertEqual(result.by_manager["Jo Park"][0].row.status, "Interview Scheduled")
        self.assertIn("later in the file", result.issues[0].message)


class SamePersonTwoJobsTest(unittest.TestCase):
    def test_each_item_names_the_other_open_jobs(self):
        result = run(
            row(2, "Lena", "Interview Requested", 15, job="Plumber"),
            row(3, "Lena", "Interview Scheduled", 10, job="Electrician", manager=""),
            row(4, "Lena", "Rejected", 1, job="Roofer"),
        )
        self.assertEqual(result.dispositions, {2: "stuck", 3: "stuck", 4: "closed"})
        self.assertEqual(result.by_manager["Jo Park"][0].also_applying, ("Electrician (Interview Scheduled)",))
        self.assertEqual(result.by_manager[""][0].also_applying, ("Plumber (Interview Requested)",))

    def test_on_track_job_is_named(self):
        result = run(row(2, "A", "Offer Sent", 20), row(3, "A", "New candidate", 1, job="Roofer"))
        self.assertEqual(result.by_manager["Jo Park"][0].also_applying, ("Roofer (New candidate)",))


class IdentityTest(unittest.TestCase):
    def test_email_case_and_spaces_are_one_candidate(self):
        result = run(
            row(2, "Amy Fox", "Offer Sent", 20, email="amy.fox@example.com"),
            row(3, "amy  FOX", "offer sent", 20, email=" AMY.FOX@example.com ", job=" plumber", manager="JO PARK"),
        )
        self.assertEqual(result.dispositions, {2: "stuck", 3: "duplicate"})
        [item] = result.by_manager["Jo Park"]
        self.assertEqual((item.row.name, item.row.job_title, item.row.status), ("Amy Fox", "Plumber", "Offer Sent"))

    def test_blank_email_falls_back_to_name(self):
        result = run(
            row(2, "Ben Ray", "Offer Sent", 20, email=""),
            row(3, "ben ray", "New candidate", 1, email=""),
            row(4, "Bo Ray", "New candidate", 1, email="other@example.com"),
        )
        self.assertEqual(result.dispositions, {2: "superseded", 3: "on_track", 4: "on_track"})

    def test_blank_email_matches_the_one_emailed_candidate_of_that_name(self):
        # review finding 2: before, row 4 was a separate person and Ben Ray could be listed twice
        result = run(
            row(2, "Ben Ray", "Offer Sent", 20, email=""),
            row(3, "ben ray", "New candidate", 1, email=""),
            row(4, "Ben Ray", "New candidate", 1, email="other@example.com"),
        )
        self.assertEqual(result.dispositions, {2: "superseded", 3: "superseded", 4: "on_track"})
        self.assertEqual([i.line for i in result.issues if i.code == "matched_by_name"], [2, 3])


class UnknownStatusTest(unittest.TestCase):
    def test_default_rule_and_one_issue_per_status(self):
        result = run(row(2, "A", "On Hold", 8), row(3, "B", "on hold", 7), row(4, "C", "Parked", 30))
        self.assertEqual(result.dispositions, {2: "stuck", 3: "on_track", 4: "stuck"})
        item = result.by_manager["Jo Park"][1]
        self.assertEqual(item.reason, "Still in 'On Hold'")
        self.assertEqual(item.action, "Review and move forward or close out")
        messages = [i.message for i in result.issues if i.code == "unknown_status"]
        self.assertEqual(len(messages), 2)
        self.assertIn("2 candidates have the status 'On Hold'", messages[0])
        self.assertIn("general rule of more than 7 days", messages[0])
        self.assertIn("1 candidate has the status 'Parked'", messages[1])
        self.assertTrue(all(i.line is None for i in result.issues))


class FutureAndBlankStatusTest(unittest.TestCase):
    def test_future_date(self):
        result = run(row(2, "A", "Offer Sent", -3))
        self.assertEqual(result.dispositions, {2: "future_date"})
        self.assertEqual(result.by_manager, {})
        self.assertEqual([(i.line, i.code) for i in result.issues], [(2, "future_date")])
        self.assertIn("3 Dec 2026", result.issues[0].message)

    def test_status_date_on_as_of_day_is_zero_days(self):
        self.assertEqual(run(row(2, "A", "Assessment Completed", 0)).dispositions, {2: "on_track"})

    def test_blank_status(self):
        result = run(row(2, "A", "", 30))
        self.assertEqual(result.dispositions, {2: "no_status"})
        self.assertEqual(result.issues, [])


class AmbiguousJobTest(unittest.TestCase):
    def test_same_title_under_two_managers(self):
        result = run(
            row(2, "A", job="Plumber", manager="Jo Park"), row(3, "B", job="plumber", manager="Sam Ode"),
            row(4, "C", job="Plumber", manager=""), row(5, "D", job="Roofer"),
        )
        [issue] = result.issues
        self.assertEqual((issue.line, issue.code), (None, "ambiguous_job"))
        self.assertIn("'Plumber'", issue.message)
        self.assertIn("(Jo Park, Sam Ode, no hiring manager)", issue.message)
        self.assertIn("treated as a separate job", issue.message)


class OrderTest(unittest.TestCase):
    def test_grouping_and_sorting(self):
        result = run(
            row(2, "Zed", "Offer Sent", 10, manager=""),
            row(3, "Bob", "Offer Sent", 10, manager="Mike"),
            row(4, "Amy", "Offer Sent", 10, manager="Mike"),
            row(5, "Cat", "Interview Requested", None, manager="Mike"),
            row(6, "Dan", "Offer Sent", 30, manager="Mike"),
            row(7, "Eve", "Offer Sent", 9, manager="dana"),
        )
        self.assertEqual(list(result.by_manager), ["dana", "Mike", ""])
        self.assertEqual([i.row.name for i in result.by_manager["Mike"]], ["Dan", "Amy", "Bob", "Cat"])


class AccountingTest(unittest.TestCase):
    """Every row the reader gives is accounted for exactly once."""

    def check(self, path: Path):
        try:
            rows, _ = read_export(path, CONFIG)
        except ExportError:
            return  # the reader refuses this file; nothing to account for
        result = find_stuck(rows, CONFIG, AS_OF)
        self.assertEqual(set(result.dispositions), {r.line for r in rows}, path.name)
        self.assertEqual(len(result.dispositions), len(rows), path.name)
        self.assertTrue(set(result.dispositions.values()) <= set(DISPOSITIONS), path.name)
        self.assertEqual(
            Counter(result.dispositions.values())["stuck"],
            sum(len(items) for items in result.by_manager.values()), path.name,
        )

    def test_sample_and_every_fixture(self):
        paths = [SAMPLE, *sorted(FIXTURES.glob("*.csv"))]
        self.assertGreater(len(paths), 10)
        for path in paths:
            with self.subTest(path=path.name):
                self.check(path)

    def test_rules_fixture(self):
        rows, _ = read_export(FIXTURES / "rules_mixed.csv", CONFIG)
        result = find_stuck(rows, CONFIG, AS_OF)
        self.assertEqual(result.dispositions, {
            2: "superseded", 3: "stuck", 4: "stuck", 5: "closed", 6: "future_date", 7: "no_status", 8: "duplicate",
        })
        self.assertEqual(
            Counter(i.code for i in result.issues),
            {"duplicate_row": 1, "status_conflict": 1, "ambiguous_job": 1, "unknown_status": 1, "future_date": 1},
        )


class SampleTest(unittest.TestCase):
    def setUp(self):
        rows, _ = read_export(SAMPLE, CONFIG)
        self.result = find_stuck(rows, CONFIG, AS_OF)

    def test_counts(self):
        self.assertEqual(
            Counter(self.result.dispositions.values()),
            {"stuck": 23, "on_track": 14, "closed": 4, "no_date": 3, "superseded": 2, "duplicate": 1},
        )
        self.assertEqual({m: len(i) for m, i in self.result.by_manager.items()},
                         {"Dana Wu": 13, "Mike Torres": 5, "": 5})

    def test_conflicts_and_duplicate(self):
        self.assertEqual([(i.line, i.code) for i in self.result.issues],
                         [(47, "duplicate_row"), (6, "status_conflict"), (25, "status_conflict")])
        self.assertEqual((self.result.dispositions[48], self.result.dispositions[24]), ("on_track", "on_track"))

    def test_dana_first_and_last(self):
        dana = self.result.by_manager["Dana Wu"]
        self.assertEqual((dana[0].row.name, dana[0].row.status, dana[0].days), ("Kai Lopez", "Interview Scheduled", 20))
        self.assertEqual((dana[-1].row.name, dana[-1].row.status, dana[-1].days), ("Pia Lee", "Interview Requested", None))

    def test_lena_lee_on_three_jobs(self):
        lena = {i.row.job_title: i.also_applying for items in self.result.by_manager.values()
                for i in items if i.row.name == "Lena Lee"}
        self.assertEqual(lena, {
            "HVAC Technician": ("Electrician (Interview Scheduled)", "Plumber (Interview Requested)"),
            "Plumber": ("Electrician (Interview Scheduled)", "HVAC Technician (Interview Requested)"),
            "Electrician": ("HVAC Technician (Interview Requested)", "Plumber (Interview Requested)"),
        })


class StageConfigTest(unittest.TestCase):
    def load_with(self, **changes) -> None:
        config = {**load_config(None), **changes}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps(config))
            load_config(str(path))

    def test_good_config_loads(self):
        self.load_with()

    def test_bad_stages_are_plain_config_errors(self):
        good = load_config(None)["stages"]
        cases = {
            "no stages": {"stages": []},
            "no name": {"stages": [{"min_days": 3, "reason": "r", "action": "a"}]},
            "bad days": {"stages": [{"status": "X", "min_days": "3", "reason": "r", "action": "a"}]},
            "no action": {"stages": [{"status": "X", "min_days": 3, "reason": "r"}]},
            "closed false": {"stages": [{"status": "X", "closed": False}]},
            "repeated": {"stages": good + [{"status": "offer  sent", "closed": True}]},
            "bad default": {"default_min_days": 0},
        }
        for label, change in cases.items():
            with self.subTest(label), self.assertRaises(ConfigError) as caught:
                self.load_with(**change)
            self.assertNotIn("Traceback", str(caught.exception))
        with self.assertRaisesRegex(ConfigError, "'offer  sent' stage: it is listed more than once"):
            self.load_with(stages=good + [{"status": "offer  sent", "closed": True}])

    def test_days_must_be_1_to_365_in_the_settings_file(self):
        good = load_config(None)["stages"]

        def with_days(days):
            return [{**s, "min_days": days} if s["status"] == "Offer Sent" else s for s in good]

        for days in (1, 365):
            with self.subTest(days=days):
                self.load_with(stages=with_days(days), default_min_days=days)
        for days in (0, 366, -1, 2.5, True, "8"):
            with self.subTest(stage_days=days), self.assertRaises(ConfigError) as caught:
                self.load_with(stages=with_days(days))
            self.assertIn("has a problem with the 'Offer Sent' stage: 'min_days' must be a whole number of days "
                          "from 1 to 365.", str(caught.exception))
            with self.subTest(general=days), self.assertRaises(ConfigError) as caught:
                self.load_with(default_min_days=days)
            self.assertIn("needs 'default_min_days' to be a whole number of days from 1 to 365.", str(caught.exception))

    def test_email_settings_shape(self):
        self.assertEqual(load_config(None)["manager_emails"]["Dana Wu"], "dana.wu@example.com")
        cases = {
            "office not text": {"office_manager_email": 5},
            "managers a list": {"manager_emails": ["dana.wu@example.com"]},
            "address not text": {"manager_emails": {"Dana Wu": None}},
        }
        for label, change in cases.items():
            with self.subTest(label), self.assertRaises(ConfigError):
                self.load_with(**change)


DURATION = re.compile(r"\d|\bweeks?\b|\bdays?\b", re.I)  # a reason that names a length of time


class ReasonWordingTest(unittest.TestCase):
    """A reason names the situation only; the days are shown beside it, so a changed rule cannot make it untrue."""

    def test_no_default_reason_states_a_duration(self):
        reasons = {s["status"]: s["reason"] for s in CONFIG["stages"] if "reason" in s}
        self.assertEqual(reasons, {
            "New candidate": "New candidate, not yet reviewed",
            "Send Assessment": "Assessment sent, not yet completed",
            "Assessment Completed": "Finished the assessment but nobody has called",
            "Interview Requested": "Invited to interview but has not booked",
            "Interview Scheduled": "Interview scheduled, no update since",
            "Offer Sent": "Offer sent, no answer recorded",
        })
        general = run(row(2, "A", "On Hold", 30)).by_manager["Jo Park"][0].reason
        self.assertEqual(general, "Still in 'On Hold'")
        for reason in [*reasons.values(), general, open_reason("Trial Shift")]:
            with self.subTest(reason):
                self.assertIsNone(DURATION.search(reason))


class RulesOverlayTest(unittest.TestCase):
    """Prompt 11: rules from the Rules screen laid over the settings, then run through the same engine."""

    def test_days_must_be_1_to_365_from_the_rules_screen(self):
        for days in (1, 365):
            with self.subTest(days=days):
                merged = apply_rules(CONFIG, {"stages": [{"status": "Offer Sent", "min_days": days}],
                                              "default_min_days": days})
                self.assertEqual(merged["default_min_days"], days)
        for days in (0, 366, -3, 7.5, False):
            with self.subTest(stage_days=days), self.assertRaises(ConfigError) as caught:
                apply_rules(CONFIG, {"stages": [{"status": "offer sent", "min_days": days}]})
            self.assertEqual(str(caught.exception), "The Rules screen has a problem with the 'Offer Sent' stage: "
                                                    "'min_days' must be a whole number of days from 1 to 365.")
            with self.subTest(general=days), self.assertRaises(ConfigError) as caught:
                apply_rules(CONFIG, {"default_min_days": days})
            self.assertEqual(str(caught.exception), "The Rules screen needs 'default_min_days' to be a whole number "
                                                    "of days from 1 to 365.")

    def stage(self, config, status):
        return next(s for s in config["stages"] if s["status"] == status)

    def test_the_settings_own_rules_change_nothing(self):
        self.assertEqual(apply_rules(CONFIG, {}), CONFIG)
        same = apply_rules(CONFIG, rules_of(CONFIG))  # may spell out "flag_without_date": false; same rules
        self.assertEqual(rules_of(same), rules_of(CONFIG))
        self.assertEqual([s["reason"] for s in same["stages"] if "reason" in s],
                         [s["reason"] for s in CONFIG["stages"] if "reason" in s])
        rows, _ = read_export(SAMPLE, CONFIG)
        self.assertEqual(find_stuck(rows, same, AS_OF).dispositions, find_stuck(rows, CONFIG, AS_OF).dispositions)

    def test_changed_days_keep_the_name_reason_and_the_rest(self):
        merged = apply_rules(CONFIG, {"stages": [{"status": "  new CANDIDATE ", "min_days": 2}]})
        self.assertEqual(self.stage(merged, "New candidate"),
                         {**self.stage(CONFIG, "New candidate"), "min_days": 2})
        self.assertEqual(merged["columns"], CONFIG["columns"])
        self.assertEqual(len(merged["stages"]), len(CONFIG["stages"]))
        self.assertEqual(find_stuck([row(2, "Ann Bell", days_ago=2)], merged, AS_OF).dispositions, {2: "stuck"})
        self.assertEqual(run(row(2, "Ann Bell", days_ago=2)).dispositions, {2: "on_track"})
        self.assertEqual(self.stage(CONFIG, "New candidate")["min_days"], 8)  # the settings are not changed

    def test_a_stage_switched_to_finished(self):
        merged = apply_rules(CONFIG, {"stages": [{"status": "Offer Sent", "closed": True}]})
        self.assertEqual(self.stage(merged, "Offer Sent"), {"status": "Offer Sent", "closed": True})
        late = row(2, "Ann Bell", "Offer Sent", days_ago=40)
        self.assertEqual(find_stuck([late], merged, AS_OF).dispositions, {2: "closed"})
        self.assertEqual(run(late).dispositions, {2: "stuck"})

    def test_a_finished_stage_switched_back_gets_a_plain_reason(self):
        merged = apply_rules(CONFIG, {"stages": [{"status": "Rejected", "min_days": 3, "closed": False,
                                                  "flag_without_date": False, "action": "Call them"}]})
        self.assertEqual(self.stage(merged, "Rejected"), {"status": "Rejected", "min_days": 3, "flag_without_date": False,
                                                          "action": "Call them", "reason": open_reason("Rejected")})
        self.assertEqual(find_stuck([row(2, "Ann Bell", "Rejected", days_ago=3)], merged, AS_OF).dispositions,
                         {2: "stuck"})

    def test_a_new_stage_is_added(self):
        merged = apply_rules(CONFIG, {"stages": [{"status": "Trial  Shift", "min_days": 4, "closed": False,
                                                  "flag_without_date": True, "action": "Book it"}]})
        self.assertEqual(merged["stages"][-1], {"status": "Trial Shift", "reason": open_reason("Trial Shift"),
                                                "min_days": 4, "flag_without_date": True, "action": "Book it"})
        result = find_stuck([row(2, "Ann Bell", "Trial Shift", days_ago=4), row(3, "Bo Chan", "trial shift", None)],
                            merged, AS_OF)
        self.assertEqual(result.dispositions, {2: "stuck", 3: "stuck"})

    def test_the_general_limit_changed(self):
        merged = apply_rules(CONFIG, {"default_min_days": 10})
        self.assertEqual(merged["default_min_days"], 10)
        result = find_stuck([row(2, "Ann Bell", "Odd Stage", days_ago=9), row(3, "Bo Chan", "Odd Stage", days_ago=10)],
                            merged, AS_OF)
        self.assertEqual(result.dispositions, {2: "on_track", 3: "stuck"})

    def test_unknown_keys_are_refused(self):
        cases = {
            "stage key": ({"stages": [{"status": "Offer Sent", "colour": "red"}]},
                          "The Rules screen has a problem with the 'Offer Sent' stage: 'colour' is not a rule the "
                          "tool knows."),
            "reason not sendable": ({"stages": [{"status": "Offer Sent", "reason": "x"}]},
                                    "'reason' is not a rule the tool knows"),
            "top key": ({"stages": [], "columns": {}}, "The Rules screen sent rules in a form the tool does not know"),
            "not an object": ([], "The Rules screen sent rules in a form the tool does not know"),
        }
        for label, (rules, message) in cases.items():
            with self.subTest(label), self.assertRaises(ConfigError) as caught:
                apply_rules(CONFIG, rules)
            self.assertIn(message, str(caught.exception))

    def test_bad_values_get_the_settings_files_messages(self):
        cases = {
            "days as text": ({"stages": [{"status": "New candidate", "min_days": "3"}]},
                             "The Rules screen has a problem with the 'New candidate' stage: 'min_days' must be a "
                             "whole number of days from 1 to 365."),
            "days a decimal": ({"stages": [{"status": "New candidate", "min_days": 2.5}]},
                               "'min_days' must be a whole number of days from 1 to 365"),
            "blank action": ({"stages": [{"status": "New candidate", "action": " "}]}, "it needs a 'action' sentence"),
            "flag not true or false": ({"stages": [{"status": "New candidate", "flag_without_date": "yes"}]},
                                       "'flag_without_date' must be true or false"),
            "closed not true or false": ({"stages": [{"status": "New candidate", "closed": "yes"}]},
                                         "'closed' must be true or false"),
            "general limit zero": ({"default_min_days": 0},
                                   "The Rules screen needs 'default_min_days' to be a whole number of days from 1 "
                                   "to 365."),
            "stages not a list": ({"stages": {}}, "The Rules screen needs a 'stages' list"),
            "no name": ({"stages": [{"min_days": 3}]}, "Stage 1 on the Rules screen needs a 'status' name."),
            "twice": ({"stages": [{"status": "Offer Sent", "closed": True}, {"status": "offer sent", "closed": True}]},
                      "'offer sent' stage: it is listed more than once"),
        }
        for label, (rules, message) in cases.items():
            with self.subTest(label), self.assertRaises(ConfigError) as caught:
                apply_rules(CONFIG, rules)
            self.assertIn(message, str(caught.exception))
            self.assertTrue(str(caught.exception).startswith(RULES_SOURCE) or "Rules screen" in str(caught.exception))


class CliTest(unittest.TestCase):
    def run_cli(self, *args):
        with tempfile.TemporaryDirectory() as out:
            return subprocess.run(
                [sys.executable, str(ROOT / "stuck.py"), *args, "--out", out],
                capture_output=True, text=True, cwd=ROOT,
            )

    def test_sample_as_of(self):
        result = self.run_cli("data/sample_export.csv", "--as-of", "2026-11-30")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = result.stdout
        for text in (
            "Checked as of 2026-11-30", "Stuck: 23", "On track: 14", "Finished (for example Rejected): 4",
            "Dana Wu (13 stuck)", "Mike Torres (5 stuck)", "No hiring manager (5 stuck)",
            "Rows that appear twice (counted once) (1)",
            "Candidates with two statuses for the same job (the latest was used) (2)",
            "  Kai Lopez | Office Assistant | Interview scheduled, no update since | 20 days",
            "| date missing | Chase the interview booking",
        ):
            self.assertIn(text, out)
        self.assertLess(out.index("Mike Torres (5 stuck)"), out.index("No hiring manager (5 stuck)"))

    def test_bad_as_of(self):
        result = self.run_cli("data/sample_export.csv", "--as-of", "banana")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1)
        self.assertIn("banana", result.stderr)

    def test_serve_checks_its_settings_file_first(self):
        result = subprocess.run([sys.executable, str(ROOT / "stuck.py"), "--serve", "--config", "no-such.json"],
                                capture_output=True, text=True, cwd=ROOT, timeout=20)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertIn("no-such.json", result.stderr)


if __name__ == "__main__":
    unittest.main()

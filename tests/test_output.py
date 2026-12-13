import dataclasses
import email
import email.policy
import re
import tempfile
import unittest
from datetime import date
from pathlib import Path

from stuck_candidates.config import load_config
from stuck_candidates.models import DISPOSITIONS, OUTCOME_WORDS, Result, StuckItem
from stuck_candidates.cli import format_result
from stuck_candidates.output import write_outputs
from stuck_candidates.reader import Issue, Row

AS_OF = date(2026, 11, 30)


def make_row(line, name, manager, job="Plumber", email_addr=None, score=None, status="Offer Sent"):
    if email_addr is None:
        email_addr = re.sub(r"[^a-z]+", ".", name.lower()).strip(".") + "@example.com"
    return Row(line, name, email_addr, job, manager, status, date(2026, 11, 1), score, "2026-11-01")


def make_item(row, days=10, reason="Offer sent more than a week ago", action="Follow up on the offer", also=()):
    return StuckItem(row, days, reason, action, tuple(also))


def make_result(by_manager, extra_dispositions=None, issues=None):
    dispositions = {i.row.line: "stuck" for items in by_manager.values() for i in items}
    dispositions.update(extra_dispositions or {})
    return Result(AS_OF, by_manager, dispositions, issues or [])


def rows_of(result, extra_rows=()):
    rows = [i.row for items in result.by_manager.values() for i in items]
    return rows + list(extra_rows)


def parse(path):
    msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    plain = msg.get_body(("plain",)).get_content()
    html = msg.get_body(("html",)).get_content()
    return msg, plain, html


class OutputTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name) / "out"
        self.config = {
            "manager_emails": {"dana wu": "dana@example.com", "Mike  Torres": "mike@example.com"},
            "office_manager_email": "office@example.com",
        }

    def tearDown(self):
        self._tmp.cleanup()

    def run_outputs(self, result, rows=None, reader_issues=(), config=None):
        paths = write_outputs(
            result, list(reader_issues), rows if rows is not None else rows_of(result),
            self.out, config if config is not None else self.config, "export.csv",
        )
        return paths, (self.out / "summary.html").read_text(encoding="utf-8")

    def two_managers(self):
        return make_result({
            "Dana Wu": [
                make_item(make_row(2, "Kai Lopez", "Dana Wu", job="Office Assistant"), days=20),
                make_item(make_row(3, "Ann Bell", "Dana Wu"), days=12, reason="Assessment not done",
                          action="Remind the candidate"),
            ],
            "Mike Torres": [make_item(make_row(4, "Lena Lee", "Mike Torres", job="HVAC Technician"), days=5,
                                      reason="Invited but not booked", action="Chase the booking")],
            "": [make_item(make_row(5, "Omar Hale", ""), days=9)],
        })

    # 1
    def test_two_managers_and_unassigned_give_two_drafts_and_summary(self):
        paths, _ = self.run_outputs(self.two_managers())
        self.assertEqual(paths, [self.out / "summary.html", self.out / "email-dana-wu.eml",
                                 self.out / "email-mike-torres.eml"])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()),
                         ["email-dana-wu.eml", "email-mike-torres.eml", "summary.html"])

    # 2
    def test_drafts_parse_back_with_headers_and_every_candidate(self):
        result = self.two_managers()
        self.run_outputs(result)
        for manager, address in (("Dana Wu", "dana@example.com"), ("Mike Torres", "mike@example.com")):
            items = result.by_manager[manager]
            slug = manager.lower().replace(" ", "-")
            msg, plain, html = parse(self.out / f"email-{slug}.eml")
            self.assertEqual(msg["To"].addresses[0].addr_spec, address)
            self.assertEqual(msg["From"].addresses[0].addr_spec, "office@example.com")
            n = len(items)
            self.assertEqual(
                msg["Subject"],
                f"Stuck candidates: {n} {'needs' if n == 1 else 'need'} your attention (as of 30 Nov 2026)",
            )
            self.assertEqual(msg["X-Unsent"], "1")
            for item in items:
                for part in (plain, html):
                    for text in (item.row.name, item.reason, f"{item.days} days", item.action):
                        self.assertIn(text, part)
            self.assertNotIn("Omar Hale", plain)  # unassigned candidates go on the summary only

    def test_email_groups_by_job_and_keeps_order(self):
        result = make_result({"Dana Wu": [
            make_item(make_row(2, "First Person", "Dana Wu", job="Plumber"), days=30),
            make_item(make_row(3, "Second Person", "Dana Wu", job="Driver"), days=20),
            make_item(make_row(4, "Third Person", "Dana Wu", job="Plumber"), days=10),
        ]})
        self.run_outputs(result)
        _, plain, _ = parse(self.out / "email-dana-wu.eml")
        order = [plain.index(t) for t in ("Plumber", "First Person", "Third Person", "Driver", "Second Person")]
        self.assertEqual(order, sorted(order))

    def test_job_groups_ordered_by_longest_wait_undated_last(self):
        result = make_result({"Dana Wu": [
            make_item(make_row(2, "Undated Person", "Dana Wu", job="Welder"), days=None),
            make_item(make_row(3, "Short Wait", "Dana Wu", job="Plumber"), days=5),
            make_item(make_row(4, "Long Wait", "Dana Wu", job="Driver"), days=30),
            make_item(make_row(5, "Plumber Undated", "Dana Wu", job="Plumber"), days=None),
        ]})
        self.run_outputs(result)
        _, plain, html = parse(self.out / "email-dana-wu.eml")
        for part, marker in ((plain, "\n{}\r\n---"), (html, "<h3>{}</h3>")):
            order = [part.index(marker.format(job)) for job in ("Driver", "Plumber", "Welder")]
            self.assertEqual(order, sorted(order))
        self.assertLess(plain.index("Short Wait"), plain.index("Plumber Undated"))

    # 3
    def test_manager_without_address_gets_draft_without_to_and_summary_warns(self):
        result = make_result({"Pat Kim": [make_item(make_row(2, "Ann Bell", "Pat Kim"))]})
        _, summary = self.run_outputs(result)
        msg, _, _ = parse(self.out / "email-pat-kim.eml")
        self.assertIsNone(msg["To"])
        self.assertIn("no email address on file; add one to the settings file", summary)

    def test_invalid_address_in_config_does_not_crash(self):
        result = make_result({"Pat Kim": [make_item(make_row(2, "Ann Bell", "Pat Kim"))]})
        config = {"manager_emails": {"Pat Kim": "not an address <<"}, "office_manager_email": "@@"}
        _, summary = self.run_outputs(result, config=config)
        msg, _, _ = parse(self.out / "email-pat-kim.eml")
        self.assertIsNone(msg["To"])
        self.assertIn("is not valid; fix it in the settings file", summary)

    # 4
    def test_missing_days_and_single_day(self):
        result = make_result({"Dana Wu": [
            make_item(dataclasses.replace(make_row(2, "Ann Bell", "Dana Wu"), status_date=None, raw_date=""), days=None),
            make_item(make_row(3, "Bo Chan", "Dana Wu"), days=1),
        ]})
        self.run_outputs(result)
        _, plain, html = parse(self.out / "email-dana-wu.eml")
        for part in (plain, html):
            self.assertIn("date missing", part)
            self.assertIn("1 day", part)
            self.assertNotIn("1 days", part)

    # 5
    def test_also_applying_and_score_only_when_present(self):
        result = make_result({"Dana Wu": [
            make_item(make_row(2, "Ann Bell", "Dana Wu", score=87), also=["Driver (Interview Requested)"]),
            make_item(make_row(3, "Bo Chan", "Dana Wu")),
        ]})
        self.run_outputs(result)
        _, plain, html = parse(self.out / "email-dana-wu.eml")
        self.assertIn("Also applying for: Driver (Interview Requested)", plain)
        self.assertIn("Driver (Interview Requested)", html)
        self.assertEqual(plain.count("Assessment score:"), 1)
        self.assertIn("Assessment score: 87", plain)
        self.assertEqual(plain.count("Also applying for:"), 1)
        self.assertIn("<td>87</td>", html)

    # 6
    def test_escaping_and_header_injection(self):
        evil_manager = "Dana\r\nBcc: x@example.com"
        result = make_result({
            evil_manager: [make_item(make_row(2, "<script>alert(1)</script>", evil_manager,
                                              email_addr="a@example.com"))],
        })
        config = {"manager_emails": {evil_manager: "dana@example.com"}}
        paths, summary = self.run_outputs(result, config=config)
        eml = paths[1]
        msg, _, html = parse(eml)
        self.assertIsNone(msg["Bcc"])
        self.assertNotIn(b"\nBcc:", eml.read_bytes())
        self.assertEqual(msg["To"].addresses[0].addr_spec, "dana@example.com")
        for page in (summary, html):
            self.assertNotIn("<script>", page)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)

    def test_script_in_source_name_and_issue_is_escaped(self):
        result = make_result({}, issues=[Issue(3, "bad_date", "<b>bad</b> date")])
        write_outputs(result, [], [], self.out, {}, "<script>x</script>.csv")
        summary = (self.out / "summary.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>", summary)
        self.assertNotIn("<b>bad</b>", summary)
        self.assertIn("&lt;b&gt;bad&lt;/b&gt; date", summary)

    # 7
    def test_slug_collision_gives_two_files(self):
        result = make_result({
            "Dana Wu": [make_item(make_row(2, "Ann Bell", "Dana Wu"))],
            "Dana-Wu": [make_item(make_row(3, "Bo Chan", "Dana-Wu"))],
        })
        paths, _ = self.run_outputs(result)
        self.assertEqual([p.name for p in paths[1:]], ["email-dana-wu.eml", "email-dana-wu-2.eml"])

    # 8
    def test_stale_drafts_removed_other_files_kept(self):
        self.run_outputs(self.two_managers())
        (self.out / "email-dana-wu.eml").rename(self.out / "email-old-manager.eml")  # a draft from an earlier run
        (self.out / "email-not-ours.eml").write_text("someone else's")
        (self.out / "notes.txt").write_text("keep me")
        self.run_outputs(self.two_managers())
        self.assertFalse((self.out / "email-old-manager.eml").exists())
        self.assertEqual((self.out / "email-not-ours.eml").read_text(), "someone else's")
        self.assertEqual((self.out / "notes.txt").read_text(), "keep me")

    # 9
    def test_nobody_stuck(self):
        row = make_row(2, "Ann Bell", "Dana Wu")
        result = make_result({}, extra_dispositions={2: "on_track"})
        paths, summary = self.run_outputs(result, rows=[row])
        self.assertEqual(paths, [self.out / "summary.html"])
        self.assertIn("nobody is stuck", summary)
        self.assertIn("<p>1 row in the file:</p><ul><li>On track: 1</li></ul>", summary)

    def test_empty_file_says_so_and_writes_no_drafts(self):
        issue = Issue(None, "empty_file", "The file has no candidate rows, so there is nothing to check.")
        paths, summary = self.run_outputs(make_result({}), rows=[], reader_issues=[issue])
        self.assertEqual(paths, [self.out / "summary.html"])
        self.assertIn("the file had no candidates", summary)
        self.assertIn(issue.message, summary)

    # 10
    def test_totals_add_up_to_row_count(self):
        result = self.two_managers()
        extra = [make_row(n, f"Person {chr(64 + n)}", "Dana Wu") for n in range(10, 17)]
        dispositions = dict(zip(range(10, 17),
                                ["on_track", "on_track", "closed", "duplicate", "superseded", "no_date",
                                 "future_date"]))
        result = make_result(result.by_manager, extra_dispositions=dispositions)
        rows = rows_of(result, extra)
        _, summary = self.run_outputs(result, rows=rows)
        totals = summary.split("<h2>Totals</h2>")[1].split("<h2>")[0]
        self.assertIn(f"<p>{len(rows)} rows in the file:</p>", totals)
        self.assertEqual(sum(int(n) for n in re.findall(r": (\d+)</li>", totals)), len(rows))
        for text in ("Stuck: 4", "On track: 2", "Finished (for example Rejected): 1", "Exact copy of another row: 1",
                     "Older row, replaced by a newer one: 1", "No status date, so the wait cannot be worked out: 1",
                     "Status date is in the future: 1"):
            self.assertIn(f"<li>{text}</li>", totals)
        left_out = summary.split("<h2>Everyone else, and why</h2>")[1]
        self.assertIn("<summary>Older row, replaced by a newer one: 1</summary>", left_out)
        self.assertIn("<details open><summary>On track: 2</summary>", left_out)
        self.assertNotIn("Stuck", left_out)

    def test_row_without_disposition_is_counted_and_flagged(self):
        result = make_result({})
        _, summary = self.run_outputs(result, rows=[make_row(2, "Ann Bell", "Dana Wu")])
        self.assertIn("<p>1 row in the file:</p><ul><li>No decision: 1</li></ul>", summary)
        self.assertIn("given no decision by the tool", summary)

    def test_every_issue_shown_grouped_with_line(self):
        reader_issues = [Issue(None, "missing_column", "No score column.")] + [
            Issue(n, "blank_date", f"Person {n} has no status date.") for n in range(2, 32)
        ]
        result = make_result({}, issues=[Issue(7, "status_conflict", "Two statuses for Rosa.")])
        _, summary = self.run_outputs(result, reader_issues=reader_issues)
        self.assertIn("Candidates with no status date (30)", summary)
        for n in range(2, 32):
            self.assertIn(f"<td>{n}</td><td>Person {n} has no status date.</td>", summary)
        self.assertIn("<td>whole file</td><td>No score column.</td>", summary)
        self.assertIn("Two statuses for Rosa.", summary)

    def test_summary_lists_unassigned_and_each_manager(self):
        _, summary = self.run_outputs(self.two_managers())
        unassigned = summary.split("<h2>No hiring manager</h2>")[1].split("<h2>")[0]
        self.assertIn("Omar Hale", unassigned)
        lists = summary.split("<h2>Each hiring manager's list</h2>")[1]
        for name in ("Kai Lopez", "Ann Bell", "Lena Lee"):
            self.assertIn(name, lists)
        self.assertNotIn("<script", summary)
        self.assertNotIn("http", summary)  # self-contained: nothing loaded from the network

    # 11
    def test_non_ascii_name_round_trips(self):
        result = make_result({"Dana Wu": [make_item(make_row(2, "José Díaz", "Dana Wu"))]})
        _, summary = self.run_outputs(result)
        _, plain, html = parse(self.out / "email-dana-wu.eml")
        self.assertIn("José Díaz", plain)
        self.assertIn("José Díaz", html)
        self.assertIn("José Díaz", summary)

    def test_non_ascii_manager_gets_ascii_slug(self):
        result = make_result({"Zoë Müller": [make_item(make_row(2, "Ann Bell", "Zoë Müller"))]})
        paths, _ = self.run_outputs(result)
        self.assertEqual(paths[1].name, "email-zoe-muller.eml")
        msg, plain, _ = parse(paths[1])
        self.assertIn("Hello Zoë Müller,", plain)


def section(page, heading):
    """The part of the page from an <h2> heading to the next <h2>."""
    return page.split(f"<h2>{heading}</h2>")[1].split("<h2>")[0]


class SummaryPolishTests(OutputTests):
    """Prompt 06: the summary page reads as instructions for the office manager."""

    # 1
    def test_what_to_do_now_comes_first_and_uses_real_counts(self):
        issues = [Issue(n, "blank_date", f"Person {n} has no status date.") for n in range(20, 23)]
        _, summary = self.run_outputs(self.two_managers(), reader_issues=issues)
        self.assertLess(summary.index("<h2>What to do now</h2>"), summary.index("<h2>Totals</h2>"))
        steps = section(summary, "What to do now")
        self.assertIn(f"<li>Send the 2 email drafts. They are in the folder {self.out}, next to this page.</li>",
                      steps)
        self.assertIn('<li><a href="#no-manager">Give 1 stuck candidate a hiring manager</a>.</li>', steps)
        self.assertIn('<li><a href="#data-problems">Look over 3 data problems</a>.</li>', steps)
        self.assertEqual(steps.count("<li>"), 3)
        self.assertIn('<section id="no-manager">', summary)
        self.assertIn('<section id="data-problems">', summary)

    def test_steps_with_zero_count_are_left_out(self):
        result = make_result({"Dana Wu": [make_item(make_row(2, "Ann Bell", "Dana Wu"))]})
        _, summary = self.run_outputs(result)
        steps = section(summary, "What to do now")
        self.assertIn("Send the 1 email draft.", steps)
        self.assertNotIn("hiring manager</a>", steps)
        self.assertNotIn("Look over", steps)

    def test_nothing_to_do_is_one_sentence(self):
        result = make_result({}, extra_dispositions={2: "on_track"})
        _, summary = self.run_outputs(result, rows=[make_row(2, "Ann Bell", "Dana Wu")])
        self.assertEqual(section(summary, "What to do now").strip(),
                         "<p>Nothing to do: nobody is stuck and the file has no data problems.</p>")

    # 2
    def test_every_outcome_has_plain_words_on_page_and_in_terminal(self):
        self.assertEqual(set(OUTCOME_WORDS), set(DISPOSITIONS))
        rows = [make_row(n, f"Person {chr(64 + n)}", "Dana Wu") for n in range(2, 10)]
        result = make_result({"Dana Wu": [make_item(rows[0])]},
                             extra_dispositions=dict(zip(range(3, 10), DISPOSITIONS[1:])))
        _, summary = self.run_outputs(result, rows=rows)
        terminal = format_result(result)
        for page in (summary, terminal):
            for word in ("superseded", "closed", "disposition"):
                self.assertNotIn(word, page.lower())
        for words in OUTCOME_WORDS.values():
            label = words[0].upper() + words[1:]
            self.assertIn(f"<li>{label}: 1</li>", summary)
            self.assertIn(f"  {label}: 1", terminal)

    # 3
    def test_left_out_lists_name_each_candidate(self):
        rows = [
            make_row(2, "Ann Bell", "Dana Wu", job="Plumber", status="Rejected"),
            make_row(3, "<b>Bo</b> Chan", "Dana Wu", job="", status=""),
        ] + [make_row(n, f"Person {n}", "Dana Wu", job="Driver") for n in range(4, 15)]
        dispositions = {2: "closed", 3: "no_status", **{n: "no_date" for n in range(4, 15)}}
        _, summary = self.run_outputs(make_result({}, extra_dispositions=dispositions), rows=rows)
        left_out = summary.split("<h2>Everyone else, and why</h2>")[1]
        head = "<tr><th>Candidate</th><th>Job</th><th>Status</th><th>Spreadsheet row</th></tr>"
        self.assertIn("<details open><summary>Finished (for example Rejected): 1</summary><table>" + head
                      + "<tr><td>Ann Bell</td><td>Plumber</td><td>Rejected</td><td>2</td></tr></table></details>",
                      left_out)
        self.assertIn("<tr><td>&lt;b&gt;Bo&lt;/b&gt; Chan</td><td>No job title</td><td>No status</td><td>3</td></tr>",
                      left_out)
        # 11 entries: still all listed, but the group starts folded away
        self.assertIn("<details><summary>No status date, so the wait cannot be worked out: 11</summary>", left_out)
        for n in range(4, 15):
            self.assertIn(f"<tr><td>Person {n}</td><td>Driver</td><td>Offer Sent</td><td>{n}</td></tr>", left_out)

    def test_on_track_candidates_are_named_with_days_waited(self):
        for count, folded in ((10, "<details open>"), (11, "<details>")):
            with self.subTest(count=count):
                rows = [make_row(n, f"Person {n}", "Dana Wu", job="Driver", status="New candidate")
                        for n in range(2, 2 + count)]
                result = make_result({}, extra_dispositions={r.line: "on_track" for r in rows})
                _, summary = self.run_outputs(result, rows=rows)
                section = summary.split("<h2>Everyone else, and why</h2>")[1]
                self.assertIn(f"{folded}<summary>On track: {count}</summary><table><tr><th>Candidate</th><th>Job</th>"
                              "<th>Status</th><th>Spreadsheet row</th><th>Days waited</th></tr>", section)
                self.assertIn("<tr><td>Person 2</td><td>Driver</td><td>New candidate</td><td>2</td><td>29</td></tr>",
                              section)  # make_row dates are 1 Nov; AS_OF is 30 Nov

    def test_ten_entries_start_open(self):
        rows = [make_row(n, f"Person {n}", "Dana Wu") for n in range(2, 12)]
        result = make_result({}, extra_dispositions={n: "duplicate" for n in range(2, 12)})
        _, summary = self.run_outputs(result, rows=rows)
        self.assertIn("<details open><summary>Exact copy of another row: 10</summary>", summary)

    # 5
    def test_no_hiring_manager_rolled_up_by_job(self):
        stuck = [make_item(make_row(n, f"Stuck {n}", "", job="Electrician")) for n in (2, 3)]
        rows = [i.row for i in stuck] + [
            make_row(4, "Waiting Ok", "", job="Electrician"),
            make_row(5, "Waiting Ok", "", job="Electrician"),  # a copy is not another candidate
            make_row(6, "Lone Welder", "", job="Welder"),
            make_row(7, "Has Manager", "Dana Wu", job="Welder"),
        ]
        result = make_result({"": stuck}, extra_dispositions={4: "on_track", 5: "duplicate", 6: "on_track",
                                                               7: "on_track"})
        _, summary = self.run_outputs(result, rows=rows)
        no_manager = section(summary, "No hiring manager")
        self.assertIn("<ul><li>Electrician: 3 candidates have no hiring manager (2 of them stuck)</li>"
                      "<li>Welder: 1 candidate has no hiring manager (not stuck)</li></ul>", no_manager)
        self.assertLess(no_manager.index("Electrician: 3"), no_manager.index("<table>"))

    def test_no_hiring_manager_none_stuck(self):
        rows = [make_row(2, "Ann Bell", "", job="Electrician"), make_row(3, "Bo Chan", "", job="Electrician")]
        result = make_result({}, extra_dispositions={2: "on_track", 3: "on_track"})
        _, summary = self.run_outputs(result, rows=rows)
        no_manager = section(summary, "No hiring manager")
        self.assertIn("Electrician: 2 candidates have no hiring manager (none of them stuck)", no_manager)
        self.assertIn("None of them is stuck.", no_manager)

    # 6
    def test_data_problems_say_spreadsheet_row(self):
        _, summary = self.run_outputs(make_result({}), reader_issues=[Issue(4, "blank_date", "No date.")])
        problems = section(summary, "Data problems")
        self.assertIn("<th>Spreadsheet row</th><th>Problem</th>", problems)
        self.assertNotIn("Line", summary)

    # 7
    def test_rules_table_comes_from_settings(self):
        config = {**load_config(None), **self.config}
        _, summary = self.run_outputs(self.two_managers(), config=config)
        self.assertTrue(summary.rstrip().endswith("</body></html>"))
        rules = summary.split("<h2>How 'stuck' is decided</h2>")[1]
        self.assertIn("<tr><th>Status</th><th>Stuck after waiting</th><th>Next step</th></tr>", rules)
        self.assertIn("<tr><td>New candidate</td><td>8 days or more</td>"
                      "<td>Review the application and send the assessment</td></tr>", rules)
        self.assertIn("<tr><td>Assessment Completed</td><td>3 days or more, or if the status date is missing</td>"
                      "<td>Call the candidate</td></tr>", rules)
        self.assertIn("<tr><td>Rejected</td><td>Never: the application is finished</td><td></td></tr>", rules)
        self.assertIn("<tr><td>Any other status</td><td>8 days or more</td>"
                      "<td>Review and move forward or close out</td></tr>", rules)
        self.assertIn("These rules come from the settings file", rules)
        self.assertEqual(rules.count("<tr>"), len(config["stages"]) + 2)  # header, each stage, general rule

    def test_rules_follow_changed_settings(self):
        config = {**self.config, "default_min_days": 1,
                  "stages": [{"status": "Phone Screen", "min_days": 1, "reason": "r", "action": "Ring them"}]}
        _, summary = self.run_outputs(self.two_managers(), config=config)
        rules = summary.split("<h2>How 'stuck' is decided</h2>")[1]
        self.assertIn("<tr><td>Phone Screen</td><td>1 day or more</td><td>Ring them</td></tr>", rules)
        self.assertIn("<tr><td>Any other status</td><td>1 day or more</td>", rules)

    # 8
    def test_long_data_problem_groups_fold_away_but_keep_every_entry(self):
        issues = [Issue(n, "blank_date", f"Person {n} has no status date.") for n in range(2, 23)]  # 21
        issues += [Issue(n, "bad_score", f"Person {n} has a bad score.") for n in range(2, 22)]    # 20
        _, summary = self.run_outputs(make_result({}), reader_issues=issues)
        problems = section(summary, "Data problems")
        self.assertIn("<details><summary>Candidates with no status date (21)</summary>", problems)
        self.assertIn("<h3>Candidates whose assessment score is not a whole number (20)</h3>", problems)
        for issue in issues:
            self.assertIn(f"<td>{issue.line}</td><td>{issue.message}</td>", problems)


if __name__ == "__main__":
    unittest.main()

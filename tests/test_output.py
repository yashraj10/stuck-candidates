import email
import email.policy
import re
import tempfile
import unittest
from datetime import date
from pathlib import Path

from stuck_candidates.models import Result, StuckItem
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
            make_item(make_row(2, "Ann Bell", "Dana Wu"), days=None),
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
        self.out.mkdir(parents=True)
        (self.out / "email-old-manager.eml").write_text("old")
        (self.out / "notes.txt").write_text("keep me")
        self.run_outputs(self.two_managers())
        self.assertFalse((self.out / "email-old-manager.eml").exists())
        self.assertEqual((self.out / "notes.txt").read_text(), "keep me")

    # 9
    def test_nobody_stuck(self):
        row = make_row(2, "Ann Bell", "Dana Wu")
        result = make_result({}, extra_dispositions={2: "on_track"})
        paths, summary = self.run_outputs(result, rows=[row])
        self.assertEqual(paths, [self.out / "summary.html"])
        self.assertIn("nobody is stuck", summary)
        self.assertIn("1 row in the file: 1 on track.", summary)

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
        match = re.search(r"(\d+) rows in the file: ([^<]*)\.", summary)
        self.assertEqual(int(match.group(1)), len(rows))
        self.assertEqual(sum(int(n) for n in re.findall(r"\d+", match.group(2))), len(rows))
        self.assertIn("11 rows in the file: 4 stuck, 2 on track, 1 closed, 1 duplicate, 1 superseded, "
                      "1 no status date, 1 dated in the future.", summary)
        self.assertIn("Superseded (1): an older row for the same person and job; the newer row was used.",
                      summary)
        self.assertNotIn("On track (", summary)

    def test_row_without_disposition_is_counted_and_flagged(self):
        result = make_result({})
        _, summary = self.run_outputs(result, rows=[make_row(2, "Ann Bell", "Dana Wu")])
        self.assertIn("1 row in the file: 1 no decision.", summary)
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


if __name__ == "__main__":
    unittest.main()

import dataclasses
import email
import email.policy
import html
import json
import re
import tempfile
import unittest
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from stuck_candidates.core.config import apply_rules, load_config, open_reason, rules_of
from stuck_candidates.core.models import DISPOSITIONS, OUTCOME_WORDS, Result, StuckItem
from stuck_candidates.cli import format_result
from stuck_candidates.render.drafts import drafts_for
from stuck_candidates.render.summary import DRAFTS_INFO, ELSE_GROUPS, PAGE_SIZE, SUMMARY_CSS, SUMMARY_SCRIPT, render_summary
from stuck_candidates.render.writer import write_outputs
from stuck_candidates.core.reader import Issue, Row
from tests.support.pipeline_check import fold, info, list_rows, rules_form, section, settings_file, tip_text, visible

AS_OF = date(2026, 11, 30)


def make_row(line, name, manager, job="Plumber", email_addr=None, score=None, status="Offer Sent"):
    if email_addr is None:
        email_addr = re.sub(r"[^a-z]+", ".", name.lower()).strip(".") + "@example.com"
    return Row(line, name, email_addr, job, manager, status, date(2026, 11, 1), score, "2026-11-01")


def make_item(row, days=10, reason="Offer sent, no answer recorded", action="Follow up on the offer", also=()):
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

    def assert_only_our_script(self, page):
        """The page's one script block is the tool's own, unchanged: nothing from the CSV is ever put in it."""
        self.assertEqual(page.count("<script"), 1)
        self.assertEqual(page.split("<script>")[1].split("</script>")[0], SUMMARY_SCRIPT)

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
                                 self.out / "email-mike-torres.eml", self.out / "list-dana-wu.html",
                                 self.out / "list-mike-torres.html"])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()),
                         ["email-dana-wu.eml", "email-mike-torres.eml", "list-dana-wu.html", "list-mike-torres.html",
                          "summary.html"])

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

    # prompt 12b: the drafts were grouped by job, so "the longest wait is first" held only inside each job
    def test_email_lists_the_longest_wait_first_across_jobs_with_the_job_on_each(self):
        result = make_result({"Dana Wu": [
            make_item(make_row(2, "First Person", "Dana Wu", job="Plumber"), days=30),
            make_item(make_row(3, "Second Person", "Dana Wu", job="Driver"), days=20),
            make_item(make_row(4, "Third Person", "Dana Wu", job="Plumber"), days=10),
        ]})
        self.run_outputs(result)
        _, plain, html = parse(self.out / "email-dana-wu.eml")
        for part in (plain, html):
            order = [part.index(t) for t in ("First Person", "Second Person", "Third Person")]
            self.assertEqual(order, sorted(order))
        self.assertIn("- Second Person <second.person@example.com>\n  Job: Driver\n", plain.replace("\r\n", "\n"))

    def test_undated_candidates_come_last_and_there_are_no_job_headings(self):
        result = make_result({"Dana Wu": [
            make_item(make_row(2, "Undated Person", "Dana Wu", job="Welder"), days=None),
            make_item(make_row(3, "Short Wait", "Dana Wu", job="Plumber"), days=5),
            make_item(make_row(4, "Long Wait", "Dana Wu", job="Driver"), days=30),
            make_item(make_row(5, "Plumber Undated", "Dana Wu", job="Plumber"), days=None),
        ]})
        self.run_outputs(result)
        _, plain, html = parse(self.out / "email-dana-wu.eml")
        for part in (plain, html):
            order = [part.index(t) for t in ("Long Wait", "Short Wait", "Undated Person", "Plumber Undated")]
            self.assertEqual(order, sorted(order))
        self.assertNotIn("<h3>", html)
        self.assertNotIn("---", plain)

    # 3
    def test_manager_without_address_gets_draft_without_to_and_summary_warns(self):
        result = make_result({"Pat Kim": [make_item(make_row(2, "Ann Bell", "Pat Kim"))]})
        _, summary = self.run_outputs(result)
        msg, _, _ = parse(self.out / "email-pat-kim.eml")
        self.assertIsNone(msg["To"])
        self.assertIn('<span class="nm">Pat Kim</span><span class="ct">1</span>'
                      '<span class="warn">No email address on file; add one to the settings file</span>', summary)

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
    def test_also_applying_only_when_present_and_no_score(self):
        result = make_result({"Dana Wu": [
            make_item(make_row(2, "Ann Bell", "Dana Wu", score=87), also=["Driver (Interview Requested)"]),
            make_item(make_row(3, "Bo Chan", "Dana Wu")),
        ]})
        self.run_outputs(result)
        _, plain, html = parse(self.out / "email-dana-wu.eml")
        self.assertIn("Also applying for: Driver (Interview Requested)", plain)
        self.assertIn("Driver (Interview Requested)", html)
        self.assertEqual(plain.count("Also applying for:"), 1)
        self.assertEqual(html.count("Also applying for:"), 1)
        # prompt 12b: the list has the brief's five columns; the score stays on the summary page
        self.assertNotIn("87", plain + html)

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
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assert_only_our_script(summary)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", summary)

    def test_script_in_source_name_and_issue_is_escaped(self):
        result = make_result({}, issues=[Issue(3, "bad_date", "<b>bad</b> date")])
        write_outputs(result, [], [], self.out, {}, "<script>x</script>.csv")
        summary = (self.out / "summary.html").read_text(encoding="utf-8")
        self.assert_only_our_script(summary)
        self.assertIn("Made from &lt;script&gt;x&lt;/script&gt;.csv", summary)
        self.assertNotIn("<b>bad</b>", summary)
        self.assertIn("&lt;b&gt;bad&lt;/b&gt; date", summary)

    # 7
    def test_slug_collision_gives_two_files(self):
        result = make_result({
            "Dana Wu": [make_item(make_row(2, "Ann Bell", "Dana Wu"))],
            "Dana-Wu": [make_item(make_row(3, "Bo Chan", "Dana-Wu"))],
        })
        paths, _ = self.run_outputs(result)
        self.assertEqual([p.name for p in paths[1:]], ["email-dana-wu.eml", "email-dana-wu-2.eml",
                                                        "list-dana-wu.html", "list-dana-wu-2.html"])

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
        self.assertIn('<section class="view" id="stuck"><div class="title"><h1>Nobody is stuck this week</h1>', summary)
        self.assertIn('<p class="lede">The one candidate in export.csv is not stuck as of 30 Nov 2026. No email drafts '
                      "were written, because there is nothing to chase.</p>", summary)
        self.assertEqual(tip_text(summary, "else"), "The file has 1 row. Every row is on the stuck list or in one of "
                                                    "these groups.")
        self.assertNotIn('<table class="list"', summary)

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
        others = section(summary, "else")
        self.assertIn('<h1>Not stuck<span class="c">7</span></h1>', others)
        # prompt 12: the long paragraph that counted every group (zeros included) and the coloured bar are gone;
        # the row total and where every row is sit behind the title's info icon
        self.assertEqual(tip_text(others, "else"), f"The file has {len(rows)} rows. Every row is on the stuck list or "
                                                   "in one of these groups.")
        self.assertNotIn("filebar", others)
        self.assertNotIn("rows in the file", others)
        folds = dict(re.findall(r'<h2 class="gh">([^<]+)<span class="n">(\d+)</span></h2>', others))
        self.assertEqual(folds, {"On track": "2", "Finished": "1", "Exact copy": "1", "Older row replaced": "1",
                                 "No status date": "1", "Future date": "1"})
        # the tabs the script shows carry the same names and counts
        tabs = dict(re.findall(r'<button type="button" class="tab" data-g="[^"]+" aria-pressed="false">([^<]+)'
                               r'<span class="k">(\d+)</span></button>', others))
        self.assertEqual(tabs, folds)
        self.assertEqual(sum(int(n) for n in folds.values()) + 4, len(rows))
        self.assertEqual(len(list_rows(summary)), 4)
        self.assertNotIn("Stuck", others)

    def test_row_without_disposition_is_counted_and_flagged(self):
        result = make_result({})
        _, summary = self.run_outputs(result, rows=[make_row(2, "Ann Bell", "Dana Wu")])
        self.assertIn('<p class="warn">1 rows were given no decision by the tool.', summary)
        # one group: a plain heading with its reason behind an info icon, no lone tab
        self.assertIn('<h2 class="gh">No decision<span class="n">1</span>'
                      + info("g0", "No decision", "")[0] + "</h2>", summary)
        self.assertNotIn('id="etabs"', summary)

    def test_every_issue_shown_grouped_with_line(self):
        reader_issues = [Issue(None, "missing_column", "No score column.")] + [
            Issue(n, "blank_date", f"Person {n} has no status date.") for n in range(2, 32)
        ]
        result = make_result({}, issues=[Issue(7, "status_conflict", "Two statuses for Rosa.")])
        _, summary = self.run_outputs(result, reader_issues=reader_issues)
        problems = section(summary, "problems")
        self.assertIn('<h1>Data problems<span class="c">32</span></h1>', problems)
        self.assertIn('<h2 class="gh">Candidates with no status date<span class="n">30</span></h2>', problems)
        for n in range(2, 32):
            self.assertIn(f'<tr><td class="r">Row {n}</td><td>Person {n} has no status date.</td></tr>', problems)
        self.assertIn('<tr><td class="r">Whole file</td><td>No score column.</td></tr>', problems)
        self.assertIn('<tr><td class="r">Row 7</td><td>Two statuses for Rosa.</td></tr>', problems)

    def test_summary_lists_unassigned_and_each_manager(self):
        _, summary = self.run_outputs(self.two_managers())
        self.assertEqual(list_rows(summary), [("2", "Dana Wu", "Kai Lopez"), ("3", "Dana Wu", "Ann Bell"),
                                              ("5", "", "Omar Hale"), ("4", "Mike Torres", "Lena Lee")])
        self.assert_only_our_script(summary)
        self.assertIsNone(re.search(r"src=\"(https?:)?//", summary))  # nothing loaded from the network
        # the only outside address is the Gmail link, opened in a new tab only when she clicks it
        self.assertEqual({h.split("?")[0] for h in re.findall(r"href=\"((?:https?:)?//[^\"]*)", summary)},
                         {"https://mail.google.com/mail/"})
        self.assertNotIn("@import", summary)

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


class AttributeCollector(HTMLParser):
    """Every start tag's attributes, decoded, to prove escaped values read back exactly."""

    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


class SummaryPageTests(OutputTests):
    """Prompt 10: the summary page is one list of every stuck candidate, longest stuck first."""

    def page(self, result, rows=None, config=None, links=None, **kwargs):
        rows = rows if rows is not None else rows_of(result)
        return render_summary(result, [], rows, config if config is not None else self.config, "export.csv",
                              links if links is not None else {}, **kwargs)

    def test_check_another_file_is_in_the_menu_of_the_web_page_only(self):
        web_page = self.page(self.two_managers(), web=True)
        nav = web_page.split('<nav class="nav"')[1].split("</nav>")[0]
        # prompt 12: a button under the file name and date, and the only place it appears
        self.assertIn('As of 30 Nov 2026</p><a class="btn back" href="/">Check another file</a><a class="n" '
                      'href="#stuck">', nav)
        self.assertEqual(web_page.count("Check another file"), 1)
        written = self.page(self.two_managers())
        self.assertNotIn("Check another file", written)  # the written page has no upload page to go back to

    # prompt 11 (was "the header comes first"): a left menu with live counts, then the four screens
    def test_left_menu_links_each_screen_with_its_count(self):
        issues = [Issue(n, "blank_date", f"Person {n} has no status date.") for n in range(20, 23)]
        extra = [make_row(9, "On Time", "Dana Wu")]
        result = make_result(self.two_managers().by_manager, extra_dispositions={9: "on_track"})
        _, summary = self.run_outputs(result, rows=rows_of(result, extra), reader_issues=issues)
        self.assertIn(
            '<div class="app"><nav class="nav" aria-label="Screens"><p class="brand">Stuck candidates</p>'
            # prompt 12: the file, then "As of" (the date checked for, not a week); no "Settings" label, and
            # nothing after Rules
            '<p class="wk">export.csv<br>As of 30 Nov 2026</p>'
            '<a class="n" href="#stuck">Stuck<span class="ct">4</span></a>'
            '<a class="n" href="#problems">Data problems<span class="ct">3</span></a>'
            '<a class="n" href="#else">Not stuck<span class="ct">1</span></a>'
            '<a class="n" href="#rules">Rules</a></nav><main>', summary)
        self.assertNotIn("Week of", summary)
        self.assertNotIn("Nothing has been sent", summary)
        # each count is the screen's own
        self.assertIn('<h1>Stuck candidates<span class="c">4</span></h1>', section(summary, "stuck"))
        self.assertIn('<h1>Data problems<span class="c">3</span></h1>', section(summary, "problems"))
        self.assertIn('<h1>Not stuck<span class="c">1</span></h1>', section(summary, "else"))
        self.assertIn("<h1>Rules</h1>", section(summary, "rules"))
        self.assertIn("<title>Stuck candidates, week of 30 Nov 2026</title>", summary)
        self.assertIn('<meta name="generator" content="stuck-candidates">', summary)

    # was "steps with zero count are left out": a count of one reads in the singular, a zero is shown as 0
    def test_one_problem_is_singular_and_no_manager_number_shows_zero(self):
        result = make_result({"Dana Wu": [make_item(make_row(2, "Ann Bell", "Dana Wu"))]})
        page = render_summary(result, [Issue(2, "bad_score", "Bad score.")], rows_of(result), self.config,
                              "export.csv", {})
        self.assertIn('<a class="n" href="#problems">Data problems<span class="ct">1</span></a>', page)
        self.assertIn('<span class="v">0</span>with no hiring manager', page)
        self.assertNotIn('id="nomgrlede"', page)

    # prompt 12: three cards; the stuck count is in the title and the menu already
    def test_three_summary_numbers(self):
        page = self.page(self.two_managers())
        self.assertEqual(section(page, "stuck").count("<li><button"), 3)
        self.assertIn(
            '<ul class="sum" aria-label="Summary. Each number filters the list.">'
            '<li><button type="button" data-q="longest" aria-pressed="false"><span class="v">20<small> days</small>'
            '</span>longest wait</button></li>'
            '<li><button type="button" data-q="b3" data-label="Waiting 15 days or more" aria-pressed="false">'
            '<span class="v">1</span>waiting 15 days or more</button></li>'
            '<li><button type="button" data-q="nomgr" aria-pressed="false"><span class="v">1</span>'
            "with no hiring manager</button></li></ul>",
            page,
        )

    def test_longest_wait_says_none_when_every_date_is_missing(self):
        result = make_result({"Dana Wu": [make_item(make_row(2, "Ann Bell", "Dana Wu"), days=None)]})
        self.assertIn('<span class="v">None</span>longest wait', self.page(result))

    def test_one_list_longest_stuck_first_whatever_the_manager(self):
        result = make_result({
            "Dana Wu": [make_item(make_row(2, "Ann Bell", "Dana Wu"), days=9),
                        make_item(make_row(3, "Undated", "Dana Wu"), days=None)],
            "Mike Torres": [make_item(make_row(4, "Bo Chan", "Mike Torres"), days=30),
                            make_item(make_row(5, "Al Ash", "Mike Torres"), days=9)],
            "": [make_item(make_row(6, "No Boss", ""), days=12)],
        })
        page = self.page(result)
        self.assertEqual(page.count('<table class="list"'), 1)
        self.assertEqual([name for _, _, name in list_rows(page)], ["Bo Chan", "No Boss", "Al Ash", "Ann Bell",
                                                                     "Undated"])
        self.assertIn('data-days="-1"', page)
        self.assertIn('<span class="days">?</span><span class="sev">No date</span>', page)

    def test_no_manager_row_is_in_the_list_with_assign_first(self):
        page = self.page(self.two_managers())
        row = page.split('data-id="5"')[1].split("</tbody>")[0]
        self.assertIn('<td class="mg"><span class="cl" title="No hiring manager">None</span></td>', row)
        self.assertIn('<span class="cl nx" title="Assign a hiring manager first">Assign a hiring manager first</span>',
                      row)
        self.assertIn("<div><dt>Then</dt><dd>Follow up on the offer</dd></div>", row)
        self.assertIn('<option value="">No hiring manager (1)</option>', page)

    def test_every_candidate_has_a_details_row_in_the_page(self):
        result = make_result({"Dana Wu": [
            make_item(make_row(2, "Ann Bell", "Dana Wu", score=87), also=["Driver (Interview Requested)"]),
            make_item(dataclasses.replace(make_row(3, "Bo Chan", "Dana Wu", email_addr=""), status_date=None,
                                          raw_date="soon"), days=None),
            make_item(dataclasses.replace(make_row(4, "Cy Dee", "Dana Wu"), status_date=None, raw_date=""), days=None),
        ]})
        page = self.page(result)
        self.assertEqual(page.count('<tr class="dt"><td></td><td colspan="8"><dl>'), 3)
        self.assertIn("<div><dt>Email</dt><dd>ann.bell@example.com</dd></div><div><dt>Assessment score</dt>"
                      "<dd>87</dd></div><div><dt>Status date</dt><dd>1 Nov 2026</dd></div><div><dt>Spreadsheet row"
                      "</dt><dd>2</dd></div><div><dt>Also applying for</dt><dd>Driver (Interview Requested)</dd></div>",
                      page)
        self.assertIn('<span class="oth">+1 other job</span>', page)
        self.assertIn("<dt>Email</dt><dd>None on file</dd>", page)
        self.assertIn("<dt>Status date</dt><dd>Unreadable: soon</dd>", page)
        self.assertIn("<dt>Status date</dt><dd>Missing</dd>", page)
        # without the script the details rows show: only the script's own class hides them
        self.assertIn(".js tr.dt{display:none}", page)

    def test_severity_bands_follow_the_general_limit(self):
        def bands(config, days):
            result = make_result({"Dana Wu": [make_item(make_row(2 + n, f"P {d}", "Dana Wu"), days=d)
                                              for n, d in enumerate(days)]})
            page = self.page(result, config=config)
            return re.findall(r'<span class="days">([^<]*)</span><span class="sev">([^<]*)</span>', page)

        self.assertEqual(bands({**self.config, "default_min_days": 8}, [15, 14, 8, 7, None]),
                         [("15", "Very late"), ("14", "Late"), ("8", "Late"), ("7", "Due"), ("?", "No date")])
        self.assertEqual(bands({**self.config, "default_min_days": 5}, [9, 8, 5, 4]),
                         [("9", "Very late"), ("8", "Late"), ("5", "Late"), ("4", "Due")])

    def test_drafts_line_links_each_draft_and_counts_applications(self):
        result = make_result({"Dana Wu": [
            make_item(make_row(2, "Ann Bell", "Dana Wu", job="Plumber")),
            make_item(make_row(3, "Ann Bell", "Dana Wu", job="Driver")),
            make_item(make_row(4, "Bo Chan", "Dana Wu")),
        ]})
        page = self.page(result, links={"Dana Wu": "email-dana-wu.eml"})
        self.assertIn('<span class="nm">Dana Wu</span><span class="ct">3 applications from 2 candidates</span>'
                      '<a class="btn cta" href="email-dana-wu.eml">Download draft</a>', page)
        page = self.page(result, links={"Dana Wu": "data:message/rfc822;base64,AAAA"})
        self.assertIn('<a class="btn cta" href="data:message/rfc822;base64,AAAA" download="email-dana-wu.eml">',
                      page)

    def test_manager_without_a_link_says_draft_not_included(self):
        page = self.page(self.two_managers(), links={"Dana Wu": "email-dana-wu.eml"})
        self.assertIn('<span class="nm">Mike Torres</span><span class="ct">1</span>'
                      '<span class="ct">Draft not included</span><details class="more">', page)
        self.assertEqual(page.count(">Download draft</a>"), 1)
        self.assertEqual(page.count(">Write in Gmail</button>"), 1)  # neither button without the draft
        self.assertEqual(page.count('class="gmbox"'), 1)
        self.assertEqual(page.count('<textarea class="gmtext"'), 1)

    def test_only_unassigned_stuck_says_no_drafts(self):
        result = make_result({"": [make_item(make_row(2, "Ann Bell", ""))]})
        self.assertIn("No drafts were written, because no stuck candidate has a hiring manager.", self.page(result))

    def test_nobody_stuck_page(self):
        rows = [make_row(2, "Amy", "Dana Wu", status="New candidate"), make_row(3, "Ben", "Dana Wu", status="Rejected")]
        result = make_result({}, extra_dispositions={2: "on_track", 3: "closed"})
        config = {**load_config(None), **self.config}
        paths, summary = self.run_outputs(result, rows=rows, config=config)
        self.assertEqual(paths, [self.out / "summary.html"])
        button, tip = info("stuck", "stuck candidates", 'A candidate is stuck after 3 or more days at Assessment '
                           "Completed or Interview Requested, or 8 or more days in any other stage. "
                           '<a href="#rules">See or change the rules</a>')
        self.assertIn(
            f'<section class="view" id="stuck"><div class="title"><h1>Nobody is stuck this week</h1>{button}</div>{tip}'
            '<p class="lede">None of the 2 candidates in export.csv is stuck as of 30 Nov 2026. No email drafts were '
            'written, because there is nothing to chase.</p></section><section class="view" id="problems">', summary)
        self.assertIn('<h1>Data problems<span class="c">0</span></h1><p class="lede">None found.</p>', summary)
        self.assertIn('<tr><td class="r">Row 2</td><td>Amy</td><td>Plumber</td><td>New candidate</td>'
                      "<td>29 days</td><td>Dana Wu</td></tr>", summary)
        self.assertIn('<h2 class="gh">Finished<span class="n">1</span></h2>', summary)
        self.assertIn('<a class="n" href="#stuck">Stuck<span class="ct">0</span></a>', summary)
        for absent in ('<table class="list"', '<ul class="sum"', '<div class="drafts">'):
            self.assertNotIn(absent, summary)

    def test_quotes_in_values_do_not_break_attributes(self):
        manager, name, job = "Dana \"D\" O'Hara", "Ann \"Q\" O'Neil <x>", "Plumber \"night\" & 'day'"
        result = make_result({manager: [make_item(make_row(2, name, manager, job=job, email_addr="a@example.com",
                                                           status="Offer \"Sent\""))]})
        page = self.page(result, links={manager: "email-dana.eml"})
        self.assertNotIn(name, page)
        self.assertIn("Ann &quot;Q&quot; O&#x27;Neil &lt;x&gt;", page)
        parser = AttributeCollector()
        parser.feed(page)
        attrs = [a for _, a in parser.tags]
        self.assertIn({"class": "c b2", "data-id": "2", "data-mgr": manager, "data-stage": 'Offer "Sent"',
                       "data-band": "b2", "data-days": "10", "data-score": "", "data-name": name.lower()}, attrs)
        for expected in ({"class": "nm", "title": name}, {"class": "sub one", "title": job},
                         {"type": "checkbox", "class": "sel", "aria-label": f"Select {name}"},
                         {"type": "button", "class": "x", "aria-expanded": "false", "aria-label": f"Details for {name}"},
                         {"type": "button", "class": "copym", "data-m": manager},
                         {"aria-label": f"More for {manager}"}, {"value": manager}, {"value": 'Offer "Sent"'}):
            self.assertIn(expected, attrs)
        self.assert_only_our_script(page)

    def test_rows_past_the_first_hundred_are_in_the_page_for_show_more(self):
        self.assertEqual(PAGE_SIZE, 100)
        items = [make_item(make_row(n, f"Person {n:03}", "Dana Wu"), days=1000 - n) for n in range(2, 152)]
        page = self.page(make_result({"Dana Wu": items}))
        names = [name for _, _, name in list_rows(page)]
        self.assertEqual(names, [f"Person {n:03}" for n in range(2, 152)])  # all 150, longest first
        self.assertIn('<div id="morebox" class="hide"><button type="button" class="btn q" id="morebtn">'
                      "Show 100 more</button></div>", page)
        self.assertIn("limit=100,PAGE=100", SUMMARY_SCRIPT)  # the script shows 100, then 100 more per click
        self.assertIn("var vis=ok&&shown<limit", SUMMARY_SCRIPT)

    def test_list_limit_keeps_the_longest_and_the_numbers_true(self):
        items = [make_item(make_row(n, f"Person {n}", "Dana Wu"), days=100 - n) for n in range(2, 12)]
        page = self.page(make_result({"Dana Wu": items}), list_limit=3)
        self.assertEqual([name for _, _, name in list_rows(page)], ["Person 2", "Person 3", "Person 4"])
        self.assertIn('<h1>Stuck candidates<span class="c">10</span></h1>', page)
        self.assertIn('<option value="Dana Wu">Dana Wu (10)</option>', page)

    def test_every_outcome_has_plain_words_on_page_and_in_terminal(self):
        self.assertEqual(set(OUTCOME_WORDS), set(DISPOSITIONS))
        rows = [make_row(n, f"Person {chr(64 + n)}", "Dana Wu") for n in range(2, 10)]
        result = make_result({"Dana Wu": [make_item(rows[0])]},
                             extra_dispositions=dict(zip(range(3, 10), DISPOSITIONS[1:])))
        _, summary = self.run_outputs(result, rows=rows)
        terminal = format_result(result)
        for page in (visible(summary), terminal):  # what a person reads, not the script or attributes
            for word in ("superseded", "closed", "disposition"):
                self.assertNotIn(word, page.lower())
        for disposition, words in OUTCOME_WORDS.items():
            label = words[0].upper() + words[1:]
            if disposition != "stuck":  # the page: a short name and a one-sentence reason per group
                name, reason = ELSE_GROUPS[disposition]
                # prompt 12: the reason moved behind an info icon beside the group's tab
                self.assertRegex(summary, f'<h2 class="gh">{name}<span class="n">1</span></h2>'
                                          f'<span class="tip" id="i-g\\d">{re.escape(html.escape(reason))}</span>')
            self.assertIn(f"  {label}: 1", terminal)

    def test_left_out_lists_name_each_candidate(self):
        rows = [
            make_row(2, "Ann Bell", "Dana Wu", job="Plumber", status="Rejected"),
            make_row(3, "<b>Bo</b> Chan", "Dana Wu", job="", status=""),
        ] + [make_row(n, f"Person {n}", "Dana Wu", job="Driver") for n in range(4, 15)]
        dispositions = {2: "closed", 3: "no_status", **{n: "no_date" for n in range(4, 15)}}
        _, summary = self.run_outputs(make_result({}, extra_dispositions=dispositions), rows=rows)
        others = section(summary, "else")
        head = ("<thead><tr><th>Row</th><th>Candidate</th><th>Role</th><th>Stage</th><th>In that stage</th>"
                "<th>Hiring manager</th></tr></thead>")
        self.assertIn('<div class="grp" data-g="0"><h2 class="gh">Finished<span class="n">1</span></h2>'
                      '<span class="tip" id="i-g0">Their stage is a finished stage in the rules (for example Rejected), '
                      f'so nobody needs chasing.</span><table class="p">{head}<tbody><tr><td class="r">Row 2</td><td>Ann Bell</td>'
                      "<td>Plumber</td><td>Rejected</td><td>29 days</td><td>Dana Wu</td></tr></tbody></table></div>",
                      others)
        self.assertIn('<tr><td class="r">Row 3</td><td>&lt;b&gt;Bo&lt;/b&gt; Chan</td><td>No job title</td>'
                      "<td>No status</td>", others)
        # 11 entries: all in the page, in their group (one tab)
        self.assertTrue(fold(others, "No status date").startswith("11</span>"))
        for n in range(4, 15):
            self.assertIn(f'<tr><td class="r">Row {n}</td><td>Person {n}</td><td>Driver</td><td>Offer Sent</td>',
                          others)

    def test_on_track_candidates_are_named_with_days_waited(self):
        rows = [make_row(n, f"Person {n}", "Dana Wu", job="Driver", status="New candidate") for n in range(2, 13)]
        result = make_result({}, extra_dispositions={r.line: "on_track" for r in rows})
        _, summary = self.run_outputs(result, rows=rows)
        on_track = fold(summary, "On track")
        self.assertTrue(on_track.startswith("11</span>"))
        self.assertIn('<tr><td class="r">Row 2</td><td>Person 2</td><td>Driver</td><td>New candidate</td>'
                      "<td>29 days</td><td>Dana Wu</td></tr>", on_track)  # make_row dates are 1 Nov; AS_OF is 30 Nov
        self.assertEqual(on_track.count("<tr><td"), 11)

    def test_one_day_is_singular(self):
        row = dataclasses.replace(make_row(2, "Ann Bell", "Dana Wu"), status_date=date(2026, 11, 29))
        _, summary = self.run_outputs(make_result({}, extra_dispositions={2: "on_track"}), rows=[row])
        self.assertIn("<td>1 day</td>", summary)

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
        roll_up = ("<ul><li>Electrician: 3 candidates have no hiring manager (2 of them stuck)</li>"
                   "<li>Welder: 1 candidate has no hiring manager (not stuck)</li></ul>")
        # always under data problems, and as the list's lede when the "no hiring manager" filter is on
        self.assertIn(f'<h2 class="gh">Candidates with no hiring manager, by job</h2>{roll_up}</div>',
                      section(summary, "problems"))
        self.assertIn(f'<div class="lede hide" id="nomgrlede">{roll_up}</div><table class="list"', summary)
        self.assertIn("nl.classList.toggle('hide',fm.value!=='')", SUMMARY_SCRIPT)

    def test_no_hiring_manager_none_stuck(self):
        rows = [make_row(2, "Ann Bell", "", job="Electrician"), make_row(3, "Bo Chan", "", job="Electrician")]
        result = make_result({}, extra_dispositions={2: "on_track", 3: "on_track"})
        _, summary = self.run_outputs(result, rows=rows)
        problems = section(summary, "problems")
        self.assertIn("Electrician: 2 candidates have no hiring manager (none of them stuck)", problems)
        self.assertIn("None of them is stuck.", problems)

    def test_data_problems_say_spreadsheet_row(self):
        _, summary = self.run_outputs(make_result({}), reader_issues=[Issue(4, "blank_date", "No date.")])
        self.assertIn('<tr><td class="r">Row 4</td><td>No date.</td></tr>', section(summary, "problems"))
        self.assertNotIn("Line", summary)

    # prompt 11: the Rules screen is a form she can change; the written page cannot apply it, only save a settings file
    def test_rules_table_comes_from_settings(self):
        config = {**load_config(None), **self.config}
        _, summary = self.run_outputs(self.two_managers(), config=config)
        rules = section(summary, "rules")
        # prompt 12: the two headings that need it carry an info icon
        fin, no_date = (info("fin", "finished stages", "Candidates in a finished stage are never chased."),
                        info("nd", "listing with no date", "List candidates in this stage even when the spreadsheet "
                                                           "has no status date for them."))
        self.assertIn(f"<thead><tr><th>Stage</th><th>Stuck after</th><th>Finished stage{''.join(fin)}</th>"
                      f"<th>List even with no date{''.join(no_date)}</th><th>Next step shown to the hiring manager</th>"
                      "</tr></thead>", rules)
        settings, rows, other = rules_form(summary)
        self.assertEqual(settings, config)  # the whole settings, for the downloaded file
        self.assertEqual([r["status"] for r in rows], [s["status"] for s in config["stages"]])
        first = rows[0]
        self.assertEqual((first["status"], first["days"], first["finished"], first["no_date"], first["action"]),
                         ("New candidate", 8, False, False, "Review the application and send the assessment"))
        assessed = next(r for r in rows if r["status"] == "Assessment Completed")
        self.assertEqual((assessed["days"], assessed["no_date"], assessed["action"]), (3, True, "Call the candidate"))
        rejected = next(r for r in rows if r["status"] == "Rejected")
        self.assertEqual((rejected["finished"], rejected["days_disabled"], rejected["days"], rejected["action"]),
                         (True, True, 8, "Review and move forward or close out"))
        self.assertIn('<tr data-status="Rejected"', rules)
        self.assertRegex(rules, r'<tr data-status="Rejected"[^>]* class="fin">')
        self.assertEqual(other, 8)
        self.assertIn("<th scope=\"row\">Any other stage", rules)
        # switches are real checkboxes, each with its own words for a screen reader
        self.assertIn('<label class="sw"><input type="checkbox" class="fn" checked><span class="tk" aria-hidden="true">'
                      '</span><span class="sr">Rejected is a finished stage</span></label>', rules)
        self.assertIn('<span class="sr">List Assessment Completed even with no date</span>', rules)
        self.assertIn('aria-label="Days before New candidate counts as stuck"', rules)
        # the written page: no Apply; the bar's main button saves a settings file, and it says the page will not change
        self.assertIn('data-web="0"', rules)
        self.assertNotIn('id="rapply"', rules)
        self.assertIn('<button type="button" class="btn q" id="rundo">Discard changes</button>'
                      '<button type="button" class="btn t" id="rsave">Download settings file</button></div>', rules)
        self.assertIn("This page is a file on your computer: it will not change until the tool is run again.", rules)
        self.assertIn("<code>python3 stuck.py your-export.csv --config stuck-settings.json</code>", rules)
        # the two paragraphs moved behind the title's info icon (no "kept in this browser": a file cannot keep them)
        self.assertEqual(tip_text(rules, "rules"), "How long a candidate can sit in each stage before they count as "
                         "stuck. Days are counted from the status date to the date the check was run for. The export "
                         "has no job ID, so two openings with the same title and hiring manager are treated as one.")
        self.assertNotIn('<p class="lede">', rules)
        self.assertEqual(rules.count("<tr"), len(config["stages"]) + 2)  # header, each stage, general rule
        self.assertTrue(summary.rstrip().endswith("</script></body></html>"))

    def test_rules_screen_offers_the_original_rules_and_saves_a_working_settings_file(self):
        defaults = {**load_config(None), **self.config}
        config = apply_rules(defaults, {"stages": [{"status": "New candidate", "min_days": 2},
                                                   {"status": "Offer Sent", "closed": True},
                                                   {"status": "Trial Shift", "min_days": 4, "closed": False,
                                                    "flag_without_date": True, "action": "Book it"}],
                                        "default_min_days": 9})
        page = self.page(self.two_managers(), config=config, defaults=defaults, web=True)
        settings, rows, other = rules_form(page)
        self.assertEqual(settings, defaults)
        self.assertEqual(other, 9)
        by = {r["status"]: r for r in rows}
        self.assertEqual((by["New candidate"]["days"], by["New candidate"]["original"]["d"]), (2, 8))
        self.assertEqual((by["Offer Sent"]["finished"], by["Offer Sent"]["original"]["c"]), (True, False))
        self.assertEqual(by["Offer Sent"]["reason"], next(s["reason"] for s in defaults["stages"]
                                                          if s["status"] == "Offer Sent"))
        self.assertIsNone(by["Trial Shift"]["original"])  # not in the original rules: hidden by "Back to the original"
        self.assertEqual(by["Trial Shift"]["reason"], open_reason("Trial Shift"))
        # the web version: Apply, a live count against the number stuck now, and the buttons she needs
        rules = section(page, "rules")
        self.assertIn('data-web="1" data-stuck="4"', rules)  # two_managers() has 4 stuck
        for button in ('id="rorig">Back to the original rules', 'id="rundo">Discard changes',
                       'id="rdown">Download settings file', 'id="rapply">Apply rules'):
            self.assertIn(button, rules)
        self.assertIn("will be used the next time you upload a file.", SUMMARY_SCRIPT)
        self.assertTrue(tip_text(rules, "rules").endswith(
            " Rules you apply are kept in this browser and used for every file you check from it; the settings file "
            "carries them to another computer."))
        # the file the page saves loads like any settings file and gives the same rules
        path = Path(self._tmp.name) / "stuck-settings.json"
        path.write_text(json.dumps(settings_file(page)), encoding="utf-8")
        self.assertEqual(rules_of(load_config(str(path))), rules_of(config))

    def test_rules_screen_escapes_what_it_shows(self):
        config = {**load_config(None), **self.config}
        config = apply_rules(config, {"stages": [{"status": 'Odd "<b>" Stage', "min_days": 3, "closed": False,
                                                  "flag_without_date": False, "action": "Say </script> & go"}]})
        page = self.page(self.two_managers(), config=config)
        self.assertNotIn("<b>\" Stage", page)
        self.assertNotIn("Say </script>", page)
        self.assertEqual(page.count("<script"), 1)
        row = rules_form(page)[1][-1]
        self.assertEqual((row["status"], row["action"]), ('Odd "<b>" Stage', "Say </script> & go"))

    def test_rules_and_definition_follow_a_changed_settings_file(self):
        settings = json.loads((Path(__file__).resolve().parents[2] / "config" / "default.json").read_text())
        settings["default_min_days"] = 10
        settings["stages"] = [
            {"status": "Phone Screen", "min_days": 1, "reason": "r", "action": "Ring them"},
            {"status": "Trial Shift", "min_days": 4, "reason": "r", "action": "Book it", "flag_without_date": True},
            {"status": "Offer Sent", "min_days": 4, "reason": "r", "action": "Chase it"},
            {"status": "Reference Check", "min_days": 10, "reason": "r", "action": "Call referees"},
            {"status": "Rejected", "closed": True},
        ]
        path = Path(self._tmp.name) / "acme.json"
        path.write_text(json.dumps(settings), encoding="utf-8")
        config = load_config(str(path))
        page = self.page(self.two_managers(), config=config)
        self.assertEqual(tip_text(page, "stuck"), 'A candidate is stuck after 1 or more days at Phone Screen, 4 or more '
                         'days at Trial Shift or Offer Sent, or 10 or more days in any other stage. <a href="#rules">See '
                         "or change the rules</a>")
        rules = section(page, "rules")
        _, rows, other = rules_form(page)
        self.assertEqual([(r["status"], r["days"], r["no_date"], r["action"]) for r in rows if not r["finished"]],
                         [("Phone Screen", 1, False, "Ring them"), ("Trial Shift", 4, True, "Book it"),
                          ("Offer Sent", 4, False, "Chase it"), ("Reference Check", 10, False, "Call referees")])
        self.assertEqual(other, 10)
        self.assertEqual(rules.count("<tr"), 7)
        self.assertNotIn("New candidate", rules)
        # the bands follow too: very late from 19 days (2 x 10 - 1), late from 10
        self.assertIn('data-label="Waiting 19 days or more"', page)
        self.assertIn('<span class="days">20</span><span class="sev">Very late</span>', page)
        self.assertIn('<span class="days">12</span><span class="sev">Late</span>', page)
        self.assertIn('<span class="days">9</span><span class="sev">Due</span>', page)

    def test_long_data_problem_groups_keep_every_entry(self):
        issues = [Issue(n, "blank_date", f"Person {n} has no status date.") for n in range(2, 23)]  # 21
        issues += [Issue(n, "bad_score", f"Person {n} has a bad score.") for n in range(2, 22)]    # 20
        _, summary = self.run_outputs(make_result({}), reader_issues=issues)
        problems = section(summary, "problems")
        self.assertIn('<h2 class="gh">Candidates with no status date<span class="n">21</span></h2>', problems)
        self.assertIn('<h2 class="gh">Candidates whose assessment score is not a whole number<span class="n">20</span>'
                      "</h2>", problems)
        for issue in issues:
            self.assertIn(f'<tr><td class="r">Row {issue.line}</td><td>{issue.message}</td></tr>', problems)


class ScreensTests(OutputTests):
    """Prompt 11: a left menu and four screens (stuck, data problems, everyone else, rules), and a score filter."""

    SAMPLE = Path(__file__).resolve().parents[3] / "data" / "sample_export.csv"

    def sample(self):
        from tests.support.pipeline_check import run_pipeline
        return run_pipeline(self.SAMPLE, self.out)

    def test_without_script_every_screen_shows_in_order_and_the_menu_jumps_to_it(self):
        page = self.sample().summary
        marks = ['<nav class="nav"', "<main>", '<section class="view" id="stuck">', '<section class="view" id="problems">',
                 '<section class="view" id="else">', '<section class="view" id="rules">', "<footer>", "</main>"]
        self.assertEqual([page.count(m) for m in marks], [1] * len(marks))
        self.assertEqual([page.index(m) for m in marks], sorted(page.index(m) for m in marks))
        for key in ("stuck", "problems", "else", "rules"):  # each menu link is the id of its screen
            self.assertIn(f'<a class="n" href="#{key}">', page)
        # only the script's own class hides screens; it shows the one named after the # in the address
        self.assertIn(".js .view{display:none} .js .view.on{display:block}", SUMMARY_CSS)
        self.assertIn("var v=location.hash.slice(1);if(!views.some(function(s){return s.id===v}))v='stuck';", SUMMARY_SCRIPT)
        self.assertIn("window.addEventListener('hashchange',function(){tipHide();show()});", SUMMARY_SCRIPT)
        # the filter bar is part of the stuck screen, so it cannot stay on screen over the others
        self.assertIn('<div class="ctl" id="ctl" hidden>', section(page, "stuck"))

    def test_sample_menu_counts(self):
        run = self.sample()
        self.assertEqual(len(run.issues), 18)
        for key, label, n in (("stuck", "Stuck", 23), ("problems", "Data problems", 18), ("else", "Not stuck", 24)):
            self.assertIn(f'<a class="n" href="#{key}">{label}<span class="ct">{n}</span></a>', run.summary)

    def test_score_column_after_days_with_a_labelled_dash_for_no_score(self):
        page = render_summary(make_result({"Dana Wu": [
            make_item(make_row(2, "Ann Bell", "Dana Wu", score=87), days=12),
            make_item(make_row(3, "Bo Chan", "Dana Wu"), days=10),
            make_item(make_row(4, "Cy Dee", "Dana Wu", score=0), days=9),
        ]}), [], [], self.config, "export.csv", {})
        self.assertIn('<th class="c5 num">Days stuck</th><th class="c9 num">Score</th><th class="c6">Hiring manager</th>',
                      page)
        cells = re.findall(r'data-id="(\d+)"[^>]*data-score="([^"]*)".*?<td class="num sc">(.*?)</td>', page)
        self.assertEqual(cells, [("2", "87", "87"), ("3", "", '<span title="No score" aria-hidden="true">&ndash;</span>'
                                                         '<span class="sr">No score</span>'), ("4", "0", "0")])
        self.assertIn('</span><span class="sev">Late</span></td><td class="num sc">87</td><td class="mg">', page)

    def test_score_filter_and_highest_score_sort(self):
        page = render_summary(self.two_managers(), [], [], self.config, "export.csv", {})
        self.assertIn('<label class="sr" for="fsc">Assessment score</label><select id="fsc" class="f2">'
                      '<option value="*">Any score</option><option value="80">Score 80 and above</option>'
                      '<option value="60">Score 60 to 79</option><option value="lo">Score below 60</option>'
                      '<option value="none">No score</option></select>', page)
        self.assertIn('<option value="daysasc">Shortest stuck first</option><option value="score">Highest score first'
                      "</option>", page)
        # the bands match the options; a removable chip names the filter like the others
        self.assertIn("k==='none'?t==='':t!==''&&(k==='80'?n>=80:k==='60'?n>=60&&n<80:n<60)", SUMMARY_SCRIPT)
        self.assertIn("chip(fsc.options[fsc.selectedIndex].text,function(){fsc.value='*'})", SUMMARY_SCRIPT)
        # highest first, no score last, ties fall through to longest stuck
        self.assertIn("if(k==='score'){var sx=x.dataset.score,sy=y.dataset.score;if(sx!==sy){if(sx==='')return 1;"
                      "if(sy==='')return -1;return sy-sx}}", SUMMARY_SCRIPT)
        self.assertIn("function reset(){q.value='';fm.value='*';fs.value='*';fsc.value='*';", SUMMARY_SCRIPT)

    def test_sample_everyone_else_groups_hold_the_right_rows(self):
        run = self.sample()
        others = section(run.summary, "else")
        found = {}
        for name, table in re.findall(r'<h2 class="gh">([^<]+)<span class="n">\d+</span></h2>(.*?)</div>', others):
            found[name] = {int(n) for n in re.findall(r'<td class="r">Row (\d+)</td>', table)}
        expected = {}
        for line, disposition in run.result.dispositions.items():
            if disposition != "stuck":
                expected.setdefault(ELSE_GROUPS[disposition][0], set()).add(line)
        self.assertEqual(found, expected)
        self.assertEqual(list(found), ["On track", "Finished", "No status date", "Older row replaced", "Exact copy"])
        self.assertEqual({k: len(v) for k, v in found.items()},
                         {"On track": 14, "Finished": 4, "No status date": 3, "Older row replaced": 2, "Exact copy": 1})
        self.assertIn('<tr><td class="r">Row 8</td><td>Rosa Smith</td><td>Electrician</td><td>Offer Sent</td>'
                      "<td>1 day</td><td>None</td></tr>", others)
        # one tab per group, shown by the script; without it every group shows
        self.assertEqual(re.findall(r'class="tab" data-g="(\d+)"', others), ["0", "1", "2", "3", "4"])
        self.assertIn('<div class="tabs" id="etabs" role="group" aria-label="Groups" hidden>', others)
        self.assertIn("groups.forEach(function(x){x.hidden=x.dataset.g!==g})", SUMMARY_SCRIPT)

    def test_a_future_date_shows_the_date_not_negative_days(self):
        row = dataclasses.replace(make_row(2, "Ann Bell", "Dana Wu"), status_date=date(2026, 12, 4))
        _, summary = self.run_outputs(make_result({}, extra_dispositions={2: "future_date"}), rows=[row])
        self.assertIn("<td>Offer Sent</td><td>Dated 4 Dec 2026</td><td>Dana Wu</td>", section(summary, "else"))
        self.assertIn('<h2 class="gh">Future date<span class="n">1</span>' + info("g0", "Future date", "")[0], summary)

    def test_a_file_where_nobody_has_a_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp) / "no-scores.csv"
            text = self.SAMPLE.read_text(encoding="utf-8-sig").splitlines()
            header = text[0].split(",")
            col = header.index("Assessment Score")
            export.write_text("\n".join(",".join(c for i, c in enumerate(line.split(",")) if i != col)
                                         for line in text) + "\n", encoding="utf-8")
            from tests.support.pipeline_check import run_pipeline
            run = run_pipeline(export, Path(tmp) / "out")
        self.assertEqual(len(list_rows(run.summary)), 23)
        self.assertEqual(run.summary.count('data-score=""'), 23)
        self.assertEqual(run.summary.count('<span class="sr">No score</span>'), 23)
        self.assertNotRegex(run.summary, r'<td class="num sc">\d')
        self.assertIn('<option value="none">No score</option>', run.summary)  # the filter still works: all match


if __name__ == "__main__":
    unittest.main()


class GmailTests(OutputTests):
    """"Write in Gmail" beside each draft. The button copies the email text (kept escaped in a hidden text box), then
    shows a small box saying how to paste it, with an "Open Gmail" link carrying only the address and subject."""

    def page(self, result, config=None, links=None):
        config = config if config is not None else self.config
        if links is None:
            links = {m: f"email-{i}.eml" for i, m in enumerate(result.by_manager) if m}
        return render_summary(result, [], rows_of(result), config, "export.csv", links)

    def gmail_links(self, page):
        """{manager: (href, attributes)} for each Write in Gmail link, read the way a browser reads them."""
        collector = AttributeCollector()
        collector.feed(page)
        links = [attrs for tag, attrs in collector.tags if tag == "a" and "gmopen" in attrs.get("class", "").split()]
        blocks = re.findall(r'<span class="d"><span class="nm">([^<]*)</span>(.*?)</details></span>', page, re.S)
        managers = [html.unescape(m) for m, block in blocks if ">Write in Gmail</button>" in block]
        self.assertEqual(len(links), len(managers))
        return {m: (a["href"], a) for m, a in zip(managers, links)}

    def hidden_texts(self, page):
        return [html.unescape(t) for t in re.findall(r'<textarea class="gmtext"[^>]*>(.*?)</textarea>', page, re.S)]

    def drafts(self, result, config=None):
        out = {}
        for manager, data in drafts_for(result, config if config is not None else self.config, "export.csv"):
            msg = email.message_from_bytes(data, policy=email.policy.default)
            out[manager] = (msg["Subject"], msg.get_body(("plain",)).get_content().replace("\r\n", "\n"))
        return out

    def boxes(self, page):
        """{manager: (copied message, failed message)} as a browser reads the box beside each "Write in Gmail"."""
        blocks = re.findall(r'<span class="d"><span class="nm">([^<]*)</span>(.*?)</details></span>', page, re.S)
        out = {}
        for manager, block in blocks:
            ok = re.search(r'<span class="gmok" id="[^"]+">([^<]*)</span>', block)
            bad = re.search(r'<span class="gmfail" id="[^"]+" hidden>([^<]*)</span>', block)
            if ok:
                out[html.unescape(manager)] = (html.unescape(ok.group(1)), html.unescape(bad.group(1)))
        return out

    # follow-up to prompt 11: the instruction comes first; Gmail opens only from the box, with an empty message
    def test_link_has_the_address_and_subject_only(self):
        result = self.two_managers()
        links, drafts = self.gmail_links(self.page(result)), self.drafts(result)
        self.assertEqual(set(links), {"Dana Wu", "Mike Torres"})
        for manager, address in (("Dana Wu", "dana@example.com"), ("Mike Torres", "mike@example.com")):
            with self.subTest(manager):
                href, attrs = links[manager]
                parts = urlsplit(href)
                self.assertEqual((parts.scheme, parts.netloc, parts.path), ("https", "mail.google.com", "/mail/"))
                self.assertEqual(parse_qs(parts.query), {
                    "view": ["cm"], "fs": ["1"], "to": [address], "su": [drafts[manager][0]]})
                self.assertNotIn("body", href)  # the message opens empty, ready for the paste
                for leak in ("Kai", "Ann", "Lopez", "Bell", "Office"):  # nothing about a candidate in the link
                    self.assertNotIn(leak, href)
                self.assertEqual((attrs["target"], attrs["rel"]), ("_blank", "noopener noreferrer"))

    def test_each_manager_has_a_box_with_the_paste_instruction_and_open_gmail(self):
        page = self.page(self.two_managers())
        self.assertEqual(self.boxes(page), {
            manager: (f"{manager}'s list is copied. In Gmail, click in the message and press Cmd+V (Ctrl+V on "
                      "Windows).",
                      "Copying did not work. The text below is selected: press Cmd+C (Ctrl+C on Windows) to copy "
                      "it, then open Gmail, click in the message and paste it.")
            for manager in ("Dana Wu", "Mike Torres")})
        blocks = re.findall(r'<span class="d">.*?</details></span>', page, re.S)
        for n, block in enumerate(blocks):
            with self.subTest(n):
                # the button opens the box (no link: nothing opens until she has read how to paste)
                self.assertIn(f'<button type="button" class="btn q gm" aria-expanded="false" aria-controls="gm{n}" '
                              'hidden>Write in Gmail</button>', block)
                # the box: hidden until the click, a non-modal dialog named by its message, so it is announced
                self.assertIn(f'<span class="gmbox" id="gm{n}" role="dialog" aria-labelledby="gm{n}ok" hidden>', block)
                self.assertRegex(block, r'<a class="btn t gmopen" href="https://mail\.google\.com/mail/\?view=cm'
                                        r'&amp;fs=1&amp;to=[^"]+&amp;su=[^"]+" target="_blank" '
                                        r'rel="noopener noreferrer">Open Gmail</a>'
                                        r'<button type="button" class="gmx" aria-label="Close">')
                self.assertEqual(block.count("<textarea"), 1)

    def test_script_copies_in_the_click_and_shows_one_box_at_a_time(self):
        gm = SUMMARY_SCRIPT.split("$('.gm')")[1].split("// Screens")[0]
        self.assertNotIn("window.open", SUMMARY_SCRIPT)  # Gmail opens only from the box's link
        self.assertIn("execCommand('copy')", gm)  # copied at once, inside the click
        self.assertIn("if(gmOpen)gmHide(gmOpen);", gm)  # only one box open
        self.assertIn("ev.key==='Escape'&&gmOpen", SUMMARY_SCRIPT)  # Escape closes it ...
        self.assertIn("b.btn.focus()", SUMMARY_SCRIPT)  # ... and focus goes back to the button
        self.assertIn("t.focus();t.select()", gm)  # copying failed: the text shows, selected

    def test_hidden_text_is_the_plain_body_of_the_draft(self):
        result = self.two_managers()
        page = self.page(result)
        drafts = self.drafts(result)
        self.assertEqual(self.hidden_texts(page), [drafts["Dana Wu"][1].rstrip("\n"), drafts["Mike Torres"][1].rstrip("\n")])
        self.assertEqual(len(re.findall(r'<textarea class="gmtext" readonly hidden aria-label="Email text for '
                                        r'[^"]+">', page)), 2)

    def test_special_characters_in_address_and_subject_are_percent_encoded(self):
        config = {"manager_emails": {"Dana Wu": "dana+hiring&o'neil@example.com"}}
        result = make_result({"Dana Wu": [make_item(make_row(2, "Kai Lopez", "Dana Wu"))]})
        page = self.page(result, config)
        href, _ = self.gmail_links(page)["Dana Wu"]
        subject = self.drafts(result, config)["Dana Wu"][0]
        self.assertIn("to=dana%2Bhiring%26o%27neil%40example.com", href)
        self.assertIn("&su=Stuck%20candidates%3A%201%20needs%20your%20attention%20%28as%20of%2030%20Nov%202026%29", href)
        self.assertNotIn(" ", href)
        self.assertEqual(parse_qs(urlsplit(href).query)["to"], ["dana+hiring&o'neil@example.com"])
        self.assertEqual(parse_qs(urlsplit(href).query)["su"], [subject])
        self.assertIn("&amp;to=dana%2Bhiring%26o%27neil%40example.com&amp;su=", page)  # escaped for the attribute

    def test_candidate_named_script_stays_text_in_the_hidden_box(self):
        evil = '<script>alert(1)</script></textarea><b>"x"'
        result = make_result({"Dana Wu": [make_item(make_row(2, evil, "Dana Wu"), action="Call </textarea>")]})
        page = self.page(result)
        self.assert_only_our_script(page)
        self.assertEqual(page.count("</textarea>"), 1)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;&lt;/textarea&gt;&lt;b&gt;&quot;x&quot;", page)
        self.assertIn(evil, self.hidden_texts(page)[0])
        self.assertNotIn("alert", self.gmail_links(page)["Dana Wu"][0])

    def test_no_address_on_file_leaves_out_to_and_keeps_the_warning(self):
        config = {"manager_emails": {"Dana Wu": "not an address <<"}}
        result = self.two_managers()
        page = self.page(result, config)
        links = self.gmail_links(page)
        for manager in ("Dana Wu", "Mike Torres"):
            query = parse_qs(urlsplit(links[manager][0]).query)
            self.assertEqual(set(query), {"view", "fs", "su"})
            self.assertTrue(self.boxes(page)[manager][0].endswith(
                " Gmail will not fill in the address: type it in the To line yourself."))
        self.assertIn("No email address on file; add one to the settings file", page)
        self.assertIn("The email address on file (not an address &lt;&lt;) is not valid", page)

    def test_one_orange_button_per_manager_and_gmail_is_quiet(self):
        page = self.page(self.two_managers())
        blocks = re.findall(r'<span class="d">.*?</details></span>', page, re.S)
        self.assertEqual(len(blocks), 2)
        for block in blocks:
            self.assertEqual(block.count("btn cta"), 1)
            self.assertRegex(block, r'<a class="btn cta" href="[^"]+">Download draft</a>'
                                    r'<button type="button" class="btn q gm" [^>]*hidden>Write in Gmail</button>'
                                    r'<span class="gmbox" [^>]*hidden>')

    def test_hidden_stays_hidden_without_script(self):
        self.assertIn("[hidden]{display:none!important}", SUMMARY_CSS)  # .btn sets display, which beats [hidden]

    def test_written_page_has_both_buttons_for_each_draft(self):
        paths, page = self.run_outputs(self.two_managers())
        self.assertEqual(page.count(">Download draft</a>"), 2)
        self.assertEqual(page.count(">Write in Gmail</button>"), 2)
        self.assertEqual(page.count(">Open Gmail</a>"), 2)
        self.assertEqual(len(self.hidden_texts(page)), 2)


class InfoIconTests(OutputTests):
    """Prompt 12: each screen says a thing once; explanations sit behind small info icons."""

    SAMPLE = Path(__file__).resolve().parents[3] / "data" / "sample_export.csv"

    def sample(self):
        from tests.support.pipeline_check import run_pipeline
        return run_pipeline(self.SAMPLE, self.out).summary

    def page(self, result, links=None):
        return render_summary(result, [], rows_of(result), self.config, "export.csv", links or {})

    def tips(self, page: str) -> dict[str, str]:
        return dict(re.findall(r'<span class="tip" id="i-([^"]+)">(.*?)</span>(?=<|$)', page))

    def test_each_icon_is_a_named_button_tied_to_its_text(self):
        page = self.sample()
        buttons = re.findall(r'<button type="button" class="info" aria-label="About ([^"]+)" '
                             r'aria-describedby="i-([^"]+)" aria-expanded="false" hidden>i</button>', page)
        self.assertEqual(len(buttons), page.count('class="info"'))
        keys = [key for _, key in buttons]
        self.assertEqual(len(keys), len(set(keys)))  # one text per icon, each id once
        for key in keys:
            self.assertEqual(page.count(f'id="i-{key}"'), 1)
        self.assertEqual({about for about, _ in buttons} >= {"stuck candidates", "the drafts", "data problems",
                                                             "rows that are not stuck"}, True)

    def test_the_moved_sentences_are_in_their_icons_and_each_shows_once(self):
        page = self.sample()
        moved = {
            "stuck": 'A candidate is stuck after 3 or more days at Assessment Completed or Interview Requested, or 8 or '
                     'more days in any other stage. <a href="#rules">See or change the rules</a>',
            "drafts": html.escape(DRAFTS_INFO),
            "problems": "Things the tool found in the spreadsheet. It kept going and nobody was lost. Fix these in "
                        "Discovered when you can.",
            "else": "The file has 47 rows. Every row is on the stuck list or in one of these groups.",
        }
        tips = self.tips(page)
        for key, text in moved.items():
            self.assertEqual(tips[key], text)
        for n, (name, reason) in enumerate(v for k, v in ELSE_GROUPS.items()
                                           if k in ("on_track", "closed", "no_date", "superseded", "duplicate")):
            self.assertIn(html.escape(reason), tips.values())
        # every explanation is said once in what a person reads, and only inside its icon
        words = visible(page)
        outside = visible(re.sub(r'<span class="tip" id="i-[^"]+">.*?</span>(?=<|$)', " ", page))
        for text in [*moved.values(), *(html.escape(r) for _, r in ELSE_GROUPS.values())]:
            sentence = visible(text).split(". ")[0]
            if sentence.strip():
                self.assertLessEqual(words.count(html.unescape(sentence)), 1, sentence)
                self.assertNotIn(html.unescape(sentence), html.unescape(outside), sentence)

    def test_the_drafts_icon_says_what_each_button_does_and_that_nothing_is_sent(self):
        page = self.page(self.two_managers(), links={"Dana Wu": "d.eml", "Mike Torres": "m.eml"})
        button, tip = info("drafts", "the drafts", html.escape(DRAFTS_INFO))
        self.assertIn(f'<div class="drafts"><span class="h">Drafts to send</span>{button}{tip}<span class="d">', page)
        for words in ("Download draft", "Write in Gmail", "Nothing is sent for you. You send each one."):
            self.assertIn(words, DRAFTS_INFO)
        # no draft at all: nothing for the icon to explain
        self.assertNotIn('id="i-drafts"', self.page(self.two_managers()))

    def test_single_group_is_a_plain_heading_not_a_lone_tab(self):
        row = make_row(2, "Ann Bell", "Dana Wu")
        _, summary = self.run_outputs(make_result({}, extra_dispositions={2: "on_track"}), rows=[row])
        others = section(summary, "else")
        self.assertNotIn('class="tab"', others)
        button, tip = info("g0", "On track", html.escape(ELSE_GROUPS["on_track"][1]))
        self.assertIn(f'<div class="grp"><h2 class="gh">On track<span class="n">1</span>{button}</h2>{tip}<table', others)

    def test_several_groups_have_tabs_with_the_icon_beside_each(self):
        page = self.sample()
        others = section(page, "else")
        tabs = re.findall(r'<span class="tb"><button type="button" class="tab" data-g="(\d)" aria-pressed="false">'
                          r'([^<]+)<span class="k">\d+</span></button><button type="button" class="info" '
                          r'aria-label="About ([^"]+)" aria-describedby="i-g(\d)"', others)
        self.assertEqual([(g, name) for g, name, _, _ in tabs], [("0", "On track"), ("1", "Finished"),
                                                                  ("2", "No status date"), ("3", "Older row replaced"),
                                                                  ("4", "Exact copy")])
        self.assertTrue(all(g == key and name == about for g, name, about, key in tabs))
        # the script moves each group's text beside the tabs, out of the groups it hides
        self.assertIn("groups.forEach(function(g){var t=g.querySelector('.tip');if(t)tabs.appendChild(t)});",
                      SUMMARY_SCRIPT)

    def test_without_script_the_text_shows_and_with_it_the_icon_opens_a_popover(self):
        self.assertIn(".tip{display:block;font-size:13px;", SUMMARY_CSS)  # no script: small type, nothing lost
        self.assertIn(".js .tip{display:none} .js .tip.open{display:block;position:fixed;", SUMMARY_CSS)
        for part in ("$('.info').forEach(function(b){", "b.hidden=false;", "'mouseenter'", "'focus'", "'mouseleave'",
                     "'focusout'", "if(ev.key!=='Escape')return;", "tipHide();b.focus();", "tipHide();tipOpen="):
            self.assertIn(part, SUMMARY_SCRIPT)

    def test_three_cards_toggle_off_when_clicked_again(self):
        self.assertIn("on=b.getAttribute('aria-pressed')==='true';\n reset();if(!on){", SUMMARY_SCRIPT)
        self.assertNotIn('data-q="all"', self.page(self.two_managers()))


class RulesEditingTests(OutputTests):
    """Prompt 12: rule editing responds as you type, and the bar no longer covers the table."""

    def rules(self, web):
        config = {**load_config(None), **self.config}
        return section(render_summary(self.two_managers(), [], rows_of(self.two_managers()), config, "export.csv", {},
                                      web=web), "rules")

    def test_no_sentence_about_the_rules_in_use_and_the_bar_starts_hidden(self):
        for web in (True, False):
            rules = self.rules(web)
            self.assertNotIn("These are the rules in use", rules + SUMMARY_SCRIPT)
            self.assertIn('<div class="savebar" id="rbar" hidden><p class="txt" id="rmsg" aria-live="polite">'
                          '<b id="rn"></b> <span id="rcount"></span></p>'
                          '<button type="button" class="btn q" id="rundo">Discard changes</button>', rules)
            self.assertNotIn('id="rorig"', rules.split('id="rbar"')[1])  # moved from the bar to the "..." menu
            self.assertNotIn('id="rdown"', rules.split('id="rbar"')[1])

    def test_the_title_has_an_info_icon_and_a_menu_with_the_two_actions(self):
        rules = self.rules(True)
        button, _ = info("rules", "the rules", "")
        self.assertIn(f'<div class="title"><h1>Rules</h1>{button}<details class="more rmenu" id="rmenu" hidden>'
                      '<summary aria-label="More for the rules">&#8943;</summary><div class="menu">'
                      '<button type="button" id="rdown">Download settings file</button>'
                      '<button type="button" id="rorig">Back to the original rules</button></div></details></div>',
                      rules)
        self.assertIn("menu.hidden=false;", SUMMARY_SCRIPT)  # the menu's buttons need the script

    def test_each_row_has_a_hidden_changed_mark(self):
        rules = self.rules(False)
        stages = len(load_config(None)["stages"])
        self.assertEqual(rules.count('<span class="chg" hidden>Changed</span>'), stages + 1)  # and "Any other stage"
        self.assertIn('<th scope="row">New candidate<span class="chg" hidden>Changed</span></th>', rules)

    def test_the_script_reacts_to_typing_and_does_not_wait_for_the_count(self):
        rules_script = SUMMARY_SCRIPT.split("function rulesScreen(f)")[1].split("var list=id('list')")[0]
        self.assertIn("f.addEventListener('input',edit);", rules_script)  # each key, not only on leaving the field
        self.assertIn("bar.hidden=!dirty&&ok;", rules_script)
        # Apply is set before the count is asked for, from what was typed alone
        self.assertLess(rules_script.index("if(ap)ap.disabled=!ok||!dirty;"), rules_script.index("post('/count',r)"))
        self.assertIn("return n+' would be stuck, '+(d?Math.abs(d)+(d>0?' more':' fewer')+' than now.':'the same as now.')",
                      rules_script)
        self.assertIn("cnt.textContent='Checking\u2026';", rules_script)
        self.assertIn("function(){if(n===seq)cnt.textContent=''}", rules_script)  # no count: left out
        self.assertIn("'&applied=1&before='+M", rules_script)

    def test_the_bar_sticks_below_the_table_on_every_width(self):
        self.assertIn(".savebar{position:sticky;bottom:16px;", SUMMARY_CSS)
        self.assertNotIn(".savebar{position:static}", SUMMARY_CSS)
        # it sits after the table in the form, so at the end of the page the last row is above it
        rules = self.rules(True)
        self.assertLess(rules.index("</table></div>"), rules.index('id="rbar"'))

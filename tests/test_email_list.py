"""Prompt 12b: each manager's list as one email-safe table, used in the draft, the Gmail copy and a page."""
import dataclasses
import email
import email.policy
import html
import re
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from stuck_candidates.output import drafts_for, manager_list_html, write_outputs
from tests.test_output import AS_OF, make_item, make_result, make_row, parse, rows_of

CONFIG = {"manager_emails": {"dana wu": "dana@example.com"}, "office_manager_email": "office@example.com"}
HOSTILE_NAME, HOSTILE_JOB = "<script>alert(1)</script>", "<b>Plumber</b>"


def dana(*items):
    return make_result({"Dana Wu": list(items)})


def mixed():
    """Five candidates over three jobs, so job order and wait order differ; one has no date; one ties."""
    return dana(
        make_item(make_row(2, "Ann Bell", "Dana Wu", job="Plumber"), days=30),
        make_item(make_row(3, "Bo Chan", "Dana Wu", job="Plumber"), days=3),
        make_item(dataclasses.replace(make_row(4, "Cy Dore", "Dana Wu", job="Welder"), status_date=None, raw_date=""),
                  days=None),
        make_item(make_row(5, "Di Eng", "Dana Wu", job="Driver"), days=20,
                  also=["Plumber (Interview Requested)"]),
        make_item(make_row(6, "Ed Fox", "Dana Wu", job="Driver"), days=10),
        make_item(make_row(7, "Flo Gee", "Dana Wu", job="Welder"), days=10),
    )


class Table(HTMLParser):
    """The rows of the fragment's table, each a list of its cells' text, as a mail client with no styles reads it."""

    def __init__(self, fragment):
        super().__init__()
        self.rows, self.cell, self.th = [], None, []
        self.feed(fragment)

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self.cell = []
            if tag == "th":
                self.th.append(dict(attrs))
        elif tag == "br" and self.cell is not None:
            self.cell.append("\n")

    def handle_endtag(self, tag):
        if tag in ("td", "th"):
            self.rows[-1].append(" ".join("".join(self.cell).split(" ")).strip())
            self.cell = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


class RendererTest(unittest.TestCase):
    def fragment(self, result=None):
        result = result or mixed()
        return manager_list_html("Dana Wu", result.by_manager["Dana Wu"], AS_OF, CONFIG, "export.csv")

    def test_one_row_per_candidate_longest_wait_first_across_jobs_no_date_last(self):
        table = Table(self.fragment())
        self.assertEqual(table.rows[0], ["Candidate", "Job", "Waiting", "Why", "Next step"])
        self.assertEqual([a.get("scope") for a in table.th], ["col"] * 5)
        names = [r[0].split("\n")[0] for r in table.rows[1:]]
        # ties (Ed Fox, Flo Gee at 10 days) keep the order they came in
        self.assertEqual(names, ["Ann Bell", "Di Eng", "Ed Fox", "Flo Gee", "Bo Chan", "Cy Dore"])
        self.assertEqual([r[1] for r in table.rows[1:]], ["Plumber", "Driver", "Driver", "Welder", "Plumber", "Welder"])

    def test_cells_hold_the_name_email_also_applying_days_word_reason_and_action(self):
        rows = {r[0].split("\n")[0]: r for r in Table(self.fragment()).rows[1:]}
        self.assertEqual(rows["Di Eng"][0].split("\n"),
                         ["Di Eng", "di.eng@example.com", "Also applying for: Plumber (Interview Requested)"])
        self.assertEqual(rows["Ann Bell"][0].split("\n"), ["Ann Bell", "ann.bell@example.com"])
        # with no default_min_days the limit is 8: 15 days or more is Very late, 8 or more Late, below that Due
        self.assertEqual([rows[n][2] for n in ("Ann Bell", "Ed Fox", "Bo Chan", "Cy Dore")],
                         ["30 days\nVery late", "10 days\nLate", "3 days\nDue", "No date\ndate missing"])
        self.assertEqual(rows["Ann Bell"][3:], ["Offer sent, no answer recorded", "Follow up on the offer"])

    def test_severity_uses_the_pages_band_colours_and_bold_days(self):
        fragment = self.fragment()
        for colour, word in (("#b3261e", "Very late"), ("#b4500b", "Late"), ("#8a6100", "Due")):
            self.assertRegex(fragment, f'<span style="[^"]*color:{colour}[^"]*">{word}</span>')
        self.assertIn("<b>30 days</b>", fragment)
        self.assertIn("<b>Ann Bell</b>", fragment)
        self.assertIn("background:#0F3833;color:#ffffff", fragment)
        self.assertIn("max-width:680px", fragment)

    def test_greeting_opening_and_made_from_line(self):
        fragment = self.fragment()
        self.assertIn("Hello Dana Wu,", fragment)
        self.assertIn("6 of your candidates have been waiting longer than they should as of 30 Nov 2026. The longest "
                      "wait is first.", fragment)
        self.assertIn("This list was made from export.csv on 30 Nov 2026.", fragment)
        self.assertLess(fragment.index("</table>"), fragment.index("This list was made from"))

    def test_email_safe_markup_only(self):
        fragment = self.fragment()
        for banned in ("http", "href", "src", "<style", "class=", "<script", "<img", "@import", "url("):
            self.assertNotIn(banned, fragment.lower())

    def test_plain_text_lists_the_same_candidates_in_the_same_order(self):
        result = mixed()
        _, data = drafts_for(result, CONFIG, "export.csv")[0]
        msg = email.message_from_bytes(data, policy=email.policy.default)
        plain = msg.get_body(("plain",)).get_content()
        fragment = msg.get_body(("html",)).get_content()
        names = ["Ann Bell", "Di Eng", "Ed Fox", "Flo Gee", "Bo Chan", "Cy Dore"]
        for part in (plain, fragment):
            self.assertEqual([part.index(n) for n in names], sorted(part.index(n) for n in names))
        self.assertIn("- Di Eng <di.eng@example.com>\n  Job: Driver\n  Waiting: 20 days (Very late)\n"
                      "  Why: Offer sent, no answer recorded\n  Next step: Follow up on the offer\n"
                      "  Also applying for: Plumber (Interview Requested)\n", plain.replace("\r\n", "\n"))
        self.assertIn("  Waiting: No date (date missing)", plain)
        self.assertNotIn("\nPlumber\n---", plain.replace("\r\n", "\n"))  # no job headings any more
        self.assertTrue(plain.replace("\r\n", "\n").rstrip().endswith("This list was made from export.csv on 30 Nov 2026."))


class EscapingTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)
        self.result = dana(make_item(make_row(2, HOSTILE_NAME, "Dana Wu", job=HOSTILE_JOB,
                                              email_addr="a@example.com"), days=20))

    def tearDown(self):
        self._tmp.cleanup()

    def test_hostile_values_are_text_in_the_draft(self):
        write_outputs(self.result, [], rows_of(self.result), self.out, CONFIG, "<i>export</i>.csv")
        _, plain, draft_html = parse(self.out / "email-dana-wu.eml")
        for where, text in (("draft", draft_html),):
            with self.subTest(where):
                self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", text)
                self.assertIn("&lt;b&gt;Plumber&lt;/b&gt;", text)
                self.assertIn("&lt;i&gt;export&lt;/i&gt;.csv", text)
                self.assertNotIn("<script", text)
                self.assertNotIn("<b>Plumber", text)
        self.assertIn(f"- {HOSTILE_NAME} <a@example.com>", plain)  # plain text shows it as written


class DraftFileTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_draft_is_multipart_alternative_plain_then_html_with_its_headers(self):
        write_outputs(mixed(), [], rows_of(mixed()), self.out, CONFIG, "export.csv")
        msg = email.message_from_bytes((self.out / "email-dana-wu.eml").read_bytes(), policy=email.policy.default)
        self.assertEqual(msg.get_content_type(), "multipart/alternative")
        self.assertEqual([p.get_content_type() for p in msg.iter_parts()], ["text/plain", "text/html"])
        self.assertEqual(msg["X-Unsent"], "1")
        self.assertEqual(msg["X-Stuck-Candidates"], "draft")
        self.assertEqual(msg["To"].addresses[0].addr_spec, "dana@example.com")
        self.assertEqual(msg["Subject"], "Stuck candidates: 6 need your attention (as of 30 Nov 2026)")
        body = msg.get_body(("html",)).get_content()
        self.assertNotIn("<style", body)
        self.assertIn(manager_list_html("Dana Wu", mixed().by_manager["Dana Wu"], AS_OF, CONFIG, "export.csv"), body)


if __name__ == "__main__":
    unittest.main()

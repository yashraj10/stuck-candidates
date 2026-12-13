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

from stuck_candidates.render.drafts import drafts_for, list_pages_for, manager_list_html
from stuck_candidates.render.summary import render_summary
from stuck_candidates.render.writer import write_outputs
from tests.unit.test_output import AS_OF, make_item, make_result, make_row, parse, rows_of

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
        self.assertEqual([a.get("scope") for a in table.th], ["col"] * 5 + ["rowgroup"] * 4)  # + a heading per band
        people = [r for r in table.rows[1:] if len(r) == 5]
        names = [r[0].split("\n")[0] for r in people]
        # ties (Ed Fox, Flo Gee at 10 days) keep the order they came in
        self.assertEqual(names, ["Ann Bell", "Di Eng", "Ed Fox", "Flo Gee", "Bo Chan", "Cy Dore"])
        self.assertEqual([r[1] for r in people], ["Plumber", "Driver", "Driver", "Welder", "Plumber", "Welder"])

    def test_cells_hold_the_name_email_also_applying_days_word_reason_and_action(self):
        rows = {r[0].split("\n")[0]: r for r in Table(self.fragment()).rows[1:] if len(r) == 5}
        self.assertEqual(rows["Di Eng"][0].split("\n"),
                         ["Di Eng", "di.eng@example.com", "Also applying for: Plumber (Interview Requested)"])
        self.assertEqual(rows["Ann Bell"][0].split("\n"), ["Ann Bell", "ann.bell@example.com"])
        # the group heading names the band, so a row shows only the days (and why, when there is no date)
        self.assertEqual([rows[n][2] for n in ("Ann Bell", "Ed Fox", "Bo Chan", "Cy Dore")],
                         ["30 days", "10 days", "3 days", "No date\ndate missing"])
        self.assertEqual(rows["Ann Bell"][3:], ["Offer sent, no answer recorded", "Follow up on the offer"])

    def test_severity_uses_the_pages_band_colours_and_bold_days(self):
        fragment = self.fragment()
        for colour, days in (("#b3261e", "30 days"), ("#b4500b", "10 days"), ("#8a6100", "3 days"),
                             ("#5d6b6f", "No date")):
            self.assertRegex(fragment, f'<b style="color:{colour}">{days}</b>')
        self.assertIn("<b>Ann Bell</b>", fragment)
        self.assertIn("background:#0F3833;color:#ffffff", fragment)
        self.assertIn("max-width:680px", fragment)

    def test_greeting_opening_and_made_from_line(self):
        fragment = self.fragment()
        self.assertIn("Hello Dana Wu,", fragment)
        self.assertIn("6 of your candidates have been waiting longer than they should as of 30 Nov 2026. The most "
                      "overdue are first.", fragment)
        self.assertNotIn("longest wait is first", fragment)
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
        self.assertIn("- Di Eng <di.eng@example.com>\n  Job: Driver\n  Waiting: 20 days\n"
                      "  Why: Offer sent, no answer recorded\n  Next step: Follow up on the offer\n"
                      "  Also applying for: Plumber (Interview Requested)\n", plain.replace("\r\n", "\n"))
        self.assertIn("  Waiting: No date (date missing)", plain)
        self.assertNotIn("\nPlumber\n---", plain.replace("\r\n", "\n"))  # no job headings any more
        self.assertTrue(plain.replace("\r\n", "\n").rstrip().endswith("This list was made from export.csv on 30 Nov 2026."))


class SeverityGroupsTest(unittest.TestCase):
    """The counts strip and one group per severity band, in the table, the plain text and the list page."""

    BANDS = ("Very late", "Late", "Due", "No date")

    def parts(self, result=None):
        """The plain text and HTML of Dana Wu's draft, and her list page."""
        result = result or mixed()
        _, data = drafts_for(result, CONFIG, "export.csv")[0]
        msg = email.message_from_bytes(data, policy=email.policy.default)
        plain = msg.get_body(("plain",)).get_content().replace("\r\n", "\n")
        return plain, msg.get_body(("html",)).get_content(), list_pages_for(result, CONFIG, "export.csv")[0][1]

    def groups(self, fragment):
        """[(heading, [names])] in table order: a one-cell row is a band heading, a five-cell row a candidate."""
        found = []
        for row in Table(fragment).rows[1:]:
            if len(row) == 1:
                found.append((row[0], []))
            else:
                found[-1][1].append(row[0].split("\n")[0])
        return found

    def test_counts_strip_matches_each_group_and_sums_to_the_total(self):
        _, fragment, _ = self.parts()
        groups = self.groups(fragment)
        self.assertEqual(groups, [("Very late (2)", ["Ann Bell", "Di Eng"]), ("Late (2)", ["Ed Fox", "Flo Gee"]),
                                  ("Due (1)", ["Bo Chan"]), ("No date (1)", ["Cy Dore"])])
        strip = re.search(r'<p[^>]*>((?:<span style="color:#\w+">\d+ [A-Za-z ]+</span>'
                          r'(?: <span style="color:#5d6b6f">·</span> )?)+)</p>', fragment)
        self.assertIsNotNone(strip)
        counts = re.findall(r">(\d+) ([A-Za-z ]+)<", strip.group(1))
        self.assertEqual(counts, [("2", "Very late"), ("2", "Late"), ("1", "Due"), ("1", "No date")])
        for (n, band), (heading, names) in zip(counts, groups):
            self.assertEqual(heading, f"{band} ({n})")
            self.assertEqual(int(n), len(names))
        self.assertEqual(sum(int(n) for n, _ in counts), 6)
        # the strip sits between the opening sentence and the table
        self.assertLess(fragment.index("most overdue are first"), strip.start())
        self.assertLessEqual(strip.end(), fragment.index("<table"))

    def test_strip_and_headings_use_the_band_colours(self):
        _, fragment, _ = self.parts()
        for colour, band, n in (("#b3261e", "Very late", 2), ("#b4500b", "Late", 2), ("#8a6100", "Due", 1),
                                ("#5d6b6f", "No date", 1)):
            self.assertRegex(fragment, f'<span style="color:{colour}">{n} {band}</span>')
            self.assertRegex(fragment, f'<th colspan="5" scope="rowgroup" style="[^"]*color:{colour}[^"]*">'
                                       f'{band} \\({n}\\)</th>')
        self.assertEqual(fragment.count("<table"), 1)  # still one table
        self.assertEqual(fragment.count('<th scope="col"'), 5)  # with the five columns

    def test_bands_with_no_one_are_left_out(self):
        result = dana(make_item(make_row(2, "Long Wait", "Dana Wu"), days=30),
                      make_item(make_row(3, "Short Wait", "Dana Wu"), days=2))
        plain, fragment, page = self.parts(result)
        self.assertEqual(self.groups(fragment), [("Very late (1)", ["Long Wait"]), ("Due (1)", ["Short Wait"])])
        self.assertIn("1 Very late · 1 Due", plain)
        for part in (plain, fragment, page):
            self.assertIn("1 Very late · 1 Due", re.sub(r"<[^>]+>", "", part))
            for missing in ("Late (", "No date (", "0 Late", "0 No date"):
                self.assertNotIn(missing, part.replace("Very late (", ""))

    def test_group_order_is_fixed_whatever_order_the_rows_come_in(self):
        result = dana(make_item(dataclasses.replace(make_row(2, "No Date", "Dana Wu"), status_date=None, raw_date=""),
                                days=None),
                      make_item(make_row(3, "Is Due", "Dana Wu"), days=1),
                      make_item(make_row(4, "Is Late", "Dana Wu"), days=9),
                      make_item(make_row(5, "Very Late", "Dana Wu"), days=40))
        plain, fragment, _ = self.parts(result)
        self.assertEqual([h for h, _ in self.groups(fragment)], ["Very late (1)", "Late (1)", "Due (1)", "No date (1)"])
        headings = [line for line in plain.split("\n") if re.fullmatch(r"(Very late|Late|Due|No date) \(\d+\)", line)]
        self.assertEqual(headings, ["Very late (1)", "Late (1)", "Due (1)", "No date (1)"])

    def test_plain_text_has_the_counts_line_then_a_heading_per_band_with_the_same_people(self):
        plain, fragment, page = self.parts()
        self.assertIn("The most overdue are first.\n\n2 Very late · 2 Late · 1 Due · 1 No date\n\nVery late (2)\n\n"
                      "- Ann Bell <ann.bell@example.com>\n", plain)
        self.assertIn("  Also applying for: Plumber (Interview Requested)\n\nLate (2)\n\n- Ed Fox", plain)
        self.assertIn("  Waiting: 30 days\n", plain)
        self.assertIn("  Waiting: No date (date missing)\n", plain)
        for band in ("Very late", "Late", "Due"):
            self.assertNotIn(f"days ({band})", plain)
        plain_names = re.findall(r"^- (\S+ \S+)", plain, re.M)
        self.assertEqual(plain_names, [n for _, names in self.groups(fragment) for n in names])
        self.assertEqual(self.groups(page), self.groups(fragment))  # the list page is the same table

    def test_gmail_copy_on_the_summary_page_has_the_strip_and_groups(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = mixed()
            write_outputs(result, [], rows_of(result), Path(tmp), CONFIG, "export.csv")
            summary = (Path(tmp) / "summary.html").read_text(encoding="utf-8")
        copy = html.unescape(summary)
        self.assertIn('2 Very late</span> <span style="color:#5d6b6f">·</span> <span', copy)
        self.assertIn("Very late (2)</th>", copy)
        self.assertIn("2 Very late · 2 Late · 1 Due · 1 No date", copy)  # the plain text the copy carries


class EscapingTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)
        self.result = dana(make_item(make_row(2, HOSTILE_NAME, "Dana Wu", job=HOSTILE_JOB,
                                              email_addr="a@example.com"), days=20))

    def tearDown(self):
        self._tmp.cleanup()

    def test_hostile_values_are_text_in_the_draft_the_page_and_the_gmail_copy(self):
        write_outputs(self.result, [], rows_of(self.result), self.out, CONFIG, "<i>export</i>.csv")
        _, plain, draft_html = parse(self.out / "email-dana-wu.eml")
        page = (self.out / "list-dana-wu.html").read_text(encoding="utf-8")
        summary = (self.out / "summary.html").read_text(encoding="utf-8")
        copy = re.search(r'<template class="gmhtml">(.*?)</template>', summary, re.S).group(1)
        for where, text in (("draft", draft_html), ("page", page), ("gmail copy", copy)):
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


class ListPageFileTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)
        self.result = make_result({
            "Dana Wu": [make_item(make_row(2, "Ann Bell", "Dana Wu"), days=20)],
            "Mike Torres": [make_item(make_row(3, "Bo Chan", "Mike Torres"), days=9)],
            "": [make_item(make_row(4, "Cy Dore", ""), days=9)],
        })

    def tearDown(self):
        self._tmp.cleanup()

    def write(self):
        return write_outputs(self.result, [], rows_of(self.result), self.out, CONFIG, "export.csv")

    def test_one_page_per_manager_next_to_the_drafts(self):
        paths = self.write()
        self.assertEqual([p.name for p in paths], ["summary.html", "email-dana-wu.eml", "email-mike-torres.eml",
                                                   "list-dana-wu.html", "list-mike-torres.html"])
        page = (self.out / "list-dana-wu.html").read_text(encoding="utf-8")
        self.assertTrue(page.startswith("<!DOCTYPE html>"))
        for part in ('<meta charset="utf-8">', '<meta name="generator" content="stuck-candidates">',
                     '<meta name="robots" content="noindex">',
                     "<title>Stuck candidates: 1 needs your attention (as of 30 Nov 2026)</title>",
                     "page-break-inside:avoid", "break-inside:avoid"):
            self.assertIn(part, page)
        self.assertIn(manager_list_html("Dana Wu", self.result.by_manager["Dana Wu"], AS_OF, CONFIG, "export.csv"),
                      page)
        self.assertEqual(dict(list_pages_for(self.result, CONFIG, "export.csv"))["Dana Wu"], page)
        self.assertNotIn("Cy Dore", page + (self.out / "list-mike-torres.html").read_text(encoding="utf-8"))

    def test_own_pages_are_replaced_and_other_files_left_alone(self):
        self.write()
        (self.out / "list-dana-wu.html").rename(self.out / "list-old-manager.html")  # from an earlier run
        (self.out / "list-mike-torres.html").write_text("someone else's page", encoding="utf-8")
        paths = self.write()
        self.assertFalse((self.out / "list-old-manager.html").exists())
        self.assertEqual((self.out / "list-mike-torres.html").read_text(encoding="utf-8"), "someone else's page")
        self.assertIn("list-mike-torres-2.html", [p.name for p in paths])
        self.assertIn("email-mike-torres-2.eml", [p.name for p in paths])  # a draft and its page share a name

    def test_summary_offers_the_page_in_each_managers_menu_and_the_html_copy(self):
        self.write()
        summary = (self.out / "summary.html").read_text(encoding="utf-8")
        self.assertIn('<a href="list-dana-wu.html">Download as a page</a>', summary)
        self.assertIn('<a href="list-mike-torres.html">Download as a page</a>', summary)
        self.assertEqual(summary.count('<template class="gmhtml">'), 2)
        copy = re.search(r'<template class="gmhtml">(.*?)</template>', summary, re.S).group(1)
        self.assertEqual(copy, manager_list_html("Dana Wu", self.result.by_manager["Dana Wu"], AS_OF, CONFIG,
                                                 "export.csv"))

    def test_page_without_drafts_offers_neither(self):
        page = render_summary(self.result, [], rows_of(self.result), CONFIG, "export.csv", {})
        self.assertNotIn('<template class="gmhtml">', page)
        self.assertNotIn("Download as a page", page)


class GmailCopyScriptTest(unittest.TestCase):
    def test_click_copies_html_and_plain_text_in_one_go_then_falls_back(self):
        from stuck_candidates.render.summary import SUMMARY_SCRIPT
        gm = SUMMARY_SCRIPT.split("$('.gm').forEach")[1].split("D.addEventListener('keydown'")[0]
        self.assertIn("navigator.clipboard.write([new ClipboardItem({'text/html':new Blob([h.innerHTML],"
                      "{type:'text/html'}),'text/plain':new Blob([t.value],{type:'text/plain'})})])", gm)
        self.assertIn("window.ClipboardItem&&navigator.clipboard&&navigator.clipboard.write", gm)
        # fallback 1: the plain text alone; fallback 2: the text box, selected
        self.assertIn("navigator.clipboard.writeText(t.value)", gm)
        self.assertIn("t.focus();t.select()", gm)
        # the click tries both formats first; the text alone only when that is missing or refused
        self.assertIn("{type:'text/plain'})})]).then(function(){show(true)},plain)}catch(e){plain()}}\n  else plain()",
                      gm)


if __name__ == "__main__":
    unittest.main()

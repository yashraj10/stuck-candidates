"""The upload page (stuck_candidates.web): called directly with a hand-built WSGI environ, plus one real server."""
from __future__ import annotations

import base64
import email
import email.policy
import importlib.util
import io
import json
import re
import tempfile
import threading
import unittest
import urllib.request
from contextlib import redirect_stderr
from datetime import date
from html import escape
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from stuck_candidates.render import upload
from stuck_candidates.web import app as web
from stuck_candidates.web.server import local_server
from stuck_candidates.core.config import apply_rules, load_config, rules_of
from stuck_candidates.core.reader import ExportError, read_export, read_export_bytes
from tests.support.pipeline_check import list_rows, settings_file, visible
from tests.integration.test_large_file import generate

ROOT = Path(__file__).resolve().parents[3]  # the repository root
SAMPLE = ROOT / "data" / "sample_export.csv"
FIXTURES = ROOT / "backend" / "tests" / "fixtures"
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                               "img-src data:; connect-src 'self'; form-action 'self'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex",
    "Cache-Control": "no-store",
}


def call(method="GET", path="/", body=b"", query="", length=None, headers=None):
    """Run the app once; returns (status code, headers, page text). `headers` are extra environ entries."""
    seen = {}

    def start_response(status, headers):
        seen["status"], seen["headers"] = status, dict(headers)

    environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query,
               "CONTENT_LENGTH": str(len(body) if length is None else length), "wsgi.input": io.BytesIO(body),
               **(headers or {})}
    page = b"".join(web.app(environ, start_response)).decode("utf-8")
    return int(seen["status"].split()[0]), seen["headers"], page


def check(body, query="as_of=2026-11-30", name="sample_export.csv", path="/check", rules=None):
    """POST a file the way the upload page does: the file name percent-encoded in the X-File-Name header, and any
    rules from the Rules screen as percent-encoded JSON in X-Rules (a str is sent as it is)."""
    headers = {"HTTP_X_FILE_NAME": quote(name, safe="")}
    if rules is not None:
        headers["HTTP_X_RULES"] = quote(rules if isinstance(rules, str) else json.dumps(rules), safe="")
    return call("POST", path, body, query, headers=headers)


def stuck_after(days: int, status: str = "New candidate") -> dict:
    """The default rules with one stage's days changed, as the Rules screen sends them."""
    rules = rules_of(load_config(None))
    next(s for s in rules["stages"] if s["status"] == status)["min_days"] = days
    return rules


class UploadPageTest(unittest.TestCase):
    def test_get_shows_the_upload_page(self):
        status, headers, page = call()
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertIn("Demo. Use made-up data only. Your file is checked in memory and is not stored.", page)
        self.assertIn('<input type="file" id="file"', page)
        # the date comes from the user's own clock, set by the page's script, not from the server's
        self.assertIn('<input type="date" id="asof" required>', page)
        self.assertIn("id('asof').value=today();", page)
        self.assertIn("t.getFullYear()+'-'+two(t.getMonth()+1)+'-'+two(t.getDate())", page)
        self.assertIn('id="try">Try the sample file</button>', page)
        self.assertIn("'sample_export.csv','2026-11-30'", page)
        # the sample is in the page, escaped, for the sample button to send
        sample = SAMPLE.read_text(encoding="utf-8-sig")
        self.assertIn(f'<textarea id="sample" hidden aria-hidden="true">{escape(sample)}</textarea>', page)

    def test_sample_post_gives_the_summary_page(self):
        status, _, page = check(SAMPLE.read_bytes())
        self.assertEqual(status, 200)
        self.assertIn('<h1>Stuck candidates<span class="c">23</span></h1>', page)
        # prompt 12: "Check another file" is only in the left menu, which shows beside every screen; the strip at
        # the top of the screens (that button and the paragraph about the two draft buttons) is gone
        self.assertEqual(page.count("Check another file"), 1)
        self.assertLess(page.index("Check another file"), page.index("<main>"))
        self.assertNotIn('class="webbar"', page)
        self.assertNotIn('class="notes"', page)  # no notice to show for the sample
        self.assertEqual(visible(page).count("Nothing is sent for you."), 1)
        self.assertIn("Made from sample_export.csv", page)
        self.assertEqual(len(list_rows(page)), 23)

    def test_drafts_are_data_links_with_the_clis_content(self):
        _, _, page = check(SAMPLE.read_bytes())
        links = re.findall(r'href="data:message/rfc822;base64,([^"]+)" download="([^"]+)">Download draft</a>', page)
        self.assertEqual([name for _, name in links], ["email-dana-wu.eml", "email-mike-torres.eml"])
        with tempfile.TemporaryDirectory() as tmp:
            from stuck_candidates.cli import main
            with redirect_stderr(io.StringIO()), mock.patch("sys.stdout", io.StringIO()):
                main([str(SAMPLE), "--as-of", "2026-11-30", "--out", tmp])
            for data, name in links:
                web_msg = email.message_from_bytes(base64.b64decode(data), policy=email.policy.default)
                cli_msg = email.message_from_bytes((Path(tmp) / name).read_bytes(), policy=email.policy.default)
                for header in ("To", "From", "Subject", "X-Unsent", "X-Stuck-Candidates"):
                    self.assertEqual(web_msg[header], cli_msg[header], header)
                for kind in ("plain", "html"):
                    self.assertEqual(web_msg.get_body((kind,)).get_content(),
                                     cli_msg.get_body((kind,)).get_content())
        to = email.message_from_bytes(base64.b64decode(links[0][0]), policy=email.policy.default)["To"]
        self.assertEqual(to.addresses[0].addr_spec, "dana.wu@example.com")

    def test_file_over_4_mb_gets_413(self):
        status, _, page = check(b"x" * (web.MAX_UPLOAD_BYTES + 1))
        self.assertEqual(status, 413)
        self.assertIn("The web version takes files up to 4 MB.", page)
        self.assertIn("python3 stuck.py your-export.csv", page)
        # the announced length alone is enough: the body is not read
        status, _, _ = call("POST", "/check", b"", "as_of=2026-11-30", length=5_000_000)
        self.assertEqual(status, 413)

    def test_file_with_no_status_column_gets_400_with_the_tools_message(self):
        body = b"Candidate Name,Email,Job Title\nAnn Bell,ann@example.com,Plumber\n"
        with self.assertRaises(ExportError) as raised:
            read_export_bytes(body, load_config(None))
        status, _, page = check(body)
        self.assertEqual(status, 400)
        self.assertIn(escape(str(raised.exception)), page)
        self.assertIn("The file has no &#x27;Status&#x27; column", page)

    def test_no_date_gets_400(self):
        for query in ("", "as_of="):
            with self.subTest(query=query):
                status, headers, page = check(SAMPLE.read_bytes(), query)
                self.assertEqual(status, 400)
                self.assertIn("The check needs the date to check as of; choose it with the date picker.", page)
                self.assertEqual(headers["X-Robots-Tag"], "noindex")

    def test_bad_date_gets_400(self):
        status, _, page = check(SAMPLE.read_bytes(), "as_of=30/11/2026")
        self.assertEqual(status, 400)
        self.assertIn("The as-of date could not be read", page)

    def test_unknown_path_404_and_wrong_method_405(self):
        self.assertEqual(call("GET", "/admin")[0], 404)
        status, headers, _ = call("GET", "/check")
        self.assertEqual((status, headers["Allow"]), (405, "POST"))
        status, headers, _ = call("PUT", "/")
        self.assertEqual((status, headers["Allow"]), (405, "GET, POST"))

    def test_every_response_has_the_security_headers(self):
        responses = [call(), check(SAMPLE.read_bytes()), check(b"x" * (web.MAX_UPLOAD_BYTES + 1)),
                     check(b"a,b\n1,2\n"), call("GET", "/nope"), call("PUT", "/")]
        with mock.patch.object(web, "find_stuck", side_effect=RuntimeError("boom")):
            responses.append(check(SAMPLE.read_bytes()))
        self.assertEqual([r[0] for r in responses], [200, 200, 413, 400, 404, 405, 500])
        for status, headers, _ in responses:
            for name, value in HEADERS.items():
                self.assertEqual(headers.get(name), value, f"{status} {name}")

    def test_script_in_the_file_name_is_escaped(self):
        status, _, page = check(SAMPLE.read_bytes(), name="<script>alert(1)</script>.csv")
        self.assertEqual(status, 200)
        self.assertNotIn("<script>alert", page)
        self.assertIn("Made from &lt;script&gt;alert(1)&lt;/script&gt;.csv", page)

    def test_an_error_inside_the_check_gives_500_without_details(self):
        with mock.patch.object(web, "find_stuck", side_effect=RuntimeError("Ana Kim ana.kim@example.com broke")):
            status, _, page = check(SAMPLE.read_bytes())
        self.assertEqual(status, 500)
        self.assertIn("Something went wrong while checking the file, and nothing was stored", page)
        for leaked in ("Traceback", "RuntimeError", "Ana Kim", "ana.kim", "sample_export.csv", 'File "'):
            self.assertNotIn(leaked, page)

    def test_a_page_too_big_keeps_the_longest_stuck_and_says_how_many_are_left_out(self):
        full = check(SAMPLE.read_bytes())[2]
        limit = len(full.encode()) - 20_000  # about half of the 23 rows' markup
        with mock.patch.object(web, "MAX_PAGE_BYTES", limit):
            status, _, page = check(SAMPLE.read_bytes())
        self.assertEqual(status, 200)
        self.assertLessEqual(len(page.encode()), limit)
        shown = list_rows(page)
        self.assertTrue(0 < len(shown) < 23, len(shown))
        self.assertEqual(shown, list_rows(full)[:len(shown)])  # the longest stuck, in order
        self.assertIn(f"The list shows the {len(shown)} longest stuck of 23, and leaves out {23 - len(shown)}.", page)
        self.assertIn('<h1>Stuck candidates<span class="c">23</span></h1>', page)  # numbers count the whole file
        self.assertIn('<span class="v">5</span>with no hiring manager', page)

    def test_a_file_with_tens_of_thousands_of_problems_keeps_its_stuck_list(self):
        """Over the size limit: drafts go first, then each Data problems group is cut to its first 200 entries,
        and only then the stuck list. Here the cut problems leave room for the whole list."""
        lines = SAMPLE.read_text(encoding="utf-8-sig").splitlines()
        body = "\n".join([lines[0], *(lines[1:] * 700)]) + "\n"  # every sample row 700 times: 32,000+ exact copies
        self.assertLess(len(body.encode()), web.MAX_UPLOAD_BYTES)
        status, _, page = check(body.encode(), name="many-problems.csv")
        self.assertEqual(status, 200)
        self.assertLessEqual(len(page.encode()), web.MAX_PAGE_BYTES)
        self.assertEqual(len(list_rows(page)), 23)  # the whole stuck list, nothing trimmed
        self.assertNotIn("too many stuck candidates for one web page", page)
        self.assertIn("<b>This file is too big to show every row on one web page.</b> Each group on the Data "
                      "problems and Not stuck screens shows its first 200; the command-line tool shows all of "
                      "them.", page)
        # counts stay true to the whole file
        problems = re.search(r'<h1>Data problems<span class="c">(\d+)</span></h1>', page)
        nav = re.search(r'href="#problems">Data problems<span class="ct">(\d+)</span>', page)
        self.assertEqual(problems.group(1), nav.group(1))
        groups = re.findall(r'<h2 class="gh">([^<]*)<span class="n">(\d+)</span></h2>(.*?)</div>',
                            page.split('id="problems"')[1].split('<section class="view" id="else"')[0], re.S)
        cut = [(name, int(n), body) for name, n, body in groups if int(n) > 200]
        self.assertTrue(cut)
        for name, n, group in cut:
            with self.subTest(name):
                self.assertEqual(group.count('<td class="r">'), 200)
                self.assertIn(f"<p>{n - 200:,} more not shown here. The command-line tool shows all of them: "
                              "run python3 stuck.py with this file on your computer.</p>", group)
        self.assertGreater(sum(int(n) for _, n, _ in groups if n), 10_000)
        # Everyone else is cut the same way: its tab counts stay whole, each group names at most 200 rows
        others = page.split('<section class="view" id="else"')[1].split('<section class="view" id="rules"')[0]
        copies = int(re.search(r'Exact copy<span class="k">(\d+)</span>', others).group(1))
        self.assertGreater(copies, 10_000)
        self.assertIn(f"<p>{copies - 200:,} more not shown here.", others)
        for group in re.findall(r'<div class="grp" data-g="\d+">(.*?)</div>', others, re.S):
            self.assertLessEqual(group.count('<td class="r">'), 200)
        self.assertIn('<h1>Stuck candidates<span class="c">23</span></h1>', page)

    def test_the_written_page_keeps_every_problem(self):
        lines = SAMPLE.read_text(encoding="utf-8-sig").splitlines()
        rows, issues = read_export_bytes(("\n".join([lines[0], *(lines[1:] * 10)]) + "\n").encode(), load_config(None))
        result = web.find_stuck(rows, load_config(None), date(2026, 11, 30))
        page = web.render_summary(result, issues, rows, load_config(None), "f.csv", {})
        self.assertNotIn("more not shown here", page)
        n = int(re.search(r'<h1>Data problems<span class="c">(\d+)</span></h1>', page).group(1))
        problems = page.split('id="problems"')[1].split('<section class="view" id="else"')[0]
        self.assertGreater(n, 200)
        self.assertEqual(problems.count('<td class="r">'), n)

    def test_bytes_and_path_read_the_same(self):
        config = load_config(None)
        for path in [SAMPLE, *sorted(FIXTURES.glob("*.csv"))]:
            with self.subTest(path.name):
                try:
                    expected = read_export(path, config)
                except ExportError as e:
                    with self.assertRaises(ExportError) as raised:
                        read_export_bytes(path.read_bytes(), config)
                    self.assertEqual(str(raised.exception), str(e))
                    continue
                self.assertEqual(read_export_bytes(path.read_bytes(), config), expected)


class VercelEntryPointTest(unittest.TestCase):
    def test_api_index_exposes_the_app_and_every_path_goes_to_it(self):
        spec = importlib.util.spec_from_file_location("vercel_entry", ROOT / "api" / "index.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertIs(module.app, web.app)
        config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
        self.assertEqual(config["rewrites"], [{"source": "/(.*)", "destination": "/api/index"}])
        # the function reads these at run time, so they must be in the project (Vercel bundles every file)
        self.assertTrue(upload.SAMPLE.is_file())
        self.assertTrue((ROOT / "backend" / "config" / "default.json").is_file())


class WebFixesTest(unittest.TestCase):
    """Follow-up fixes: drafts left out before the list is trimmed, file name in a header, size check in the
    browser, and routing that tolerates the path Vercel's rewrite passes on."""

    # 1. page too big: drafts go first, then the list is trimmed
    def test_ten_thousand_rows_leave_out_drafts_and_still_show_stuck_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp) / "big.csv"
            generate(export, 10_000, seed=1)
            config = load_config(None)
            from stuck_candidates.core.rules import find_stuck
            result = find_stuck(*[read_export(export, config)[0]], config, date(2026, 11, 30))
            total = sum(len(items) for items in result.by_manager.values())
            managers = [m for m, items in result.by_manager.items() if m and items]
            status, _, page = check(export.read_bytes(), name="big.csv")
        self.assertEqual(status, 200)
        self.assertLessEqual(len(page.encode()), web.MAX_PAGE_BYTES)
        self.assertNotIn("data:message/rfc822", page)
        self.assertNotIn(">Download draft</a>", page)
        self.assertNotIn("Write in Gmail", page)
        self.assertNotIn('<textarea class="gmtext"', page)
        self.assertNotIn('class="gmbox"', page)  # no paste box without a draft
        self.assertEqual(page.count('<span class="ct">Draft not included</span>'), len(managers))
        self.assertIn("This file is too large for the web version to include email drafts; run the tool on your "
                      "computer to get them.", page)
        shown = len(list_rows(page))
        self.assertGreater(shown, 0)
        self.assertIn(f'<h1>Stuck candidates<span class="c">{total}</span></h1>', page)  # true to the whole file
        if shown < total:
            self.assertIn(f"The list shows the {shown} longest stuck of {total}, and leaves out {total - shown}.",
                          page)

    def test_drafts_over_the_limit_are_left_out_and_the_list_is_kept_whole(self):
        with mock.patch.object(web, "MAX_INLINE_DRAFT_BYTES", 100):
            status, _, page = check(SAMPLE.read_bytes())
        self.assertEqual(status, 200)
        self.assertEqual(page.count('<span class="ct">Draft not included</span>'), 2)
        self.assertNotIn("Write in Gmail", page)
        self.assertNotIn('<textarea class="gmtext"', page)
        self.assertNotIn('class="gmbox"', page)  # no paste box without a draft
        self.assertNotIn("data:message/rfc822", page)
        self.assertIn("too large for the web version to include email drafts", page)
        self.assertEqual(len(list_rows(page)), 23)
        self.assertNotIn("longest stuck of", page)

    def test_drafts_under_the_limit_are_kept(self):
        _, _, page = check(SAMPLE.read_bytes())
        self.assertEqual(page.count(">Download draft</a>"), 2)
        self.assertEqual(page.count(">Write in Gmail</button>"), 2)
        self.assertEqual(page.count(">Open Gmail</a>"), 2)
        self.assertEqual(page.count('<textarea class="gmtext"'), 2)
        self.assertNotIn("body=", page)
        self.assertIn('href="https://mail.google.com/mail/?view=cm&amp;fs=1&amp;to=dana.wu%40example.com&amp;su=', page)
        self.assertIn("&quot;Write in Gmail&quot; copies the email text and shows how to paste it into a new Gmail "
                      "message.", page)  # prompt 12: in the drafts' info icon
        self.assertNotIn("Draft not included", page)
        self.assertNotIn("include email drafts", page)

    # prompt 12b: each manager's list as a table, copied for Gmail and offered as a page
    def test_each_included_manager_has_one_html_copy_and_one_page_link(self):
        from stuck_candidates.render.drafts import list_pages_for, manager_list_html
        config = load_config(None)
        rows = read_export(SAMPLE, config)[0]
        from stuck_candidates.core.rules import find_stuck
        result = find_stuck(rows, config, date(2026, 11, 30))
        _, _, page = check(SAMPLE.read_bytes())
        self.assertEqual(page.count('<template class="gmhtml">'), 2)
        links = re.findall(r'<a href="data:text/html;base64,([^"]+)" download="(list-[a-z-]+\.html)">'
                           r'Download as a page</a>', page)
        self.assertEqual([name for _, name in links], ["list-dana-wu.html", "list-mike-torres.html"])
        pages = dict(list_pages_for(result, config, "sample_export.csv"))
        for (data, _), manager in zip(links, ("Dana Wu", "Mike Torres")):
            self.assertEqual(base64.b64decode(data).decode("utf-8"), pages[manager])
            fragment = manager_list_html(manager, result.by_manager[manager], result.as_of, config,
                                         "sample_export.csv")
            self.assertIn(f'<template class="gmhtml">{fragment}</template>', page)
        self.assertIn("This list was made from sample_export.csv on 30 Nov 2026.", page)

    def test_html_copies_and_page_links_go_with_the_drafts(self):
        with mock.patch.object(web, "MAX_INLINE_DRAFT_BYTES", 100):
            _, _, page = check(SAMPLE.read_bytes())
        self.assertNotIn('<template class="gmhtml">', page)
        self.assertNotIn("data:text/html", page)
        self.assertNotIn("Download as a page", page)

    def test_twelve_thousand_rows_stay_under_the_limit_without_copies_or_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp) / "big.csv"
            generate(export, 12_000, seed=1)
            status, _, page = check(export.read_bytes(), name="big.csv")
        self.assertEqual(status, 200)
        self.assertLessEqual(len(page.encode()), web.MAX_PAGE_BYTES)
        self.assertIn("too large for the web version to include email drafts", page)
        for gone in ('<template class="gmhtml">', "data:text/html", "Download as a page", "Write in Gmail"):
            self.assertNotIn(gone, page)
        self.assertGreater(len(list_rows(page)), 0)

    def test_list_is_trimmed_only_after_the_drafts_are_gone(self):
        with mock.patch.object(web, "MAX_INLINE_DRAFT_BYTES", 100):
            full = check(SAMPLE.read_bytes())[2]
        limit = len(full.encode()) - 20_000
        with mock.patch.object(web, "MAX_INLINE_DRAFT_BYTES", 100), mock.patch.object(web, "MAX_PAGE_BYTES", limit):
            page = check(SAMPLE.read_bytes())[2]
        shown = len(list_rows(page))
        self.assertTrue(0 < shown < 23)
        self.assertIn("include email drafts", page)
        self.assertIn(f"The list shows the {shown} longest stuck of 23", page)

    # 2. the file name travels in a header, not the address
    def test_file_name_comes_from_the_header_not_the_query(self):
        _, _, page = check(SAMPLE.read_bytes(), query="as_of=2026-11-30&name=from-query.csv",
                           name="Ann's export <v2>.csv")
        self.assertIn("Made from Ann&#x27;s export &lt;v2&gt;.csv", page)
        self.assertNotIn("from-query", page)
        _, _, page = call("POST", "/check", SAMPLE.read_bytes(), "as_of=2026-11-30")
        self.assertIn("Made from upload.csv", page)

    def test_upload_page_sends_the_name_in_a_header(self):
        page = call()[2]
        self.assertIn("'X-File-Name':encodeURIComponent(name)", page)
        self.assertIn("fetch('/check?as_of='+encodeURIComponent(day),", page)
        self.assertNotIn("&name=", page)

    # 3. the browser refuses a file over 4 MB before sending it, with the server's own message
    def test_upload_page_checks_the_size_before_sending(self):
        page = call()[2]
        self.assertIn(f"if(f.size>{web.MAX_UPLOAD_BYTES}){{say(id('toobig').textContent);return}}", page)
        self.assertIn(f'<p id="toobig" hidden>{escape(web.TOO_BIG)}</p>', page)
        self.assertIn(escape(web.TOO_BIG), check(b"x" * (web.MAX_UPLOAD_BYTES + 1))[2])
        self.assertLess(page.index("f.size>"), page.index("f.arrayBuffer()"))

    # 4. routing after the rewrite
    def test_api_prefixes_are_stripped_before_routing(self):
        for path in ("/", "/api", "/api/", "/api/index", "/api/index/"):
            with self.subTest(path):
                status, _, page = call("GET", path)
                self.assertEqual(status, 200)
                self.assertIn("Try the sample file", page)
        for path in ("/check", "/api/check", "/api/index/check"):
            with self.subTest(path):
                status, _, page = check(SAMPLE.read_bytes(), path=path)
                self.assertEqual(status, 200)
                self.assertIn('<span class="c">23</span>', page)
        for path in ("/nope", "/api/nope", "/api/index/nope", "/apix", "/checks"):
            with self.subTest(path):
                self.assertEqual(call("GET", path)[0], 404)
        self.assertEqual(call("GET", "/api/index/check")[0], 405)

    def test_post_to_the_root_paths_runs_the_check(self):
        """The host may pass on the rewrite's destination instead of /check, so a POST there is a check too."""
        def same(page):  # each draft has a random MIME boundary, and each draft and list page names the file, so
            # compare with their links blanked out
            return re.sub(r'data:(message/rfc822|text/html);base64,[^"]*', "DRAFT",
                          page.replace("root post.csv", "sample_export.csv"))

        expected = check(SAMPLE.read_bytes(), path="/check")
        for path in ("/", "/api", "/api/", "/api/index", "/api/index/"):
            with self.subTest(path):
                status, headers, page = check(SAMPLE.read_bytes(), path=path, name="root post.csv")
                self.assertEqual(status, 200)
                self.assertEqual(len(list_rows(page)), 23)
                self.assertEqual(page.count(">Download draft</a>"), 2)
                self.assertIn("Made from root post.csv", page)
                self.assertEqual(same(page), same(expected[2]))
                self.assertEqual(status, expected[0])
        self.assertEqual(check(b"x" * (web.MAX_UPLOAD_BYTES + 1), path="/api/index")[0], 413)
        self.assertEqual(check(SAMPLE.read_bytes(), query="as_of=nope", path="/")[0], 400)

    def test_root_paths_take_get_and_post_only(self):
        for path in ("/", "/api", "/api/index"):
            for method in ("PUT", "DELETE", "PATCH"):
                with self.subTest(path=path, method=method):
                    status, headers, _ = call(method, path)
                    self.assertEqual((status, headers["Allow"]), (405, "GET, POST"))
        status, headers, _ = call("POST", "/nope")
        self.assertEqual(status, 404)


class RulesOnTheWebTest(unittest.TestCase):
    """Prompt 11: rules changed on the Rules screen, sent in X-Rules, and the numbers-only /count."""

    def dispositions(self, **kwargs):
        """Run a check and return (status, page, the dispositions the engine gave)."""
        seen = {}
        real = web.find_stuck

        def spy(*args):
            seen["result"] = real(*args)
            return seen["result"]

        with mock.patch.object(web, "find_stuck", side_effect=spy):
            status, _, page = check(SAMPLE.read_bytes(), **kwargs)
        return status, page, seen.get("result") and seen["result"].dispositions

    def test_rules_sent_match_a_settings_file_with_the_same_rules(self):
        rules = stuck_after(2)
        rules["stages"].append({"status": "Trial Shift", "min_days": 4, "closed": False, "flag_without_date": True,
                                "action": "Book it"})
        next(s for s in rules["stages"] if s["status"] == "Offer Sent").update(closed=True)
        rules["default_min_days"] = 6
        status, page, sent = self.dispositions(rules=rules)
        self.assertEqual(status, 200)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "same.json"
            path.write_text(json.dumps(apply_rules(load_config(None), rules)), encoding="utf-8")
            config = load_config(str(path))
        rows, _ = read_export(SAMPLE, config)
        self.assertEqual(sent, web.find_stuck(rows, config, date(2026, 11, 30)).dispositions)
        self.assertNotEqual(sent, self.dispositions()[2])
        # the page shows the rules used, and the file the page saves gives the same result again
        self.assertIn("A candidate is stuck after 2 or more days at New candidate", page)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stuck-settings.json"
            path.write_text(json.dumps(settings_file(page)), encoding="utf-8")
            again = load_config(str(path))
        self.assertEqual(web.find_stuck(read_export(SAMPLE, again)[0], again, date(2026, 11, 30)).dispositions, sent)

    def test_new_candidate_at_two_days_makes_25_stuck(self):
        status, page, _ = self.dispositions(rules=stuck_after(2))
        self.assertEqual(status, 200)
        self.assertIn('<h1>Stuck candidates<span class="c">25</span></h1>', page)
        self.assertEqual(len(list_rows(page)), 25)
        self.assertNotIn("Rules applied.", page)
        _, page, _ = self.dispositions(rules=stuck_after(2), query="as_of=2026-11-30&applied=1")
        self.assertIn("<b>Rules applied.</b>", page)
        self.assertLess(page.index("Rules applied."), page.index('<section class="view" id="stuck">'))
        status, _, body = check(SAMPLE.read_bytes(), path="/count", rules=stuck_after(2))
        self.assertEqual((status, json.loads(body)["stuck"]), (200, 25))

    def test_a_stage_changed_to_two_days_keeps_a_true_reason(self):
        _, page, _ = self.dispositions(rules=stuck_after(2))
        rows = re.findall(r'data-stage="New candidate" data-band="[^"]*" data-days="(\d+)".*?class="cl why" '
                          r'title="([^"]*)"', page, re.S)
        self.assertTrue(rows)
        self.assertIn("2", [days for days, _ in rows])  # stuck at 2 days: a "more than a week" reason would be false
        self.assertEqual({reason for _, reason in rows}, {"New candidate, not yet reviewed"})
        reasons = re.findall(r'class="cl why" title="([^"]*)"', page)
        self.assertEqual(len(reasons), 25)
        for reason in reasons:
            self.assertNotRegex(reason, r"\d|\bweeks?\b|\bdays?\b")

    def test_no_rules_means_the_settings_rules(self):
        self.assertEqual(self.dispositions()[2], self.dispositions(rules=rules_of(load_config(None)))[2])

    def test_bad_rules_get_400_with_the_checkers_message(self):
        cases = {
            "zero days": (stuck_after(0, "Offer Sent"),
                          "The Rules screen has a problem with the 'Offer Sent' stage: 'min_days' must be a whole "
                          "number of days from 1 to 365."),
            "over a year": (stuck_after(366),
                            "The Rules screen has a problem with the 'New candidate' stage: 'min_days' must be a whole "
                            "number of days from 1 to 365."),
            "general zero": (rules_of(load_config(None)) | {"default_min_days": 0},
                             "The Rules screen needs 'default_min_days' to be a whole number of days from 1 to 365."),
            "general over a year": (rules_of(load_config(None)) | {"default_min_days": 366},
                                    "The Rules screen needs 'default_min_days' to be a whole number of days from 1 "
                                    "to 365."),
            "decimal": ({"stages": [{"status": "New candidate", "min_days": 2.5}]},
                        "The Rules screen has a problem with the 'New candidate' stage: 'min_days' must be a whole "
                        "number of days from 1 to 365."),
            "unknown key": ({"stages": [{"status": "New candidate", "colour": "red"}]},
                            "'colour' is not a rule the tool knows"),
            "not json": ("{stages:", "The changed rules could not be read."),
            "bad percent-encoding": ("%FF", "The changed rules could not be read."),
        }
        for label, (rules, message) in cases.items():
            for path in ("/check", "/count"):
                with self.subTest(label, path=path):
                    if label == "bad percent-encoding":
                        status, _, page = call("POST", path, SAMPLE.read_bytes(), "as_of=2026-11-30",
                                               headers={"HTTP_X_RULES": "%FF"})
                    else:
                        status, _, page = check(SAMPLE.read_bytes(), path=path, rules=rules)
                    self.assertEqual(status, 400)
                    self.assertIn("<h1>These rules cannot be used</h1>", page)
                    self.assertIn(escape(message), page)
                    self.assertNotIn("Traceback", page)

    def test_rules_over_8000_bytes_get_400(self):
        rules = rules_of(load_config(None))
        rules["stages"][0]["action"] = "x" * web.MAX_RULES_BYTES
        for path in ("/check", "/count"):
            with self.subTest(path):
                status, _, page = check(SAMPLE.read_bytes(), path=path, rules=rules)
                self.assertEqual(status, 400)
                self.assertIn("The changed rules are too long to use", page)

    def test_count_gives_the_pages_numbers_and_nothing_else(self):
        for rules in (None, stuck_after(2), stuck_after(30)):
            with self.subTest(rules=rules and rules["stages"][0]["min_days"]):
                _, page, sent = self.dispositions(rules=rules)
                status, headers, body = check(SAMPLE.read_bytes(), path="/count", rules=rules)
                self.assertEqual(status, 200)
                self.assertEqual(headers["Content-Type"], "application/json")
                counts = json.loads(body)
                self.assertEqual(set(counts), {"stuck", "on_track", "finished"})
                values = list(sent.values())
                self.assertEqual(counts, {"stuck": values.count("stuck"), "on_track": values.count("on_track"),
                                          "finished": values.count("closed")})
                self.assertIn(f'<h1>Stuck candidates<span class="c">{counts["stuck"]}</span></h1>', page)
                self.assertIn(f'On track<span class="k">{counts["on_track"]}</span>', page)
                self.assertIn(f'Finished<span class="k">{counts["finished"]}</span>', page)
                for leaked in ("@", "Kai", "Dana", "sample_export", "Office Assistant"):
                    self.assertNotIn(leaked, body)

    def test_count_has_the_security_headers_and_the_checks_limits_and_paths(self):
        responses = {
            "ok": check(SAMPLE.read_bytes(), path="/count"),
            "api path": check(SAMPLE.read_bytes(), path="/api/count"),
            "api index path": check(SAMPLE.read_bytes(), path="/api/index/count"),
            "too big": check(b"x" * (web.MAX_UPLOAD_BYTES + 1), path="/count"),
            "no date": check(SAMPLE.read_bytes(), path="/count", query=""),
            "not a csv": check(b"a,b\n1,2\n", path="/count"),
            "get": call("GET", "/count"),
        }
        self.assertEqual({k: v[0] for k, v in responses.items()},
                         {"ok": 200, "api path": 200, "api index path": 200, "too big": 413, "no date": 400,
                          "not a csv": 400, "get": 405})
        for label, (status, headers, _) in responses.items():
            for name, value in HEADERS.items():
                self.assertEqual(headers.get(name), value, f"{label} {name}")

    def test_upload_page_sends_saved_rules_and_keeps_small_files_for_the_rules_screen(self):
        page = call()[2]
        self.assertIn("r=rules();if(r)h['X-Rules']=encodeURIComponent(r);", page)
        self.assertIn(f"if(u.length>{upload.MAX_KEPT_FILE_BYTES})", page)
        self.assertEqual(upload.MAX_KEPT_FILE_BYTES, 1_500_000)
        saved = escape(json.dumps(rules_of(load_config(None))))
        self.assertIn(f'<p class="saved" id="saved" data-rules="{saved}" hidden>This browser has its own rules, saved '
                      "from the Rules screen. They will be used for this check. "
                      '<a href="#" id="orig">Use the original rules</a></p>', page)
        self.assertIn("localStorage.removeItem('stuck-rules')", page)

    def test_results_page_menu_and_button_both_go_back_to_the_upload_page(self):
        page = check(SAMPLE.read_bytes())[2]
        nav = page.split('<nav class="nav"')[1].split("</nav>")[0]
        self.assertIn('As of 30 Nov 2026</p><a class="btn back" href="/">Check another file</a>', nav)
        self.assertEqual(page.count("Check another file"), 1)  # prompt 12: the button over the screens is gone

    # prompt 12: after applying, a short notice says so and how the stuck count changed
    def test_applied_notice_says_how_the_count_changed(self):
        for before, words in (("23", "25 candidates are stuck now, 2 more than before."),
                              ("27", "25 candidates are stuck now, 2 fewer than before."),
                              ("25", "25 candidates are stuck now, the same as before."),
                              ("", "25 candidates are stuck now."), ("2x", "25 candidates are stuck now.")):
            with self.subTest(before=before):
                page = check(SAMPLE.read_bytes(), query=f"as_of=2026-11-30&applied=1&before={before}",
                             rules=stuck_after(2))[2]
                self.assertIn(f'<div class="notes" role="status"><p><b>Rules applied.</b> {words}</p></div>', page)
                self.assertEqual(page.count("Rules applied."), 1)

    def test_rules_tag_in_the_menu_only_when_the_rules_in_use_differ(self):
        changed = check(SAMPLE.read_bytes(), rules=stuck_after(2))[2]
        self.assertIn('<a class="n" href="#rules">Rules<span class="chg">Changed</span></a>', changed)
        for page in (check(SAMPLE.read_bytes(), rules=stuck_after(8))[2], check(SAMPLE.read_bytes())[2]):
            self.assertIn('<a class="n" href="#rules">Rules</a>', page)  # the same rules as the original: no tag
            self.assertNotIn('<span class="chg">Changed</span>', page)

    def test_the_results_rules_screen_can_apply(self):
        page = check(SAMPLE.read_bytes())[2]
        self.assertIn('data-web="1" data-stuck="23"', page)
        self.assertIn('id="rapply">Apply rules</button>', page)
        self.assertNotIn("This page is a file on your computer", page)
        self.assertEqual(page.count("<script"), 1)


class RealServerTest(unittest.TestCase):
    def test_local_server_serves_the_page_and_logs_nothing(self):
        server = local_server(0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        log = io.StringIO()
        with redirect_stderr(log):
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                with urllib.request.urlopen(base + "/") as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.headers["X-Robots-Tag"], "noindex")
                    self.assertIn("Try the sample file", response.read().decode("utf-8"))
                request = urllib.request.Request(base + "/check?as_of=2026-11-30", data=SAMPLE.read_bytes(),
                                                 method="POST", headers={"X-File-Name": "secret-name.csv"})
                with urllib.request.urlopen(request) as response:
                    self.assertIn('<span class="c">23</span>', response.read().decode("utf-8"))
            finally:
                server.shutdown()
                server.server_close()
                thread.join()
        self.assertEqual(server.server_address[0], "127.0.0.1")
        self.assertNotIn("secret-name", log.getvalue())
        self.assertEqual(log.getvalue(), "")


if __name__ == "__main__":
    unittest.main()

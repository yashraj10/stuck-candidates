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

from stuck_candidates import web
from stuck_candidates.config import load_config
from stuck_candidates.reader import ExportError, read_export, read_export_bytes
from tests.pipeline_check import list_rows

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "data" / "sample_export.csv"
FIXTURES = ROOT / "tests" / "fixtures"
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                               "img-src data:; connect-src 'self'; form-action 'self'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex",
    "Cache-Control": "no-store",
}


def call(method="GET", path="/", body=b"", query="", length=None):
    """Run the app once; returns (status code, headers, page text)."""
    seen = {}

    def start_response(status, headers):
        seen["status"], seen["headers"] = status, dict(headers)

    environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query,
               "CONTENT_LENGTH": str(len(body) if length is None else length), "wsgi.input": io.BytesIO(body)}
    page = b"".join(web.app(environ, start_response)).decode("utf-8")
    return int(seen["status"].split()[0]), seen["headers"], page


def check(body, query="as_of=2026-11-30&name=sample_export.csv"):
    return call("POST", "/check", body, query)


class UploadPageTest(unittest.TestCase):
    def test_get_shows_the_upload_page(self):
        status, headers, page = call()
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertIn("Demo. Use made-up data only. Your file is checked in memory and is not stored.", page)
        self.assertIn('<input type="file" id="file"', page)
        self.assertIn(f'<input type="date" id="asof" value="{date.today().isoformat()}">', page)
        self.assertIn('id="try">Try the sample file</button>', page)
        self.assertIn("'sample_export.csv','2026-11-30'", page)
        # the sample is in the page, escaped, for the sample button to send
        sample = SAMPLE.read_text(encoding="utf-8-sig")
        self.assertIn(f'<textarea id="sample" hidden aria-hidden="true">{escape(sample)}</textarea>', page)

    def test_sample_post_gives_the_summary_page(self):
        status, _, page = check(SAMPLE.read_bytes())
        self.assertEqual(status, 200)
        self.assertIn('<h1>Stuck candidates<span class="c">23</span></h1>', page)
        self.assertIn('<a class="btn q" href="/">Check another file</a>', page)
        self.assertLess(page.index("Check another file"), page.index("<header>"))
        self.assertIn("Made from sample_export.csv", page)
        self.assertEqual(len(list_rows(page)), 23)

    def test_drafts_are_data_links_with_the_clis_content(self):
        _, _, page = check(SAMPLE.read_bytes())
        links = re.findall(r'href="data:message/rfc822;base64,([^"]+)" download="([^"]+)">Open draft</a>', page)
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

    def test_bad_date_gets_400(self):
        status, _, page = check(SAMPLE.read_bytes(), "as_of=30/11/2026&name=x.csv")
        self.assertEqual(status, 400)
        self.assertIn("The as-of date could not be read", page)

    def test_unknown_path_404_and_wrong_method_405(self):
        self.assertEqual(call("GET", "/admin")[0], 404)
        status, headers, _ = call("GET", "/check")
        self.assertEqual((status, headers["Allow"]), (405, "POST"))
        status, headers, _ = call("POST", "/")
        self.assertEqual((status, headers["Allow"]), (405, "GET"))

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
        status, _, page = check(SAMPLE.read_bytes(), "as_of=2026-11-30&name=%3Cscript%3Ealert(1)%3C/script%3E.csv")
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
        self.assertTrue(web.SAMPLE.is_file())
        self.assertTrue((ROOT / "config" / "default.json").is_file())


class RealServerTest(unittest.TestCase):
    def test_local_server_serves_the_page_and_logs_nothing(self):
        server = web.local_server(0)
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
                request = urllib.request.Request(base + "/check?as_of=2026-11-30&name=secret-name.csv",
                                                 data=SAMPLE.read_bytes(), method="POST")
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

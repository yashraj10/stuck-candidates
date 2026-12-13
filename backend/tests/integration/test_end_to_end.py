"""The whole command, run as the office manager would run it."""
from __future__ import annotations

import email
import html
import email.policy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support.pipeline_check import list_rows, section, visible

ROOT = Path(__file__).resolve().parents[3]  # the repository root
SAMPLE = ROOT / "data" / "sample_export.csv"


def run_cli(*args, cwd=ROOT):
    return subprocess.run([sys.executable, str(ROOT / "stuck.py"), *args], capture_output=True, text=True, cwd=cwd)


def plain_body(path: Path) -> tuple[email.message.EmailMessage, str]:
    msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    return msg, msg.get_body(("plain",)).get_content()


class SampleRunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_sample_writes_summary_and_two_drafts(self):
        out = self.tmp / "results"
        result = run_cli(str(SAMPLE), "--as-of", "2026-11-30", "--out", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            sorted(p.name for p in out.iterdir()),
            ["email-dana-wu.eml", "email-mike-torres.eml", "list-dana-wu.html", "list-mike-torres.html", "summary.html"]
        )

        msg, plain = plain_body(out / "email-dana-wu.eml")
        self.assertEqual(msg["To"].addresses[0].addr_spec, "dana.wu@example.com")
        self.assertEqual(sum(1 for line in plain.splitlines() if line.startswith("- ")), 13)
        msg, _ = plain_body(out / "email-mike-torres.eml")
        self.assertEqual(msg["To"].addresses[0].addr_spec, "mike.torres@example.com")

        summary = (out / "summary.html").read_text(encoding="utf-8")
        self.assertIn('<span class="tip" id="i-else">The file has 47 rows. Every row is on the stuck list or in one of '
                      "these groups.</span>", summary)
        self.assertIn('<a class="n" href="#stuck">Stuck<span class="ct">23</span></a>', summary)
        for heading, n in (("On track", 14), ("Finished", 4), ("Exact copy", 1), ("Older row replaced", 2),
                           ("No status date", 3)):
            self.assertIn(f'<h2 class="gh">{heading}<span class="n">{n}</span></h2>', summary)
        self.assertIn('<h1>Stuck candidates<span class="c">23</span></h1>', summary)
        self.assertIn('<a class="btn cta" href="email-dana-wu.eml">Download draft</a>', summary)

        self.assertIn(f"Files written to {out}", result.stdout)
        self.assertIn(f"Summary page: {out / 'summary.html'}", result.stdout)
        # prompt 12b: each manager's list as a page, listed after the drafts
        self.assertIn(f"  Email draft:  {out / 'email-mike-torres.eml'}\n  List page:    {out / 'list-dana-wu.html'}\n"
                      f"  List page:    {out / 'list-mike-torres.html'}\n", result.stdout)
        self.assertIn(f"Email draft:  {out / 'email-dana-wu.eml'}", result.stdout)
        self.assertIn(f"Email draft:  {out / 'email-mike-torres.eml'}", result.stdout)
        self.assertTrue(result.stdout.rstrip().endswith(
            f"Open {out / 'summary.html'} in your browser, check it, then send each draft."
        ))

    def test_text_that_looks_like_code_is_flagged_and_the_candidate_still_listed(self):
        export = self.tmp / "suspect.csv"
        export.write_text(
            "Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date\n"
            '"=HYPERLINK(""http://x.example"",""Ann"")",ann@example.com,<b>Plumber</b>,Dana Wu,New candidate,2026-11-01\n'
            "Bo Chan,bo@example.com,Plumber,Dana Wu,New candidate,2026-11-01\n", encoding="utf-8")
        out = self.tmp / "suspect"
        result = run_cli(str(export), "--as-of", "2026-11-30", "--out", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        page = (out / "summary.html").read_text(encoding="utf-8")
        names = [name for _, _, name in list_rows(page)]
        self.assertIn(html.escape('=HYPERLINK("http://x.example","Ann")'), names)  # still on the stuck list
        self.assertEqual(len(names), 2)
        problems = section(page, "problems")
        self.assertIn("Names or titles that look like code or a formula (kept; check them)", problems)
        self.assertIn(html.escape("The candidate name on row 2 looks like code or a formula "
                                  """('=HYPERLINK("http://x.example","Ann")'), so check it in Discovered. """
                                  "The row was kept."), problems)
        self.assertIn(html.escape("The job title on row 2 looks like code or a formula ('<b>Plumber</b>')"), problems)
        self.assertNotIn("<b>Plumber</b>", page)  # still escaped everywhere it is shown
        _, plain = plain_body(out / "email-dana-wu.eml")
        self.assertIn('=HYPERLINK("http://x.example","Ann")', plain)  # the draft lists them as before

    def test_sample_still_reports_18_data_problems(self):
        result = run_cli(str(SAMPLE), "--as-of", "2026-11-30", "--out", str(self.tmp / "s"))
        self.assertIn("Data problems found:  18", result.stdout)
        self.assertIn("Rows in the file:     47", result.stdout)
        self.assertIn("Stuck: 23", result.stdout)

    def test_internal_outcome_names_never_shown(self):
        # Prompt 06 item 2: page, drafts and terminal use plain words only
        for fixture in (SAMPLE, ROOT / "backend" / "tests" / "fixtures" / "kitchen_sink.csv"):
            out = self.tmp / fixture.stem
            result = run_cli(str(fixture), "--as-of", "2026-11-30", "--out", str(out))
            self.assertEqual(result.returncode, 0, result.stderr)
            shown = [result.stdout, *(p.read_text(encoding="utf-8") for p in out.iterdir())]
            shown = [visible(t) for t in shown]  # what a person reads, not the script or attributes
            for text in shown:
                for word in ("superseded", "closed", "disposition"):
                    self.assertNotIn(word, text.lower(), fixture.name)

    def test_default_folder_is_out_and_the_as_of_date(self):
        result = run_cli(str(SAMPLE), "--as-of", "2026-11-30", cwd=self.tmp)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.tmp / "out" / "2026-11-30" / "summary.html").exists())
        self.assertIn("Open out/2026-11-30/summary.html in your browser", result.stdout)

    def test_no_file_and_no_serve_is_one_plain_sentence(self):
        result = run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.strip(),
                         "Give the CSV file to check, for example: python3 stuck.py data/sample_export.csv")

    def test_empty_file_writes_summary_and_no_drafts(self):
        export = self.tmp / "empty.csv"
        export.write_bytes(b"")
        out = self.tmp / "results"
        result = run_cli(str(export), "--as-of", "2026-11-30", "--out", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([p.name for p in out.iterdir()], ["summary.html"])
        summary = (out / "summary.html").read_text(encoding="utf-8")
        self.assertIn("The file has no candidate rows", summary)
        self.assertIn("the file had no candidates", summary)
        self.assertIn("No email drafts", result.stdout)

    def test_folder_that_cannot_be_written_is_one_plain_sentence(self):
        blocker = self.tmp / "not-a-folder"
        blocker.write_text("x")
        result = run_cli(str(SAMPLE), "--as-of", "2026-11-30", "--out", str(blocker))
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1)
        self.assertIn(str(blocker), result.stderr)


if __name__ == "__main__":
    unittest.main()

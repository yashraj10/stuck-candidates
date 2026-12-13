"""Run the whole pipeline (reader -> rules -> output) on a file and check nothing went missing.

Shared by the messy-input and large-file tests. Not a test module itself.
"""
from __future__ import annotations

import email
import email.policy
import io
from dataclasses import dataclass
from datetime import date
from html import escape
from pathlib import Path

from stuck_candidates.config import load_config
from stuck_candidates.models import Result
from stuck_candidates.output import write_outputs
from stuck_candidates.reader import SKIP_CODES, Issue, Row, read_export
from stuck_candidates.rules import find_stuck

CONFIG = load_config(None)
AS_OF = date(2026, 11, 30)


@dataclass
class Run:
    rows: list[Row]
    reader_issues: list[Issue]
    result: Result
    summary: str             # summary.html as text
    drafts: dict[str, str]   # file name -> plain-text body

    @property
    def issues(self) -> list[Issue]:
        return [*self.reader_issues, *self.result.issues]

    @property
    def codes(self) -> set[str]:
        return {i.code for i in self.issues}


def run_pipeline(path: Path, out_dir: Path) -> Run:
    rows, reader_issues = read_export(path, CONFIG)
    result = find_stuck(rows, CONFIG, AS_OF)
    write_outputs(result, reader_issues, rows, out_dir, CONFIG, path.name)
    drafts = {}
    for eml in sorted(Path(out_dir).glob("email-*.eml")):
        msg = email.message_from_bytes(eml.read_bytes(), policy=email.policy.default)
        drafts[eml.name] = msg.get_body(("plain",)).get_content()
    return Run(rows, reader_issues, result, (Path(out_dir) / "summary.html").read_text(encoding="utf-8"), drafts)


def assert_accounted(test, path: Path, run: Run) -> None:
    """Every data line in the file is a row with one disposition, or a skipped row named in an issue.

    Assumes no quoted value spans lines (true for every file this is used on).
    """
    test.assertEqual(set(run.result.dispositions), {r.line for r in run.rows}, path.name)
    skipped = {i.line for i in run.reader_issues if i.code in SKIP_CODES}
    test.assertFalse(skipped & {r.line for r in run.rows}, path.name)
    text = path.read_text(encoding="utf-8-sig") if path.stat().st_size else ""
    if text.lower().startswith("sep="):  # Excel hides this line, so the header is still row 1
        text = text.partition("\n")[2]
    n_lines = len(list(io.StringIO(text, newline="")))
    if run.rows or skipped:  # header on line 1, so data is lines 2..n
        test.assertEqual({r.line for r in run.rows} | skipped, set(range(2, n_lines + 1)), path.name)


def assert_told(test, run: Run, *codes: str) -> None:
    """Each expected issue code is present, and every issue's message is on the summary page."""
    for code in codes:
        test.assertIn(code, run.codes)
    for issue in run.issues:
        test.assertIn(escape(issue.message), run.summary, issue.code)

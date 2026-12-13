"""Run the whole pipeline (reader -> rules -> output) on a file and check nothing went missing.

Shared by the messy-input and large-file tests. Not a test module itself.
"""
from __future__ import annotations

import email
import email.policy
import io
import re
from collections import Counter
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
    manager_drafts: dict[str, tuple[str, str]]  # hiring manager -> (plain-text body, HTML body)

    @property
    def issues(self) -> list[Issue]:
        return [*self.reader_issues, *self.result.issues]

    @property
    def codes(self) -> set[str]:
        return {i.code for i in self.issues}


def run_pipeline(path: Path, out_dir: Path) -> Run:
    rows, reader_issues = read_export(path, CONFIG)
    result = find_stuck(rows, CONFIG, AS_OF)
    written = write_outputs(result, reader_issues, rows, out_dir, CONFIG, path.name)
    drafts, manager_drafts = {}, {}
    managers = [m for m, items in result.by_manager.items() if m and items]  # write_outputs keeps this order
    for manager, eml in zip(managers, written[1:]):
        msg = email.message_from_bytes(eml.read_bytes(), policy=email.policy.default)
        drafts[eml.name] = msg.get_body(("plain",)).get_content()
        manager_drafts[manager] = (drafts[eml.name], msg.get_body(("html",)).get_content())
    summary = (Path(out_dir) / "summary.html").read_text(encoding="utf-8")
    return Run(rows, reader_issues, result, summary, drafts, manager_drafts)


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
    assert_listed(test, path, run)


def assert_listed(test, path: Path, run: Run) -> None:
    """Every stuck row is in the summary page's one list (with its manager, or none), and every stuck row with a
    hiring manager is in that manager's draft (plain text and HTML)."""
    expected = Counter(
        (str(i.row.line), escape(manager), escape(i.row.name or i.row.email))
        for manager, items in run.result.by_manager.items() for i in items
    )
    test.assertEqual(Counter(list_rows(run.summary)), expected, f"{path.name}: the summary page's list")
    for manager, items in run.result.by_manager.items():
        if not manager:
            continue
        cells = Counter(escape(i.row.name or i.row.email) for i in items)
        plain, html = run.manager_drafts[manager]
        lines = Counter(
            f"- {_one_line(i.row.name or i.row.email)}"
            + (f" <{_one_line(i.row.email)}>" if i.row.name and i.row.email else "")
            for i in items
        )
        test.assertEqual(Counter(line for line in plain.splitlines() if line.startswith("- ")), lines,
                         f"{path.name}: {manager}'s plain-text draft")
        test.assertEqual(Counter(re.findall(r"<tr><td>([^<]*)</td>", html)), cells, f"{path.name}: {manager}'s HTML draft")


LIST_ROW = re.compile(r'<tbody class="c [^"]*" data-id="(\d+)" data-mgr="([^"]*)".*?<span class="nm" title="[^"]*">([^<]*)</span>')


def list_rows(page: str) -> list[tuple[str, str, str]]:
    """(spreadsheet row, hiring manager, name) for each row of the summary page's list, in page order."""
    return LIST_ROW.findall(page)


def section(page: str, section_id: str) -> str:
    """The part of the summary page inside one screen, <section class="view" id="...">."""
    return page.split(f'<section class="view" id="{section_id}">')[1].split("</section>")[0]


def fold(page: str, heading: str) -> str:
    """The rest of the group whose heading is `heading` then its count: the count, then its table."""
    return page.split(f'<h2 class="gh">{heading}<span class="n">')[1].split("</div>")[0]


def _one_line(text: str) -> str:
    return " ".join(text.split())


def assert_told(test, run: Run, *codes: str) -> None:
    """Each expected issue code is present, and every issue's message is on the summary page."""
    for code in codes:
        test.assertIn(code, run.codes)
    for issue in run.issues:
        test.assertIn(escape(issue.message), run.summary, issue.code)

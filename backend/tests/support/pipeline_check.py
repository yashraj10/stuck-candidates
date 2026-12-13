"""Run the whole pipeline (reader -> rules -> output) on a file and check nothing went missing.

Shared by the messy-input and large-file tests. Not a test module itself.
"""
from __future__ import annotations

import email
import email.policy
import html
import io
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from html import escape
from pathlib import Path

from stuck_candidates.core.config import load_config
from stuck_candidates.core.models import Result
from stuck_candidates.render.writer import write_outputs
from stuck_candidates.core.reader import SKIP_CODES, Issue, Row, read_export
from stuck_candidates.core.rules import find_stuck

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
        test.assertEqual(Counter(re.findall(r'<tr><td style="[^"]*"><b>([^<]*)</b>', html)), cells,
                         f"{path.name}: {manager}'s HTML draft")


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


def rules_form(page: str) -> tuple[dict, list[dict], int]:
    """The Rules screen's form as its script reads it: (the settings in data-settings, one dict per stage row with
    status, reason, days, finished, no_date, action, original, days_disabled, and the "Any other stage" days)."""
    form = re.search(r'<form class="rules" id="rform"[^>]*data-settings="([^"]*)"[^>]*>(.*?)</form>', page, re.S)
    settings, body = json.loads(html.unescape(form.group(1))), form.group(2)
    rows = []
    for m in re.finditer(r'<tr data-status="([^"]*)" data-reason="([^"]*)" data-o="([^"]*)"[^>]*>(.*?)</tr>', body, re.S):
        cells = m.group(4)
        days = re.search(r'class="dy"[^>]*value="(\d+)"[^>]*>', cells)
        rows.append({
            "status": html.unescape(m.group(1)), "reason": html.unescape(m.group(2)),
            "original": json.loads(html.unescape(m.group(3))), "days": int(days.group(1)),
            "days_disabled": " disabled" in days.group(0),
            "finished": bool(re.search(r'class="fn" checked', cells)),
            "no_date": bool(re.search(r'class="nd" checked', cells)),
            "action": html.unescape(re.search(r'class="ac" value="([^"]*)"', cells).group(1)),
        })
    other = int(re.search(r'id="dother"[^>]*value="(\d+)"', body).group(1))
    return settings, rows, other


def settings_file(page: str) -> dict:
    """The settings file "Download settings file" saves, built from the form the way the page's script builds it."""
    settings, rows, other = rules_form(page)
    stages = []
    for r in rows:
        if r["finished"]:
            stages.append({"status": r["status"], "closed": True})
            continue
        stage = {"status": r["status"], "min_days": r["days"], "reason": r["reason"], "action": r["action"].strip()}
        if r["no_date"]:
            stage["flag_without_date"] = True
        stages.append(stage)
    return {**settings, "stages": stages, "default_min_days": other}


def info(key: str, about: str, text: str) -> tuple[str, str]:
    """An info icon as the page writes it: (its button, its text)."""
    return (f'<button type="button" class="info" aria-label="About {about}" aria-describedby="i-{key}" '
            f'aria-expanded="false" hidden>i</button>', f'<span class="tip" id="i-{key}">{text}</span>')


def tip_text(page: str, key: str) -> str:
    """The text of one info icon, as written in the page (HTML)."""
    return page.split(f'<span class="tip" id="i-{key}">')[1].split("</span>")[0]


def visible(page: str) -> str:
    """The words a person reads: the script, the tags and their attributes (such as the settings file the Rules
    screen saves, whose keys include "closed") left out."""
    return re.sub(r"<[^>]*>", " ", re.sub(r"<script>.*?</script>", " ", page, flags=re.S))

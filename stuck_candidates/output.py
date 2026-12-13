"""Write one email draft per hiring manager and one summary page for the office manager."""
from __future__ import annotations

import email.policy
import re
import unicodedata
from datetime import date, datetime
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from email.parser import BytesHeaderParser
from html import escape
from pathlib import Path
from typing import Optional

from .config import text_key
from .models import DISPOSITIONS, SKIPPED_LABEL, Result, StuckItem, outcome_label
from .reader import SKIP_CODES, Issue, Row
from .rules import DEFAULT_ACTION, _with_first_spellings, candidate_key

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
EML_POLICY = email.policy.default.clone(linesep="\r\n")  # .eml files use CRLF line endings
DRAFT_HEADER = "X-Stuck-Candidates"  # value "draft": marks a draft this tool wrote, so a rerun may replace it
GENERATOR_META = '<meta name="generator" content="stuck-candidates">'  # the same mark on summary.html

# Plain-English heading per issue code, in the order the groups are shown.
ISSUE_HEADINGS = {
    "empty_file": "The file has no candidate rows",
    "encoding": "The file was not saved as UTF-8",
    "missing_column": "Columns missing from the file (left blank)",
    "unknown_column": "Columns the tool does not know (ignored)",
    "unclosed_quote": "Rows with an unmatched quotation mark",
    "date_order": "Order of day and month in dates",
    "blank_row": "Empty rows (skipped)",
    "repeated_header": "Rows that repeat the column headings (skipped)",
    "no_identity": "Rows with no name or email (skipped)",
    "extra_fields": "Rows with more values than columns (extra values ignored)",
    "bad_email": "Emails that are not email addresses (left blank)",
    "blank_status": "Candidates with no status",
    "blank_manager": "Candidates with no hiring manager",
    "blank_date": "Candidates with no status date",
    "bad_date": "Candidates whose status date could not be read",
    "bad_score": "Candidates whose assessment score is not a whole number",
    "matched_by_name": "Candidates with no email, matched by name (check them)",
    "duplicate_row": "Rows that appear twice (counted once)",
    "status_conflict": "Candidates with two statuses for the same job (the latest was used)",
    "ambiguous_job": "Job titles used by more than one hiring manager (treated as separate jobs)",
    "unknown_status": "Statuses the tool does not know (general rule used)",
    "future_date": "Candidates whose status date is in the future (not checked)",
}
class OutputError(Exception):
    """The output folder cannot be used. The message is shown to the user."""


NO_DECISION = "no_decision"  # a row the rules gave no disposition; should not happen, but never hide it
OPEN_UP_TO = 10   # an "Everyone else, and why" group this long or shorter starts open
LONG_GROUP = 20   # a "Data problems" group longer than this starts collapsed

CSS = """
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
       max-width: 1100px; margin: 2em auto; padding: 0 1em; color: #222; line-height: 1.4; }
h1 { font-size: 1.6em; } h2 { margin-top: 2em; border-bottom: 1px solid #ccc; }
table { border-collapse: collapse; width: 100%; margin: 0.5em 0 1.5em; }
th, td { border: 1px solid #bbb; padding: 0.35em 0.5em; text-align: left; vertical-align: top; }
th { background: #f0f0f0; }
.warn { color: #a40000; font-weight: bold; }
.muted { color: #666; }
"""


def write_outputs(
    result: Result, reader_issues: list[Issue], rows: list[Row], out_dir, config: dict, source_name: str
) -> list[Path]:
    """Write summary.html and one email-<slug>.eml per named manager. Returns the paths, summary first.

    Only files this tool wrote are replaced: a draft name taken by someone else's file moves to the next
    free name, and a summary.html the tool did not write stops the run (OutputError) before anything is written.
    """
    out = Path(out_dir)
    summary = out / "summary.html"
    if summary.is_file() and GENERATOR_META not in summary.read_text(encoding="utf-8", errors="replace"):
        raise OutputError(
            f"The folder {out} already has a summary.html that this tool did not write, so nothing was saved; "
            "please choose another folder with --out."
        )
    out.mkdir(parents=True, exist_ok=True)
    slugs: set[str] = set()  # draft names in use; someone else's email-*.eml keeps its name
    for old in out.glob("email-*.eml"):
        if _is_own_draft(old):
            old.unlink()
        else:
            slugs.add(old.name[len("email-"):-len(".eml")])

    addresses = _manager_addresses(config)
    sender_text = config.get("office_manager_email", "")
    sender = _address("", sender_text) if isinstance(sender_text, str) and sender_text.strip() else None
    drafts = []  # (manager, address text or "", problem with the address or "", items, file name)
    eml_paths = []
    for manager, items in result.by_manager.items():
        if not manager or not items:
            continue
        raw_address = addresses.get(_key(manager), "")
        to = _address(manager, raw_address) if raw_address else None
        if not raw_address:
            problem = "no email address on file; add one to the settings file"
        elif to is None:
            problem = f"the email address on file ({raw_address}) is not valid; fix it in the settings file"
        else:
            problem = ""
        path = out / f"email-{_unique_slug(manager, slugs)}.eml"
        path.write_bytes(_draft(manager, items, result.as_of, to, sender).as_bytes(policy=EML_POLICY))
        eml_paths.append(path)
        drafts.append((manager, raw_address if to else "", problem, items, path.name))

    summary.write_text(
        _summary(result, reader_issues, rows, drafts, source_name, datetime.now(), out, config),
        encoding="utf-8",
    )
    return [summary, *eml_paths]


# ---------- email drafts ----------

def _draft(
    manager: str, items: list[StuckItem], as_of: date, to: Optional[Address], sender: Optional[Address]
) -> EmailMessage:
    msg = EmailMessage()
    if to:
        msg["To"] = to
    if sender:
        msg["From"] = sender
    n, people = len(items), len({candidate_key(i.row) for i in items})
    count = str(n) if people == n else f"{n} applications from {_count(people, 'candidate')}"
    msg["Subject"] = f"Stuck candidates: {count} {'needs' if n == 1 else 'need'} your attention (as of {_day(as_of)})"
    msg["X-Unsent"] = "1"
    msg[DRAFT_HEADER] = "draft"

    name = _one_line(manager)
    who = f"{n} of your candidates" if people == n else f"{n} applications from {people} of your candidates"
    opening = (
        f"{who} {'has' if n == 1 else 'have'} been waiting longer than they should "
        f"as of {_day(as_of)}. The longest wait is first."
    )
    closing = "Please update their status in Discovered once you have acted. Thank you."

    lines = [f"Hello {name},", "", opening]
    for job, job_items in _by_job(items):
        lines += ["", job, "-" * len(job)]
        for item in job_items:
            lines += _plain_item(item)
    lines += ["", closing, ""]
    msg.set_content("\n".join(lines))

    parts = [f"<p>Hello {escape(name)},</p>", f"<p>{escape(opening)}</p>"]
    for job, job_items in _by_job(items):
        parts += [f"<h3>{escape(job)}</h3>", _items_table(job_items, show_job=False)]
    parts.append(f"<p>{escape(closing)}</p>")
    msg.add_alternative(_page(msg["Subject"], "\n".join(parts)), subtype="html")
    return msg


def _plain_item(item: StuckItem) -> list[str]:
    row = item.row
    who = _one_line(row.name or row.email)
    lines = [f"- {who}" + (f" <{_one_line(row.email)}>" if row.name and row.email else "")]
    lines.append(f"  Why: {_one_line(item.reason)}")
    lines.append(f"  Waiting: {_one_line(waiting(item))}")
    lines.append(f"  Next step: {_one_line(item.action)}")
    if row.score is not None:
        lines.append(f"  Assessment score: {row.score}")
    if item.also_applying:
        lines.append(f"  Also applying for: {_one_line(', '.join(item.also_applying))}")
    return lines


def _by_job(items: list[StuckItem]) -> list[tuple[str, list[StuckItem]]]:
    """Group by job title, keeping the order inside each group.

    Groups go by their longest-waiting candidate, so the worst case is at the top;
    a group whose candidates all have no date goes last. Ties keep first appearance.
    """
    groups: dict[str, list[StuckItem]] = {}
    for item in items:
        groups.setdefault(_one_line(item.row.job_title) or "No job title", []).append(item)
    known = {job: [i.days for i in group if i.days is not None] for job, group in groups.items()}
    return sorted(groups.items(), key=lambda g: (not known[g[0]], -max(known[g[0]], default=0)))


# ---------- summary page ----------

def _summary(
    result: Result, reader_issues: list[Issue], rows: list[Row], drafts: list, source_name: str, now: datetime,
    out_dir: Path, config: dict,
) -> str:
    issues = [*reader_issues, *result.issues]
    unassigned = result.by_manager.get("", [])
    parts = [
        f"<h1>Stuck candidates: {escape(source_name)}</h1>",
        f"<p>As of {_day(result.as_of)}. Generated {_day(now.date())} at {now:%H:%M}.</p>",
        "<h2>What to do now</h2>",
        _to_do_html(len(drafts), len(unassigned), len(issues), out_dir),
    ]
    counts = _disposition_counts(result, rows)
    skipped = sum(1 for i in reader_issues if i.code in SKIP_CODES)
    parts += ["<h2>Totals</h2>", _totals_html(len(rows), skipped, counts)]
    if counts.get(NO_DECISION):
        parts.append(
            f'<p class="warn">{counts[NO_DECISION]} rows were given no decision by the tool. '
            "This is a fault in the tool; please report it.</p>"
        )

    parts.append("<h2>Email drafts written</h2>")
    if drafts:
        body = "".join(
            f"<tr><td>{escape(manager)}</td><td>"
            + (f'<span class="warn">{escape(problem)}</span>' if problem else escape(address))
            + f"</td><td>{len(items)}</td><td>{escape(file_name)}</td></tr>"
            for manager, address, problem, items, file_name in drafts
        )
        parts.append(
            "<table><tr><th>Hiring manager</th><th>Email address</th><th>Applications</th><th>File</th></tr>"
            f"{body}</table>"
        )
    elif not rows:
        parts.append("<p>No drafts were written: the file had no candidates.</p>")
    elif not any(result.by_manager.values()):
        parts.append("<p>No drafts were written: nobody is stuck.</p>")
    else:
        parts.append("<p>No drafts were written: every stuck candidate has no hiring manager (see below).</p>")

    parts.append('<section id="no-manager"><h2>No hiring manager</h2>')
    parts.append(_no_manager_html(result, rows))
    parts.append(_items_table(unassigned, show_job=True) + "</section>" if unassigned else "</section>")

    if drafts:
        parts.append("<h2>Each hiring manager's list</h2>")
        parts.append('<p class="muted">The same lists as the email drafts, in case a draft will not open.</p>')
        for manager, _, _, items, _ in drafts:
            parts += [f"<h3>{escape(manager)} ({len(items)})</h3>", _items_table(items, show_job=True)]

    parts += ['<section id="data-problems"><h2>Data problems</h2>', _issues_html(issues), "</section>"]
    parts += ["<h2>Everyone else, and why</h2>", _left_out_html(result, rows)]
    parts.append(_rules_html(config))
    return _page(f"Stuck candidates: {source_name}", "\n".join(parts))


def _to_do_html(n_drafts: int, n_unassigned: int, n_issues: int, out_dir: Path) -> str:
    """Numbered steps from the real counts; a step whose count is zero is left out."""
    steps = []
    if n_drafts:
        steps.append(
            f"Send the {_count(n_drafts, 'email draft')}. They are in the folder "
            f"{escape(str(out_dir))}, next to this page."
        )
    if n_unassigned:
        steps.append(f'<a href="#no-manager">Give {_count(n_unassigned, "stuck candidate")} a hiring manager</a>.')
    if n_issues:
        steps.append(f'<a href="#data-problems">Look over {_count(n_issues, "data problem")}</a>.')
    if not steps:
        return "<p>Nothing to do: nobody is stuck and the file has no data problems.</p>"
    return "<ol>" + "".join(f"<li>{step}</li>" for step in steps) + "</ol>"


def _disposition_counts(result: Result, rows: list[Row]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        disposition = result.dispositions.get(row.line, NO_DECISION)
        counts[disposition] = counts.get(disposition, 0) + 1
    return counts


def _ordered(dispositions) -> list[str]:
    """Known dispositions in the usual order, anything else after."""
    return sorted(dispositions, key=lambda d: DISPOSITIONS.index(d) if d in DISPOSITIONS else len(DISPOSITIONS))


def _totals_html(n_rows: int, skipped: int, counts: dict[str, int]) -> str:
    """Every data row in the file: the rows read, by outcome, then the rows skipped."""
    shown = "".join(f"<li>{escape(outcome_label(d))}: {counts[d]}</li>" for d in _ordered(counts) if counts[d])
    if skipped:
        shown += f"<li>{escape(SKIPPED_LABEL)}: {skipped}</li>"
    n_rows += skipped
    head = f"<p>{n_rows} {'row' if n_rows == 1 else 'rows'} in the file{':' if shown else '.'}</p>"
    return head + (f"<ul>{shown}</ul>" if shown else "")


def _no_manager_html(result: Result, rows: list[Row]) -> str:
    """One line per job with candidates who have no hiring manager, then whether any are stuck."""
    jobs: dict[str, list] = {}  # job key -> [title as first written, candidates, stuck]
    for row in rows:
        # copies and older rows of an application are not extra candidates
        if (not row.hiring_manager and row.line not in result.manager_filled
                and result.dispositions.get(row.line) not in ("duplicate", "superseded")):
            jobs.setdefault(text_key(row.job_title), [row.job_title or "No job title", 0, 0])[1] += 1
    for item in result.by_manager.get("", []):
        jobs.setdefault(text_key(item.row.job_title), [item.row.job_title or "No job title", 0, 0])[2] += 1
    if not jobs:
        return "<p>None.</p>"
    lines = []
    for title, n, n_stuck in sorted(jobs.values(), key=lambda job: -job[1]):
        if n == 1:
            stuck = "stuck" if n_stuck else "not stuck"
        else:
            stuck = f"{n_stuck} of them stuck" if n_stuck else "none of them stuck"
        lines.append(
            f"<li>{escape(_one_line(title))}: {_count(n, 'candidate')} {'has' if n == 1 else 'have'} "
            f"no hiring manager ({stuck})</li>"
        )
    roll_up = f"<ul>{''.join(lines)}</ul>"
    if not result.by_manager.get(""):
        roll_up += "<p>None of them is stuck.</p>"
    return roll_up


def _issues_html(issues: list[Issue]) -> str:
    if not issues:
        return "<p>No data problems found.</p>"
    groups: dict[str, list[Issue]] = {}
    for issue in issues:
        groups.setdefault(issue.code, []).append(issue)
    order = [c for c in ISSUE_HEADINGS if c in groups] + [c for c in groups if c not in ISSUE_HEADINGS]
    parts = []
    for code in order:
        title = f"{ISSUE_HEADINGS.get(code, code.replace('_', ' ').capitalize())} ({len(groups[code])})"
        body = "".join(
            f"<tr><td>{'whole file' if i.line is None else i.line}</td><td>{escape(i.message)}</td></tr>"
            for i in groups[code]
        )
        table = f"<table><tr><th>Spreadsheet row</th><th>Problem</th></tr>{body}</table>"
        if len(groups[code]) > LONG_GROUP:
            parts.append(_details(title, table, open_=False))
        else:
            parts.append(f"<h3>{escape(title)}</h3>{table}")
    return "\n".join(parts)


def _left_out_html(result: Result, rows: list[Row]) -> str:
    """Every row that is not stuck, named and grouped by outcome; on-track rows also show the days waited.

    Names, jobs and statuses are spelt as on the row that was kept, as in the drafts.
    """
    if not rows:
        return "<p>None.</p>"
    groups: dict[str, list[Row]] = {}
    for row in _with_first_spellings(rows):
        disposition = result.dispositions.get(row.line, NO_DECISION)
        if disposition != "stuck":
            groups.setdefault(disposition, []).append(row)
    if not groups:
        return "<p>Nobody else: every candidate is on a stuck list above.</p>"
    parts = []
    for disposition in _ordered(groups):
        group = groups[disposition]
        on_track = disposition == "on_track"
        body = "".join(
            "<tr>" + "".join(f"<td>{escape(c)}</td>" for c in (
                row.name or row.email, row.job_title or "No job title", row.status or "No status", str(row.line),
                *([str((result.as_of - row.status_date).days) if row.status_date else ""] if on_track else []),
            )) + "</tr>"
            for row in group
        )
        head = "<th>Candidate</th><th>Job</th><th>Status</th><th>Spreadsheet row</th>"
        head += "<th>Days waited</th>" if on_track else ""
        table = f"<table><tr>{head}</tr>{body}</table>"
        parts.append(_details(f"{outcome_label(disposition)}: {len(group)}", table, open_=len(group) <= OPEN_UP_TO))
    return "\n".join(parts)


def _rules_html(config: dict) -> str:
    """The stuck rules from the settings, so the office manager can see why someone is listed."""
    stages = config.get("stages")
    if not stages:  # only a hand-made settings dict in tests lacks stages; load_config requires them
        return ""
    rules = []
    for stage in stages:
        if stage.get("closed"):
            rules.append((stage["status"], "Never: the application is finished", ""))
            continue
        when = f"{_count(stage['min_days'], 'day')} or more"
        if stage.get("flag_without_date"):
            when += ", or if the status date is missing"
        rules.append((stage["status"], when, stage["action"]))
    if "default_min_days" in config:
        rules.append(("Any other status", f"{_count(config['default_min_days'], 'day')} or more", DEFAULT_ACTION))
    body = "".join("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in rule) + "</tr>" for rule in rules)
    return (
        "<h2>How 'stuck' is decided</h2>"
        "<p>A candidate is stuck when they have been at the same status for at least the time below, "
        "counted from the status date to the as-of date. The export has no job ID, so two openings with the "
        "same title and hiring manager are treated as one.</p>"
        "<table><tr><th>Status</th><th>Stuck after waiting</th><th>Next step</th></tr>"
        f"{body}</table>"
        '<p class="muted">These rules come from the settings file (config/default.json unless another '
        "was chosen); change them there.</p>"
    )


# ---------- shared pieces ----------

def _items_table(items: list[StuckItem], show_job: bool) -> str:
    head = ["Job"] if show_job else []
    head += ["Candidate", "Email", "Why", "Waiting", "Next step", "Score", "Also applying for"]
    body = []
    for item in items:
        row = item.row
        cells = [row.job_title or "No job title"] if show_job else []
        cells += [
            row.name or row.email, row.email, item.reason, waiting(item), item.action,
            "" if row.score is None else str(row.score), ", ".join(item.also_applying),
        ]
        body.append("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in cells) + "</tr>")
    header = "".join(f"<th>{h}</th>" for h in head)
    return f"<table><tr>{header}</tr>{''.join(body)}</table>"


def _details(summary: str, body: str, open_: bool) -> str:
    """A section the reader can fold away; `summary` is plain text and stays visible."""
    return f"<details{' open' if open_ else ''}><summary>{escape(summary)}</summary>{body}</details>"


def _page(title: str, body: str) -> str:
    return (
        f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">{GENERATOR_META}'
        f"<title>{escape(title)}</title><style>{CSS}</style></head>\n<body>\n{body}\n</body></html>\n"
    )


def _is_own_draft(path: Path) -> bool:
    """True when the file is a draft this tool wrote (it carries the X-Stuck-Candidates header)."""
    try:
        with open(path, "rb") as f:
            headers = BytesHeaderParser(policy=email.policy.default).parse(f)
    except OSError:
        return False
    return str(headers.get(DRAFT_HEADER, "")).strip() == "draft"


def _manager_addresses(config: dict) -> dict[str, str]:
    emails = config.get("manager_emails", {})
    if not isinstance(emails, dict):
        return {}
    return {_key(str(name)): value.strip() for name, value in emails.items() if isinstance(value, str)}


def _address(name: str, addr: str) -> Optional[Address]:
    """A header-safe address, or None when the address cannot be used."""
    try:
        return Address(display_name=_one_line(name), addr_spec=_one_line(addr))
    except (ValueError, IndexError, HeaderParseError):  # the parser raises any of these on a bad address
        return None


def _unique_slug(manager: str, taken: set[str]) -> str:
    ascii_name = unicodedata.normalize("NFKD", manager).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-") or "manager"
    slug, n = base, 1
    while slug in taken:
        n += 1
        slug = f"{base}-{n}"
    taken.add(slug)
    return slug


def _one_line(text: str) -> str:
    """Collapse all whitespace, CR and LF included, so a value cannot break a header or a line."""
    return " ".join(text.split())


def _key(name: str) -> str:
    return _one_line(name).casefold()


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def waiting(item: StuckItem) -> str:
    """How long the candidate has waited, or why that is not known."""
    if item.days is None:
        return f"status date unreadable: {item.row.raw_date}" if item.row.raw_date else "date missing"
    return _count(item.days, "day")


def _day(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"

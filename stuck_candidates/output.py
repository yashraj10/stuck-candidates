"""Write one email draft per hiring manager and one summary page for the office manager."""
from __future__ import annotations

import email.policy
import re
import unicodedata
from datetime import date, datetime
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from html import escape
from pathlib import Path
from typing import Optional

from .models import DISPOSITIONS, Result, StuckItem
from .reader import Issue, Row

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
EML_POLICY = email.policy.default.clone(linesep="\r\n")  # .eml files use CRLF line endings

# Plain-English heading per issue code, in the order the groups are shown.
ISSUE_HEADINGS = {
    "empty_file": "The file has no candidate rows",
    "encoding": "The file was not saved as UTF-8",
    "missing_column": "Columns missing from the file (left blank)",
    "unknown_column": "Columns the tool does not know (ignored)",
    "unclosed_quote": "Rows with a quotation mark that is never closed",
    "blank_row": "Empty rows (skipped)",
    "no_identity": "Rows with no name or email (skipped)",
    "extra_fields": "Rows with more values than columns (extra values ignored)",
    "blank_status": "Candidates with no status",
    "blank_manager": "Candidates with no hiring manager",
    "blank_date": "Candidates with no status date",
    "bad_date": "Candidates whose status date could not be read",
    "bad_score": "Candidates whose assessment score is not a whole number",
    "duplicate_row": "Rows that appear twice (counted once)",
    "status_conflict": "Candidates with two statuses for the same job (the latest was used)",
    "ambiguous_job": "Job titles used by more than one hiring manager (treated as separate jobs)",
    "unknown_status": "Statuses the tool does not know (general rule used)",
    "future_date": "Candidates whose status date is in the future (not checked)",
}
# Wording per disposition in the totals sentence.
COUNT_LABELS = {
    "stuck": "stuck",
    "on_track": "on track",
    "closed": "closed",
    "duplicate": "duplicate",
    "superseded": "superseded",
    "no_date": "no status date",
    "no_status": "no status",
    "future_date": "dated in the future",
}
# Heading and one-sentence reason for each disposition that is on no list.
LEFT_OUT = {
    "closed": ("Closed", "the status means the application is finished (for example Rejected), so nobody needs chasing."),
    "duplicate": ("Duplicate", "an exact copy of another row, so it was counted once."),
    "superseded": ("Superseded", "an older row for the same person and job; the newer row was used."),
    "no_date": ("No status date", "the status date is blank or unreadable, so the tool cannot tell how long they have waited."),
    "no_status": ("No status", "the row has no status, so the tool cannot tell which stage they are at."),
    "future_date": ("Dated in the future", "the status date is after the as-of date, so the days waiting cannot be counted."),
}
NO_DECISION = "no_decision"  # a row the rules gave no disposition; should not happen, but never hide it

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
    """Write summary.html and one email-<slug>.eml per named manager. Returns the paths, summary first."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob("email-*.eml"):
        stale.unlink()

    addresses = _manager_addresses(config)
    sender_text = config.get("office_manager_email", "")
    sender = _address("", sender_text) if isinstance(sender_text, str) and sender_text.strip() else None
    drafts = []  # (manager, address text or "", problem with the address or "", items, file name)
    slugs: set[str] = set()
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

    summary = out / "summary.html"
    summary.write_text(
        _summary(result, reader_issues, rows, drafts, source_name, datetime.now()), encoding="utf-8"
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
    n = len(items)
    msg["Subject"] = f"Stuck candidates: {n} {'needs' if n == 1 else 'need'} your attention (as of {_day(as_of)})"
    msg["X-Unsent"] = "1"

    name = _one_line(manager)
    opening = (
        f"{n} of your candidates {'has' if n == 1 else 'have'} been waiting longer than they should "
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
    lines.append(f"  Waiting: {_waiting(item.days)}")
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
    result: Result, reader_issues: list[Issue], rows: list[Row], drafts: list, source_name: str, now: datetime
) -> str:
    parts = [
        f"<h1>Stuck candidates: {escape(source_name)}</h1>",
        f"<p>As of {_day(result.as_of)}. Generated {_day(now.date())} at {now:%H:%M}.</p>",
    ]
    counts = _disposition_counts(result, rows)
    parts += ["<h2>Totals</h2>", f"<p>{escape(_totals_sentence(len(rows), counts))}</p>"]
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
            "<table><tr><th>Hiring manager</th><th>Email address</th><th>Candidates</th><th>File</th></tr>"
            f"{body}</table>"
        )
    elif not rows:
        parts.append("<p>No drafts were written: the file had no candidates.</p>")
    elif not any(result.by_manager.values()):
        parts.append("<p>No drafts were written: nobody is stuck.</p>")
    else:
        parts.append("<p>No drafts were written: every stuck candidate has no hiring manager (see below).</p>")

    parts.append("<h2>No hiring manager</h2>")
    unassigned = result.by_manager.get("", [])
    parts.append(_items_table(unassigned, show_job=True) if unassigned else "<p>None.</p>")

    if drafts:
        parts.append("<h2>Each hiring manager's list</h2>")
        parts.append('<p class="muted">The same lists as the email drafts, in case a draft will not open.</p>')
        for manager, _, _, items, _ in drafts:
            parts += [f"<h3>{escape(manager)} ({len(items)})</h3>", _items_table(items, show_job=True)]

    parts += ["<h2>Data problems</h2>", _issues_html([*reader_issues, *result.issues])]
    parts += ["<h2>Not on any list, and why</h2>", _left_out_html(counts)]
    return _page(f"Stuck candidates: {source_name}", "\n".join(parts))


def _disposition_counts(result: Result, rows: list[Row]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        disposition = result.dispositions.get(row.line, NO_DECISION)
        counts[disposition] = counts.get(disposition, 0) + 1
    return counts


def _totals_sentence(n_rows: int, counts: dict[str, int]) -> str:
    order = [*DISPOSITIONS, *sorted(d for d in counts if d not in DISPOSITIONS)]
    shown = [
        f"{counts[d]} {COUNT_LABELS.get(d, d.replace('_', ' '))}" for d in order if counts.get(d)
    ]
    return f"{n_rows} {'row' if n_rows == 1 else 'rows'} in the file" + (f": {', '.join(shown)}." if shown else ".")


def _issues_html(issues: list[Issue]) -> str:
    if not issues:
        return "<p>No data problems found.</p>"
    groups: dict[str, list[Issue]] = {}
    for issue in issues:
        groups.setdefault(issue.code, []).append(issue)
    order = [c for c in ISSUE_HEADINGS if c in groups] + [c for c in groups if c not in ISSUE_HEADINGS]
    parts = []
    for code in order:
        heading = ISSUE_HEADINGS.get(code, code.replace("_", " ").capitalize())
        body = "".join(
            f"<tr><td>{'whole file' if i.line is None else i.line}</td><td>{escape(i.message)}</td></tr>"
            for i in groups[code]
        )
        parts.append(
            f"<h3>{escape(heading)} ({len(groups[code])})</h3>"
            f"<table><tr><th>Line</th><th>Problem</th></tr>{body}</table>"
        )
    return "\n".join(parts)


def _left_out_html(counts: dict[str, int]) -> str:
    lines = []
    for disposition, n in counts.items():
        if disposition in ("stuck", "on_track") or not n:
            continue
        label, why = LEFT_OUT.get(
            disposition, (disposition.replace("_", " ").capitalize(), "the tool gave no reason; please report it.")
        )
        lines.append(f"<li>{escape(label)} ({n}): {escape(why)}</li>")
    return f"<ul>{''.join(lines)}</ul>" if lines else "<p>Every row is either stuck or on track.</p>"


# ---------- shared pieces ----------

def _items_table(items: list[StuckItem], show_job: bool) -> str:
    head = ["Job"] if show_job else []
    head += ["Candidate", "Email", "Why", "Waiting", "Next step", "Score", "Also applying for"]
    body = []
    for item in items:
        row = item.row
        cells = [row.job_title or "No job title"] if show_job else []
        cells += [
            row.name or row.email, row.email, item.reason, _waiting(item.days), item.action,
            "" if row.score is None else str(row.score), ", ".join(item.also_applying),
        ]
        body.append("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in cells) + "</tr>")
    header = "".join(f"<th>{h}</th>" for h in head)
    return f"<table><tr>{header}</tr>{''.join(body)}</table>"


def _page(title: str, body: str) -> str:
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        f"<title>{escape(title)}</title><style>{CSS}</style></head>\n<body>\n{body}\n</body></html>\n"
    )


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


def _waiting(days: Optional[int]) -> str:
    if days is None:
        return "date missing"
    return f"{days} {'day' if days == 1 else 'days'}"


def _day(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"

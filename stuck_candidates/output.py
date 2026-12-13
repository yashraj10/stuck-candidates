"""Write one email draft per hiring manager and one summary page for the office manager."""
from __future__ import annotations

import email.policy
import json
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
from urllib.parse import quote

from .config import open_reason, rules_of, text_key
from .models import DISPOSITIONS, Result, StuckItem, outcome_label
from .reader import SKIP_CODES, Issue, Row
from .rules import DEFAULT_ACTION, _with_first_spellings, candidate_key

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
EML_POLICY = email.policy.default.clone(linesep="\r\n")  # .eml files use CRLF line endings
DRAFT_HEADER = "X-Stuck-Candidates"  # value "draft": marks a draft this tool wrote, so a rerun may replace it
GENERATOR_META = '<meta name="generator" content="stuck-candidates">'  # the same mark on summary.html
WRAP_OPEN = '<div class="wrap">'  # the body of the web version's own pages (upload page, messages)
MAIN_OPEN = "<main>"  # the summary page's screens start here; the web version adds its notices after it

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
    "suspect_text": "Names or titles that look like code or a formula (kept; check them)",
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
# "Not stuck": one group per outcome, in this order, each with a short name and a one-sentence reason.
ELSE_GROUPS = {
    "on_track": ("On track", "They have moved recently enough under the rules in use."),
    "closed": ("Finished", "Their stage is a finished stage in the rules (for example Rejected), so nobody needs "
                           "chasing."),
    "no_date": ("No status date", "The status date is missing or could not be read, so the wait cannot be worked "
                                  "out. Add the date in Discovered."),
    "superseded": ("Older row replaced", "A newer row for the same candidate and job was used instead; data problems "
                                         "lists each pair."),
    "duplicate": ("Exact copy", "The row repeats another row exactly, so it was counted once."),
    "no_status": ("No status", "The row has no status, so there is no stage to check. Add the status in Discovered."),
    "future_date": ("Future date", "The status date is after the date the check was run for, so they were not "
                                   "checked."),
    NO_DECISION: ("No decision", "The tool gave these rows no decision. This is a fault in the tool; please report "
                                 "it."),
}
SEVERITY = {"b3": "Very late", "b2": "Late", "b1": "Due", "none": "No date"}  # always shown as words, not colour alone
GMAIL_COMPOSE = "https://mail.google.com/mail/"  # Gmail's new-message page; ?view=cm&fs=1 opens it full size
GMAIL_COPIED = "{name}'s list is copied. In Gmail, click in the message and press Cmd+V (Ctrl+V on Windows)."
GMAIL_FAILED = ("Copying did not work. The text below is selected: press Cmd+C (Ctrl+C on Windows) to copy it, then "
                "open Gmail, click in the message and paste it.")
GMAIL_NO_ADDRESS = " Gmail will not fill in the address: type it in the To line yourself."
DRAFTS_INFO = ('"Download draft" saves that email draft, for you to open in your mail program and send. "Write in Gmail" '
               "copies the email text and shows how to paste it into a new Gmail message. Nothing is sent for you. "
               "You send each one.")
PAGE_SIZE = 100  # list rows the script shows before "Show 100 more"; the same number is PAGE in SUMMARY_SCRIPT
CHANGED_MARK = '<span class="chg" hidden>Changed</span>'  # on a Rules row the script finds changed
SETTINGS_FILE = "stuck-settings.json"  # the name the Rules screen saves a settings file under; also in SUMMARY_SCRIPT
FALLBACK_MIN_DAYS = 8  # only hand-made settings in tests lack default_min_days; load_config requires it

# Each manager's list as email-safe HTML: tables and inline styles only, readable with every style stripped.
EMAIL_FONT = "-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,Helvetica,Arial,sans-serif"
EMAIL_INK, EMAIL_SOFT, EMAIL_LINE, EMAIL_HEAD = "#1d2b2e", "#5d6b6f", "#d5e3e2", "#0F3833"
BAND_COLOURS = {"b3": "#b3261e", "b2": "#b4500b", "b1": "#8a6100", "none": EMAIL_SOFT}  # the page's --b3/--b2/--b1
EMAIL_COLUMNS = ("Candidate", "Job", "Waiting", "Why", "Next step")


def write_outputs(
    result: Result, reader_issues: list[Issue], rows: list[Row], out_dir, config: dict, source_name: str
) -> list[Path]:
    """Write summary.html, one email-<slug>.eml and one list-<slug>.html per named manager. Returns the paths:
    summary first, then the drafts, then the list pages, each in the order of the result.

    Only files this tool wrote are replaced: a name taken by someone else's file moves the draft and its page to the
    next free name, and a summary.html the tool did not write stops the run (OutputError) before anything is written.
    """
    out = Path(out_dir)
    summary = out / "summary.html"
    if summary.is_file() and GENERATOR_META not in summary.read_text(encoding="utf-8", errors="replace"):
        raise OutputError(
            f"The folder {out} already has a summary.html that this tool did not write, so nothing was saved; "
            "please choose another folder with --out."
        )
    out.mkdir(parents=True, exist_ok=True)
    slugs: set[str] = set()  # names in use; someone else's email-*.eml or list-*.html keeps its name
    for pattern, own in (("email-*.eml", _is_own_draft), ("list-*.html", _is_own_page)):
        for old in out.glob(pattern):
            if own(old):
                old.unlink()
            else:
                slugs.add(old.stem.split("-", 1)[1])

    eml_paths, page_paths, links, pages = [], [], {}, {}
    for (manager, data), (_, page) in zip(drafts_for(result, config, source_name),
                                          list_pages_for(result, config, source_name)):
        slug = _unique_slug(manager, slugs)
        eml, html_page = out / f"email-{slug}.eml", out / f"list-{slug}.html"
        eml.write_bytes(data)
        html_page.write_text(page, encoding="utf-8")
        eml_paths.append(eml)
        page_paths.append(html_page)
        links[manager], pages[manager] = eml.name, html_page.name
    summary.write_text(render_summary(result, reader_issues, rows, config, source_name, links, page_links=pages),
                       encoding="utf-8")
    return [summary, *eml_paths, *page_paths]


# ---------- email drafts ----------

def drafts_for(result: Result, config: dict, source_name: str = "the export") -> list[tuple[str, bytes]]:
    """(hiring manager, .eml bytes) for each named manager with a stuck candidate, in the order of the result."""
    addresses = _manager_addresses(config)
    sender_text = config.get("office_manager_email", "")
    sender = _address("", sender_text) if isinstance(sender_text, str) and sender_text.strip() else None
    drafts = []
    for manager, items in result.by_manager.items():
        if not manager or not items:
            continue
        raw_address = addresses.get(_key(manager), "")
        to = _address(manager, raw_address) if raw_address else None
        draft = _draft(manager, items, result.as_of, to, sender, config, source_name)
        drafts.append((manager, draft.as_bytes(policy=EML_POLICY)))
    return drafts


def list_pages_for(result: Result, config: dict, source_name: str = "the export") -> list[tuple[str, str]]:
    """(hiring manager, page) for each manager drafts_for writes a draft for: the list alone, to print or attach."""
    return [
        (manager, _list_page(_wording(manager, items, result.as_of)[0],
                             manager_list_html(manager, items, result.as_of, config, source_name)))
        for manager, items in result.by_manager.items() if manager and items
    ]


def _address_problem(manager: str, config: dict) -> str:
    """What is wrong with a manager's address in the settings, or "" when it can be used."""
    raw_address = _manager_addresses(config).get(_key(manager), "")
    if not raw_address:
        return "No email address on file; add one to the settings file"
    if _address(manager, raw_address) is None:
        return f"The email address on file ({raw_address}) is not valid; fix it in the settings file"
    return ""


def _draft(
    manager: str, items: list[StuckItem], as_of: date, to: Optional[Address], sender: Optional[Address],
    config: dict, source_name: str,
) -> EmailMessage:
    msg = EmailMessage()
    if to:
        msg["To"] = to
    if sender:
        msg["From"] = sender
    subject = _wording(manager, items, as_of)[0]
    msg["Subject"] = subject
    msg["X-Unsent"] = "1"
    msg[DRAFT_HEADER] = "draft"
    msg.set_content(_plain_body(manager, items, as_of, config, source_name))
    fragment = manager_list_html(manager, items, as_of, config, source_name)
    msg.add_alternative(
        f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>{escape(subject)}</title></head>'
        f'<body style="margin:0;padding:16px;background:#ffffff">\n{fragment}\n</body></html>\n', subtype="html")
    return msg


def _wording(manager: str, items: list[StuckItem], as_of: date) -> tuple[str, str, str, str]:
    """Subject, greeting name, opening and closing of a manager's email: one wording for every way it is sent."""
    n, people = len(items), len({candidate_key(i.row) for i in items})
    count = str(n) if people == n else f"{n} applications from {_count(people, 'candidate')}"
    subject = f"Stuck candidates: {count} {'needs' if n == 1 else 'need'} your attention (as of {_day(as_of)})"
    who = f"{n} of your candidates" if people == n else f"{n} applications from {people} of your candidates"
    opening = (
        f"{who} {'has' if n == 1 else 'have'} been waiting longer than they should "
        f"as of {_day(as_of)}. The longest wait is first."
    )
    closing = "Please update their status in Discovered once you have acted. Thank you."
    return subject, _one_line(manager), opening, closing


def _plain_body(manager: str, items: list[StuckItem], as_of: date, config: dict, source_name: str) -> str:
    """The plain-text email: the draft's text part, and the text "Write in Gmail" copies. The same candidates in the
    same order as the table in manager_list_html, so the two never disagree."""
    _, name, opening, closing = _wording(manager, items, as_of)
    lines = [f"Hello {name},", "", opening]
    for item in _email_order(items):
        lines += ["", *_plain_item(item, config)]
    lines += ["", closing, _made_from(source_name, as_of), ""]
    return "\n".join(lines)


def _gmail_link(manager: str, items: list[StuckItem], as_of: date, config: dict) -> str:
    """A link that opens a new Gmail message with the address and subject filled in and an empty body, ready for the
    paste. It never carries the email text or anything about a candidate: links end up in browser history and server
    logs."""
    raw_address = _manager_addresses(config).get(_key(manager), "")
    to = _address(manager, raw_address) if raw_address else None
    query = "view=cm&fs=1" + (f"&to={quote(to.addr_spec, safe='')}" if to else "")
    return f"{GMAIL_COMPOSE}?{query}&su={quote(_wording(manager, items, as_of)[0], safe='')}"


def _plain_item(item: StuckItem, config: dict) -> list[str]:
    row = item.row
    who = _one_line(row.name or row.email)
    days, word = _waiting_words(item, config)
    lines = [f"- {who}" + (f" <{_one_line(row.email)}>" if row.name and row.email else ""),
             f"  Job: {_one_line(row.job_title) or 'No job title'}",
             f"  Waiting: {days} ({word})",
             f"  Why: {_one_line(item.reason)}",
             f"  Next step: {_one_line(item.action)}"]
    if item.also_applying:
        lines.append(f"  Also applying for: {_one_line(', '.join(item.also_applying))}")
    return lines


def manager_list_html(manager: str, items: list[StuckItem], as_of: date, config: dict, source_name: str) -> str:
    """One manager's list as email-safe HTML: the greeting, one table with a row per stuck candidate (longest wait
    first, no date last), and where the list came from. Used as the draft's HTML body, the formatted text "Write in
    Gmail" copies and the downloadable page. Tables and inline styles only: no classes, links, images or styles
    block, and every value from the file is escaped. With every style stripped it still reads as a table."""
    _, name, opening, closing = _wording(manager, items, as_of)
    cell = f"padding:10px 12px;border-bottom:1px solid {EMAIL_LINE};text-align:left;vertical-align:top"
    head = "".join(f'<th scope="col" style="{cell};background:{EMAIL_HEAD};color:#ffffff;font-weight:600">{h}</th>'
                   for h in EMAIL_COLUMNS)
    body = "".join(_email_row(item, config, cell) for item in _email_order(items))
    para = "margin:0 0 14px"
    return (
        f'<div style="max-width:680px;font-family:{EMAIL_FONT};font-size:14px;line-height:1.45;color:{EMAIL_INK};'
        f'background:#ffffff"><p style="{para}">Hello {escape(name)},</p><p style="{para}">{escape(opening)}</p>'
        '<table cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:680px;border-collapse:'
        f'collapse;margin:0 0 16px"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'
        f'<p style="{para}">{escape(closing)}</p>'
        f'<p style="margin:0;color:{EMAIL_SOFT};font-size:12px">{escape(_made_from(source_name, as_of))}</p></div>'
    )


def _email_row(item: StuckItem, config: dict, cell: str) -> str:
    row = item.row
    small = f"color:{EMAIL_SOFT};font-size:12px"
    who = [f"<b>{escape(_one_line(row.name or row.email))}</b>"]
    if row.name and row.email:
        who.append(f'<span style="{small}">{escape(_one_line(row.email))}</span>')
    if item.also_applying:
        who.append(f'<span style="{small}">Also applying for: {escape(_one_line(", ".join(item.also_applying)))}'
                   "</span>")
    days, word = _waiting_words(item, config)
    colour = BAND_COLOURS[_band(item.days, config)]
    cells = (
        "<br>".join(who),
        escape(_one_line(row.job_title) or "No job title"),
        f'<b>{escape(days)}</b><br><span style="color:{colour};font-size:12px;font-weight:600">{escape(word)}</span>',
        escape(_one_line(item.reason)),
        escape(_one_line(item.action)),
    )
    return "<tr>" + "".join(f'<td style="{cell}">{c}</td>' for c in cells) + "</tr>"


def _email_order(items: list[StuckItem]) -> list[StuckItem]:
    """Longest wait first across every job, no date last; ties keep the order they came in."""
    return sorted(items, key=lambda i: (i.days is None, -(i.days or 0)))


def _waiting_words(item: StuckItem, config: dict) -> tuple[str, str]:
    """("41 days", "Very late"), or ("No date", why) when the wait cannot be worked out."""
    if item.days is None:
        return "No date", waiting(item)
    return waiting(item), SEVERITY[_band(item.days, config)]


def _made_from(source_name: str, as_of: date) -> str:
    return f"This list was made from {_one_line(source_name)} on {_day(as_of)}."


def _list_page(title: str, fragment: str) -> str:
    """A manager's list on its own page, to print or attach. Rows are not split across printed pages."""
    return (
        f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">{GENERATOR_META}'
        '<meta name="robots" content="noindex"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(title)}</title><style>body{{margin:24px;background:#ffffff}}"
        "@media print{body{margin:0}tr{break-inside:avoid;page-break-inside:avoid}}</style></head>\n"
        f"<body>\n{fragment}\n</body></html>\n"
    )


# ---------- summary page ----------

def render_summary(
    result: Result, reader_issues: list[Issue], rows: list[Row], config: dict, source_name: str,
    draft_links: dict[str, str], list_limit: Optional[int] = None, defaults: Optional[dict] = None,
    web: bool = False, group_limit: Optional[int] = None, page_links: Optional[dict[str, str]] = None,
) -> str:
    """The summary page as text. `draft_links` maps each hiring manager to the href of their draft, and
    `page_links` to the href of their list as a page (offered only beside a draft).

    `list_limit` keeps only that many of the longest-stuck rows in the list (the web version uses it to
    keep a page small); every number on the page still counts the whole file. `config` is the settings the
    result was worked out with; `defaults` the settings before any rules from the Rules screen were laid over
    them (the same when None). `web` is True for the web version, where the Rules screen can apply rules.
    `group_limit` shows only that many entries of each group on the Data problems and Not stuck screens, saying
    how many more there are (the web version uses it before trimming the list); the counts still count them all.
    """
    issues = [*reader_issues, *result.issues]
    items = _longest_first(result)
    week = _day(result.as_of)
    counts = _disposition_counts(result, rows)
    skipped = sum(1 for i in reader_issues if i.code in SKIP_CODES)
    n_others = len(rows) - counts.get("stuck", 0)
    if items:
        stuck = [
            _stuck_head(len(items), config),
            _numbers_html(items, result, config),
            _drafts_html(result, config, draft_links, page_links or {}, source_name),
            _controls_html(items, result),
            _no_manager_lede(result, rows),
            _list_html(items if list_limit is None else items[:list_limit], config),
        ]
    else:
        stuck = [_nobody_html(rows, source_name, week, config)]
    screens = [
        f'<section class="view" id="stuck">{"".join(stuck)}</section>',
        _problems_html(issues, result, rows, group_limit),
        _others_html(result, rows, counts, skipped, n_others, group_limit),
        _rules_html(config, config if defaults is None else defaults, web, len(items)),
        f"<footer>Made from {escape(source_name)} by the stuck-candidates tool.</footer>",
    ]
    changed = defaults is not None and defaults is not config and rules_of(config) != rules_of(defaults)
    nav = _nav_html(week, source_name, len(items), len(issues), n_others, web, changed)
    return _summary_page(f"Stuck candidates, week of {week}", f'{nav}{MAIN_OPEN}{"".join(screens)}</main>')


def _longest_first(result: Result) -> list[StuckItem]:
    """Every stuck application, the longest wait first, missing dates last, then by name."""
    items = [i for group in result.by_manager.values() for i in group]
    return sorted(items, key=lambda i: (i.days is None, -(i.days or 0), text_key(i.row.name or i.row.email),
                                        i.row.line))


def _general_limit(config: dict) -> int:
    return config.get("default_min_days", FALLBACK_MIN_DAYS)


def _band(days: Optional[int], config: dict) -> str:
    """Severity band: "b3" Very late, "b2" Late, "b1" Due, "none" No date. Limits come from the settings."""
    if days is None:
        return "none"
    general = _general_limit(config)
    return "b3" if days >= 2 * general - 1 else "b2" if days >= general else "b1"


def _days(n: int) -> str:
    """'8 or more days', for sentences."""
    return f"{n} or more days"


def _definition(config: dict) -> str:
    """One sentence saying when a candidate is stuck, built from the stages in the settings."""
    general = _general_limit(config)
    by_days: dict[int, list[str]] = {}
    for stage in config.get("stages", []):
        if not stage.get("closed") and stage["min_days"] != general:
            by_days.setdefault(stage["min_days"], []).append(stage["status"])
    if not by_days:
        return f"A candidate is stuck after {_days(general)} in any stage."
    special = ", ".join(f"{_days(n)} at {_either(names)}" for n, names in sorted(by_days.items()))
    return f"A candidate is stuck after {special}, or {_days(general)} in any other stage."


def _either(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"


def _nav_html(day: str, source_name: str, n_stuck: int, n_issues: int, n_others: int, web: bool = False,
              changed: bool = False) -> str:
    """The left menu: the file and its as-of date, "Check another file" (web version only: the written page has no
    upload page), then one link per screen with its count. Without the script the links jump down the page.
    `changed` adds a "Changed" tag to Rules when the rules in use differ from the original ones."""
    links = (("stuck", "Stuck", n_stuck), ("problems", "Data problems", n_issues), ("else", "Not stuck", n_others))
    return (
        f'<nav class="nav" aria-label="Screens"><p class="brand">Stuck candidates</p>'
        f'<p class="wk">{escape(source_name)}<br>As of {day}</p>'
        + ('<a class="btn back" href="/">Check another file</a>' if web else "")
        + "".join(f'<a class="n" href="#{key}">{label}<span class="ct">{n}</span></a>' for key, label, n in links)
        + '<a class="n" href="#rules">Rules' + ('<span class="chg">Changed</span>' if changed else "") + "</a></nav>"
    )


def _info(key: str, about: str, text: str) -> tuple[str, str]:
    """An info icon: (its button, put after a title or label; its text, put after the title). `text` is HTML,
    already escaped. The script shows the text as a popover on hover, focus or tap; without the script the button
    stays hidden and the text shows in small type, so nothing is lost."""
    tip = f"i-{key}"
    return (f'<button type="button" class="info" aria-label="About {escape(about)}" aria-describedby="{tip}" '
            f'aria-expanded="false" hidden>i</button>', f'<span class="tip" id="{tip}">{text}</span>')


def _title(heading: str, key: str, about: str, text: str) -> str:
    """A screen's title (already HTML) with its info icon, then the icon's text."""
    button, tip = _info(key, about, text)
    return f'<div class="title"><h1>{heading}</h1>{button}</div>{tip}'


def _stuck_head(n: int, config: dict) -> str:
    return _title(f'Stuck candidates<span class="c">{n}</span>', "stuck", "stuck candidates",
                  f'{escape(_definition(config))} <a href="#rules">See or change the rules</a>')


def _numbers_html(items: list[StuckItem], result: Result, config: dict) -> str:
    """Three summary numbers; with the script on, each one filters the list, and clicking it again clears that."""
    longest = max((i.days for i in items if i.days is not None), default=None)
    very_late = sum(1 for i in items if _band(i.days, config) == "b3")
    threshold = f"Waiting {2 * _general_limit(config) - 1} days or more"
    buttons = [
        ("longest", "None" if longest is None else f"{longest}<small> {'day' if longest == 1 else 'days'}</small>",
         "longest wait", ""),
        ("b3", str(very_late), threshold[:1].lower() + threshold[1:], f' data-label="{threshold}"'),
        ("nomgr", str(len(result.by_manager.get("", []))), "with no hiring manager", ""),
    ]
    return '<ul class="sum" aria-label="Summary. Each number filters the list.">' + "".join(
        f'<li><button type="button" data-q="{q}"{extra} aria-pressed="false">'
        f'<span class="v">{value}</span>{label}</button></li>'
        for q, value, label, extra in buttons
    ) + "</ul>"


def _drafts_html(result: Result, config: dict, draft_links: dict[str, str], page_links: dict[str, str],
                 source_name: str) -> str:
    """One entry per hiring manager with a draft: name, count, any address problem, "Download draft" and
    "Write in Gmail" (with the email text in a hidden box for the script to copy), and a menu that also offers the
    list as a page when there is one."""
    parts = ['<div class="drafts"><span class="h">Drafts to send</span>']
    taken: set[str] = set()
    managers = [m for m, items in result.by_manager.items() if m and items]
    if any(draft_links.get(m) for m in managers):  # nothing to explain when every draft was left out
        parts.extend(_info("drafts", "the drafts", escape(DRAFTS_INFO)))
    for n_manager, manager in enumerate(managers):
        items = result.by_manager[manager]
        n, people = len(items), len({candidate_key(i.row) for i in items})
        count = str(n) if people == n else f"{n} applications from {_count(people, 'candidate')}"
        problem = _address_problem(manager, config)
        name = escape(manager)
        href = draft_links.get(manager)
        # a data: link has no file name of its own, so the browser is given one to save it under
        slug = _unique_slug(manager, taken)
        save_as = f' download="email-{slug}.eml"' if href and href.startswith("data:") else ""
        page = page_links.get(manager) if href else None  # the page goes with the draft
        page_item = (f'<a href="{escape(page)}"' + (f' download="list-{slug}.html"' if page.startswith("data:") else "")
                     + ">Download as a page</a>") if page else ""
        parts.append(
            f'<span class="d"><span class="nm">{name}</span><span class="ct">{escape(count)}</span>'
            + (f'<span class="warn">{escape(problem)}</span>' if problem else "")
            + (_draft_buttons(manager, items, result.as_of, config, href, save_as, f"gm{n_manager}", source_name)
               if href
               else '<span class="ct">Draft not included</span>')
            + f'<details class="more"><summary aria-label="More for {name}">&#8943;</summary><div class="menu">{page_item}'
            f'<button type="button" class="copym" data-m="{name}">Copy {name}\'s list as text</button>'
            f'<button type="button" class="showm" data-m="{name}">Show only {name}</button></div></details></span>'
        )
    if not managers:
        parts.append('<span class="ct">No drafts were written, because no stuck candidate has a hiring manager.</span>')
    return "".join(parts) + "</div>"


def _draft_buttons(manager: str, items: list[StuckItem], as_of: date, config: dict, href: str, save_as: str,
                   box: str, source_name: str) -> str:
    """"Download draft" (the one orange button), then "Write in Gmail", hidden until the script shows it. Its click
    copies the list as a table and as plain text (the table kept in a <template>, the text in a hidden text box) and
    opens the box `box`: how to paste it, and "Open Gmail"."""
    link = _gmail_link(manager, items, as_of, config)
    copied = GMAIL_COPIED.format(name=manager) + ("" if "&to=" in link else GMAIL_NO_ADDRESS)
    failed = GMAIL_FAILED + ("" if "&to=" in link else GMAIL_NO_ADDRESS)
    return (
        f'<a class="btn cta" href="{escape(href)}"{save_as}>Download draft</a>'
        f'<button type="button" class="btn q gm" aria-expanded="false" aria-controls="{box}" hidden>Write in Gmail'
        f'</button><span class="gmbox" id="{box}" role="dialog" aria-labelledby="{box}ok" hidden>'
        f'<span class="gmok" id="{box}ok">{escape(copied)}</span>'
        f'<span class="gmfail" id="{box}fail" hidden>{escape(failed)}</span>'
        f'<textarea class="gmtext" readonly hidden aria-label="Email text for {escape(manager)}">'
        f'{escape(_plain_body(manager, items, as_of, config, source_name).rstrip(chr(10)))}</textarea>'
        f'<template class="gmhtml">{manager_list_html(manager, items, as_of, config, source_name)}</template>'
        f'<a class="btn t gmopen" href="{escape(link)}" target="_blank" rel="noopener noreferrer">Open Gmail</a>'
        '<button type="button" class="gmx" aria-label="Close">&times;</button></span>'
    )


def _controls_html(items: list[StuckItem], result: Result) -> str:
    """Search, filters and sort. Hidden until the script shows them: without it they would do nothing."""
    managers = [m for m, group in result.by_manager.items() if m and group]
    unassigned = result.by_manager.get("", [])
    manager_options = "".join(
        f'<option value="{escape(m)}">{escape(m)} ({len(result.by_manager[m])})</option>' for m in managers
    ) + (f'<option value="">No hiring manager ({len(unassigned)})</option>' if unassigned else "")
    stage_options = "".join(
        f'<option value="{escape(s)}">{escape(s)}</option>' for s in sorted({i.row.status for i in items})
    )
    return (
        '<div class="ctl" id="ctl" hidden><div class="row">\n'
        '<label class="sr" for="q">Search name or role</label>'
        '<input id="q" type="search" placeholder="Search name or role" autocomplete="off">\n'
        '<button type="button" class="btn q" id="ftoggle" aria-expanded="false">Filters</button>\n'
        '<label class="sr" for="fm">Hiring manager</label><select id="fm" class="f2">'
        f'<option value="*">All hiring managers</option>{manager_options}</select>\n'
        '<label class="sr" for="fs">Stage</label><select id="fs" class="f2">'
        f'<option value="*">All stages</option>{stage_options}</select>\n'
        '<label class="sr" for="fsc">Assessment score</label><select id="fsc" class="f2">'
        '<option value="*">Any score</option><option value="80">Score 80 and above</option>'
        '<option value="60">Score 60 to 79</option><option value="lo">Score below 60</option>'
        '<option value="none">No score</option></select>\n'
        '<label class="sr" for="so">Sort</label><select id="so" class="f2"><option value="days">Longest stuck first'
        '</option><option value="daysasc">Shortest stuck first</option><option value="score">Highest score first'
        '</option><option value="name">Name, A to Z</option><option value="mgr">Hiring manager</option></select>\n'
        '<label class="t f2"><input type="checkbox" id="hd">Hide done</label></div>\n'
        '<div class="st"><span id="chips"></span><span class="bulk" id="bulk"><b id="nsel"></b>'
        '<button type="button" class="btn q" id="bdone">Mark done</button>'
        '<button type="button" class="btn q" id="bundo">Mark not done</button>'
        '<button type="button" class="btn q" id="bcopy">Copy</button>'
        '<button type="button" class="btn q" id="bclear">Clear</button></span>'
        '<span class="r" id="count" aria-live="polite"></span></div></div>'
    )


def _no_manager_lede(result: Result, rows: list[Row]) -> str:
    """The roll-up per job, shown above the list by the script when "no hiring manager" is chosen."""
    if not result.by_manager.get(""):
        return ""
    return f'<div class="lede hide" id="nomgrlede">{_no_manager_html(result, rows)}</div>'


def _list_html(items: list[StuckItem], config: dict) -> str:
    """One table of every stuck application. Each row's details are in the page; the script folds them."""
    head = (
        '<table class="list" id="list"><thead><tr><th class="c1"><input type="checkbox" class="sel" id="all" '
        'aria-label="Select all shown"></th><th class="c2">Candidate</th><th class="c3">Stage</th>'
        '<th>Why they are stuck</th><th class="c5 num">Days stuck</th><th class="c9 num">Score</th>'
        '<th class="c6">Hiring manager</th>'
        '<th class="c7">Next step</th><th class="c8"><span class="sr">Details</span></th></tr></thead>'
    )
    tail = (
        '</table><div class="msg hide" id="nores"><p>No stuck candidate matches these filters.</p>'
        '<button type="button" class="btn q" id="clr">Clear filters</button></div>'
        f'<div id="morebox" class="hide"><button type="button" class="btn q" id="morebtn">'
        f"Show {PAGE_SIZE} more</button></div>"
    )
    return head + "".join(_list_row(item, config) for item in items) + tail


def _list_row(item: StuckItem, config: dict) -> str:
    row = item.row
    who, manager, job = escape(row.name or row.email), escape(row.hiring_manager), escape(row.job_title)
    status, reason = escape(row.status), escape(item.reason)
    band = _band(item.days, config)
    action = escape(item.action if row.hiring_manager else "Assign a hiring manager first")
    others = len(item.also_applying)
    other_jobs = f'<span class="oth">+{_count(others, "other job")}</span>' if others else ""
    if row.status_date:
        dated = _day(row.status_date)
    else:
        dated = f"Unreadable: {row.raw_date}" if row.raw_date else "Missing"
    details = [
        ("Email", row.email or "None on file"),
        ("Assessment score", "None" if row.score is None else str(row.score)),
        ("Status date", dated),
        ("Spreadsheet row", str(row.line)),
    ]
    if not row.hiring_manager:
        details.append(("Then", item.action))
    if item.also_applying:
        details.append(("Also applying for", ", ".join(item.also_applying)))
    detail_list = "".join(f"<div><dt>{escape(k)}</dt><dd>{escape(v)}</dd></div>" for k, v in details)
    score = ('<span title="No score" aria-hidden="true">&ndash;</span><span class="sr">No score</span>'
             if row.score is None else str(row.score))
    return (
        f'<tbody class="c {band}" data-id="{row.line}" data-mgr="{manager}" data-stage="{status}" '
        f'data-band="{band}" data-days="{-1 if item.days is None else item.days}" '
        f'data-score="{"" if row.score is None else row.score}" '
        f'data-name="{escape((row.name or row.email).lower())}">'
        f'<tr class="m"><td class="cb"><input type="checkbox" class="sel" aria-label="Select {who}"></td>'
        f'<td><div class="one"><span class="nm" title="{who}">{who}</span><span class="tag">Done</span>{other_jobs}'
        f'</div><div class="sub one" title="{job}">{job or "No job title"}</div></td>'
        f'<td class="st2"><span class="cl" title="{status}">{status}</span></td>'
        f'<td><span class="cl why" title="{reason}">{reason}</span></td>'
        f'<td class="num dy"><span class="days">{"?" if item.days is None else item.days}</span>'
        f'<span class="sev">{SEVERITY[band]}</span></td><td class="num sc">{score}</td>'
        f'<td class="mg"><span class="cl" title="{manager or "No hiring manager"}">{manager or "None"}</span></td>'
        f'<td><span class="cl nx" title="{action}">{action}</span></td>'
        f'<td class="ex"><button type="button" class="x" aria-expanded="false" aria-label="Details for {who}">'
        f'</button></td></tr><tr class="dt"><td></td><td colspan="8"><dl>{detail_list}</dl></td></tr></tbody>'
    )


def _nobody_html(rows: list[Row], source_name: str, week: str, config: dict) -> str:
    name = escape(source_name)
    if not rows:
        return (
            f'<h1>No candidates in this file</h1><p class="lede">{name} has no candidate rows, '
            "so there is nothing to check. No email drafts were written: the file had no candidates.</p>"
        )
    who = f"None of the {len(rows)} candidates in {name} is" if len(rows) > 1 else f"The one candidate in {name} is not"
    return (
        _title("Nobody is stuck this week", "stuck", "stuck candidates",
               f'{escape(_definition(config))} <a href="#rules">See or change the rules</a>')
        + f'<p class="lede">{who} stuck as of {week}. No email drafts were written, because there is nothing to '
        "chase.</p>"
    )


def _problems_html(issues: list[Issue], result: Result, rows: list[Row], limit: Optional[int] = None) -> str:
    """Every data problem, grouped, each with its spreadsheet row; then the no-manager roll-up per job.
    With `limit`, each group shows its first `limit` entries and says how many more there are."""
    heading = f'Data problems<span class="c">{len(issues)}</span>'
    parts = ['<section class="view" id="problems">' + (
        _title(heading, "problems", "data problems", "Things the tool found in the spreadsheet. It kept going and "
               "nobody was lost. Fix these in Discovered when you can.") if issues
        else f'<h1>{heading}</h1><p class="lede">None found.</p>')]
    groups: dict[str, list[Issue]] = {}
    for issue in issues:
        groups.setdefault(issue.code, []).append(issue)
    order = [c for c in ISSUE_HEADINGS if c in groups] + [c for c in groups if c not in ISSUE_HEADINGS]
    for code in order:
        heading = ISSUE_HEADINGS.get(code, code.replace("_", " ").capitalize())
        total = len(groups[code])
        if limit is not None:
            groups[code] = groups[code][:limit]
        body = "".join(
            f'<tr><td class="r">{"Whole file" if i.line is None else f"Row {i.line}"}</td><td>{escape(i.message)}</td></tr>'
            for i in groups[code]
        )
        parts.append(_group(heading, total, f'<table class="p"><tbody>{body}</tbody></table>'
                                            f'{_more_html(total, len(groups[code]))}'))
    roll_up = _no_manager_html(result, rows)
    if roll_up:
        parts.append(_group("Candidates with no hiring manager, by job", None, roll_up))
    return "".join(parts) + "</section>"


def _no_manager_html(result: Result, rows: list[Row]) -> str:
    """One line per job with candidates who have no hiring manager, then whether any are stuck; "" if none."""
    jobs: dict[str, list] = {}  # job key -> [title as first written, candidates, stuck]
    for row in rows:
        # copies and older rows of an application are not extra candidates
        if (not row.hiring_manager and row.line not in result.manager_filled
                and result.dispositions.get(row.line) not in ("duplicate", "superseded")):
            jobs.setdefault(text_key(row.job_title), [row.job_title or "No job title", 0, 0])[1] += 1
    for item in result.by_manager.get("", []):
        jobs.setdefault(text_key(item.row.job_title), [item.row.job_title or "No job title", 0, 0])[2] += 1
    if not jobs:
        return ""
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


def _disposition_counts(result: Result, rows: list[Row]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        disposition = result.dispositions.get(row.line, NO_DECISION)
        counts[disposition] = counts.get(disposition, 0) + 1
    return counts


def _ordered(dispositions) -> list[str]:
    """Known dispositions in the usual order, anything else after."""
    return sorted(dispositions, key=lambda d: DISPOSITIONS.index(d) if d in DISPOSITIONS else len(DISPOSITIONS))


def _others_html(result: Result, rows: list[Row], counts: dict[str, int], skipped: int, n_others: int,
                 limit: Optional[int] = None) -> str:
    """Every row that is not stuck, named in its group: one tab per group when there are several, a plain heading
    when there is one. With `limit`, each group names its first `limit` rows and says how many more there are."""
    heading = f'Not stuck<span class="c">{n_others}</span>'
    total = len(rows) + skipped
    if not total:
        return f'<section class="view" id="else"><h1>{heading}</h1><p class="lede">None: the file has no rows.</p></section>'
    about = (f"The file has {_count(total, 'row')}. Every row is on the stuck list or in one of these groups"
             + (", and skipped rows are under Data problems." if skipped else "."))
    parts = ['<section class="view" id="else">' + _title(heading, "else", "rows that are not stuck", escape(about))]
    if counts.get(NO_DECISION):
        parts.append(f'<p class="warn">{counts[NO_DECISION]} rows were given no decision by the tool. '
                     "This is a fault in the tool; please report it.</p>")
    groups: dict[str, list[Row]] = {}
    for row in _with_first_spellings(rows):  # spelt as on the row that was kept, as in the drafts
        disposition = result.dispositions.get(row.line, NO_DECISION)
        if disposition != "stuck":
            groups.setdefault(disposition, []).append(row)
    order = [d for d in ELSE_GROUPS if d in groups] + [d for d in groups if d not in ELSE_GROUPS]
    names = {d: ELSE_GROUPS.get(d, (outcome_label(d), ""))[0] for d in order}
    reasons = {d: ELSE_GROUPS.get(d, ("", ""))[1] for d in order}
    icons = {d: _info(f"g{n}", names[d], escape(reasons[d])) if reasons[d] else ("", "") for n, d in enumerate(order)}
    tabbed = len(order) > 1
    if tabbed:
        # the script shows these tabs and one group at a time; without it every group shows under its heading
        # (each group is known by its place in the order: the internal names are never shown, even in the markup)
        parts.append('<div class="tabs" id="etabs" role="group" aria-label="Groups" hidden>' + "".join(
            f'<span class="tb"><button type="button" class="tab" data-g="{n}" aria-pressed="false">{escape(names[d])}'
            f'<span class="k">{len(groups[d])}</span></button>{icons[d][0]}</span>' for n, d in enumerate(order))
            + "</div>")
    head = ("<tr><th>Row</th><th>Candidate</th><th>Role</th><th>Stage</th><th>In that stage</th>"
            "<th>Hiring manager</th></tr>")
    for n, disposition in enumerate(order):
        shown = groups[disposition] if limit is None else groups[disposition][:limit]
        body = "".join(
            f'<tr><td class="r">Row {row.line}</td>' + "".join(f"<td>{escape(c)}</td>" for c in (
                row.name or row.email, row.job_title or "No job title", row.status or "No status",
                _in_stage(row, result.as_of), row.hiring_manager or "None",
            )) + "</tr>"
            for row in shown
        )
        button, tip = icons[disposition]
        parts.append(_group(names[disposition], len(groups[disposition]),
                            tip + f'<table class="p"><thead>{head}</thead><tbody>{body}</tbody></table>'
                            + _more_html(len(groups[disposition]), len(shown)),
                            f' data-g="{n}"' if tabbed else "", "" if tabbed else button))
    return "".join(parts) + "</section>"


def _more_html(total: int, shown: int) -> str:
    """The line under a group cut short on the web page; "" when the group is whole."""
    if total <= shown:
        return ""
    return (f"<p>{total - shown:,} more not shown here. The command-line tool shows all of them: run python3 "
            "stuck.py with this file on your computer.</p>")


def _in_stage(row: Row, as_of: date) -> str:
    """How long a row has been in its stage, for the "Not stuck" tables."""
    if not row.status_date:
        return "No date"
    days = (as_of - row.status_date).days
    return _count(days, "day") if days >= 0 else f"Dated {_day(row.status_date)}"


def _rules_html(config: dict, defaults: dict, web: bool, n_stuck: int) -> str:
    """The Rules screen: the rules in use as a table she can change. The page never works out who is stuck: the web
    version asks the server, and the written page offers a settings file to run the tool again with. The bar at the
    bottom stays hidden until something differs from the rules in use."""
    general = _general_limit(config)
    base = {text_key(stage["status"]): stage for stage in defaults.get("stages", [])}
    rows = []
    for n, stage in enumerate(config.get("stages", [])):
        orig = base.get(text_key(stage["status"]))
        rows.append(_rule_row(n, stage, orig, _rule_values(stage, orig, general), _rule_values(orig, None, general)
                              if orig else None))
    other = (
        f'<tr class="other"><th scope="row">Any other stage{CHANGED_MARK}<span class="sub">A stage not listed above'
        f'</span></th><td data-l="Stuck after">{_days_input("other", general, "any other stage", False)}</td><td></td>'
        f'<td></td><td class="sub">{escape(DEFAULT_ACTION)}</td></tr>'
    )
    about = ("How long a candidate can sit in each stage before they count as stuck. Days are counted from the status "
             "date to the date the check was run for. The export has no job ID, so two openings with the same title "
             "and hiring manager are treated as one.")
    if web:
        about += (" Rules you apply are kept in this browser and used for every file you check from it; the settings "
                  "file carries them to another computer.")
        note = ""
        main = '<button type="button" class="btn t" id="rapply">Apply rules</button>'
    else:
        note = ('<p class="note">This page is a file on your computer: it will not change until the tool is run '
                "again. To use changed rules, download the settings file, then run the tool with it: "
                f"<code>python3 stuck.py your-export.csv --config {SETTINGS_FILE}</code></p>")
        main = '<button type="button" class="btn t" id="rsave">Download settings file</button>'
    button, tip = _info("rules", "the rules", escape(about))
    fin = _info("fin", "finished stages", "Candidates in a finished stage are never chased.")
    no_date = _info("nd", "listing with no date", "List candidates in this stage even when the spreadsheet has no "
                                                  "status date for them.")
    menu = ('<details class="more rmenu" id="rmenu" hidden><summary aria-label="More for the rules">&#8943;</summary>'
            '<div class="menu"><button type="button" id="rdown">Download settings file</button>'
            '<button type="button" id="rorig">Back to the original rules</button></div></details>')
    return (
        f'<section class="view" id="rules"><div class="title"><h1>Rules</h1>{button}{menu}</div>{tip}{note}'
        f'<form class="rules" id="rform" data-web="{int(web)}" data-stuck="{n_stuck}" '
        f'data-settings="{escape(json.dumps(defaults))}" novalidate><div class="panel"><table class="p rt"><thead><tr>'
        f'<th>Stage</th><th>Stuck after</th><th>Finished stage{"".join(fin)}</th>'
        f'<th>List even with no date{"".join(no_date)}</th><th>Next step shown to the hiring manager</th></tr></thead>'
        f'<tbody>{"".join(rows)}{other}</tbody></table></div>'
        '<div class="savebar" id="rbar" hidden><p class="txt" id="rmsg" aria-live="polite"><b id="rn"></b> '
        f'<span id="rcount"></span></p><button type="button" class="btn q" id="rundo">Discard changes</button>{main}'
        "</div></form><noscript><p>Changing the rules needs JavaScript. The table shows the rules in use.</p></noscript>"
        "</section>"
    )


def _rule_values(stage: Optional[dict], fallback: Optional[dict], general: int) -> dict:
    """What a stage's row shows: days, finished, listed with no date, next step and reason. A finished stage shows
    the values it would have if switched back on: those of `fallback` (the settings' own stage) when it is open
    there, else the general limit and next step."""
    shown = stage if stage and not stage.get("closed") else fallback if fallback and not fallback.get("closed") else None
    return {"d": shown["min_days"] if shown else general, "c": bool(stage and stage.get("closed")),
            "f": bool(shown and shown.get("flag_without_date")), "a": shown["action"] if shown else DEFAULT_ACTION,
            "r": shown["reason"] if shown else None}


def _rule_row(n: int, stage: dict, orig: Optional[dict], now: dict, before: Optional[dict]) -> str:
    """One stage of the Rules screen. `before` is the row in the settings' own rules (None for a stage they lack),
    for "Back to the original rules"; `data-reason` is the reason the settings file gets when the stage is open."""
    name = escape(stage["status"])
    reason = now["r"] or open_reason(stage["status"])
    fin, off = (' class="fin"', " disabled") if now["c"] else ("", "")
    original = json.dumps(None if before is None else {k: before[k] for k in ("d", "c", "f", "a")})
    return (
        f'<tr data-status="{name}" data-reason="{escape(reason)}" data-o="{escape(original)}"{fin}>'
        f'<th scope="row">{name}{CHANGED_MARK}</th><td data-l="Stuck after">{_days_input(n, now["d"], stage["status"], now["c"])}</td>'
        f'<td data-l="Finished stage"><label class="sw"><input type="checkbox" class="fn"{" checked" if now["c"] else ""}>'
        f'<span class="tk" aria-hidden="true"></span><span class="sr">{name} is a finished stage</span></label></td>'
        f'<td data-l="List even with no date"><label class="sw"><input type="checkbox" class="nd"'
        f'{" checked" if now["f"] else ""}{off}><span class="tk" aria-hidden="true"></span>'
        f'<span class="sr">List {name} even with no date</span></label></td>'
        f'<td data-l="Next step"><input type="text" class="ac" value="{escape(now["a"])}" maxlength="300" '
        f'aria-label="Next step for {name}" aria-describedby="ea{n}"{off}><span class="err" id="ea{n}"></span></td></tr>'
    )


def _days_input(key, days: int, stage: str, disabled: bool) -> str:
    return (f'<input type="number" class="dy" id="d{key}" min="1" max="365" step="1" value="{days}" '
            f'aria-label="Days before {escape(stage)} counts as stuck" aria-describedby="ed{key}"'
            f'{" disabled" if disabled else ""}><span class="u">days</span><span class="err" id="ed{key}"></span>')


def _group(heading: str, n: Optional[int], body: str, attrs: str = "", info: str = "") -> str:
    """A group under its heading, with its count and any info icon. `body` must not contain a <div>: tests find a
    group's end by it."""
    count = "" if n is None else f'<span class="n">{n}</span>'
    return f'<div class="grp"{attrs}><h2 class="gh">{escape(heading)}{count}{info}</h2>{body}</div>'


def _summary_page(title: str, body: str) -> str:
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">{GENERATOR_META}'
        f"<title>{escape(title)}</title><style>{SUMMARY_CSS}</style></head><body>"
        f'<div class="app">{body}</div>'
        f"<script>{SUMMARY_SCRIPT}</script></body></html>\n"
    )


# ---------- shared pieces ----------

def _is_own_draft(path: Path) -> bool:
    """True when the file is a draft this tool wrote (it carries the X-Stuck-Candidates header)."""
    try:
        with open(path, "rb") as f:
            headers = BytesHeaderParser(policy=email.policy.default).parse(f)
    except OSError:
        return False
    return str(headers.get(DRAFT_HEADER, "")).strip() == "draft"


def _is_own_page(path: Path) -> bool:
    """True when the file is a list page this tool wrote (it carries the generator mark)."""
    try:
        return GENERATOR_META in path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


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


# ---------- summary page styling and script ----------
# Taken from the approved design. The script only shows one screen at a time and adds filtering, sorting,
# selection, "show 100 more" and remembering "done" ticks; the page is complete without it, with every screen
# shown one after another. Nothing from the CSV is ever put in the script, and it never decides who is stuck.

SUMMARY_CSS = r'''
:root{--ink:#1d2b2e;--text:#3a474a;--soft:#5d6b6f;--line:#d5e3e2;--wash:#f1f8f8;--mint:#e7f4f4;--deep:#0f3833;--teal:#17705f;--teal2:#33b29c;--cta:#ff9f2c;--ctad:#f08a0b;--b1:#8a6100;--b2:#b4500b;--b3:#b3261e;--s:14px;--m:16px;--l:30px}
*{box-sizing:border-box} @media (prefers-reduced-motion:reduce){*{transition:none!important}}
body{margin:0;background:var(--mint);color:var(--text);font:400 var(--m)/1.5 "Avenir Next",Avenir,Poppins,"Century Gothic","Segoe UI",system-ui,sans-serif}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
a{color:var(--teal)} b,strong,th,h1,h2{font-weight:600}
:focus-visible{outline:3px solid var(--teal);outline-offset:2px;border-radius:4px}
[hidden]{display:none!important} .hide{display:none!important}
h1{font-size:var(--l);line-height:1.2;margin:0;color:var(--ink);font-weight:700;letter-spacing:-.01em} h1 .c{color:var(--teal);font-weight:600;margin-left:8px}
.lede{margin:8px 0 0;max-width:72ch;color:var(--soft)}
.btn{font:inherit;font-weight:600;font-size:var(--s);cursor:pointer;border-radius:999px;padding:8px 18px;text-decoration:none;border:1px solid transparent;display:inline-block}
.btn.cta{background:var(--cta);color:#3b2400} .btn.cta:hover{background:var(--ctad)}
.btn.q{background:#fff;border-color:var(--line);color:var(--ink)} .btn.q:hover{background:var(--wash)}
.btn.t{background:var(--teal);color:#fff} .btn.t:hover{background:#125a4c} .btn[disabled]{opacity:.45;cursor:default}
.warn{color:var(--b3);font-size:var(--s)}
.wrap{max-width:1200px;margin:0 auto;padding:0 24px 64px}
header,.empty{background:var(--deep);box-shadow:0 0 0 100vmax var(--deep);clip-path:inset(0 -100vmax);color:#cfe9e4}
header{padding:40px 0 88px} .empty{padding:56px 0} header h1,.empty h1{color:#fff;font-size:34px} .empty h1{margin-bottom:8px}
.def{margin:8px 0 0;max-width:62ch;color:#cfe9e4}
.app{display:grid;grid-template-columns:248px minmax(0,1fr);min-height:100vh}
.nav{background:var(--deep);color:#cfe9e4;padding:24px 16px;position:sticky;top:0;height:100vh;overflow-y:auto;display:flex;flex-direction:column;gap:4px}
.nav p{margin:0} .brand{color:#fff;font-weight:700;font-size:18px;padding:0 12px 4px} .wk{font-size:13px;padding:0 12px 20px;color:#9cc9c1;overflow-wrap:anywhere}
.nav a.n{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:10px 12px;border-radius:10px;color:#cfe9e4;text-decoration:none;font-weight:600}
.nav a.n:hover{background:rgba(255,255,255,.08)} .nav a.n[aria-current=page]{background:#fff;color:var(--deep)}
.nav .ct{font-size:13px;background:rgba(255,255,255,.14);border-radius:999px;padding:1px 9px;min-width:28px;text-align:center} .nav a.n[aria-current=page] .ct{background:var(--mint)}
.nav .back{background:transparent;color:#fff;border-color:rgba(255,255,255,.35);text-align:center;margin:0 4px 16px} .nav .back:hover{background:rgba(255,255,255,.08)}
.nav .chg{font-size:12px;font-weight:600;background:var(--cta);color:#3b2400;border-radius:999px;padding:1px 9px} .nav :focus-visible{outline-color:#fff}
.title{display:flex;align-items:center;gap:6px 10px;flex-wrap:wrap}
.info{font:italic 700 13px/1 Georgia,"Times New Roman",serif;width:22px;height:22px;padding:0;border-radius:50%;border:1.5px solid #8a999c;background:#fff;color:var(--soft);cursor:pointer;display:inline-grid;place-items:center;vertical-align:middle;margin-left:8px;flex:none}
.title .info{margin-left:0} .info:hover,.info[aria-expanded=true]{border-color:var(--teal);color:var(--teal)}
.tip{display:block;font-size:13px;font-weight:400;color:var(--soft);max-width:72ch;margin:4px 0 0;text-align:left;white-space:normal}
.js .tip{display:none} .js .tip.open{display:block;position:fixed;z-index:50;margin:0;max-width:none;background:var(--ink);color:#fff;font-size:var(--s);line-height:1.45;border-radius:10px;padding:10px 14px;box-shadow:0 8px 24px rgba(29,43,46,.25)}
.js .tip.open a{color:#a6eadb}
main{padding:32px 40px 72px;min-width:0}
.view{margin-bottom:64px} .js .view{display:none} .js .view.on{display:block}
.panel,.drafts,.grp,table.list,.msg{background:#fff;border-radius:18px;box-shadow:0 2px 10px rgba(15,56,51,.07)}
footer{font-size:var(--s);color:var(--soft)}
.sum{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin:24px 0 0;padding:0;list-style:none}
.sum button{font:inherit;text-align:left;width:100%;min-width:0;background:#fff;border-radius:18px;padding:16px 20px;border:2px solid transparent;cursor:pointer;color:var(--text);box-shadow:0 2px 10px rgba(15,56,51,.07);transition:border-color .15s}
.sum button:hover{border-color:var(--teal2)} .sum button[aria-pressed=true]{border-color:var(--teal)}
.sum .v{display:block;font-size:40px;font-weight:700;color:var(--teal);line-height:1.1} .sum .v small{font-size:17px;font-weight:600}
.drafts{display:flex;gap:10px 28px;align-items:center;flex-wrap:wrap;padding:14px 20px;margin-top:16px}
.drafts .h{font-weight:600;color:var(--ink)} .drafts .h+.info{margin-left:-20px} .drafts>.tip{flex:1 0 100%;margin:0} .d{display:flex;gap:8px;align-items:center;flex-wrap:wrap} .d .nm{color:var(--ink)} .d .ct{color:var(--soft);font-size:var(--s)}
.gmbox{flex:1 1 420px;display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;background:var(--mint);border:1px solid var(--line);border-radius:12px;padding:10px 8px 10px 14px;font-size:var(--s);color:var(--ink)}
.gmok,.gmfail{flex:1 1 240px} .gmtext{flex:1 0 100%;min-height:12em;font:inherit;font-size:var(--s);padding:8px;order:3}
.gmx{font:inherit;font-size:20px;line-height:1;background:none;border:0;cursor:pointer;width:32px;height:32px;border-radius:50%;color:var(--soft)} .gmx:hover{background:#fff}
.more{position:relative} .more summary{list-style:none;cursor:pointer;width:32px;height:32px;border-radius:50%;display:grid;place-items:center;color:var(--soft)} .more summary::-webkit-details-marker{display:none}
.more summary:hover{background:var(--wash)} .more[open] .menu{position:absolute;right:0;top:36px;z-index:9;background:#fff;border:1px solid var(--line);border-radius:8px;box-shadow:0 8px 24px rgba(29,43,46,.16);padding:8px;min-width:190px}
.menu button{font:inherit;font-size:var(--s);background:none;border:0;padding:8px;width:100%;text-align:left;cursor:pointer;border-radius:4px;color:var(--ink)} .menu button:hover{background:var(--wash)}
.ctl{position:sticky;top:0;z-index:5;background:rgba(231,244,244,.95);backdrop-filter:blur(6px);padding:16px 0 8px;margin-top:12px}
.ctl .row{display:flex;gap:8px 12px;align-items:center;flex-wrap:wrap}
.ctl input[type=search],.ctl select{font:inherit;font-size:var(--s);color:var(--ink);height:44px;border:2px solid transparent;border-radius:999px;background:#fff;padding:0 16px;box-shadow:0 1px 3px rgba(15,56,51,.12)}
.ctl input[type=search]{flex:1 1 200px;max-width:300px;padding-left:42px;background:#fff url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%235d6b6f' stroke-width='2'%3E%3Ccircle cx='11' cy='11' r='7'/%3E%3Cpath d='M21 21l-4.3-4.3'/%3E%3C/svg%3E") 15px 50%/17px no-repeat}
.ctl input:focus,.ctl select:focus{outline:0;border-color:var(--teal2)} .ctl label.t{font-size:var(--s);display:inline-flex;gap:8px;align-items:center;cursor:pointer}
input[type=checkbox]{width:16px;height:16px;accent-color:var(--teal);cursor:pointer}
#ftoggle{display:none}
.st{display:flex;gap:8px;align-items:center;flex-wrap:wrap;min-height:32px;margin-top:8px;font-size:var(--s);color:var(--soft)} .st .r{margin-left:auto}
.chip{font:inherit;font-size:var(--s);border:1px solid var(--line);background:#fff;border-radius:999px;padding:4px 10px 4px 14px;cursor:pointer;color:var(--ink)} .chip::after{content:" \00d7";color:var(--soft)} .chip:hover{background:var(--wash)}
.bulk{display:none;gap:8px;align-items:center;color:var(--ink)} .bulk.on{display:flex}
table.list{border-collapse:separate;border-spacing:0;width:100%;table-layout:fixed}
.list th{font-size:var(--s);color:var(--soft);text-align:left;padding:14px 8px 10px;border-bottom:1px solid var(--line);white-space:nowrap}
.list th:first-child,.list td:first-child{padding-left:20px} .list th:last-child,.list td:last-child{padding-right:16px}
.list td{padding:8px;vertical-align:top;height:64px} .list tbody.c>tr.m>td{border-top:1px solid var(--line)} .list tbody.c:first-of-type>tr.m>td{border-top:0}
.list tbody.c:hover>tr.m{background:#f6fbfb} .list .num{text-align:right}
.list tbody.c:last-of-type>tr:last-child>td:first-child{border-bottom-left-radius:18px} .list tbody.c:last-of-type>tr:last-child>td:last-child{border-bottom-right-radius:18px}
.c1{width:52px}.c2{width:17%}.c3{width:12%}.c5{width:112px}.c9{width:64px}.c6{width:12%}.c7{width:17%}.c8{width:52px}
.cl{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden} .one{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.nm{color:var(--ink);font-weight:600} .sub{font-size:var(--s);color:var(--soft)} .oth{font-size:13px;color:var(--teal);margin-left:8px;font-weight:400;white-space:nowrap}
.days{font-size:20px;font-weight:700;color:var(--ink);white-space:nowrap} .sev{display:block;font-size:13px;font-weight:600;white-space:nowrap}
.b3 .sev,.b3 .days{color:var(--b3)} .b2 .sev,.b2 .days{color:var(--b2)} .b1 .sev,.b1 .days{color:var(--b1)} .none .sev{color:var(--soft)}
.sev::before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;background:currentColor} .none .sev::before{background:none;border:1.5px solid currentColor}
.sc{color:var(--ink)} .sc span{color:var(--soft)}
.x{font:inherit;background:none;border:0;cursor:pointer;width:32px;height:32px;border-radius:50%;color:var(--soft);display:none} .x:hover{background:var(--wash)}
.js .x{display:inline-grid;place-items:center} .x::before{content:"";width:8px;height:8px;border-right:2px solid currentColor;border-bottom:2px solid currentColor;transform:rotate(45deg);margin-top:-4px}
.x[aria-expanded=true]::before{transform:rotate(-135deg);margin-top:4px}
tr.dt td{height:auto;padding:0 8px 16px;font-size:var(--s);color:var(--text)} .js tr.dt{display:none} .js tbody.open tr.dt{display:table-row}
.dt dl{display:flex;gap:8px 32px;flex-wrap:wrap;margin:0;padding:10px 16px;background:var(--mint);border-radius:10px} .dt dt{color:var(--soft)} .dt dd{margin:0;color:var(--ink)}
tbody.done>tr.m{opacity:.5} tbody.done .nm{text-decoration:line-through} .tag{display:none;font-size:var(--s);font-weight:400;color:var(--soft);margin-left:8px} tbody.done .tag{display:inline}
.msg{padding:40px 8px;text-align:center;color:var(--ink)} .msg p{margin:0 0 16px} #morebox{text-align:center;padding:16px}
#nomgrlede ul{margin:8px 0 0}
.grp{margin-top:16px;padding:0 0 8px;overflow:hidden} .gh{font-size:var(--m);color:var(--ink);margin:0;padding:16px 20px 8px} .gh .n{color:var(--soft);font-weight:400;margin-left:8px}
.grp>.lede,.grp>.tip{margin:0;padding:0 20px 8px;font-size:var(--s)} .grp>ul{margin:0;padding:0 20px 8px 40px} .grp>p{margin:0;padding:0 20px 8px}
table.p{border-collapse:collapse;width:100%;font-size:var(--s)} .p td,.p th{padding:8px 20px;text-align:left;vertical-align:top;border-top:1px solid #e8f0ef} .p th{color:var(--soft);font-weight:600} .p .r{white-space:nowrap;color:var(--soft);width:110px}
.tabs{display:flex;gap:8px;flex-wrap:wrap;margin:20px 0 0} .tab{font:inherit;font-size:var(--s);font-weight:600;border:1px solid var(--line);background:#fff;color:var(--ink);border-radius:999px;padding:7px 16px;cursor:pointer}
.tb{display:inline-flex;align-items:center} .tb .info{margin-left:6px} .tab:hover{background:var(--wash)} .tab[aria-pressed=true]{background:var(--deep);border-color:var(--deep);color:#fff} .tab .k{font-weight:400;opacity:.8;margin-left:6px}
.js #else .grp[data-g]>.gh{display:none} .js #else .grp[data-g]{padding-top:8px}
.panel{margin-top:20px;overflow:hidden}
.rt td,.rt th{vertical-align:middle} .rt tbody th{color:var(--ink)} .rt .sub{display:block;font-weight:400}
.rt input[type=number]{font:inherit;width:76px;height:40px;border:1.5px solid var(--line);border-radius:10px;padding:0 10px;color:var(--ink);text-align:right}
.rt input[type=text]{font:inherit;font-size:var(--s);width:100%;min-width:180px;height:40px;border:1.5px solid var(--line);border-radius:10px;padding:0 12px;color:var(--ink)}
.rt input:focus{outline:0;border-color:var(--teal2)} .rt input[aria-invalid=true]{border-color:var(--b3)} .rt input:disabled{background:var(--wash)}
.rt .u{color:var(--soft);margin-left:6px} .err{display:block;color:var(--b3);font-size:13px} .err:empty{display:none}
.rt tr.fin td:nth-child(2),.rt tr.fin td:nth-child(4),.rt tr.fin td:nth-child(5){opacity:.4}
.sw{position:relative;display:inline-block;width:44px;height:26px} .sw input{position:absolute;opacity:0;inset:0;width:100%;height:100%;margin:0;cursor:pointer;z-index:1}
.sw .tk{position:absolute;inset:0;border-radius:999px;background:#c5d3d2;transition:background .15s} .sw .tk::after{content:"";position:absolute;left:3px;top:3px;width:20px;height:20px;border-radius:50%;background:#fff;transition:transform .15s}
.sw input:checked+.tk{background:var(--teal)} .sw input:checked+.tk::after{transform:translateX(18px)} .sw input:focus-visible+.tk{outline:3px solid var(--teal);outline-offset:2px} .sw input:disabled+.tk{opacity:.5}
.title .rmenu{margin-left:auto} .rmenu summary{border:1px solid var(--line);background:#fff;font-size:20px;width:40px;height:40px}
.rt .chg{display:inline-block;margin-left:8px;font-size:12px;font-weight:600;color:#7a4b00;background:#fff3df;border-radius:999px;padding:1px 8px;vertical-align:middle}
.rt tr.changed{background:#fffaf2} .rt thead .info{margin-left:6px}
.savebar{position:sticky;bottom:16px;margin-top:16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:14px 20px;background:#fff;border-radius:18px;box-shadow:0 8px 28px rgba(15,56,51,.18)}
.savebar .txt{flex:1 1 260px;margin:0;color:var(--ink)}
.note{background:#fff7ec;border:1px solid #f3dcbc;color:#7a4b00;border-radius:12px;padding:10px 16px;margin:16px 0 0;max-width:72ch;font-size:var(--s)} .note code{overflow-wrap:anywhere}
@media (max-width:900px){.app{display:block}.nav{position:static;height:auto;flex-direction:row;flex-wrap:wrap;align-items:center;padding:12px}.brand{width:100%;padding:0 8px 4px}.wk{display:none}.nav .back{order:9;margin:0 0 0 auto}
 main{padding:20px 16px 56px}h1{font-size:26px}.sum{gap:8px}.sum button{padding:12px}.sum .v{font-size:26px}.sum .v small{font-size:14px}
 #ftoggle{display:inline-block}.js .ctl .f2{display:none}.js .ctl.openf .f2{display:inline-flex}.ctl{position:static}
 .list,.list tbody,.list tr,.list td{display:block;width:auto}.list thead{display:none}.list td{height:auto;padding:0 12px 0 44px}
 .list tr.m{position:relative;padding:12px 0}.list tbody.c>tr.m>td{border-top:0}.list tbody.c>tr.m{border-top:1px solid var(--line)}.list tbody.c:first-of-type>tr.m{border-top:0}
 .cl{display:inline}.one{white-space:normal}tbody.c:not(.none) .days::after{content:" days"}.list td.cb{position:absolute;left:0;top:14px;padding:0 12px}.list td.ex{position:absolute;right:0;top:6px;padding:0}
 .list td.dy{padding-top:4px}.list .num{text-align:left}.sev{display:inline;margin-left:8px}.list td.mg::before{content:"Hiring manager: ";color:var(--soft)}.list td.st2::before{content:"Stage: ";color:var(--soft)}.list td.sc::before{content:"Score: ";color:var(--soft)}
 .js tbody.open tr.dt{display:block}tr.dt td{padding:0 12px 12px 44px}.list th:first-child,.list td:first-child{padding-left:44px}.list td.cb{padding-left:12px}
 .p thead{display:none}.p,.p tbody,.p tr,.p td{display:block;width:auto}.p tr{border-top:1px solid #e8f0ef;padding:8px 0}.p td{border:0;padding:2px 20px}.p .r{width:auto}
 .rt tbody th{display:block;padding:4px 20px}.rt td[data-l]{display:flex;gap:12px;align-items:center;padding:4px 20px}.rt td[data-l]::before{content:attr(data-l);color:var(--soft);flex:0 0 9em}.rt td:empty{display:none}.err{flex-basis:100%}
 .savebar{bottom:8px;padding:12px 14px}}
@media print{body{background:#fff}.app{display:block}.nav,.ctl,.savebar,.drafts .btn,.more,.x,.cb,.c1,.c8,.ex,#morebox,.tabs,.info{display:none!important}main{padding:0}
 .js .view{display:block!important}.js #else .grp[hidden]{display:block!important}.js #else .grp[data-g]>.gh{display:block}
 .js .tip{display:block!important;position:static!important;background:none!important;color:var(--soft)!important;box-shadow:none!important;padding:0!important}
 tr.dt{display:table-row!important}tbody.c{break-inside:avoid}.hide{display:revert!important}h1,h2{break-after:avoid}
 .panel,.drafts,.grp,table.list,.sum button{box-shadow:none;border:1px solid #bbb}}
'''

SUMMARY_SCRIPT = r'''
(function(){var D=document,$=function(s,r){return [].slice.call((r||D).querySelectorAll(s))},id=function(i){return D.getElementById(i)};
// The Gmail button: copy the email text at once, inside the click (a later copy could be refused), then show the
// box beside the button with how to paste it and the "Open Gmail" link. One box at a time; Escape or the close
// control shuts it and puts the focus back on the button.
var gmOpen=null;
function gmHide(b){b.box.hidden=true;b.btn.setAttribute('aria-expanded','false');if(gmOpen===b)gmOpen=null}
function gmClose(){var b=gmOpen;if(b){gmHide(b);b.btn.focus()}}
$('.gm').forEach(function(btn){btn.hidden=false;var box=id(btn.getAttribute('aria-controls')),me={btn:btn,box:box},
 t=box.querySelector('.gmtext'),ok=box.querySelector('.gmok'),bad=box.querySelector('.gmfail'),go=box.querySelector('.gmopen');
 function show(copied){ok.hidden=!copied;bad.hidden=copied;t.hidden=copied;box.setAttribute('aria-labelledby',(copied?ok:bad).id);
  box.hidden=false;btn.setAttribute('aria-expanded','true');if(copied)go.focus();else{t.focus();t.select()}}
 function plain(){var c=D.createElement('textarea'),done=false;
  c.value=t.value;c.setAttribute('readonly','');c.style.position='fixed';c.style.opacity='0';
  D.body.appendChild(c);c.select();try{done=D.execCommand('copy')}catch(e){}D.body.removeChild(c);
  if(done)show(true);else if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(t.value).then(function(){show(true)},function(){show(false)});else show(false)}
 // the list as a table and as plain text in one go, so Gmail pastes the table; the text alone if that is refused
 btn.addEventListener('click',function(){if(gmOpen)gmHide(gmOpen);gmOpen=me;var h=box.querySelector('.gmhtml');
  if(h&&window.ClipboardItem&&navigator.clipboard&&navigator.clipboard.write){try{navigator.clipboard.write([new ClipboardItem({'text/html':new Blob([h.innerHTML],{type:'text/html'}),'text/plain':new Blob([t.value],{type:'text/plain'})})]).then(function(){show(true)},plain)}catch(e){plain()}}
  else plain()});
 box.querySelector('.gmx').addEventListener('click',gmClose)});
D.addEventListener('keydown',function(ev){if(ev.key==='Escape'&&gmOpen){ev.preventDefault();gmClose()}});
// Info icons: the text shows on hover, focus or tap, beside the icon; Escape, moving away or tapping elsewhere closes
// it, and only one is open at a time. A tap keeps it open until tapped again. Without the script the text shows inline.
var tipOpen=null,tipTimer;
function tipHide(){clearTimeout(tipTimer);if(tipOpen){tipOpen.t.classList.remove('open');tipOpen.b.setAttribute('aria-expanded','false');tipOpen=null}}
function tipShow(b,pin){var t=id(b.getAttribute('aria-describedby'));clearTimeout(tipTimer);
 if(tipOpen&&tipOpen.b===b){if(pin)tipOpen.pin=true;return}tipHide();tipOpen={b:b,t:t,pin:!!pin};
 t.classList.add('open');b.setAttribute('aria-expanded','true');
 var r=b.getBoundingClientRect(),W=D.documentElement.clientWidth,H=D.documentElement.clientHeight,w=Math.min(340,W-16);
 t.style.width=w+'px';t.style.left=Math.max(8,Math.min(r.left-12,W-w-8))+'px';t.style.top=(r.bottom+8)+'px';
 if(r.bottom+8+t.offsetHeight>H-8&&r.top-8-t.offsetHeight>8)t.style.top=(r.top-8-t.offsetHeight)+'px'}
function tipLater(){if(tipOpen&&!tipOpen.pin){clearTimeout(tipTimer);tipTimer=setTimeout(tipHide,250)}}
function tipOff(ev){if(tipOpen&&!tipOpen.b.contains(ev.relatedTarget)&&!tipOpen.t.contains(ev.relatedTarget))tipHide()}
$('.info').forEach(function(b){var t=id(b.getAttribute('aria-describedby'));b.hidden=false;
 b.addEventListener('click',function(){if(tipOpen&&tipOpen.b===b&&tipOpen.pin)tipHide();else tipShow(b,true)});
 b.addEventListener('mouseenter',function(){tipShow(b,false)});b.addEventListener('focus',function(){tipShow(b,false)});
 b.addEventListener('mouseleave',tipLater);b.addEventListener('focusout',tipOff);
 t.addEventListener('mouseenter',function(){clearTimeout(tipTimer)});t.addEventListener('mouseleave',tipLater);t.addEventListener('focusout',tipOff)});
D.addEventListener('click',function(ev){if(tipOpen&&!tipOpen.b.contains(ev.target)&&!tipOpen.t.contains(ev.target))tipHide();
 $('.more[open]').forEach(function(d){if(!d.contains(ev.target))d.open=false})});
window.addEventListener('scroll',tipHide,true);window.addEventListener('resize',tipHide);
D.addEventListener('keydown',function(ev){if(ev.key!=='Escape')return;
 if(tipOpen){var b=tipOpen.b;tipHide();b.focus();ev.preventDefault();return}
 $('.more[open]').forEach(function(d){d.open=false;d.querySelector('summary').focus()})});
// Screens: one at a time, chosen by the address's # part, so the back button works. Without the script all show.
D.documentElement.classList.add('js');
var views=$('section.view'),links=$('.nav a.n');
var show=function(){var v=location.hash.slice(1);if(!views.some(function(s){return s.id===v}))v='stuck';
 views.forEach(function(s){s.classList.toggle('on',s.id===v)});
 links.forEach(function(a){if(a.getAttribute('href')==='#'+v)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current')});window.scrollTo(0,0)};
window.addEventListener('hashchange',function(){tipHide();show()});show();
// Not stuck: one tab per group, one group shown at a time. Each group's info text moves beside its tab, out of the
// groups that are hidden.
var tabs=id('etabs');if(tabs){var groups=$('#else .grp[data-g]');tabs.hidden=false;
 groups.forEach(function(g){var t=g.querySelector('.tip');if(t)tabs.appendChild(t)});
 var tab=function(g){groups.forEach(function(x){x.hidden=x.dataset.g!==g});$('.tab',tabs).forEach(function(b){b.setAttribute('aria-pressed',b.dataset.g===g)})};
 tabs.addEventListener('click',function(ev){var b=ev.target.closest('.tab');if(b)tab(b.dataset.g)});tab(groups[0].dataset.g)}
// Rules: the page never works out who is stuck. It reads the rules she typed as she types, marks each changed row,
// and shows the bar only when something differs from the rules in use; the web version asks the server to count
// with them (while the file is kept in this tab), saves them in this browser, or applies them. Both offer the rules
// as a settings file.
var rf=id('rform');if(rf)rulesScreen(rf);
function rulesScreen(f){var web=f.dataset.web==='1',base=JSON.parse(f.dataset.settings),M=+f.dataset.stuck,
 rows=$('tr[data-status]',f),other=id('dother'),otherRow=other.closest('tr'),bar=id('rbar'),rn=id('rn'),cnt=id('rcount'),
 ap=id('rapply'),save=id('rsave'),dl=id('rdown'),menu=id('rmenu'),file=null,timer,seq=0;
 try{file=JSON.parse(sessionStorage.getItem('stuck-file')||'null')}catch(e){}
 menu.hidden=false;if(web&&!file)ap.hidden=true;
 function rule(st,d,c,nd,a){return c?{status:st,closed:true}:{status:st,min_days:d,closed:false,flag_without_date:nd,action:a}}
 function one(r){var g=function(s){return r.querySelector(s)};
  return r.hidden?null:rule(r.dataset.status,+g('.dy').value,g('.fn').checked,g('.nd').checked,g('.ac').value.trim())}
 function read(){return JSON.stringify({stages:rows.filter(function(r){return !r.hidden}).map(one),default_min_days:+other.value})}
 var original=JSON.stringify({stages:base.stages.map(function(s){return rule(s.status,s.min_days,!!s.closed,!!s.flag_without_date,s.action)}),
  default_min_days:base.default_min_days}),applied=read();
 rows.forEach(function(r){r.dataset.was=JSON.stringify(one(r))});
 function err(i,t){id(i.getAttribute('aria-describedby')).textContent=t;i.setAttribute('aria-invalid',t?'true':'false')}
 function valid(){var ok=true;$('.dy,.ac',f).forEach(function(i){var v=i.value.trim(),t='';if(!i.disabled&&!i.closest('tr').hidden){
  if(i.classList.contains('dy')){if(!/^\d+$/.test(v)||+v<1||+v>365)t='Enter whole days, 1 to 365'}else if(!v)t='Write the next step'}
  err(i,t);if(t)ok=false});return ok}
 function lock(r){var c=r.querySelector('.fn').checked;r.classList.toggle('fin',c);$('.dy,.nd,.ac',r).forEach(function(i){i.disabled=c})}
 function mark(r,c){r.classList.toggle('changed',c);r.querySelector('.chg').hidden=!c;return c?1:0}
 function keep(r){try{if(r===original)localStorage.removeItem('stuck-rules');else localStorage.setItem('stuck-rules',r)}catch(e){}}
 function bytes(s){var u=new Uint8Array(s.length);for(var i=0;i<s.length;i++)u[i]=s.charCodeAt(i);return u}
 function post(path,r){return fetch(path+'?as_of='+encodeURIComponent(file.day)+(path==='/check'?'&applied=1&before='+M:''),{method:'POST',body:bytes(file.data),
  headers:{'Content-Type':'text/csv','X-File-Name':encodeURIComponent(file.name),'X-Rules':encodeURIComponent(r)}})}
 function say(n){var d=n-M;return n+' would be stuck, '+(d?Math.abs(d)+(d>0?' more':' fewer')+' than now.':'the same as now.')}
 function changed(user){var ok=valid(),r=read(),dirty=r!==applied,n=++seq,k=0;clearTimeout(timer);
  rows.forEach(function(w){k+=mark(w,JSON.stringify(one(w))!==w.dataset.was)});k+=mark(otherRow,other.value.trim()!==other.defaultValue);
  bar.hidden=!dirty&&ok;rn.textContent=k===1?'1 rule changed.':k+' rules changed.';cnt.textContent='';
  dl.disabled=!ok;if(save)save.disabled=!ok;if(ap)ap.disabled=!ok||!dirty;
  if(!ok){cnt.textContent='Fix the entries marked in red first.';return}
  if(!web)return;
  if(!file){if(user)keep(r);if(dirty)cnt.textContent='Saved in this browser: they will be used the next time you upload a file.';return}
  if(!dirty)return;
  cnt.textContent='Checking…';
  timer=setTimeout(function(){post('/count',r).then(function(x){if(!x.ok)throw 0;return x.json()}).then(function(j){if(n===seq)cnt.textContent=say(j.stuck)},
   function(){if(n===seq)cnt.textContent=''})},300)}
 function edit(ev){if(ev.target.classList.contains('fn'))lock(ev.target.closest('tr'));changed(true)}
 f.addEventListener('input',edit);f.addEventListener('change',edit);
 id('rundo').onclick=function(){f.reset();rows.forEach(function(r){r.hidden=false;lock(r)});changed(true)};
 id('rorig').onclick=function(){menu.open=false;rows.forEach(function(r){var o=JSON.parse(r.dataset.o),g=function(s){return r.querySelector(s)};r.hidden=!o;
  if(o){g('.dy').value=o.d;g('.fn').checked=o.c;g('.nd').checked=o.f;g('.ac').value=o.a;lock(r)}});other.value=base.default_min_days;changed(true)};
 function download(){menu.open=false;var s=JSON.parse(f.dataset.settings),r=JSON.parse(read());s.default_min_days=r.default_min_days;
  s.stages=r.stages.map(function(x){if(x.closed)return x;var row=rows.filter(function(w){return w.dataset.status===x.status})[0],o={status:x.status,min_days:x.min_days,reason:row.dataset.reason,action:x.action};
   if(x.flag_without_date)o.flag_without_date=true;return o});
  var a=D.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(s,null,2)+'\n'],{type:'application/json'}));a.download='stuck-settings.json';
  D.body.appendChild(a);a.click();D.body.removeChild(a)}
 dl.onclick=download;if(save)save.onclick=download;
 if(web)ap.onclick=function(){var r=read();keep(r);ap.disabled=true;cnt.textContent='Applying the rules…';
  post('/check',r).then(function(x){return x.text()}).then(function(page){history.replaceState(null,'','#stuck');D.open();D.write(page);D.close()},
   function(){ap.disabled=false;cnt.textContent='The rules could not be sent. Check your internet connection and try again.'})};
 changed(false)}
var list=id('list');if(!list)return;id('ctl').hidden=false;
var q=id('q'),fm=id('fm'),fs=id('fs'),fsc=id('fsc'),so=id('so'),hd=id('hd'),chips=id('chips'),count=id('count'),quick='all',limit=100,PAGE=100;
var all=$('tbody.c',list),KEY='stuck-done:'+D.title,done={};try{done=JSON.parse(localStorage.getItem(KEY)||'{}')}catch(e){}
function save(){try{localStorage.setItem(KEY,JSON.stringify(done))}catch(e){}}
var maxd=Math.max.apply(null,all.map(function(b){return +b.dataset.days}));
all.forEach(function(b){if(done[b.dataset.id])b.classList.add('done')});
function sorted(){var k=so.value,a=all.slice();a.sort(function(x,y){var dx=+x.dataset.days,dy=+y.dataset.days;
 if(k==='name')return x.dataset.name<y.dataset.name?-1:1;
 if(k==='mgr'){var mx=x.dataset.mgr||'￿',my=y.dataset.mgr||'￿';if(mx!==my)return mx<my?-1:1}
 if(k==='score'){var sx=x.dataset.score,sy=y.dataset.score;if(sx!==sy){if(sx==='')return 1;if(sy==='')return -1;return sy-sx}}
 if(k==='daysasc'){if((dx<0)!==(dy<0))return dx<0?1:-1;return dx-dy||(x.dataset.name<y.dataset.name?-1:1)}
 if((dx<0)!==(dy<0))return dx<0?1:-1;return dy-dx||(x.dataset.name<y.dataset.name?-1:1)});return a}
function scored(b){var t=b.dataset.score,n=+t,k=fsc.value;
 return k==='*'||(k==='none'?t==='':t!==''&&(k==='80'?n>=80:k==='60'?n>=60&&n<80:n<60))}
function match(b){var t=q.value.trim().toLowerCase();
 if(t&&b.querySelector('tr.m').textContent.toLowerCase().indexOf(t)<0)return false;
 if(fm.value!=='*'&&b.dataset.mgr!==fm.value)return false; if(fs.value!=='*'&&b.dataset.stage!==fs.value)return false;
 if(!scored(b))return false; if(hd.checked&&b.classList.contains('done'))return false;
 if(quick==='b3'&&b.dataset.band!=='b3')return false; if(quick==='longest'&&+b.dataset.days!==maxd)return false; return true}
function chip(label,fn){var c=D.createElement('button');c.type='button';c.className='chip';c.textContent=label;c.setAttribute('aria-label','Remove filter: '+label);c.onclick=function(){fn();render()};chips.appendChild(c)}
function render(){var a=sorted(),shown=0,total=0;
 a.forEach(function(b){list.appendChild(b);var ok=match(b);if(ok)total++;var vis=ok&&shown<limit;if(vis)shown++;b.classList.toggle('hide',!vis);if(!ok)b.querySelector('.sel').checked=false});
 chips.textContent='';var any=false;
 if(q.value.trim()){any=true;chip('"'+q.value.trim()+'"',function(){q.value=''})}
 if(fm.value!=='*'){any=true;chip(fm.value||'No hiring manager',function(){fm.value='*';if(quick==='nomgr')quick='all'})}
 if(fs.value!=='*'){any=true;chip(fs.value,function(){fs.value='*'})}
 if(fsc.value!=='*'){any=true;chip(fsc.options[fsc.selectedIndex].text,function(){fsc.value='*'})}
 if(quick==='b3'){any=true;chip(D.querySelector('.sum [data-q=b3]').dataset.label,function(){quick='all'})}
 if(quick==='longest'){any=true;chip('Longest wait',function(){quick='all'})}
 if(hd.checked){any=true;chip('Hiding done',function(){hd.checked=false})}
 if(any)chips.insertBefore(D.createTextNode('Filtered by: '),chips.firstChild);
 var nd=all.filter(function(b){return b.classList.contains('done')}).length;
 count.textContent=(any?'Showing '+total+' of '+all.length+'. ':'')+nd+' of '+all.length+' done';
 id('nores').classList.toggle('hide',total>0);list.classList.toggle('hide',total===0);
 id('morebox').classList.toggle('hide',total<=shown);
 var nl=id('nomgrlede');if(nl)nl.classList.toggle('hide',fm.value!=='');
 $('.sum button').forEach(function(b){var k=b.dataset.q,on=k==='nomgr'?fm.value==='':k===quick;b.setAttribute('aria-pressed',on)});
 bulk()}
function selected(){return all.filter(function(b){return !b.classList.contains('hide')&&b.querySelector('.sel').checked})}
function bulk(){var s=selected();id('bulk').classList.toggle('on',s.length>0);id('nsel').textContent=s.length+' selected';
 var vis=all.filter(function(b){return !b.classList.contains('hide')});id('all').checked=vis.length>0&&s.length===vis.length}
function text(b){var g=function(s){return b.querySelector(s).textContent};return '- '+g('.nm')+' ('+g('.sub')+', '+g('.st2')+'): '+g('.why')+'. '+(+b.dataset.days<0?'No status date':b.dataset.days+' days')+'. Next: '+g('.nx')+'.'}
function copy(lines,btn){var t=lines.join('\n');if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(t).then(function(){var o=btn.textContent;btn.textContent='Copied';setTimeout(function(){btn.textContent=o},1400)},function(){})}
function reset(){q.value='';fm.value='*';fs.value='*';fsc.value='*';hd.checked=false;quick='all';limit=PAGE}
[q,fm,fs,fsc,so,hd].forEach(function(el){el.addEventListener(el===q?'input':'change',function(){limit=PAGE;if(el===fm&&quick==='nomgr')quick='all';render()})});
$('.sum button').forEach(function(b){b.addEventListener('click',function(){var k=b.dataset.q,on=b.getAttribute('aria-pressed')==='true';
 reset();if(!on){if(k==='nomgr')fm.value='';else quick=k}so.value='days';render()})});
id('clr').onclick=function(){reset();render()};id('morebtn').onclick=function(){limit+=PAGE;render()};
id('ftoggle').onclick=function(){var o=id('ctl').classList.toggle('openf');this.setAttribute('aria-expanded',o)};
list.addEventListener('click',function(ev){var x=ev.target.closest('.x');if(!x)return;var b=x.closest('tbody');var o=b.classList.toggle('open');x.setAttribute('aria-expanded',o)});
list.addEventListener('change',function(ev){if(ev.target.id==='all'){var on=ev.target.checked;all.forEach(function(b){if(!b.classList.contains('hide'))b.querySelector('.sel').checked=on})}bulk()});
function mark(v){selected().forEach(function(b){b.classList.toggle('done',v);if(v)done[b.dataset.id]=1;else delete done[b.dataset.id];b.querySelector('.sel').checked=false});save();render()}
id('bdone').onclick=function(){mark(true)};id('bundo').onclick=function(){mark(false)};
id('bclear').onclick=function(){all.forEach(function(b){b.querySelector('.sel').checked=false});bulk()};
id('bcopy').onclick=function(){copy(selected().map(text),this)};
$('.copym').forEach(function(b){b.onclick=function(){var m=b.dataset.m;copy([m].concat(sorted().filter(function(x){return x.dataset.mgr===m}).map(text)),b)}});
$('.showm').forEach(function(b){b.onclick=function(){reset();fm.value=b.dataset.m;render();b.closest('details').open=false;list.scrollIntoView()}});
var keep;window.addEventListener('beforeprint',function(){keep=so.value;so.value='mgr';var l=limit;limit=1e9;render();limit=l});
window.addEventListener('afterprint',function(){if(keep){so.value=keep;render()}});
render()})();
'''

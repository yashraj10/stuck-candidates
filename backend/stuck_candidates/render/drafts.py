"""The email drafts (.eml), each manager's list as email-safe HTML and plain text, and the list pages."""
from __future__ import annotations

import email.policy
from datetime import date
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from html import escape
from typing import Optional
from urllib.parse import quote

from ..core.models import Result, StuckItem
from ..core.rules import candidate_key
from .assets import asset, fill
from .common import GENERATOR_META, SEVERITY, _band, _count, _day, _key, _one_line, waiting

EML_POLICY = email.policy.default.clone(linesep="\r\n")  # .eml files use CRLF line endings
DRAFT_HEADER = "X-Stuck-Candidates"  # value "draft": marks a draft this tool wrote, so a rerun may replace it
GMAIL_COMPOSE = "https://mail.google.com/mail/"  # Gmail's new-message page; ?view=cm&fs=1 opens it full size


# Each manager's list as email-safe HTML: tables and inline styles only, readable with every style stripped.
# These styles stay here, on each element: email programs drop a page's <style> block.
EMAIL_FONT = "-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,Helvetica,Arial,sans-serif"
EMAIL_INK, EMAIL_SOFT, EMAIL_LINE, EMAIL_HEAD = "#1d2b2e", "#5d6b6f", "#d5e3e2", "#0F3833"
BAND_COLOURS = {"b3": "#b3261e", "b2": "#b4500b", "b1": "#8a6100", "none": EMAIL_SOFT}  # the page's --b3/--b2/--b1
EMAIL_COLUMNS = ("Candidate", "Job", "Waiting", "Why", "Next step")
EMAIL_WASH = "#f1f8f8"  # the page's --wash: the band heading rows
BAND_ORDER = ("b3", "b2", "b1", "none")  # most urgent first: the counts line and the groups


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
    msg.add_alternative(fill("templates/email.html", title=escape(subject), body=fragment), subtype="html")
    return msg


def _wording(manager: str, items: list[StuckItem], as_of: date) -> tuple[str, str, str, str]:
    """Subject, greeting name, opening and closing of a manager's email: one wording for every way it is sent."""
    n, people = len(items), len({candidate_key(i.row) for i in items})
    count = str(n) if people == n else f"{n} applications from {_count(people, 'candidate')}"
    subject = f"Stuck candidates: {count} {'needs' if n == 1 else 'need'} your attention (as of {_day(as_of)})"
    who = f"{n} of your candidates" if people == n else f"{n} applications from {people} of your candidates"
    opening = (
        f"{who} {'has' if n == 1 else 'have'} been waiting longer than they should "
        f"as of {_day(as_of)}. The most overdue are first."
    )
    closing = "Please update their status in Discovered once you have acted. Thank you."
    return subject, _one_line(manager), opening, closing


def _plain_body(manager: str, items: list[StuckItem], as_of: date, config: dict, source_name: str) -> str:
    """The plain-text email: the draft's text part, and the text "Write in Gmail" copies. The same candidates in the
    same order as the table in manager_list_html, so the two never disagree."""
    _, name, opening, closing = _wording(manager, items, as_of)
    groups = _band_groups(items, config)
    lines = [f"Hello {name},", "", opening, "", " · ".join(f"{len(g)} {SEVERITY[b]}" for b, g in groups)]
    for band, group in groups:
        lines += ["", f"{SEVERITY[band]} ({len(group)})"]
        for item in group:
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
    lines = [f"- {who}" + (f" <{_one_line(row.email)}>" if row.name and row.email else ""),
             f"  Job: {_one_line(row.job_title) or 'No job title'}",
             f"  Waiting: {_waiting_plain(item)}",
             f"  Why: {_one_line(item.reason)}",
             f"  Next step: {_one_line(item.action)}"]
    if item.also_applying:
        lines.append(f"  Also applying for: {_one_line(', '.join(item.also_applying))}")
    return lines


def manager_list_html(manager: str, items: list[StuckItem], as_of: date, config: dict, source_name: str) -> str:
    """One manager's list as email-safe HTML: the greeting, a line of counts by severity band, one table with a heading
    row per band (most urgent first) and a row per stuck candidate (longest wait first, no date last), and where the
    list came from. Used as the draft's HTML body, the formatted text "Write in
    Gmail" copies and the downloadable page. Tables and inline styles only: no classes, links, images or styles
    block, and every value from the file is escaped. With every style stripped it still reads as a table."""
    _, name, opening, closing = _wording(manager, items, as_of)
    cell = f"padding:10px 12px;border-bottom:1px solid {EMAIL_LINE};text-align:left;vertical-align:top"
    head = "".join(f'<th scope="col" style="{cell};background:{EMAIL_HEAD};color:#ffffff;font-weight:600">{h}</th>'
                   for h in EMAIL_COLUMNS)
    groups = _band_groups(items, config)
    strip = f' <span style="color:{EMAIL_SOFT}">·</span> '.join(
        f'<span style="color:{BAND_COLOURS[b]}">{len(g)} {SEVERITY[b]}</span>' for b, g in groups)
    body = "".join(
        f'<tbody><tr><th colspan="5" scope="rowgroup" style="{cell};background:{EMAIL_WASH};color:{BAND_COLOURS[b]};'
        f'font-weight:700">{SEVERITY[b]} ({len(g)})</th></tr>'
        + "".join(_email_row(item, config, cell) for item in g) + "</tbody>"
        for b, g in groups)
    para = "margin:0 0 14px"
    return (
        f'<div style="max-width:680px;font-family:{EMAIL_FONT};font-size:14px;line-height:1.45;color:{EMAIL_INK};'
        f'background:#ffffff"><p style="{para}">Hello {escape(name)},</p><p style="{para}">{escape(opening)}</p>'
        f'<p style="{para};font-weight:600">{strip}</p>'
        '<table cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:680px;border-collapse:'
        f'collapse;margin:0 0 16px"><thead><tr>{head}</tr></thead>{body}</table>'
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
    colour = BAND_COLOURS[_band(item.days, config)]
    cells = (
        "<br>".join(who),
        escape(_one_line(row.job_title) or "No job title"),
        f'<b style="color:{colour}">{escape(_waiting_days(item))}</b>'
        + (f'<br><span style="{small}">{escape(waiting(item))}</span>' if item.days is None else ""),
        escape(_one_line(item.reason)),
        escape(_one_line(item.action)),
    )
    return "<tr>" + "".join(f'<td style="{cell}">{c}</td>' for c in cells) + "</tr>"


def _email_order(items: list[StuckItem]) -> list[StuckItem]:
    """Longest wait first across every job, no date last; ties keep the order they came in."""
    return sorted(items, key=lambda i: (i.days is None, -(i.days or 0)))


def _band_groups(items: list[StuckItem], config: dict) -> list[tuple[str, list[StuckItem]]]:
    """(band, its items longest wait first) for each band with anyone in it, most urgent first. The group heading
    names the band, so a row shows only the days."""
    ordered = _email_order(items)
    groups = [(band, [i for i in ordered if _band(i.days, config) == band]) for band in BAND_ORDER]
    return [(band, group) for band, group in groups if group]


def _waiting_days(item: StuckItem) -> str:
    """"41 days", or "No date" when the wait cannot be worked out."""
    return "No date" if item.days is None else waiting(item)


def _waiting_plain(item: StuckItem) -> str:
    """"41 days", or "No date (why)" when the wait cannot be worked out."""
    return f"No date ({waiting(item)})" if item.days is None else waiting(item)


def _made_from(source_name: str, as_of: date) -> str:
    return f"This list was made from {_one_line(source_name)} on {_day(as_of)}."


def _list_page(title: str, fragment: str) -> str:
    """A manager's list on its own page, to print or attach. Rows are not split across printed pages."""
    return fill("templates/list.html", generator=GENERATOR_META, title=escape(title), style=asset("styles/list.css"),
                body=fragment)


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

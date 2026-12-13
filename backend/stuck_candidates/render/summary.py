"""The summary page for the office manager: four screens (Stuck, Data problems, Not stuck, Rules)."""
from __future__ import annotations

import json
from datetime import date
from html import escape
from typing import Optional

from ..core.config import open_reason, rules_of, text_key
from ..core.models import DISPOSITIONS, Result, StuckItem, outcome_label
from ..core.reader import SKIP_CODES, Issue, Row
from ..core.rules import DEFAULT_ACTION, _with_first_spellings, candidate_key
from .assets import asset, fill
from .common import (GENERATOR_META, SEVERITY, _band, _count, _day, _days, _general_limit, _one_line,
                     _unique_slug)
from .drafts import _address_problem, _gmail_link, _plain_body, manager_list_html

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
GMAIL_COPIED = "{name}'s list is copied. In Gmail, click in the message and press Cmd+V (Ctrl+V on Windows)."
GMAIL_FAILED = ("Copying did not work. The text below is selected: press Cmd+C (Ctrl+C on Windows) to copy it, then "
                "open Gmail, click in the message and paste it.")
GMAIL_NO_ADDRESS = " Gmail will not fill in the address: type it in the To line yourself."
DRAFTS_INFO = ('"Download draft" saves that email draft, for you to open in your mail program and send. "Write in Gmail" '
               "copies the email text and shows how to paste it into a new Gmail message. Nothing is sent for you. "
               "You send each one.")
PAGE_SIZE = 100  # list rows the script shows before "Show 100 more"; the same number is PAGE in scripts/summary.js
CHANGED_MARK = '<span class="chg" hidden>Changed</span>'  # on a Rules row the script finds changed
SETTINGS_FILE = "stuck-settings.json"  # the name the Rules screen saves a settings file under; also in scripts/summary.js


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
    return fill("templates/summary.html", generator=GENERATOR_META, title=escape(title),
                style=asset("styles/base.css"), body=body, script=asset("scripts/summary.js"))



# The stylesheet and the script, taken from the approved design, are frontend/styles/base.css and
# frontend/scripts/summary.js. The script only shows one screen at a time and adds filtering, sorting, selection,
# "show 100 more" and remembering "done" ticks; the page is complete without it, with every screen shown one after
# another. Nothing from the CSV is ever put in the script, and it never decides who is stuck.
_PAGE_FILES = {"SUMMARY_CSS": "styles/base.css", "SUMMARY_SCRIPT": "scripts/summary.js"}


def __getattr__(name: str) -> str:
    """SUMMARY_CSS and SUMMARY_SCRIPT: the page's stylesheet and script, read from frontend/ when first used."""
    if name in _PAGE_FILES:
        return asset(_PAGE_FILES[name])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

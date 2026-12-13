"""Group the rows into applications, settle duplicates and conflicts, and apply the stuck rules."""
from __future__ import annotations

import dataclasses
from collections import Counter, defaultdict
from datetime import date
from typing import Optional

from .config import text_key
from .models import Result, StuckItem
from .reader import Issue, Row

DEFAULT_REASON = "In '{status}' for more than a week"
DEFAULT_ACTION = "Review and move forward or close out"
TEXT_FIELDS = ("name", "email", "job_title", "hiring_manager", "status")
NAME_ONLY = "Matched by name only (no email), so check these are the same person."


def find_stuck(rows: list[Row], config: dict, as_of: date) -> Result:
    """Give every row a disposition and list the stuck applications per hiring manager."""
    rows = _with_first_spellings(rows)
    dispositions: dict[int, str] = {}
    issues: list[Issue] = []

    unique = _drop_duplicates(rows, dispositions, issues)
    no_email = {row.line for row in unique if not row.email}
    unique = _match_by_name(unique, issues)
    unique, filled = _fill_managers(unique)
    current = _pick_current(unique, dispositions, issues, no_email, filled)
    issues += _ambiguous_jobs(unique)

    stages = {text_key(s["status"]): s for s in config["stages"]}
    unknown: Counter = Counter()
    stuck: list[tuple[Row, Optional[int], str, str]] = []
    for row in current:
        disposition, item = _evaluate(row, stages, config["default_min_days"], as_of)
        dispositions[row.line] = disposition
        if disposition == "future_date":
            issues.append(Issue(
                row.line, "future_date",
                f"{_who(row)}'s status date for {_job(row)} ({_day(row.status_date)}) is after "
                f"{_day(as_of)}, the date the check was run for, so they were not checked.",
            ))
        if row.status and text_key(row.status) not in stages:
            unknown[row.status] += 1
        if item:
            stuck.append(item)
    issues += _unknown_status_issues(unknown, config["default_min_days"])

    open_jobs = defaultdict(list)  # candidate -> "<job> (<status>)" for every open application
    for row in current:
        if dispositions[row.line] != "closed":
            open_jobs[candidate_key(row)].append(row)
    items = [
        StuckItem(row, days, reason, action, tuple(sorted(
            f"{_job(other)} ({other.status or 'no status'})"
            for other in open_jobs[candidate_key(row)] if other.line != row.line
        )))
        for row, days, reason, action in stuck
    ]
    return Result(as_of, _group(items), dict(sorted(dispositions.items())), issues, frozenset(filled))


def _with_first_spellings(rows: list[Row]) -> list[Row]:
    """Show each name, job, manager and status as it was first written in the file."""
    first: dict[str, str] = {}
    for row in rows:
        for field in TEXT_FIELDS:
            first.setdefault(text_key(getattr(row, field)), " ".join(getattr(row, field).split()))
    return [
        dataclasses.replace(row, **{f: first[text_key(getattr(row, f))] for f in TEXT_FIELDS})
        for row in rows
    ]


def _drop_duplicates(rows: list[Row], dispositions: dict, issues: list) -> list[Row]:
    """Keep the first of rows that say the same thing; the rest are counted once.

    The parsed date is compared, not the text, so 12 Nov 2026 and 2026-11-12 match.
    """
    first_line: dict[tuple, int] = {}
    unique = []
    for row in rows:
        key = (*(text_key(getattr(row, f)) for f in TEXT_FIELDS), row.status_date, row.score,
               "" if row.status_date else text_key(row.raw_date))
        if key in first_line:
            dispositions[row.line] = "duplicate"
            issues.append(Issue(
                row.line, "duplicate_row",
                f"{_who(row)}'s row for {_job(row)} appears twice (rows {first_line[key]} and {row.line}); "
                "it was counted once.",
            ))
        else:
            first_line[key] = row.line
            unique.append(row)
    return unique


def _match_by_name(rows: list[Row], issues: list) -> list[Row]:
    """A row with no email is the candidate of the same name who has one, when exactly one does."""
    emails: dict[str, dict[str, str]] = defaultdict(dict)  # name -> {email key: email}
    for row in rows:
        if row.name and row.email:
            emails[text_key(row.name)].setdefault(text_key(row.email), row.email)
    matched = []
    for row in rows:
        found = emails.get(text_key(row.name), {}) if row.name and not row.email else {}
        if len(found) == 1:
            (address,) = found.values()
            issues.append(Issue(
                row.line, "matched_by_name",
                f"{row.name} has no email on row {row.line}; matched to {address} by name. "
                "Check it is the same person.",
            ))
            row = dataclasses.replace(row, email=address)
        elif found:
            issues.append(Issue(
                row.line, "matched_by_name",
                f"{row.name} has no email on row {row.line}, and {len(found)} candidates with an email have that "
                f"name ({', '.join(sorted(found.values()))}), so they were kept as a separate person. "
                "Check who this is.",
            ))
        matched.append(row)
    return matched


def _fill_managers(rows: list[Row]) -> tuple[list[Row], set[int]]:
    """A row with no manager joins the candidate's application for that job when it has exactly one named manager.

    Returns the rows and the lines whose manager was taken from another row.
    """
    named: dict[tuple, dict[str, str]] = defaultdict(dict)  # (candidate, job) -> {manager key: manager}
    for row in rows:
        if row.hiring_manager:
            named[(candidate_key(row), text_key(row.job_title))].setdefault(
                text_key(row.hiring_manager), row.hiring_manager)
    filled, out = set(), []
    for row in rows:
        managers = named.get((candidate_key(row), text_key(row.job_title)), {})
        if not row.hiring_manager and len(managers) == 1:
            row = dataclasses.replace(row, hiring_manager=next(iter(managers.values())))
            filled.add(row.line)
        out.append(row)
    return out, filled


def _pick_current(
    rows: list[Row], dispositions: dict, issues: list, no_email: set[int], filled: set[int]
) -> list[Row]:
    """One row per application: the latest status date wins, then the later line in the file."""
    applications: dict[tuple, list[Row]] = defaultdict(list)
    for row in rows:
        applications[(candidate_key(row), text_key(row.job_title), text_key(row.hiring_manager))].append(row)
    current = []
    for group in applications.values():
        kept = max(group, key=lambda r: (r.status_date is not None, r.status_date or date.min, r.line))
        current.append(kept)
        for row in group:
            if row is not kept:
                dispositions[row.line] = "superseded"
                issues.append(_conflict_issue(row, kept, no_email, filled))
    return sorted(current, key=lambda r: r.line)


def _conflict_issue(old: Row, kept: Row, no_email: set[int], filled: set[int]) -> Issue:
    if old.status_date == kept.status_date:
        why = "both have the same date, so the one later in the file was used"
    elif old.status_date is None:
        why = "the one with a date was used"
    else:
        why = "the later one was used"
    notes = [
        f"Row {row.line} had no hiring manager, so it was counted as {kept.hiring_manager}'s, taken from the other row."
        for row in (old, kept) if row.line in filled
    ]
    if old.line in no_email or kept.line in no_email:
        notes.append(NAME_ONLY)
    return Issue(
        old.line, "status_conflict",
        " ".join([
            f"{_who(kept)} has two statuses for {_job(kept)}: '{old.status or 'no status'}' "
            f"{_dated(old.status_date)} (row {old.line}) and '{kept.status or 'no status'}' "
            f"{_dated(kept.status_date)} (row {kept.line}); {why}, '{kept.status or 'no status'}'.",
            *notes,
        ]),
    )


def _ambiguous_jobs(rows: list[Row]) -> list[Issue]:
    managers: dict[str, dict[str, str]] = defaultdict(dict)  # title -> {manager key: manager as written}
    titles: dict[str, str] = {}
    for row in rows:
        if row.job_title:  # a blank title is not a job anyone could mix up
            titles.setdefault(text_key(row.job_title), row.job_title)
            managers[text_key(row.job_title)].setdefault(text_key(row.hiring_manager), row.hiring_manager)
    issues = []
    for key, by_manager in managers.items():
        if len(by_manager) > 1:
            names = sorted(by_manager.values(), key=lambda m: (m == "", m.casefold()))
            shown = ", ".join(m or "no hiring manager" for m in names)
            issues.append(Issue(
                None, "ambiguous_job",
                f"The job '{titles[key]}' appears under more than one hiring manager ({shown}), "
                "so each was treated as a separate job.",
            ))
    return issues


def _evaluate(
    row: Row, stages: dict, default_min_days: int, as_of: date
) -> tuple[str, Optional[tuple[Row, Optional[int], str, str]]]:
    """Return the disposition, and (row, days, reason, action) when the row is stuck."""
    if not row.status:
        return "no_status", None
    stage = stages.get(text_key(row.status))
    if stage and stage.get("closed"):
        return "closed", None
    if stage is None:
        stage = {
            "min_days": default_min_days,
            "reason": DEFAULT_REASON.format(status=row.status),
            "action": DEFAULT_ACTION,
        }
    if row.status_date is None:
        if stage.get("flag_without_date"):
            why = f"status date unreadable: {row.raw_date}" if row.raw_date else "status date missing"
            return "stuck", (row, None, f"{stage['reason']} ({why})", stage["action"])
        return "no_date", None
    if row.status_date > as_of:
        return "future_date", None
    days = (as_of - row.status_date).days
    if days >= stage["min_days"]:
        return "stuck", (row, days, stage["reason"], stage["action"])
    return "on_track", None


def _unknown_status_issues(unknown: Counter, default_min_days: int) -> list[Issue]:
    return [
        Issue(
            None, "unknown_status",
            f"{count} {'candidate has' if count == 1 else 'candidates have'} the status '{status}', "
            f"which is not in the settings; checked with the general rule of more than "
            f"{default_min_days - 1} days.",
        )
        for status, count in unknown.items()
    ]


def _group(items: list[StuckItem]) -> dict[str, list[StuckItem]]:
    """Managers alphabetically with "" (no hiring manager) last; most days first, missing days last."""
    groups: dict[str, list[StuckItem]] = defaultdict(list)
    for item in items:
        groups[item.row.hiring_manager].append(item)
    return {
        manager: sorted(
            groups[manager],
            key=lambda i: (i.days is None, -(i.days or 0), text_key(_who(i.row)), i.row.line),
        )
        for manager in sorted(groups, key=lambda m: (m == "", m.casefold()))
    }


def candidate_key(row: Row) -> str:
    """Who a row is about: the email, or the name when there is no email."""
    return text_key(row.email) or text_key(row.name)


def _who(row: Row) -> str:
    return row.name or row.email


def _job(row: Row) -> str:
    return row.job_title or "no job title"


def _dated(day: Optional[date]) -> str:
    return f"on {_day(day)}" if day else "with no date"


def _day(day: Optional[date]) -> str:
    return f"{day.day} {day:%b %Y}" if day else "no date"

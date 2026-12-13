"""Read the weekly export into clean rows, recording every data problem as an Issue."""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Optional

FIELDS = ("name", "email", "job_title", "hiring_manager", "status", "status_date", "score")


@dataclass(frozen=True)
class Row:
    line: int                    # line number in the file; header is line 1
    name: str                    # "" when blank
    email: str                   # lower-cased, "" when blank
    job_title: str
    hiring_manager: str          # "" when blank
    status: str                  # trimmed, as written
    status_date: Optional[date]  # None when blank or unreadable
    score: Optional[int]
    raw_date: str                # the date text as written


@dataclass(frozen=True)
class Issue:
    line: Optional[int]          # None for file-level issues
    code: str
    message: str                 # plain English, shown to the office manager


class ExportError(Exception):
    """The export cannot be used at all. The message is shown to the user."""


def read_export(path, config: dict) -> tuple[list[Row], list[Issue]]:
    """Read the export at `path`. Bad rows become Issues; only an unusable file raises."""
    text, issues = _read_text(path)
    records = _parse_csv(text)
    non_blank = [r for r in records if not _is_blank(r[1])]
    if len(non_blank) < 2:  # nothing at all, or a header with no data rows
        return [], [Issue(None, "empty_file", "The file has no candidate rows, so there is nothing to check.")]

    header_line, headers = non_blank[0]
    labels = {f: (config["columns"].get(f) or [f])[0] for f in FIELDS}
    positions, header_issues = _match_headers(headers, config, labels)
    issues.extend(header_issues)

    formats = config["date_formats"]
    rows: list[Row] = []
    for line, fields in records:
        if line <= header_line:
            continue
        row, row_issues = _clean_row(line, fields, positions, len(headers), formats)
        issues.extend(row_issues)
        if row is not None:
            rows.append(row)
    return rows, issues


def _read_text(path) -> tuple[str, list[Issue]]:
    data = Path(path).read_bytes()
    try:
        return data.decode("utf-8-sig"), []
    except UnicodeDecodeError:
        # errors="replace" so the handful of bytes cp1252 leaves undefined cannot crash us.
        text = data.decode("cp1252", errors="replace")
        return text, [Issue(
            None, "encoding",
            "The file was not saved as UTF-8, so it was read as Windows text; "
            "check that accented names look right.",
        )]


def _parse_csv(text: str) -> list[tuple[int, list[str]]]:
    """Return (first line of the record, fields). Lines stay right across quoted newlines."""
    reader = csv.reader(io.StringIO(text, newline=""))
    records = []
    start = 1
    try:
        for fields in reader:
            records.append((start, fields))
            start = reader.line_num + 1
    except csv.Error:
        raise ExportError(
            f"The file could not be read near line {reader.line_num}; "
            "it may not be a CSV export from Discovered."
        ) from None
    return records


def _is_blank(fields: list[str]) -> bool:
    return not any(f.strip() for f in fields)


def _normalise(header: str) -> str:
    return re.sub(r"[\s_-]", "", header.lower())


def _match_headers(headers: list[str], config: dict, labels: dict) -> tuple[dict, list[Issue]]:
    alias_to_field = {
        _normalise(alias): field
        for field, aliases in config["columns"].items()
        for alias in aliases
    }
    positions: dict[str, int] = {}
    issues = []
    for i, header in enumerate(headers):
        shown = header.strip()
        field = alias_to_field.get(_normalise(header))
        if not shown:
            message = f"Column {i + 1} has no heading, so it was ignored."
        elif field is None:
            message = f"Column '{shown}' is not one the tool knows, so it was ignored."
        elif field in positions:
            message = f"Column '{shown}' repeats the '{labels[field]}' column, so it was ignored."
        else:
            positions[field] = i
            continue
        issues.append(Issue(None, "unknown_column", message))

    found = ", ".join(h.strip() for h in headers)
    if "status" not in positions:
        raise ExportError(
            f"The file has no '{labels['status']}' column, so it cannot be checked. "
            f"Columns found: {found}."
        )
    if "name" not in positions and "email" not in positions:
        raise ExportError(
            f"The file has neither a '{labels['name']}' nor an '{labels['email']}' column, "
            f"so candidates cannot be told apart. Columns found: {found}."
        )
    for field in FIELDS:
        if field not in positions:
            issues.append(Issue(
                None, "missing_column",
                f"The file has no '{labels[field]}' column, so that information is blank for every candidate.",
            ))
    return positions, issues


def _clean_row(
    line: int, fields: list[str], positions: dict, n_headers: int, formats: list[str]
) -> tuple[Optional[Row], list[Issue]]:
    if _is_blank(fields):
        return None, [Issue(line, "blank_row", f"Line {line} is empty, so it was skipped.")]

    def value(field: str) -> str:
        i = positions.get(field)
        return fields[i].strip() if i is not None and i < len(fields) else ""  # short rows pad with ""

    name, email = value("name"), value("email").lower()
    if not name and not email:
        return None, [Issue(line, "no_identity", f"The row on line {line} has no name or email, so it was left out.")]

    who = name or email
    issues = []
    if len(fields) > n_headers:
        issues.append(Issue(
            line, "extra_fields",
            f"{who}'s row has more values than the file has columns, so the extra values were ignored.",
        ))
    status = value("status")
    if not status:
        issues.append(Issue(
            line, "blank_status",
            f"{who} has no status; they were kept, but the tool cannot tell which stage they are at.",
        ))
    manager = value("hiring_manager")
    if not manager:
        issues.append(Issue(
            line, "blank_manager",
            f"{who} has no hiring manager; they were kept and will go on the unassigned list.",
        ))
    raw_date = value("status_date")
    status_date = _parse_date(raw_date, formats) if raw_date else None
    if not raw_date:
        issues.append(Issue(
            line, "blank_date",
            f"{who} has no status date; they were kept, with the date marked as missing.",
        ))
    elif status_date is None:
        issues.append(Issue(
            line, "bad_date",
            f"{who}'s status date '{raw_date}' could not be read; they were kept, with the date marked as missing.",
        ))
    raw_score = value("score")
    score = _parse_score(raw_score) if raw_score else None
    if raw_score and score is None:
        issues.append(Issue(
            line, "bad_score",
            f"{who}'s assessment score '{raw_score}' is not a whole number, so it was left blank.",
        ))

    row = Row(
        line=line, name=name, email=email, job_title=value("job_title"),
        hiring_manager=manager, status=status, status_date=status_date,
        score=score, raw_date=raw_date,
    )
    return row, issues


def _parse_date(text: str, formats: list[str]) -> Optional[date]:
    """Try each configured format in order; the first match wins."""
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _parse_score(text: str) -> Optional[int]:
    """Whole numbers only; '85.0' counts as 85. None when it is not a whole number."""
    try:
        return int(text)
    except ValueError:
        pass
    try:
        number = float(text)
    except ValueError:
        return None
    return int(number) if number.is_integer() else None

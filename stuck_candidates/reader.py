"""Read the weekly export into clean rows, recording every data problem as an Issue."""
from __future__ import annotations

import codecs
import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Optional

FIELDS = ("name", "email", "job_title", "hiring_manager", "status", "status_date", "score")
MIN_YEAR = 2000  # an earlier year is a typo (e.g. 11/20/0026), not a real status date
CLOCK_TIME = re.compile(r"[\sT]\d{1,2}:\d\d")  # " 14:32", "T14:32", " 2:32"
SLASH_DATE = re.compile(r"\s*(\d{1,2})/(\d{1,2})/\d")  # 11/25/2026 or 25/11/2026: the first two numbers
SEPARATORS = ",;\t"  # tried in this order; a tie goes to the first
SKIP_CODES = frozenset({"blank_row", "no_identity", "repeated_header"})  # issues for rows that were left out
# A value that looks like markup ("<" then later ">") or a spreadsheet formula ("=", "+" or "@" then a letter).
# Only flagged for a person to check: the value is kept as it is, and escaped wherever it is shown.
SUSPECT_TEXT = re.compile(r"<.*>|^[=+@][^\W\d_]", re.S)
SUSPECT_FIELDS = (("name", "candidate name"), ("job_title", "job title"), ("hiring_manager", "hiring manager"))
SUSPECT_QUOTE = 60  # characters of the value quoted in the message


@dataclass(frozen=True)
class Row:
    line: int                    # spreadsheet row; header is row 1 (see _parse_csv)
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
    return read_export_bytes(Path(path).read_bytes(), config)


def read_export_bytes(data: bytes, config: dict) -> tuple[list[Row], list[Issue]]:
    """Read an export already in memory (the web version never writes uploads to disk); as read_export."""
    text, issues = _decode(data)
    text, separator = _find_separator(text, config)
    records, quote_issues = _parse_csv(text, separator)
    issues.extend(quote_issues)
    non_blank = [r for r in records if not _is_blank(r[1])]
    if len(non_blank) < 2:  # nothing at all, or a header with no data rows
        return [], [Issue(None, "empty_file", "The file has no candidate rows, so there is nothing to check.")]

    header_line, headers = non_blank[0]
    labels = {f: (config["columns"].get(f) or [f])[0] for f in FIELDS}
    positions, header_issues = _match_headers(headers, config, labels)
    issues.extend(header_issues)

    formats, order_issues = _slash_date_order(records, header_line, positions.get("status_date"),
                                              config["date_formats"])
    issues.extend(order_issues)
    header_key = _row_key(headers)
    rows: list[Row] = []
    for line, fields in records:
        if line <= header_line:
            continue
        if _row_key(fields) == header_key:
            issues.append(Issue(line, "repeated_header", f"Row {line} repeats the column headings, so it was skipped."))
            continue
        row, row_issues = _clean_row(line, fields, positions, len(headers), formats)
        issues.extend(row_issues)
        if row is not None:
            rows.append(row)
    return rows, issues


def _decode(data: bytes) -> tuple[str, list[Issue]]:
    if data.startswith(b"PK\x03\x04"):  # the start of every zip file, and so of every .xlsx workbook
        raise ExportError(
            "This looks like an Excel workbook, not a CSV file. In Excel choose Save As, then CSV (comma delimited)."
        )
    try:
        if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            return data.decode("utf-16"), []  # "utf-16" reads the mark for byte order and drops it
        return data.decode("utf-8-sig"), []
    except UnicodeDecodeError:
        # errors="replace" so the handful of bytes cp1252 leaves undefined cannot crash us.
        text = data.decode("cp1252", errors="replace")
        return text, [Issue(
            None, "encoding",
            "The file was not saved as UTF-8, so it was read as Windows text; "
            "check that accented names look right.",
        )]


def _find_separator(text: str, config: dict) -> tuple[str, str]:
    """Return the text and the character between values.

    A first line "sep=;" names it and is dropped, as Excel hides that line too, so the
    header stays row 1. Otherwise: comma, semicolon or tab, whichever splits the header
    line into the most columns the settings know.
    """
    first, _, rest = text.partition("\n")
    if first.lower().startswith("sep=") and len(first.strip()) >= 5:
        return rest, first[4]
    header = next((line for line in text.splitlines() if line.strip()), "")
    known = {_normalise(alias) for aliases in config["columns"].values() for alias in aliases}
    return text, max(SEPARATORS, key=lambda sep: sum(
        _normalise(h) in known for h in next(csv.reader([header], delimiter=sep), [])))


def _parse_csv(text: str, separator: str) -> tuple[list[tuple[int, list[str]]], list[Issue]]:
    """Return (spreadsheet row, fields) per record, plus any unclosed_quote issues.

    Rows are counted as a spreadsheet shows them: the header is row 1, a blank row
    counts, and a value with a line break in it is still one row. A record broken by
    an unclosed quote is re-read one file line at a time, so the rows it swallowed are
    not lost; those re-read lines are numbered one row each (they follow the file, not
    the spreadsheet, which is the best that can be done with a broken quote).
    """
    lines = list(io.StringIO(text, newline=""))  # same line splitting the csv module sees
    reader = csv.reader(lines, delimiter=separator)
    records, issues = [], []
    start, row = 1, 0  # start: first file line of the next record; row: last spreadsheet row used
    try:
        for fields in reader:
            end = reader.line_num
            span = lines[start - 1:end]
            if _has_unclosed_quote(span, separator):
                issues.append(_unclosed_quote_issue(row + 1, row + len(span)))
                records.extend((row + 1 + i, _read_line_alone(line, separator)) for i, line in enumerate(span))
                row += len(span)
            else:
                row += 1
                records.append((row, fields))
            start = end + 1
    except csv.Error:
        raise ExportError(
            f"The file could not be read near row {row + 1}; "
            "it may not be a CSV export from Discovered."
        ) from None
    return records, issues


def _has_unclosed_quote(span: list[str], separator: str) -> bool:
    """True when the quotes in this record do not pair up into proper quoted values.

    Only records that span several lines, or have an odd number of quotes, can have
    swallowed other rows. For those, a strict re-parse fails exactly when a quote was
    closed in the wrong place or never closed; genuine multi-line values pass.
    A single-line record with stray quotes ("Amy" Smith) is left to the normal parse.
    """
    if len(span) == 1 and span[0].count('"') % 2 == 0:
        return False
    try:
        list(csv.reader(span, strict=True, delimiter=separator))
    except csv.Error:
        return True
    return False


def _read_line_alone(line: str, separator: str) -> list[str]:
    if line.count('"') % 2:
        line = line.replace('"', "")
    return next(csv.reader([line], delimiter=separator), [])


def _unclosed_quote_issue(start: int, end: int) -> Issue:
    rows = f"rows {start} to {end} were read one row at a time" if end > start else f"row {start} was read on its own"
    return Issue(
        start, "unclosed_quote",
        f"Row {start} has an unmatched quotation mark, so {rows} and nobody was lost; "
        "please check those rows.",
    )


def _is_blank(fields: list[str]) -> bool:
    return not any(f.strip() for f in fields)


def _normalise(header: str) -> str:
    return re.sub(r"[\s_-]", "", header.lower())


def _row_key(fields: list[str]) -> list[str]:
    """How a row is compared with the header row: spacing, case and trailing blank values ignored."""
    values = [_normalise(f) for f in fields]
    while values and not values[-1]:
        values.pop()
    return values


def _slash_date_order(
    records: list[tuple[int, list[str]]], header_line: int, column: Optional[int], formats: list[str]
) -> tuple[list[str], list[Issue]]:
    """Decide once per file whether slash dates are month/day or day/month.

    Month first unless some date can only be day first (25/11/2026) and none can only be
    month first (11/25/2026); then every %m/%d format is read as %d/%m instead.
    """
    only = {}  # "day" or "month" -> (row, date text) of the first date that can only be read that way
    for line, fields in records:
        if column is None or line <= header_line or column >= len(fields):
            continue
        match = SLASH_DATE.match(fields[column])
        if match:
            first, second = int(match[1]), int(match[2])
            if first > 12 >= second:
                only.setdefault("day", (line, fields[column].strip()))
            elif second > 12 >= first:
                only.setdefault("month", (line, fields[column].strip()))
    if "day" in only and "month" not in only:
        line, text = only["day"]
        return [f.replace("%m/%d", "%d/%m") for f in formats], [Issue(
            None, "date_order",
            f"The date {text} on row {line} can only be day/month/year, so every date written with "
            "slashes in this file was read as day/month/year.",
        )]
    if "day" in only:
        (m_line, m_text), (d_line, d_text) = only["month"], only["day"]
        return formats, [Issue(
            None, "date_order",
            f"Dates written with slashes are mixed: {m_text} on row {m_line} can only be month/day/year, but "
            f"{d_text} on row {d_line} can only be day/month/year. They were read as month/day/year, "
            "so dates such as 05/11/2026 may be wrong; please check them.",
        )]
    return formats, []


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
        return None, [Issue(line, "blank_row", f"Row {line} is empty, so it was skipped.")]

    def value(field: str) -> str:
        i = positions.get(field)
        return fields[i].strip() if i is not None and i < len(fields) else ""  # short rows pad with ""

    name, email = value("name"), value("email").lower()
    issues = []
    if email and "@" not in email:  # a placeholder such as "n/a" would merge everyone who has it
        issues.append(Issue(
            line, "bad_email",
            f"{name or f'Row {line}'}'s email '{value('email')}' is not an email address, so it was left blank.",
        ))
        email = ""
    if not name and not email:
        return None, [*issues, Issue(line, "no_identity", f"Row {line} has no name or email, so it was left out.")]

    who = name or email
    if any(f.strip() for f in fields[n_headers:]):  # trailing blank values are harmless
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
            f"{who} has no hiring manager on row {line}; the summary page shows where they were listed.",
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
    for field, label in SUSPECT_FIELDS:
        text = value(field)
        if SUSPECT_TEXT.search(text):
            quoted = text if len(text) <= SUSPECT_QUOTE else text[:SUSPECT_QUOTE] + "..."
            issues.append(Issue(
                line, "suspect_text",
                f"The {label} on row {line} looks like code or a formula ('{quoted}'), so check it in Discovered. "
                "The row was kept.",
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
    """Try each configured format in order; the first match wins.

    If nothing matches and the text has a clock time ("2026-11-20 14:32"), try again
    on the part before the time. Years before MIN_YEAR count as unreadable.
    """
    for fmt in formats:
        try:
            parsed = datetime.strptime(text, fmt).date()
        except ValueError:
            continue
        if parsed.year >= MIN_YEAR:
            return parsed
    time = CLOCK_TIME.search(text)
    if time and time.start() > 0:
        return _parse_date(text[:time.start()].strip(), formats)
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

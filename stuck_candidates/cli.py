"""Command line: python3 stuck.py <export.csv> [--config PATH] [--as-of YYYY-MM-DD] [--out DIR]."""
from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from .config import ConfigError, load_config
from .models import DISPOSITIONS, Result
from .output import write_outputs
from .reader import ExportError, Issue, Row, read_export
from .rules import find_stuck

# Order and wording of the issue groups in the printed summary.
HEADINGS = {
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
# Plain-English label per disposition, in DISPOSITIONS order.
DISPOSITION_LABELS = {
    "stuck": "Stuck",
    "on_track": "On track",
    "closed": "Closed (rejected)",
    "duplicate": "Duplicate rows (counted once)",
    "superseded": "Older statuses replaced by a newer one",
    "no_date": "No status date, so cannot tell how long",
    "no_status": "No status",
    "future_date": "Status date in the future",
}
SKIP_CODES = {"blank_row", "no_identity"}
MAX_SHOWN = 10


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="stuck.py", description="Check a Discovered applicant export for stuck candidates."
    )
    parser.add_argument("export", help="the CSV file exported from Discovered")
    parser.add_argument("--config", help="settings file to use instead of config/default.json")
    parser.add_argument("--as-of", help="check as if today were this date, written YYYY-MM-DD (default: today)")
    parser.add_argument("--out", help="folder to write the drafts and summary page to (default: out/<as-of date>)")
    args = parser.parse_args(argv)

    as_of = date.today()
    if args.as_of is not None:
        try:
            as_of = datetime.strptime(args.as_of, "%Y-%m-%d").date()
        except ValueError:
            return _fail(f"The --as-of date '{args.as_of}' could not be read; write it like 2026-11-30.")

    path = Path(args.export)
    if not path.exists():
        return _fail(f"Could not find the file {path}, so nothing was checked.")
    if path.is_dir():
        return _fail(f"{path} is a folder, not an export file, so nothing was checked.")
    try:
        config = load_config(args.config)
        rows, issues = read_export(path, config)
    except (ConfigError, ExportError) as e:
        return _fail(str(e))
    except OSError:
        return _fail(f"Could not open the file {path}, so nothing was checked.")

    result = find_stuck(rows, config, as_of)
    out_dir = Path(args.out) if args.out else Path("out") / as_of.isoformat()
    try:
        written = write_outputs(result, issues, rows, out_dir, config, path.name)
    except OSError:
        return _fail(f"Could not save the results in the folder {out_dir}; check that it is a folder you can save to.")
    print(format_summary(path, rows, issues + result.issues))
    print()
    print(format_result(result))
    print()
    print(format_written(out_dir, written))
    return 0


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def format_summary(path: Path, rows: list[Row], issues: list[Issue]) -> str:
    skipped = sum(1 for i in issues if i.code in SKIP_CODES)
    out = [
        f"Read {path}",
        f"  Candidate rows read:  {len(rows)}",
        f"  Rows skipped:         {skipped}",
        f"  Data problems found:  {len(issues)}",
    ]
    groups: dict[str, list[Issue]] = defaultdict(list)
    for issue in issues:
        groups[issue.code].append(issue)
    for code in sorted(groups, key=lambda c: list(HEADINGS).index(c) if c in HEADINGS else len(HEADINGS)):
        group = groups[code]
        out += ["", f"{HEADINGS.get(code, code)} ({len(group)})"]
        messages = [i.message for i in group if i.line is None]
        out += [f"  {m}" for m in messages[:MAX_SHOWN]]
        if len(messages) > MAX_SHOWN:
            out.append(f"  and {len(messages) - MAX_SHOWN} more")
        lines = [str(i.line) for i in group if i.line is not None]
        if lines:
            more = f" and {len(lines) - MAX_SHOWN} more" if len(lines) > MAX_SHOWN else ""
            out.append(f"  {'Line' if len(lines) == 1 else 'Lines'} {', '.join(lines[:MAX_SHOWN])}{more}")
    return "\n".join(out)


def format_written(out_dir: Path, written: list[Path]) -> str:
    """Where the files went and what to do next. `written` is the summary page, then the drafts."""
    summary, drafts = written[0], written[1:]
    out = [f"Files written to {out_dir}", f"  Summary page: {summary}"]
    out += [f"  Email draft:  {draft}" for draft in drafts]
    if drafts:
        out += ["", f"Open {summary} in your browser, check it, then send each draft."]
    else:
        out += ["  No email drafts: no hiring manager has a stuck candidate.", "",
                f"Open {summary} in your browser and check it."]
    return "\n".join(out)


def format_result(result: Result) -> str:
    """The as-of date, what happened to each row, then each manager's stuck list."""
    counts = Counter(result.dispositions.values())
    out = [f"Checked as of {result.as_of:%Y-%m-%d}", "", "What happened to each row"]
    out += [f"  {DISPOSITION_LABELS[d]}: {counts[d]}" for d in DISPOSITIONS if counts[d]]
    for manager, items in result.by_manager.items():
        out += ["", f"{manager or 'No hiring manager'} ({len(items)} stuck)"]
        for item in items:
            row = item.row
            days = "date missing" if item.days is None else f"{item.days} day{'' if item.days == 1 else 's'}"
            line = f"  {row.name or row.email} | {row.job_title or 'no job title'} | {item.reason} | {days} | {item.action}"
            if item.also_applying:
                line += f" | also applying for {', '.join(item.also_applying)}"
            out.append(line)
    if not result.by_manager:
        out += ["", "Nobody is stuck."]
    return "\n".join(out)

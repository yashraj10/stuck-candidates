"""Command line: python3 stuck.py <export.csv> [--config PATH]."""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path
from typing import Optional

from .config import ConfigError, load_config
from .reader import ExportError, Issue, Row, read_export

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
}
SKIP_CODES = {"blank_row", "no_identity"}
MAX_SHOWN = 10


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="stuck.py", description="Check a Discovered applicant export for stuck candidates."
    )
    parser.add_argument("export", help="the CSV file exported from Discovered")
    parser.add_argument("--config", help="settings file to use instead of config/default.json")
    args = parser.parse_args(argv)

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

    print(format_summary(path, rows, issues))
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
            out.append(f"  Lines {', '.join(lines[:MAX_SHOWN])}{more}")
    return "\n".join(out)

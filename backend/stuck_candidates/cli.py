"""Command line: python3 stuck.py <export.csv> [--config PATH] [--as-of YYYY-MM-DD] [--out DIR],
or python3 stuck.py --serve [--port N] [--config PATH] for the upload page in the browser."""
from __future__ import annotations

import argparse
import sys
import webbrowser
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from .core.config import ConfigError, load_config
from .core.models import DISPOSITIONS, SKIPPED_LABEL, Result, outcome_label
from .core.reader import SKIP_CODES, ExportError, Issue, Row, read_export
from .core.rules import find_stuck
from .render.assets import AssetError
from .render.common import waiting
from .render.summary import ISSUE_HEADINGS
from .render.writer import OutputError, write_outputs

HEADINGS = ISSUE_HEADINGS  # same order and wording as the summary page
MAX_SHOWN = 10


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="stuck.py", description="Check a Discovered applicant export for stuck candidates."
    )
    parser.add_argument("export", nargs="?", help="the CSV file exported from Discovered")
    parser.add_argument("--config", help="settings file to use instead of backend/config/default.json")
    parser.add_argument("--as-of", help="check as if today were this date, written YYYY-MM-DD (default: today)")
    parser.add_argument("--out", help="folder to write the drafts and summary page to (default: out/<as-of date>)")
    parser.add_argument("--serve", action="store_true", help="open the upload page in your browser instead")
    parser.add_argument("--port", type=int, default=8000, help="port for --serve (default: 8000)")
    args = parser.parse_args(argv)
    if args.serve:
        return serve(args.port, args.config)
    if args.export is None:
        return _fail("Give the CSV file to check, for example: python3 stuck.py data/sample_export.csv")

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
    except (OutputError, AssetError) as e:
        return _fail(str(e))
    except OSError:
        return _fail(f"Could not save the results in the folder {out_dir}; check that it is a folder you can save to.")
    print(format_summary(path, rows, issues + result.issues))
    print()
    print(format_result(result, sum(1 for i in issues if i.code in SKIP_CODES)))
    print()
    print(format_written(out_dir, written))
    return 0


def serve(port: int, config_path: Optional[str] = None) -> int:
    """Run the upload page on this computer only, with the given settings file, and open it in the browser.
    Ctrl+C stops it."""
    from .web.server import local_server  # only needed here

    try:
        load_config(config_path)  # a broken settings file is reported now, not on every upload
    except ConfigError as e:
        return _fail(str(e))
    try:
        server = local_server(port, config_path)
    except OSError:
        return _fail(f"Could not start the page on port {port}; it may be in use. Try another, like --port 8001.")
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"The upload page is at {url}")
    print("It runs on this computer only. Press Ctrl+C to stop it.")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def format_summary(path: Path, rows: list[Row], issues: list[Issue]) -> str:
    skipped = sum(1 for i in issues if i.code in SKIP_CODES)
    out = [
        f"Read {path}",
        f"  Rows in the file:     {len(rows) + skipped}",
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
            out.append(f"  {'Row' if len(lines) == 1 else 'Rows'} {', '.join(lines[:MAX_SHOWN])}{more}")
    return "\n".join(out)


def format_written(out_dir: Path, written: list[Path]) -> str:
    """Where the files went and what to do next. `written` is the summary page, the drafts, then the list pages."""
    summary = written[0]
    drafts = [p for p in written[1:] if p.suffix == ".eml"]
    out = [f"Files written to {out_dir}", f"  Summary page: {summary}"]
    out += [f"  Email draft:  {draft}" for draft in drafts]
    out += [f"  List page:    {page}" for page in written[1:] if page.suffix == ".html"]
    if drafts:
        out += ["", f"Open {summary} in your browser, check it, then send each draft."]
    else:
        out += ["  No email drafts: no hiring manager has a stuck candidate.", "",
                f"Open {summary} in your browser and check it."]
    return "\n".join(out)


def format_result(result: Result, skipped: int = 0) -> str:
    """The as-of date, what happened to each row (skipped rows last), then each manager's stuck list."""
    counts = Counter(result.dispositions.values())
    out = [f"Checked as of {result.as_of:%Y-%m-%d}", "", "What happened to each row"]
    out += [f"  {outcome_label(d)}: {counts[d]}" for d in DISPOSITIONS if counts[d]]
    if skipped:
        out.append(f"  {SKIPPED_LABEL}: {skipped}")
    for manager, items in result.by_manager.items():
        out += ["", f"{manager or 'No hiring manager'} ({len(items)} stuck)"]
        for item in items:
            row = item.row
            line = (f"  {row.name or row.email} | {row.job_title or 'no job title'} | {item.reason} | "
                    f"{waiting(item)} | {item.action}")
            if item.also_applying:
                line += f" | also applying for {', '.join(item.also_applying)}"
            out.append(line)
    if not result.by_manager:
        out += ["", "Nobody is stuck."]
    return "\n".join(out)

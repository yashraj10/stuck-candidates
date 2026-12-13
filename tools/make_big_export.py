"""Make a large, made-up export for testing: python3 tools/make_big_export.py --rows N --seed S --out PATH

The same arguments always give the same file. Everyone is made up and uses @example.com.
About 10% of rows are messy: blank manager, date or status, unreadable or future date,
another date style, exact duplicate, a second status for the same job, the same person on
another job, an unknown status, no name or email, or an empty row. Dates are spread over
the 60 days before 2026-11-30, so a check run --as-of 2026-11-30 finds stuck and on-track rows.
An unclosed quote is left out: one would make the rest of the file be re-read line by line,
which tests/fixtures/kitchen_sink.csv already covers.
"""
from __future__ import annotations

import argparse
import csv
import random
from datetime import date, timedelta
from pathlib import Path

HEADER = ["Candidate Name", "Email", "Job Title", "Hiring Manager", "Status", "Status Date", "Assessment Score"]
FIRST = ["Ada", "Ben", "Cal", "Dee", "Eli", "Fay", "Gus", "Hana", "Ivy", "Jo", "Kai", "Lena", "Max", "Nia",
         "Omar", "Pia", "Quinn", "Rosa", "Sam", "Tara", "Uma", "Vic", "Wes", "Yara", "Zed"]
LAST = ["Brown", "Chen", "Diaz", "Fox", "Garcia", "Hale", "Kim", "Lee", "Lopez", "Moss", "Nguyen", "Orr",
        "Patel", "Ray", "Santos", "Smith", "Tran", "Wu"]
MANAGERS = ["Dana Wu", "Mike Torres", "Ann Bell", "Raj Mehta", "Sue Ho", "Tom Park", "Lia Cruz", "Ken Abe"]
JOBS = ["Plumber", "Electrician", "HVAC Technician", "Office Assistant", "Customer Service Rep", "Driver",
        "Welder", "Carpenter", "Dispatcher", "Warehouse Associate"]
STATUSES = ["New candidate", "Send Assessment", "Assessment Completed", "Interview Requested",
            "Interview Scheduled", "Offer Sent", "Rejected"]
BASE = date(2026, 11, 30)
MESS = ["blank_manager", "blank_date", "bad_date", "future_date", "other_style", "duplicate", "conflict",
        "second_job", "blank_status", "unknown_status", "no_identity", "blank_row"]


def make_rows(n: int, seed: int) -> list[list[str]]:
    rng = random.Random(seed)
    rows: list[list[str]] = []
    for i in range(n):
        first, last = rng.choice(FIRST), rng.choice(LAST)
        status_date = BASE - timedelta(days=rng.randint(0, 60))
        row = [
            f"{first} {last}", f"{first}.{last}{i}@example.com".lower(), rng.choice(JOBS), rng.choice(MANAGERS),
            rng.choice(STATUSES), status_date.isoformat(), str(rng.randint(40, 100)) if rng.random() < 0.7 else "",
        ]
        if rows and rng.random() < 0.10:
            row = _mess(rng, row, rows)
        rows.append(row)
    return rows


def _mess(rng: random.Random, row: list[str], earlier: list[list[str]]) -> list[str]:
    kind = rng.choice(MESS)
    other = rng.choice(earlier)
    if kind == "blank_manager":
        row[3] = ""
    elif kind == "blank_date":
        row[5] = ""
    elif kind == "bad_date":
        row[5] = rng.choice(["31/31/2026", "soon", "TBC", "2026-13-01"])
    elif kind == "future_date":
        row[5] = (BASE + timedelta(days=rng.randint(1, 30))).isoformat()
    elif kind == "other_style":
        day = date.fromisoformat(row[5])
        row[5] = rng.choice([f"{day.day} {day:%b %Y}", f"{day:%m/%d/%Y}", f"{row[5]} 14:32"])
    elif kind == "duplicate" and other[0]:
        row = list(other)
    elif kind == "conflict" and other[0]:
        row = [*other[:4], rng.choice(STATUSES), row[5], other[6]]
    elif kind == "second_job" and other[0]:
        row = [other[0], other[1], *row[2:]]
    elif kind == "blank_status":
        row[4] = ""
    elif kind == "unknown_status":
        row[4] = rng.choice(["On Hold", "Withdrawn", "Background Check"])
    elif kind == "no_identity":
        row[0] = row[1] = ""
    elif kind == "blank_row":
        row = [""] * len(HEADER)
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description="Make a large, made-up export for testing.")
    parser.add_argument("--rows", type=int, required=True, help="number of data rows")
    parser.add_argument("--seed", type=int, default=1, help="same seed, same file")
    parser.add_argument("--out", required=True, help="where to write the CSV")
    args = parser.parse_args()
    with open(Path(args.out), "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(make_rows(args.rows, args.seed))


if __name__ == "__main__":
    main()

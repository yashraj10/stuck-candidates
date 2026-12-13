"""Shapes passed from the rules stage to the output stage."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from .reader import Issue, Row


@dataclass(frozen=True)
class StuckItem:
    row: Row
    days: Optional[int]              # None when the status date is missing
    reason: str                      # plain English, from config
    action: str                      # suggested next action, from config
    also_applying: tuple[str, ...]   # other open jobs, e.g. ("Plumber (Interview Requested)",)


@dataclass(frozen=True)
class Result:
    as_of: date
    by_manager: dict[str, list[StuckItem]]  # manager name as first written -> sorted items; "" = no hiring manager
    dispositions: dict[int, str]            # Row.line -> disposition, one entry for every row
    issues: list[Issue]                     # issues found by the rules (not the reader's)


DISPOSITIONS = ("stuck", "on_track", "closed", "duplicate", "superseded", "no_date", "no_status", "future_date")

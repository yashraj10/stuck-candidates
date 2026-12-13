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
    manager_filled: frozenset[int] = frozenset()  # Row.line whose blank manager was taken from another row


DISPOSITIONS = ("stuck", "on_track", "closed", "duplicate", "superseded", "no_date", "no_status", "future_date")
# Plain words for each disposition, shared by the summary page and the terminal summary.
# The internal names ("closed", "superseded") are never shown to the user.
OUTCOME_WORDS = {
    "stuck": "stuck",
    "on_track": "on track",
    "closed": "finished (for example Rejected)",
    "duplicate": "exact copy of another row",
    "superseded": "older row, replaced by a newer one",
    "no_date": "no status date, so the wait cannot be worked out",
    "no_status": "no status",
    "future_date": "status date is in the future",
}


# Rows the reader left out (see reader.SKIP_CODES), as shown in the totals.
SKIPPED_LABEL = "Skipped (empty, no name or email, or a repeat of the headings)"


def outcome_label(disposition: str) -> str:
    """The plain words for a disposition, with a capital first letter, for use as a label."""
    words = OUTCOME_WORDS.get(disposition, disposition.replace("_", " "))
    return words[:1].upper() + words[1:]

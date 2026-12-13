"""Plain-English wording shared by the drafts and the summary page: days, dates, counts, severity bands, slugs."""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Optional

from ..core.models import StuckItem

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
GENERATOR_META = '<meta name="generator" content="stuck-candidates">'  # the same mark on summary.html
SEVERITY = {"b3": "Very late", "b2": "Late", "b1": "Due", "none": "No date"}  # always shown as words, not colour alone
FALLBACK_MIN_DAYS = 8  # only hand-made settings in tests lack default_min_days; load_config requires it


def _general_limit(config: dict) -> int:
    return config.get("default_min_days", FALLBACK_MIN_DAYS)


def _band(days: Optional[int], config: dict) -> str:
    """Severity band: "b3" Very late, "b2" Late, "b1" Due, "none" No date. Limits come from the settings."""
    if days is None:
        return "none"
    general = _general_limit(config)
    return "b3" if days >= 2 * general - 1 else "b2" if days >= general else "b1"


def _days(n: int) -> str:
    """'8 or more days', for sentences."""
    return f"{n} or more days"


def _unique_slug(manager: str, taken: set[str]) -> str:
    ascii_name = unicodedata.normalize("NFKD", manager).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-") or "manager"
    slug, n = base, 1
    while slug in taken:
        n += 1
        slug = f"{base}-{n}"
    taken.add(slug)
    return slug


def _one_line(text: str) -> str:
    """Collapse all whitespace, CR and LF included, so a value cannot break a header or a line."""
    return " ".join(text.split())


def _key(name: str) -> str:
    return _one_line(name).casefold()


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def waiting(item: StuckItem) -> str:
    """How long the candidate has waited, or why that is not known."""
    if item.days is None:
        return f"status date unreadable: {item.row.raw_date}" if item.row.raw_date else "date missing"
    return _count(item.days, "day")


def _day(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"

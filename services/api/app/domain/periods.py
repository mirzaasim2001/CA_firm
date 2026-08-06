"""Indian financial-year period arithmetic.

The Indian FY runs 1 April - 31 March. "FY 2026-27" starts in April 2026, and its
assessment year (AY 2027-28) starts the following April. Every date rule in
``compliance.py`` is expressed against these helpers, so the off-by-one-year
mistakes that plague this domain live in exactly one place.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from enum import Enum

FY_START_MONTH = 4


class Frequency(str, Enum):
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL = "annual"


def fy_start_year(d: date) -> int:
    """Return the starting calendar year of the FY containing ``d``.

    >>> fy_start_year(date(2026, 3, 31))
    2025
    >>> fy_start_year(date(2026, 4, 1))
    2026
    """
    return d.year if d.month >= FY_START_MONTH else d.year - 1


def fy_label(start_year: int) -> str:
    """2026 -> 'FY 2026-27'."""
    return f"FY {start_year}-{str(start_year + 1)[-2:]}"


def fy_key(start_year: int) -> str:
    """2026 -> 'FY2026-27'. Stable identifier used as a period_key."""
    return f"FY{start_year}-{str(start_year + 1)[-2:]}"


def assessment_year_start(fy: int) -> int:
    """FY 2026-27 is assessed in AY 2027-28, which starts in 2027."""
    return fy + 1


def end_of_month(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def add_months(d: date, n: int) -> date:
    """Shift by whole months, clamping to the end of a short month."""
    total = d.month - 1 + n
    year = d.year + total // 12
    month = total % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def nth_of_following_month(period_end: date, day: int) -> date:
    """Day ``day`` of the month after ``period_end``.

    This is the shape of nearly every GST due date: a return for August is due on
    the 11th/20th of September.
    """
    nxt = add_months(period_end.replace(day=1), 1)
    return date(nxt.year, nxt.month, day)


@dataclass(frozen=True)
class Period:
    """A window an obligation is filed *for* (not when it is due)."""

    key: str
    label: str
    frequency: Frequency
    start: date
    end: date
    fy: int
    """Starting year of the FY this period belongs to."""

    index: int = 0
    """1-based position within the FY: month 1-12, quarter 1-4, annual 1."""


def month_period(year: int, month: int) -> Period:
    start = date(year, month, 1)
    end = end_of_month(year, month)
    fy = fy_start_year(start)
    return Period(
        key=f"{year:04d}-{month:02d}",
        label=start.strftime("%b %Y"),
        frequency=Frequency.MONTHLY,
        start=start,
        end=end,
        fy=fy,
        index=(month - FY_START_MONTH) % 12 + 1,
    )


def months_in_fy(fy: int) -> list[Period]:
    return [month_period(*_fy_month(fy, i)) for i in range(12)]


def _fy_month(fy: int, offset: int) -> tuple[int, int]:
    month = (FY_START_MONTH - 1 + offset) % 12 + 1
    year = fy if month >= FY_START_MONTH else fy + 1
    return year, month


def quarter_period(fy: int, q: int) -> Period:
    """FY-aligned quarter. Q1 = Apr-Jun, Q4 = Jan-Mar (of the next calendar year)."""
    if not 1 <= q <= 4:
        raise ValueError(f"quarter must be 1-4, got {q}")
    first_offset = (q - 1) * 3
    sy, sm = _fy_month(fy, first_offset)
    ey, em = _fy_month(fy, first_offset + 2)
    return Period(
        key=f"{fy}-{str(fy + 1)[-2:]}-Q{q}",
        label=f"Q{q} {fy}-{str(fy + 1)[-2:]} ({date(sy, sm, 1):%b}-{date(ey, em, 1):%b})",
        frequency=Frequency.QUARTERLY,
        start=date(sy, sm, 1),
        end=end_of_month(ey, em),
        fy=fy,
        index=q,
    )


def quarters_in_fy(fy: int) -> list[Period]:
    return [quarter_period(fy, q) for q in (1, 2, 3, 4)]


def annual_period(fy: int) -> Period:
    return Period(
        key=fy_key(fy),
        label=fy_label(fy),
        frequency=Frequency.ANNUAL,
        start=date(fy, FY_START_MONTH, 1),
        end=date(fy + 1, FY_START_MONTH - 1, 31),
        fy=fy,
        index=1,
    )


def fy_range(from_date: date, to_date: date) -> list[int]:
    """Every FY start-year touched by the window."""
    return list(range(fy_start_year(from_date), fy_start_year(to_date) + 1))

"""Bangladesh holiday calendar.

Used by the forecaster's seasonal-naive bucketing (refined plan §3.3):
a pre-holiday afternoon looks different from a regular weekday afternoon,
and that difference is exactly the "Eid demand" signal the problem
statement is built around.

This module returns whether a given date is the eve of a major Bangladesh
holiday. The list is hard-coded for the demo (the relevant holidays are
known: Eid ul-Fitr, Eid ul-Adha, Victory Day, Independence Day, Pahela
Baishakh). In production, swap the source for a feed.
"""

from datetime import date
from typing import Set


# Major Bangladesh holidays for the relevant demo year (2026).
# A "pre-holiday eve" for forecasting purposes is the calendar day BEFORE
# each. So if Eid ul-Fitr is 2026-03-20, the eve is 2026-03-19.
_HOLIDAYS_2026: Set[date] = {
    date(2026, 2, 21),  # International Mother Language Day
    date(2026, 3, 20),  # Eid ul-Fitr (illustrative — adjust to actual date)
    date(2026, 3, 26),  # Independence Day
    date(2026, 4, 14),  # Pahela Baishakh
    date(2026, 5, 1),  # May Day
    date(2026, 5, 27),  # Eid ul-Adha (illustrative — adjust to actual date)
    date(2026, 12, 16),  # Victory Day
}


def is_pre_holiday(d: date) -> bool:
    """Return True if `d` is the eve of a major holiday."""
    return any((h - d).days == 1 for h in _HOLIDAYS_2026)


def is_holiday(d: date) -> bool:
    return d in _HOLIDAYS_2026


def day_type(d: date) -> str:
    """Refined plan §3.3 — 'pre_holiday' / 'weekend' / 'weekday'.

    Bangladesh weekend is Friday + Saturday.
    """
    if is_pre_holiday(d):
        return "pre_holiday"
    # weekday(): Mon=0, Sun=6. Fri=4, Sat=5.
    if d.weekday() in (4, 5):
        return "weekend"
    return "weekday"

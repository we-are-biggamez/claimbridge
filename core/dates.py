"""Date helpers for warranty periods."""

import calendar
from datetime import date, timedelta


def add_months(start: date, months: int) -> date:
    """
    Add calendar months to a date, clamping to the last day of the month.

    Example: add_months(31 Jan 2026, 1) -> 28 Feb 2026.
    """
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def warranty_end_date(start: date, months: int) -> date:
    """
    Last day of coverage. A 12-month warranty starting 16 Dec 2026 ends on
    15 Dec 2027 (the day before the same date one year later).
    """
    return add_months(start, months) - timedelta(days=1)

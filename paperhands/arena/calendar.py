"""NYSE sessions. Holidays: NYSE's published 2026-2028 calendar."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")
LAST_KNOWN_YEAR = 2028
HOLIDAYS = {date.fromisoformat(d) for d in """
2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25 2026-06-19 2026-07-03 2026-09-07 2026-11-26 2026-12-25
2027-01-01 2027-01-18 2027-02-15 2027-03-26 2027-05-31 2027-06-18 2027-07-05 2027-09-06 2027-11-25 2027-12-24
2028-01-17 2028-02-21 2028-04-14 2028-05-29 2028-06-19 2028-07-04 2028-09-04 2028-11-23 2028-12-25
""".split()}
EARLY = {date.fromisoformat(d) for d in "2026-11-27 2026-12-24 2027-11-26 2028-07-03 2028-11-24".split()}


def is_session(d):
    if d.year > LAST_KNOWN_YEAR:
        raise ValueError(f"Add the NYSE holidays for {d.year} to arena/calendar.py")
    return d.weekday() < 5 and d not in HOLIDAYS


def next_session(d):
    d += timedelta(days=1)
    while not is_session(d):
        d += timedelta(days=1)
    return d


def open_at(d):
    return datetime.combine(d, time(9, 30), ET)


def close_at(d):
    return datetime.combine(d, time(13) if d in EARLY else time(16), ET)


def last_closed(now, delay_minutes=0):
    """Latest session whose close is at least delay_minutes old."""
    d = now.astimezone(ET).date()
    while not (is_session(d) and now >= close_at(d) + timedelta(minutes=delay_minutes)):
        d -= timedelta(days=1)
    return d


def sessions_left_in_month(d):
    """Decision nights from d to the end of its calendar month, d included."""
    n, m = 0, d.month
    while d.month == m:
        n += is_session(d)
        d += timedelta(days=1)
    return max(n, 1)

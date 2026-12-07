"""Observed 2026-2027 trade.xyz / CME US-index calendar for external-price context."""

import argparse
import json
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

from .playbook_market import MINUTE, ny_at
from .runner import canonical

SPEC = "https://docs.trade.xyz/perpetuals/specifications-and-schedules/specification-index.md"
HOLIDAYS = "https://docs.trade.xyz/perpetuals/specifications-and-schedules/holiday-closures.md"
CME_HOLIDAYS = "https://www.cmegroup.com/tools-information/holiday-calendar.html"
VERIFIED = "2026-12-07"
VERIFIED_YEARS = (2026, 2027)
CALENDAR_EXPIRY_WARNING_DAYS = 14

# Futures closures shown in the trade.xyz / CME Group sources.
# 2026 month/day table matches US holiday weekdays (including NFP Good Friday 09:15 ET close).
SPECIAL_2026 = {
    "01-01": (),
    "01-19": ((0, 0, 13, 0), (18, 0, 24, 0)),
    "02-16": ((0, 0, 13, 0), (18, 0, 24, 0)),
    "04-03": ((0, 0, 9, 15),),
    "05-25": ((0, 0, 13, 0), (18, 0, 24, 0)),
    "06-19": ((0, 0, 13, 0),),
    "07-03": ((0, 0, 13, 0),),
    "09-07": ((0, 0, 13, 0), (18, 0, 24, 0)),
    "11-26": ((0, 0, 13, 0), (18, 0, 24, 0)),
    "11-27": ((0, 0, 13, 15),),
    "12-24": ((0, 0, 13, 15),),
    "12-25": (),
    "12-31": ((0, 0, 17, 0),),
}

# Verified 2027 CME Group Equity Index Futures / trade.xyz holiday & early-close schedule:
# - Good Friday 2027-03-26 is NOT an NFP Friday -> full closure.
# - Juneteenth (Sat 06-19) observed Fri 06-18 -> 13:00 ET halt, weekend follows.
# - Independence Day (Sun 07-04) observed Mon 07-05 -> 13:00 ET halt, 18:00 ET reopen.
# - Day After Thanksgiving Fri 11-26 -> 13:15 ET early close.
# - Christmas Day (Sat 12-25) observed Fri 12-24 -> full closure.
SPECIAL_2027 = {
    "01-01": (),
    "01-18": ((0, 0, 13, 0), (18, 0, 24, 0)),
    "02-15": ((0, 0, 13, 0), (18, 0, 24, 0)),
    "03-26": (),
    "05-31": ((0, 0, 13, 0), (18, 0, 24, 0)),
    "06-18": ((0, 0, 13, 0),),
    "07-05": ((0, 0, 13, 0), (18, 0, 24, 0)),
    "09-06": ((0, 0, 13, 0), (18, 0, 24, 0)),
    "11-25": ((0, 0, 13, 0), (18, 0, 24, 0)),
    "11-26": ((0, 0, 13, 15),),
    "12-24": (),
    "12-31": ((0, 0, 17, 0),),
}

SPECIAL_BY_YEAR = {
    2026: SPECIAL_2026,
    2027: SPECIAL_2027,
}


def _build_year_days(year: int):
    if year not in SPECIAL_BY_YEAR:
        raise ValueError("no observed XYZ futures holiday calendar for the requested year")
    special = SPECIAL_BY_YEAR[year]
    days = {}
    day = date(year, 1, 1)
    while day.year == year:
        if day.weekday() == 5:
            spans = ()
        elif day.weekday() == 6:
            spans = ((18, 0, 24, 0),)
        elif day.weekday() == 4:
            spans = ((0, 0, 17, 0),)
        else:
            spans = ((0, 0, 17, 0), (18, 0, 24, 0))
        override = day.strftime("%m-%d") in special
        spans = special.get(day.strftime("%m-%d"), spans)
        sessions = [
            [
                ny_at(day, a, am),
                ny_at(day + timedelta(days=1), 0) if b == 24 else ny_at(day, b, bm),
            ]
            for a, am, b, bm in spans
        ]
        opening = ny_at(day, 8, 45)
        close = next((end for start, end in sessions if start <= opening < end), None)
        flatten = min(ny_at(day, 15, 50), close - 10 * MINUTE) if close is not None else None
        regular_close = ny_at(day, 17, 0)
        early_close = bool(override and close is not None and close < regular_close)
        days[day.isoformat()] = (
            {
                "sessions": sessions,
                "opening": opening if flatten is not None and opening < flatten else None,
                "flatten": flatten,
                "holiday_override": override,
                "early_close": early_close,
            }
            if sessions
            else None
        )
        day += timedelta(days=1)
    holiday_dates = [f"{year}-{month_day}" for month_day in special]
    return days, holiday_dates


def observed_xyz_calendar(year=2026):
    days, holiday_dates = _build_year_days(year)
    return {
        "source": f"{SPEC} {HOLIDAYS} {CME_HOLIDAYS}",
        "verified_at": VERIFIED,
        "year": year,
        "years": [year],
        "basis": "xyz_forward_observed_schedule",
        "year_basis": f"verified {year} trade.xyz / CME Group equity index holiday & early-close schedule",
        "days": days,
        "holiday_dates": holiday_dates,
    }


def observed_xyz_calendar_range(years=VERIFIED_YEARS):
    """Build a continuous multi-year verified calendar (e.g. 2026-2027) for cross-year lookbacks."""
    ordered = tuple(sorted(set(years)))
    if not ordered or any(year not in SPECIAL_BY_YEAR for year in ordered):
        raise ValueError("no observed XYZ futures holiday calendar for the requested year")
    days = {}
    holiday_dates = []
    for year in ordered:
        year_days, year_holidays = _build_year_days(year)
        days.update(year_days)
        holiday_dates.extend(year_holidays)
    return {
        "source": f"{SPEC} {HOLIDAYS} {CME_HOLIDAYS}",
        "verified_at": VERIFIED,
        "year": ordered[0] if len(ordered) == 1 else None,
        "years": list(ordered),
        "basis": "xyz_forward_observed_schedule",
        "year_basis": f"verified {ordered[0]}-{ordered[-1]} trade.xyz / CME Group equity index schedule",
        "days": days,
        "holiday_dates": holiday_dates,
    }


def calendar_coverage_status(calendar, asof_day, *, warn_days=CALENDAR_EXPIRY_WARNING_DAYS):
    """Inspect verified calendar horizon and emit a warning within `warn_days` of expiry."""
    if isinstance(asof_day, str):
        asof_day = date.fromisoformat(asof_day)
    days = calendar.get("days") if isinstance(calendar, dict) else None
    if not isinstance(days, dict) or not days:
        return {
            "first_verified_day": None,
            "last_verified_day": None,
            "days_remaining": None,
            "warn_days": warn_days,
            "expired": True,
            "expiring_soon": False,
            "warning": "calendar_coverage_missing",
        }
    parsed = sorted(date.fromisoformat(key) for key in days)
    first_day, last_day = parsed[0], parsed[-1]
    remaining = (last_day - asof_day).days
    expired = remaining < 0
    expiring_soon = 0 <= remaining <= warn_days
    warning = (
        "calendar_coverage_expired"
        if expired
        else (f"calendar_coverage_expiring_within_{warn_days}_days" if expiring_soon else None)
    )
    return {
        "first_verified_day": first_day.isoformat(),
        "last_verified_day": last_day.isoformat(),
        "days_remaining": remaining,
        "warn_days": warn_days,
        "expired": expired,
        "expiring_soon": expiring_soon,
        "warning": warning,
    }


def load_verified_xyz_calendar(path, day):
    """Import a reviewed external-hours file, with no inferred dates or intervals."""
    calendar = json.loads(Path(path).read_bytes())
    if (
        calendar.get("basis") != "xyz_forward_observed_schedule"
        or not isinstance(calendar.get("source"), str)
        or not calendar["source"].strip()
        or date.fromisoformat(calendar["verified_at"]) > day
        or not isinstance(calendar.get("days"), dict)
        or day.isoformat() not in calendar["days"]
    ):
        raise ValueError("verified XYZ calendar has no applicable source or requested day")
    days = calendar["days"]
    if not set(calendar.get("holiday_dates", ())) <= days.keys():
        raise ValueError("holiday dates must have explicit calendar entries")
    for key, schedule in days.items():
        current = date.fromisoformat(key)
        if current.isoformat() != key:
            raise ValueError("calendar must use canonical local dates")
        if schedule is None:
            continue
        start, end = ny_at(current, 0), ny_at(current + timedelta(days=1), 0)
        spans = schedule["sessions"]
        if (
            not spans
            or any(
                type(a) is not int
                or type(b) is not int
                or not start <= a < b <= end
                or a % MINUTE
                or b % MINUTE
                for a, b in spans
            )
            or any(left[1] > right[0] for left, right in pairwise(spans))
        ):
            raise ValueError("calendar has invalid local external session intervals")
        opening = ny_at(current, 8, 45)
        close = next((b for a, b in spans if a <= opening < b), None)
        flatten = min(ny_at(current, 15, 50), close - 10 * MINUTE) if close is not None else None
        expected_open = opening if flatten is not None and opening < flatten else None
        if schedule.get("opening") != expected_open or schedule.get("flatten") != flatten:
            raise ValueError(
                "calendar opening or exit differs from the declared external intervals"
            )
    return calendar


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=2026)
    parser.add_argument(
        "--multi-year",
        action="store_true",
        help="Emit the continuous multi-year verified calendar (2026-2027).",
    )
    args = parser.parse_args()
    payload = (
        observed_xyz_calendar_range(VERIFIED_YEARS)
        if args.multi_year
        else observed_xyz_calendar(args.year)
    )
    print(canonical(payload))


if __name__ == "__main__":
    main()

"""Observed 2026 trade.xyz US-index calendar for external-price context."""

import argparse
import json
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

from .playbook_market import MINUTE, ny_at
from .runner import canonical

SPEC = "https://docs.trade.xyz/perpetuals/specifications-and-schedules/specification-index.md"
HOLIDAYS = "https://docs.trade.xyz/perpetuals/specifications-and-schedules/holiday-closures.md"
VERIFIED = "2026-11-05"

# Futures closures shown in the source retrieved on VERIFIED. The source's
# month/day table is assigned to 2026, matching its listed US holiday weekdays.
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


def observed_xyz_calendar(year=2026):
    if year != 2026:
        raise ValueError("no observed XYZ futures holiday calendar for the requested year")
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
        spans = SPECIAL_2026.get(day.strftime("%m-%d"), spans)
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
        days[day.isoformat()] = (
            {
                "sessions": sessions,
                "opening": opening if flatten is not None and opening < flatten else None,
                "flatten": flatten,
                "holiday_override": day.strftime("%m-%d") in SPECIAL_2026,
            }
            if sessions
            else None
        )
        day += timedelta(days=1)
    return {
        "source": SPEC + " " + HOLIDAYS,
        "verified_at": VERIFIED,
        "year": year,
        "basis": "xyz_forward_observed_schedule",
        "year_basis": "current 2026 month/day holiday table and matching US holiday weekdays",
        "days": days,
        "holiday_dates": [f"{year}-{month_day}" for month_day in SPECIAL_2026],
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
    args = parser.parse_args()
    print(canonical(observed_xyz_calendar(args.year)))


if __name__ == "__main__":
    main()

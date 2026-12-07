"""Teaching-clock references from complete, causally available external minutes."""

from bisect import bisect_left
from datetime import datetime, timedelta
from decimal import Decimal

from .playbook_market import MINUTE, NY, ny_at, ny_windows


def week_opening(day, asof):
    sunday = day - timedelta(days=(day.weekday() + 1) % 7)
    if day == sunday and asof < ny_at(sunday, 18):
        sunday -= timedelta(days=7)
    return sunday, ny_at(sunday, 18)


def teaching_windows(day, asof):
    windows = ny_windows(day)
    prior = ny_windows(day - timedelta(days=1))
    windows.update(
        {"prior_" + name: prior[name] for name in ("asia", "london", "am", "pm") if name in prior}
    )
    sunday, _ = week_opening(day, asof)
    windows["prior_week"] = (
        ny_at(sunday - timedelta(days=7), 18),
        ny_at(sunday - timedelta(days=2), 17),
    )
    return windows


def window_sources(name):
    if name.startswith("macro_"):
        return ["AP07-K07"]
    if name in ("prior_civil_day", "prior_globex_day", "prior_week"):
        return ["AP02-K02"]
    if any(char.isdigit() for char in name):
        return ["AP02-K14", "AP02-K16", "AP02-K19", "AP02-K20", "AF10-G15"]
    return ["AP02-K12"]


def time_references(rows, data, windows, asof, market):
    day = datetime.fromtimestamp(asof / 1000, NY).date()
    sunday, week = week_opening(day, asof)
    indexed = {}
    for row in rows:
        indexed[row.start] = None if row.start in indexed else row
    starts = [row.start for row in rows]
    opens, statuses, points, gaps = {}, [], [], []
    source_ids = set()

    def status(name, start, end, state, reason, reference=None, source=()):
        statuses.append(
            {
                "id": f"reference_status:{market}:{name}:{start}:{end}",
                "kind": "reference_availability",
                "name": name,
                "start": start,
                "end": end,
                "known": asof,
                "status": state,
                "reason": reason,
                "reference": reference,
                "source": list(source),
            }
        )

    expected = [
        ("cycle_" + name, start, window_sources(name))
        for name, (start, _end) in windows.items()
        if any(char.isdigit() for char in name) and not name.startswith("macro_")
    ]
    expected.extend(
        ("period_" + name, windows[name][0], ["AP02-K16"])
        for name in ("asia", "london", "am", "pm")
        if name in windows
    )
    expected.extend(
        (name, ny_at(day, hour, minute), ["AF10-G11", "AP02-K16"])
        for name, hour, minute in (
            ("midnight", 0, 0),
            ("07_00", 7, 0),
            ("08_30", 8, 30),
            ("09_30", 9, 30),
            ("13_00", 13, 0),
        )
    )
    expected.append(("week", week, ["AP02-K02"]))
    for name, start, source in expected:
        row = indexed.get(start)
        if row is None:
            reason = "opening_minute_unavailable" if start + MINUTE <= asof else "not_closed"
            if start in indexed:
                reason = "ambiguous_opening_minute"
            status(name, start, start + MINUTE, "unavailable", reason, source=source)
            continue
        reference = {
            "id": f"open_{name}:{row.id}",
            "kind": "reference_open",
            "name": name,
            "low": str(row.o),
            "high": str(row.o),
            "start": row.start,
            "end": row.end,
            "formed": row.end,
            "known": row.known,
            "bars": [row.id],
            "source": source,
        }
        if row.contract != rows[-1].contract:
            reference["distance_unavailable"] = "contract_roll"
        opens[name] = reference
        source_ids.add(row.id)
        status(name, start, row.end, "available", None, reference["id"], source)

    for name, (start, end) in windows.items():
        reference = data["levels"].get(name)
        source = window_sources(name)
        coverage = data["coverage"][name]
        state = "available" if reference is not None else coverage["status"]
        status(
            name,
            start,
            end,
            state,
            None if reference else coverage["status"],
            reference["id"] if reference else None,
            source,
        )
        if reference is None:
            continue
        window = rows[bisect_left(starts, start) : bisect_left(starts, end)]
        for side, field in (("high", "h"), ("low", "l")):
            price = Decimal(reference[field])
            ties = [row for row in window if getattr(row, field) == price]
            source_ids.update(row.id for row in ties)
            points.append(
                {
                    "id": f"point_{name}_{side}:{reference['id']}",
                    "kind": "window_" + side,
                    "frame": "reference",
                    "name": name,
                    "side": side,
                    "low": str(price),
                    "high": str(price),
                    "start": start,
                    "end": end,
                    "formed": end,
                    "known": reference["known"],
                    "bars": [row.id for row in ties],
                    "parents": [reference["id"]],
                    "formation_precision": "source_bar_close",
                    "source": source,
                }
            )

    closing = ny_at(sunday - timedelta(days=2), 17)
    left, right = indexed.get(closing - MINUTE), indexed.get(week)
    reason = None
    if left is None or right is None:
        if (closing - MINUTE in indexed and left is None) or (week in indexed and right is None):
            reason = "ambiguous_boundary_minute"
        else:
            reason = "boundary_minute_unavailable" if week + MINUTE <= asof else "not_closed"
    elif left.contract != right.contract:
        reason = "contract_roll"
    if reason is None:
        low_px = min(left.c, right.o)
        high_px = max(left.c, right.o)
        ce_px = (low_px + high_px) / 2
        gap = {
            "id": f"weekend_gap:{left.id}:{right.id}",
            "kind": "weekend_gap",
            "low": str(low_px),
            "high": str(high_px),
            "midpoint": str(ce_px),
            "ce": str(ce_px),
            "prior_close_price": str(left.c),
            "reopen_price": str(right.o),
            "signed_move_points": str(right.o - left.c),
            "start": left.start,
            "end": right.end,
            "formed": right.end,
            "known": max(left.known, right.known),
            "bars": [left.id, right.id],
            "source": ["engineering_weekend_boundary"],
        }
        gaps.append(gap)
        source_ids.update(gap["bars"])
    status(
        "weekend_gap",
        closing - MINUTE,
        week + MINUTE,
        "unavailable" if reason else "available",
        reason,
        gaps[0]["id"] if gaps else None,
        ["engineering_weekend_boundary"],
    )
    return opens, statuses, points, gaps, source_ids


def _build_opening_gap_record(kind, left, right, source):
    low_px = min(left.c, right.o)
    high_px = max(left.c, right.o)
    ce_px = (low_px + high_px) / 2
    return {
        "id": f"{kind}:{left.id}:{right.id}",
        "kind": kind,
        "gap_type": kind,
        "low": str(low_px),
        "high": str(high_px),
        "midpoint": str(ce_px),
        "ce": str(ce_px),
        "prior_close_price": str(left.c),
        "reopen_price": str(right.o),
        "signed_move_points": str(right.o - left.c),
        "start": left.start,
        "end": right.end,
        "formed": right.end,
        "known": max(left.known, right.known),
        "bars": [left.id, right.id],
        "source": list(source),
    }


def extract_opening_gaps(rows, asof, market, *, sessions=None):
    """Extract causal NWOG (Fri 17:00 -> Sun 18:00 ET) and NDOG (daily 17:00 -> 18:00 ET) with 50% CE."""
    day = datetime.fromtimestamp(asof / 1000, NY).date()
    sunday, week = week_opening(day, asof)
    indexed = {}
    for row in rows:
        if row.known <= asof:
            indexed[row.start] = None if row.start in indexed else row
    opening_gaps, statuses = [], []
    source_ids = set()

    def add_status(name, start, end, state, reason, reference, source):
        statuses.append(
            {
                "id": f"reference_status:{market}:{name}:{start}:{end}",
                "kind": "reference_availability",
                "name": name,
                "start": start,
                "end": end,
                "known": asof,
                "status": state,
                "reason": reason,
                "reference": reference,
                "source": list(source),
            }
        )

    def resolve_gap(name, close_end, reopen_start, source):
        close_minute = close_end - MINUTE
        left, right = indexed.get(close_minute), indexed.get(reopen_start)
        reason = None
        if left is None or right is None:
            if (close_minute in indexed and left is None) or (
                reopen_start in indexed and right is None
            ):
                reason = "ambiguous_boundary_minute"
            else:
                reason = (
                    "boundary_minute_unavailable"
                    if reopen_start + MINUTE <= asof
                    else "not_closed"
                )
        elif left.contract != right.contract:
            reason = "contract_roll"
        record = None
        if reason is None:
            record = _build_opening_gap_record(name, left, right, source)
            opening_gaps.append(record)
            source_ids.update(record["bars"])
        add_status(
            name,
            close_minute,
            reopen_start + MINUTE,
            "unavailable" if reason else "available",
            reason,
            record["id"] if record else None,
            source,
        )
        return record

    # 1. NWOG: Friday 17:00 ET close (16:59 bar close) -> Sunday 18:00 ET reopen (18:00 bar open)
    friday = sunday - timedelta(days=2)
    friday_close = ny_at(friday, 17)
    if sessions:
        day_start = ny_at(friday, 0)
        friday_ends = [
            end for start, end in sessions if day_start <= start < end <= friday_close
        ]
        if friday_ends:
            friday_close = max(friday_ends)
    resolve_gap("nwog", friday_close, week, ["ict_opening_gap_nwog"])

    # 2. NDOG: daily 17:00 ET (or early-close) -> 18:00 ET reopen for the current Globex day
    today_reopen = ny_at(day, 18)
    reopen_day = day if today_reopen is not None and asof >= today_reopen else day - timedelta(days=1)
    if reopen_day.weekday() in (4, 5, 6):
        anchor_start = ny_at(reopen_day, 17) or asof
        anchor_end = ny_at(reopen_day, 18) or asof
        add_status(
            "ndog",
            anchor_start,
            anchor_end,
            "unavailable",
            "weekend_boundary_uses_nwog",
            None,
            ["ict_opening_gap_ndog"],
        )
    else:
        reopen_start = ny_at(reopen_day, 18)
        daily_close = ny_at(reopen_day, 17)
        if sessions and daily_close is not None:
            day_start = ny_at(reopen_day, 0)
            day_ends = [
                end for start, end in sessions if day_start <= start < end <= daily_close
            ]
            if day_ends:
                daily_close = max(day_ends)
        if daily_close is not None and reopen_start is not None:
            resolve_gap("ndog", daily_close, reopen_start, ["ict_opening_gap_ndog"])

    return opening_gaps, statuses, source_ids

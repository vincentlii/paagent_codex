"""Bounded, fully enumerated candidate scopes over one frozen observation clock."""

from bisect import bisect_left
from dataclasses import asdict
from datetime import datetime, timedelta
from decimal import Decimal

from .measurements import POLICY, VOLATILITY_LOOKBACK_DAYS, candidate_catalog
from .playbook_market import MINUTE, NY, calendar_known, ny_at, ny_four_hour_windows, ny_windows

ARCHIVE_FRAMES = {
    "archive_5m": "5",
    "archive_15m": "15",
    "archive_1h": "60",
    "archive_ny_4h": "ny_4h",
    "archive_ny_day": "ny_globex_day",
}


def candidate_archive(
    frames,
    background,
    sessions,
    asof,
    *,
    include_current=False,
    calendar_days=None,
    quantize_ratios=False,
):
    day = datetime.fromtimestamp(asof / 1000, NY).date()
    dates = [day - timedelta(days=offset) for offset in range(VOLATILITY_LOOKBACK_DAYS, -2, -1)]

    def external(start, end):
        return not calendar_known(start, end, calendar_days) or any(
            left < end and right > start for left, right in sessions
        )

    intraday = [
        (name, start, end)
        for date in (dates[-8:] if include_current else dates[-8:-1])
        for name, (start, end) in ny_windows(date).items()
        if name in ("asia", "london", "am", "pm")
        and (start < asof or (include_current and start == asof))
        and external(start, end)
    ][-5:]
    hour_days = [
        ("civil_day", ny_at(date, 0), ny_at(date + timedelta(days=1), 0)) for date in dates[-8:-1]
    ]
    candidates, sources, inventory = [], {}, []

    def add(frame, name, start, end, rows, expected, adjacency=None):
        catalog = candidate_catalog(
            rows,
            asof,
            k=POLICY["pivot_k"],
            tolerance=Decimal(POLICY["equal_tolerance_points"]),
            reclaim_bars=POLICY["reclaim_bars"],
            scheduled_adjacent=adjacency,
            quantize_ratios=quantize_ratios,
        )
        prefix = f"archive:{frame}:{start}:"
        candidates.extend(
            fact
            | {
                "id": prefix + fact["id"],
                "frame": frame,
                "archive_start": start,
                "archive_end": end,
            }
            | ({"parents": [prefix + key for key in fact["parents"]]} if "parents" in fact else {})
            for fact in catalog
        )
        sources.update({row.id: asdict(row) | {"id": row.id, "frame": frame} for row in rows})
        inventory.append(
            {
                "frame": frame,
                "name": name,
                "start": start,
                "end": min(end, asof),
                "bars": len(rows),
                "expected_bars": expected
                if calendar_known(start, min(end, asof), calendar_days)
                else None,
                "candidates": len(catalog),
            }
        )

    for size, windows in ((5, intraday), (15, intraday), (60, hour_days)):
        rows = frames[size]
        starts = [row.start for row in rows]
        for name, start, end in windows:
            width = size * MINUTE
            expected = sum(
                max(0, min(end, right, asof) // width - (max(start, left) + width - 1) // width)
                for left, right in sessions
            )
            add(
                str(size),
                name,
                start,
                end,
                rows[bisect_left(starts, start) : bisect_left(starts, end)],
                expected,
            )

    for frame, rows, spans in (
        (
            "ny_4h",
            background["4h"],
            [span for date in dates for span in ny_four_hour_windows(date)],
        ),
        (
            "ny_globex_day",
            background["globex_day"],
            [(ny_at(date - timedelta(days=1), 18), ny_at(date, 17)) for date in dates],
        ),
    ):
        slots = {
            (start, end): index
            for index, (start, end) in enumerate(
                (start, end)
                for start, end in spans
                if start is not None and end is not None and end <= asof and external(start, end)
            )
        }

        def adjacent(left, right, slots=slots):
            index = slots.get((left.start, left.end))
            return index is not None and slots.get((right.start, right.end)) == index + 1

        start = ny_at(dates[0] - timedelta(days=1), 18)
        add(frame, "scheduled_external", start, asof, rows, len(slots), adjacency=adjacent)
    return candidates, list(sources.values()), inventory

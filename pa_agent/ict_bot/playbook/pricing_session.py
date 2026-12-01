"""Verified venue closures and a separate catalogue of internal-price evidence."""

from bisect import bisect_left
from datetime import date, datetime
from decimal import Decimal

from .measurements import POLICY, candidate_catalog
from .playbook_market import NY, aggregate

INTERNAL_MODES = ("internal_maintenance", "internal_weekend", "internal_holiday")


def calendar_day_modes(calendar):
    days = calendar["days"]
    holiday_dates = set(calendar.get("holiday_dates", ()))
    if not holiday_dates <= days.keys():
        raise ValueError("holiday dates must belong to the verified venue calendar")
    modes = {}
    for day, schedule in days.items():
        if day in holiday_dates or (schedule and schedule.get("holiday_override")):
            modes[day] = "holiday"
        elif schedule is not None or date.fromisoformat(day).weekday() >= 5:
            modes[day] = "regular"
    return modes


def nonexternal_xyz_mode(stamp, day_modes):
    local = datetime.fromtimestamp(stamp / 1000, NY)
    day = day_modes.get(local.date().isoformat())
    if day == "holiday":
        return "internal_holiday"
    if day == "regular":
        weekday = local.weekday()
        if (
            weekday == 5
            or (weekday == 6 and local.hour < 18)
            or (weekday == 4 and local.hour >= 17)
        ):
            return "internal_weekend"
        if weekday < 4 and local.hour == 17:
            return "internal_maintenance"
    return "calendar_unverified"


def internal_context(rows, asof, day_modes):
    """Bounded intraday geometry only, on complete bars of one known pricing mode."""
    groups = {mode: [] for mode in INTERNAL_MODES}
    for row in rows:
        mode = nonexternal_xyz_mode(row.start, day_modes)
        if mode in groups:
            groups[mode].append(row)

    def record(bar, frame, mode):
        return bar.to_record() | {"id": bar.id, "frame": frame, "pricing_mode": mode}

    sources, raw_sources, candidates, inventory = [], {}, [], []
    for mode, minutes in groups.items():
        starts = [row.start for row in minutes]
        for width, limit, frame in (
            (5, 24, "internal_5m"),
            (15, 48, "internal_15m"),
            (60, 48, "internal_1h"),
        ):
            bars = aggregate(minutes, width, asof)[-limit:]
            if not bars:
                continue
            for bar in bars:
                constituents = minutes[
                    bisect_left(starts, bar.start) : bisect_left(starts, bar.end)
                ]
                raw_sources.update((row.id, (row, mode)) for row in constituents)
                sources.append(
                    record(bar, frame, mode) | {"bars": [row.id for row in constituents]}
                )
            catalog = candidate_catalog(
                bars,
                asof,
                k=POLICY["pivot_k"],
                tolerance=Decimal(POLICY["equal_tolerance_points"]),
                reclaim_bars=POLICY["reclaim_bars"],
            )
            prefix = f"{frame}:{mode}:"
            candidates.extend(
                row
                | {"id": prefix + row["id"], "frame": frame, "pricing_mode": mode}
                | (
                    {"parents": [prefix + key for key in row["parents"]]}
                    if "parents" in row
                    else {}
                )
                for row in catalog
            )
            inventory.append(
                {
                    "mode": mode,
                    "frame": frame,
                    "start": bars[0].start,
                    "end": bars[-1].end,
                    "bars": len(bars),
                    "candidates": len(catalog),
                }
            )
    return {
        "internal_path": [
            record(row, "internal_1m", nonexternal_xyz_mode(row.start, day_modes))
            for row in rows[-12:]
        ],
        "internal_sources": sources
        + [record(row, "internal_1m", mode) for row, mode in raw_sources.values()],
        "internal_candidates": candidates,
        "internal_catalog": inventory,
    }

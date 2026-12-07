"""Causal comparisons and range coordinates for neutral market context."""

from bisect import bisect_left
from datetime import datetime, timedelta
from decimal import Decimal

from .measurements import compare_reference, segments
from .playbook_market import (
    MINUTE,
    NY,
    calendar_known,
    external_window,
    geometry,
    ny_at,
    ny_four_hour_windows,
)


def scheduled_4h_pivots(rows, asof, sessions, *, calendar_days=None):
    """Use neighboring scheduled external slots, including the NY three-hour tail."""
    if not rows:
        return (), []
    first = datetime.fromtimestamp(rows[0].start / 1000, NY).date()
    last = datetime.fromtimestamp(asof / 1000, NY).date() + timedelta(days=1)
    slots = {
        span: index
        for index, span in enumerate(
            (start, end)
            for offset in range((last - first).days + 1)
            for start, end in ny_four_hour_windows(first + timedelta(days=offset))
            if start is not None
            and end is not None
            and rows[0].start <= start < end <= asof
            and (
                not calendar_known(start, end, calendar_days)
                or any(a < end and b > start for a, b in sessions)
            )
        )
    }

    def adjacent(left, right):
        first_index = slots.get((left.start, left.end))
        return first_index is not None and slots.get((right.start, right.end)) == first_index + 1

    runs = tuple(segments(rows, asof, scheduled_adjacent=adjacent))
    facts = [
        fact | {"frame": "ny_4h", "continuity": "scheduled_external_slots"}
        for fact in geometry(rows, asof, scheduled_adjacent=adjacent)
        if fact["kind"] in ("local_high", "local_low")
    ]
    latest_complete = slots.get((rows[-1].start, rows[-1].end)) == len(slots) - 1
    return runs[-1] if runs and latest_complete else (), facts


def range_context(
    rows, windows, frames, four_hour_run, data, asof, sessions, latest, *, calendar_days=None
):
    """Provide complete observed prefixes and the latest distinct high/low pivot pair."""
    result = []
    day = datetime.fromtimestamp(asof / 1000, NY).date()
    globex = day + timedelta(days=asof >= ny_at(day, 18))
    active = {
        "civil_day": (ny_at(day, 0), ny_at(day + timedelta(days=1), 0)),
        "globex_day": (ny_at(globex - timedelta(days=1), 18), ny_at(globex, 17)),
        **{
            name: bounds
            for name, bounds in windows.items()
            if not name.startswith(("prior_", "macro_"))
        },
    }
    starts = [row.start for row in rows]
    for name, (start, end) in active.items():
        if not start <= asof < end:
            continue
        through = asof // MINUTE * MINUTE
        used = rows[bisect_left(starts, start) : bisect_left(starts, through)]
        period = external_window(used, start, through, asof, sessions, calendar_days=calendar_days)
        if period is None or period.contract != latest.contract:
            continue
        result.append(
            {
                "id": "active_range:" + name + ":" + period.id,
                "name": name,
                "kind": "active_range",
                "low": str(period.l),
                "high": str(period.h),
                "start": start,
                "end": through,
                "through": through,
                "known": period.known,
                "bars": [row.id for row in used if row.l == period.l or row.h == period.h],
            }
        )
    hour_run = next(reversed(tuple(segments(frames[60], asof))), ())
    for frame, run in (("60", hour_run), ("ny_4h", four_hour_run)):
        if not run or run[-1].contract != latest.contract:
            continue
        eligible = sorted(
            (
                fact
                for fact in data["candidates"]
                if fact["frame"] == frame
                and fact["kind"] in ("local_high", "local_low")
                and (frame != "ny_4h" or "continuity" in fact)
                and fact["formed"] > run[0].start
            ),
            key=lambda fact: (fact["formed"], fact["known"], fact["id"]),
        )
        if not eligible:
            continue
        newer = eligible[-1]
        if len(eligible) > 1 and eligible[-2]["formed"] == newer["formed"]:
            continue
        older = next(
            (
                fact
                for fact in reversed(eligible[:-1])
                if fact["kind"] != newer["kind"] and fact["formed"] < newer["formed"]
            ),
            None,
        )
        if older is None:
            continue
        low, high = (older, newer) if older["kind"] == "local_low" else (newer, older)
        if Decimal(low["low"]) >= Decimal(high["high"]):
            continue
        result.append(
            {
                "id": "swing_range:" + low["id"] + ":" + high["id"],
                "name": "swing_" + frame,
                "kind": "swing_range",
                "frame": frame,
                "low": low["low"],
                "high": high["high"],
                "start": older["formed"],
                "end": newer["confirmed"],
                "through": newer["confirmed"],
                "known": max(low["known"], high["known"]),
                "parents": [low["id"], high["id"]],
            }
        )
    return result


def paired_structure(
    markets, data, paths, asof, sessions, *, calendar_days=None, quantize_ratios=False
):
    """Match named openings and confirmed same-frame, same-time pivots."""
    anchors = []
    for market in markets:
        source = data[market]
        own = {
            ("open", name, "", row["start"], row["end"], side): row
            for name, row in source["reference_opens"].items()
            for side in ("high", "low")
        }
        own.update(
            {
                ("window", row["name"], "", row["formed"], row["end"], row["side"]): row
                for row in source["point_facts"]
            }
        )
        own.update(
            {
                (
                    "pivot",
                    "",
                    row["frame"],
                    row["formed"],
                    row["confirmed"],
                    row["kind"].removeprefix("local_"),
                ): row
                for row in source["candidates"]
                if row["kind"] in ("local_high", "local_low")
                and (row["frame"] != "ny_4h" or "continuity" in row)
            }
        )
        anchors.append(own)
        source["structure_comparisons"] = []
    matched = []
    for key in sorted(anchors[0].keys() & anchors[1].keys()):
        category, name, frame, formed, confirmed, side = key
        references = [own[key] for own in anchors]
        known = max(row["known"] for row in references)
        evidence = []
        for market, reference in zip(markets, references, strict=True):
            rows, starts, baseline, by_id = paths[market]
            # For a pivot the final confirmation and anchor share one contract.
            anchor = by_id[reference["bars"][-1]]
            tail = rows[bisect_left(starts, known) :]
            fact = compare_reference(
                tail,
                reference,
                side,
                baseline,
                asof,
                sessions,
                comparable_at=known,
                calendar_days=calendar_days,
                contract=anchor.contract,
                latest_contract=rows[-1].contract,
                quantize_ratios=quantize_ratios,
            )
            data[market]["structure_comparisons"].append(fact)
            evidence.append(fact["id"])
        matched.append(
            {
                "category": category,
                "name": name,
                "frame": frame,
                "side": side,
                "formed": formed,
                "confirmed": confirmed,
                "known": known,
                "left": evidence[0],
                "right": evidence[1],
            }
        )
    return matched

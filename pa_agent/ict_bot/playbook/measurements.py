"""Neutral, causal geometry catalog. Interpretation remains with the ICT role."""

from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import combinations
from statistics import median

from .playbook_market import MINUTE, NY, external_window, geometry, ny_at, window_coverage

PRICE_FIELDS = (
    "o",
    "h",
    "l",
    "c",
    "low",
    "high",
    "midpoint",
    "ce",
    "quarter",
    "three_quarter",
    "current_price",
    "prior_close_price",
    "reopen_price",
)
DELTA_FIELDS = (
    "tolerance_points",
    "overshoot_points",
    "close_excess_points",
    "body_points",
    "range_points",
    "signed_move_points",
    "second_extreme_delta_points",
    "distance_points",
    "normalization_range_points",
    "mean_range_points",
    "crossing_distance_points",
    "spread_points",
    "tick_points",
)
TIME_FIELDS = (
    "start",
    "end",
    "known",
    "through",
    "observed_at",
    "formed",
    "confirmed",
    "window_start",
    "first_cross_known",
    "comparison_start",
    "archive_start",
    "archive_end",
    "quote_known",
    "quote_expires",
)
ID_FIELDS = (
    "first_overlap",
    "first_beyond",
    "first_midpoint",
    "first_close_beyond",
    "reference",
    "first_above",
    "first_below",
    "first_close_above",
    "first_close_below",
    "first_cross",
    "point",
)
ID_LIST_FIELDS = ("bars", "parents")
RATIO_QUANTUM = Decimal("0.0001")
RATIO_FIELDS = (
    "body_to_range",
    "range_to_previous_median",
    "proportion_of_reference",
    "max_penetration_from_above",
    "max_penetration_from_below",
    "coordinate_low_to_high",
    "distance_in_ranges",
    "crossing_distance_in_ranges",
    "range_used",
    "range_percentile",
)
POLICY = {"pivot_k": 2, "equal_tolerance_points": "0", "reclaim_bars": 3, "range_baseline_bars": 20}
VOLATILITY_PROFILE = "volatility_v1"
TIME_MAP_PROFILE = "time_map_v1"
STRUCTURE_CONTEXT_PROFILE = "structure_context_v1"
CANDIDATE_CATALOG_PROFILE = "candidate_catalog_v1"
NATIVE_BACKFILL_PROFILE = "native_backfill_v1"
MARKET_HEADER_PROFILE = "market_header_v1"
PRICING_SESSION_PROFILE = "pricing_sessions_v1"
PRICING_SESSION_V2_PROFILE = "pricing_sessions_v2"
CACHE_FIRST_BRIEF_PROFILE = "cache_first_v3"
PRICING_SESSION_PROFILES = (
    PRICING_SESSION_PROFILE,
    PRICING_SESSION_V2_PROFILE,
    CACHE_FIRST_BRIEF_PROFILE,
)
MARKET_HEADER_PROFILES = (MARKET_HEADER_PROFILE, *PRICING_SESSION_PROFILES)
NATIVE_HISTORY_PROFILES = (NATIVE_BACKFILL_PROFILE, *MARKET_HEADER_PROFILES)
BRIEF_PROFILES = (
    VOLATILITY_PROFILE,
    TIME_MAP_PROFILE,
    STRUCTURE_CONTEXT_PROFILE,
    CANDIDATE_CATALOG_PROFILE,
    NATIVE_BACKFILL_PROFILE,
    *MARKET_HEADER_PROFILES,
)
VOLATILITY_SAMPLES = 20
VOLATILITY_LOOKBACK_DAYS = 35


def quantize_ratio(value):
    """Quantize a dimensionless derived ratio to 4 decimal places (Decimal('0.0001')).

    Real prices, OHLC, ticks, CE, and point deltas must never pass through this helper.
    """
    if value is None:
        return None
    if isinstance(value, Fraction):
        decimal_value = Decimal(value.numerator) / Decimal(value.denominator)
    elif isinstance(value, Decimal):
        decimal_value = value
    elif isinstance(value, str):
        if "/" in value:
            frac = Fraction(value)
            decimal_value = Decimal(frac.numerator) / Decimal(frac.denominator)
        else:
            decimal_value = Decimal(value)
    else:
        decimal_value = Decimal(value)
    quantized = decimal_value.quantize(RATIO_QUANTUM)
    text = format(quantized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def volatility_environment(
    rows, frames, background, market, asof, sessions, *, calendar_days=None, quantize_ratios=False
):
    """Compare complete external bars. An unavailable window contributes no value."""
    count = VOLATILITY_SAMPLES
    day = datetime.fromtimestamp(asof / 1000, NY).date()
    if asof >= ny_at(day, 18):
        day += timedelta(days=1)
    start = ny_at(day - timedelta(days=1), 18)
    end = min(ny_at(day, 17), asof // MINUTE * MINUTE)
    today = external_window(rows, start, end, asof, sessions, calendar_days=calendar_days)
    daily = background["globex_day"]
    previous_days = tuple(row for row in daily if row.end <= start)[-count:]
    sources = {}

    def measure(kind, frame, current, baseline):
        samples = [row.h - row.l for row in baseline]
        width = current.h - current.l if current is not None else None
        sources.update((row.id, row) for row in baseline)
        if current is not None:
            sources[current.id] = current
        value = {
            "id": f"{kind}:{market}:{frame}:{asof}",
            "kind": kind,
            "frame": frame,
            "known": asof,
            "reference": current.id if current is not None else None,
            "bars": [row.id for row in baseline],
            "sample_count": len(samples),
            "required_samples": count,
            "range_points": str(width) if width is not None else None,
        }
        if current is not None:
            value["through"] = current.end
        if kind == "daily_range_used":
            mean = sum(samples, Decimal(0)) / count if len(samples) == count else None
            ratio = Fraction(width) / Fraction(mean) if width is not None and mean else None
            return value | {
                "mean_range_points": str(mean) if mean is not None else None,
                "range_used": (
                    quantize_ratio(ratio) if quantize_ratios else str(ratio)
                )
                if ratio is not None
                else None,
            }
        pct = (
            Fraction(sum(sample <= width for sample in samples), count)
            if width is not None and len(samples) == count
            else None
        )
        return value | {
            "range_percentile": (quantize_ratio(pct) if quantize_ratios else str(pct))
            if pct is not None
            else None,
        }

    values = [measure("daily_range_used", "ny_globex_day", today, previous_days)]
    for frame, group in (
        *((str(size), frames[size]) for size in (5, 15, 60)),
        ("ny_4h", background["4h"]),
        ("ny_globex_day", daily),
    ):
        values.append(
            measure("range_percentile", frame, group[-1] if group else None, group[-count - 1 : -1])
        )
    return values, tuple(sources.values())


def segments(bars, asof, *, scheduled_adjacent=None):
    rows = sorted((row for row in bars if row.known <= asof), key=lambda row: row.start)
    run = []
    for row in rows:
        if run and (
            (
                not scheduled_adjacent(run[-1], row)
                if scheduled_adjacent is not None
                else run[-1].end != row.start
            )
            or run[-1].contract != row.contract
            or run[-1].market != row.market
        ):
            yield run
            run = []
        run.append(row)
    if run:
        yield run


def measured(kind, low, high, source, *, parents=(), identity=None, **values):
    source = sorted({row.id: row for row in source}.values(), key=lambda row: row.start)
    last = source[-1]
    return {
        "id": identity or f"{kind}:{':'.join(parents)}:{last.id}",
        "kind": kind,
        "low": str(low),
        "high": str(high),
        "formed": last.end,
        "confirmed": last.end,
        "known": max(row.known for row in source),
        "bars": [row.id for row in source],
        "parents": list(parents),
        **values,
    }


def later_rows(rows, reference):
    return [
        row
        for row in rows
        if row.start >= reference["confirmed"] and row.known >= reference["known"]
    ]


def range_interactions(rows, candidate, *, quantize_ratios=False):
    path = later_rows(rows, candidate)
    low, high = Decimal(candidate["low"]), Decimal(candidate["high"])
    midpoint = (low + high) / 2
    predicates = {
        "first_overlap": lambda row: row.l <= high and row.h >= low,
        "first_midpoint": lambda row: row.l <= midpoint <= row.h,
        "first_above": lambda row: row.h > high,
        "first_below": lambda row: row.l < low,
        "first_close_above": lambda row: row.c > high,
        "first_close_below": lambda row: row.c < low,
    }
    result = {
        key: next((row.id for row in path if predicate(row)), None)
        for key, predicate in predicates.items()
    }
    result.update(
        through=path[-1].end if path else candidate["confirmed"],
        observed_at=max([candidate["known"], *(row.known for row in path)]),
    )
    if high > low:
        pen_above = max(
            [Decimal(0), *(min(Decimal(1), (high - row.l) / (high - low)) for row in path)]
        )
        pen_below = max(
            [Decimal(0), *(min(Decimal(1), (row.h - low) / (high - low)) for row in path)]
        )
        fmt = quantize_ratio if quantize_ratios else str
        result["max_penetration_from_above"] = fmt(pen_above)
        result["max_penetration_from_below"] = fmt(pen_below)
    return result


def pivot_interactions(rows, pivot, reclaim_bars):
    high = pivot["kind"] == "local_high"
    level = Decimal(pivot["high"])
    path = later_rows(rows, pivot)
    close = next((row for row in path if (row.c > level if high else row.c < level)), None)
    if close is not None:
        used = [row for row in rows if row.id in pivot["bars"]] + [
            row for row in path if row.end <= close.end
        ]
        yield measured(
            "close_over_high" if high else "close_under_low",
            level,
            level,
            used,
            parents=(pivot["id"],),
            close_excess_points=str(abs(close.c - level)),
        )
    anchor = [row for row in rows if row.id in pivot["bars"]]
    for index, row in enumerate(path):
        previous = path[index - 1] if index else anchor[-1]
        started = (
            previous.c <= level and row.h > level if high else previous.c >= level and row.l < level
        )
        if not started:
            continue
        attempted = path[index : index + reclaim_bars]
        returned = next(
            (bar for bar in attempted if (bar.c <= level if high else bar.c >= level)), None
        )
        if returned is not None:
            used = [bar for bar in attempted if bar.end <= returned.end]
            overshoot = (
                max(bar.h for bar in used) - level if high else level - min(bar.l for bar in used)
            )
            yield measured(
                "cross_above_reclaim" if high else "cross_below_reclaim",
                level,
                level,
                [*anchor, previous, *used],
                parents=(pivot["id"],),
                n=reclaim_bars,
                elapsed_bars=len(used),
                overshoot_points=str(overshoot),
            )


def candidate_catalog(
    bars,
    asof,
    *,
    k=2,
    tolerance=Decimal(0),
    reclaim_bars=3,
    scheduled_adjacent=None,
    quantize_ratios=False,
):
    if (
        not tolerance.is_finite()
        or tolerance < 0
        or type(reclaim_bars) is not int
        or not 1 <= reclaim_bars <= 10
    ):
        raise ValueError("invalid declared geometric parameters")
    result = []
    for rows in segments(bars, asof, scheduled_adjacent=scheduled_adjacent):
        first_result = len(result)
        basic = list(geometry(rows, asof, k, scheduled_adjacent=scheduled_adjacent))
        result.extend(basic)
        gaps = [row for row in basic if row["kind"].startswith("gap_")]
        pivots = [row for row in basic if row["kind"].startswith("local_")]
        by_id = {row.id: row for row in rows}
        for left, right in combinations(gaps, 2):
            low = max(Decimal(left["low"]), Decimal(right["low"]))
            high = min(Decimal(left["high"]), Decimal(right["high"]))
            if left["kind"] != right["kind"] and low < high:
                ids = set(left["bars"]) | set(right["bars"])
                used = [row for row in rows if row.id in ids]
                result.append(
                    measured("gap_overlap", low, high, used, parents=(left["id"], right["id"]))
                )
        for left, right in combinations(pivots, 2):
            if left["kind"] != right["kind"]:
                continue
            a, b = Decimal(left["low"]), Decimal(right["low"])
            if abs(a - b) <= tolerance:
                ids = set(left["bars"]) | set(right["bars"])
                result.append(
                    measured(
                        "equal_highs" if left["kind"] == "local_high" else "equal_lows",
                        min(a, b),
                        max(a, b),
                        [row for row in rows if row.id in ids],
                        parents=(left["id"], right["id"]),
                        k=k,
                        tolerance_points=str(tolerance),
                    )
                )
        for pivot in pivots:
            result.extend(pivot_interactions(rows, pivot, reclaim_bars))
        for side, extreme in (
            ("low", min(rows, key=lambda row: (row.l, -row.end))),
            ("high", max(rows, key=lambda row: (row.h, row.end))),
        ):
            opposite = "local_high" if side == "low" else "local_low"
            before = [
                row
                for row in pivots
                if row["kind"] == opposite
                and row["formed"] < extreme.end
                and row["known"] <= extreme.known
            ]
            if before:
                pivot = max(before, key=lambda row: row["formed"])
                used = [by_id[key] for key in pivot["bars"]] + [extreme]
                result.append(
                    measured(
                        "pivot_before_window_" + side,
                        Decimal(pivot["low"]),
                        Decimal(pivot["high"]),
                        used,
                        parents=(pivot["id"],),
                        window_start=rows[0].start,
                        identity=f"pivot_before_{side}:{rows[0].id}:{extreme.id}:{pivot['id']}",
                    )
                )
        for first, last in combinations(pivots, 2):
            if first["kind"] != last["kind"] or first["formed"] >= last["formed"]:
                continue
            between = [
                p
                for p in pivots
                if p["kind"] != first["kind"] and first["formed"] < p["formed"] < last["formed"]
            ]
            if not between:
                continue
            middle = max(between, key=lambda row: row["formed"])
            upward = first["kind"] == "local_low"
            level = Decimal(middle["low"])
            crossed = next(
                (
                    row
                    for row in later_rows(rows, last)
                    if row.known >= middle["known"] and (row.c > level if upward else row.c < level)
                ),
                None,
            )
            if crossed is not None:
                used = [row for row in rows if first["formed"] <= row.end <= crossed.end]
                delta = Decimal(last["low"]) - Decimal(first["low"])
                result.append(
                    measured(
                        "low_high_low_close_over" if upward else "high_low_high_close_under",
                        level,
                        level,
                        used,
                        parents=(first["id"], middle["id"], last["id"]),
                        second_extreme_delta_points=str(delta),
                        second_is_beyond_first=delta < 0 if upward else delta > 0,
                    )
                )
        active = []
        direction = 0
        for row in rows:
            sign = (row.c > row.o) - (row.c < row.o)
            if active and sign != direction:
                result.append(
                    measured(
                        "completed_same_direction_open",
                        active[0].o,
                        active[0].o,
                        [*active, row],
                        identity=f"sequence_open:{active[0].id}:{row.id}",
                        direction="up" if direction > 0 else "down",
                        sequence_bars=len(active),
                    )
                )
                active = []
            if sign:
                active.append(row)
            direction = sign
        for candidate in result[first_result:]:
            candidate.update(range_interactions(rows, candidate, quantize_ratios=quantize_ratios))
    return sorted(result, key=lambda row: (row["known"], row["id"]))


def displacement(bars, asof, baseline=20, *, quantize_ratios=False):
    result = []
    fmt = quantize_ratio if quantize_ratios else str
    for rows in segments(bars, asof):
        run, prior_sign = 0, 0
        for index, row in enumerate(rows):
            sign = (row.c > row.o) - (row.c < row.o)
            run = run + 1 if sign and sign == prior_sign else int(bool(sign))
            prior_sign = sign
            window = rows[max(0, index - baseline) : index]
            reference = (
                median([bar.h - bar.l for bar in window]) if len(window) == baseline else None
            )
            spread = row.h - row.l
            result.append(
                measured(
                    "bar_displacement",
                    row.l,
                    row.h,
                    [*window, row],
                    body_points=str(abs(row.c - row.o)),
                    range_points=str(spread),
                    body_to_range=fmt(abs(row.c - row.o) / spread) if spread else None,
                    range_to_previous_median=fmt(spread / reference) if reference else None,
                    baseline_bars=baseline,
                    baseline_available=len(window) == baseline,
                    baseline_zero_range=reference == 0 if reference is not None else None,
                    consecutive_body_bars=run,
                )
            )
    return result


def range_coordinate(reference, current, *, quantize_ratios=False):
    low = Decimal(reference.get("l", reference.get("low")))
    high = Decimal(reference.get("h", reference.get("high")))
    width = high - low
    fmt = quantize_ratio if quantize_ratios else str
    return {
        "id": f"range_coordinate:{reference['id']}:{current.id}",
        "kind": "range_coordinate",
        "low": str(low),
        "high": str(high),
        "midpoint": str((low + high) / 2),
        "quarter": str(low + width / 4),
        "three_quarter": str(low + width * 3 / 4),
        "current_price": str(current.c),
        "coordinate_low_to_high": fmt((current.c - low) / width) if width else None,
        "known": max(reference["known"], current.known),
        "bars": [current.id],
        "parents": [reference["id"]],
        "orientation": "low_to_high",
    }


def compare_reference(
    rows,
    reference,
    side,
    baseline,
    asof,
    sessions,
    *,
    contract,
    latest_contract,
    point=None,
    comparable_at=None,
    calendar_days=None,
    quantize_ratios=False,
):
    """One market's observed crossing of an already known, fixed reference."""
    level = Decimal(reference.get("h" if side == "high" else "l", reference.get(side)))
    start_clock = reference["known"] if comparable_at is None else comparable_at
    start = (start_clock + MINUTE - 1) // MINUTE * MINUTE
    path = sorted((row for row in rows if row.start >= start), key=lambda row: row.start)
    boundary = next((index for index, row in enumerate(path) if row.contract != contract), None)
    rolled = boundary is not None or (latest_contract is not None and latest_contract != contract)
    if boundary is not None:
        path = path[:boundary]
    coverage = window_coverage(path, start, asof, asof, sessions, calendar_days=calendar_days)
    if rolled:
        coverage["status"] = "conflicting_or_roll"
        coverage["contract_roll"] = True
    cross = next(
        (row for row in path if (row.h > level if side == "high" else row.l < level)), None
    )
    typical = median([row.h - row.l for row in baseline[-20:]]) if len(baseline) >= 20 else None
    current = path[-1] if path and not rolled else None
    fmt = quantize_ratio if quantize_ratios else str
    result = {
        "id": f"reference_cross_{side}:{reference['id']}:{asof}",
        "kind": "reference_cross_" + side,
        "low": str(level),
        "high": str(level),
        "known": max(
            [
                reference["known"],
                *(row.known for row in path),
                *(row.known for row in baseline[-20:]),
            ]
        ),
        "parents": [reference["id"]],
        "bars": [row.id for row in baseline[-20:]],
        "first_cross": cross.id if cross else None,
        "crossing_observed": cross is not None,
        "absence_known": coverage["status"] == "complete",
        "coverage": coverage,
        "distance_points": str(current.c - level) if current else None,
        "normalization_range_points": str(typical) if typical else None,
        "distance_in_ranges": fmt((current.c - level) / typical) if current and typical else None,
    }
    if rolled:
        result["known"] = asof
    if point is not None or comparable_at is not None:
        close_count = sum(row.c > level if side == "high" else row.c < level for row in path)
        overshoot = abs((cross.h if side == "high" else cross.l) - level) if cross else None
        result.update(
            observed_close_cross_count=close_count,
            close_cross_count=close_count if result["absence_known"] else None,
            first_cross_known=cross.known if cross else None,
            crossing_distance_points=str(overshoot) if overshoot is not None else None,
            crossing_distance_in_ranges=fmt(overshoot / typical)
            if overshoot is not None and typical and not rolled
            else None,
        )
    if point is not None:
        result["point"] = point["id"]
    if comparable_at is not None:
        result.update(known=asof, comparison_start=start, through=asof // MINUTE * MINUTE)
    return result

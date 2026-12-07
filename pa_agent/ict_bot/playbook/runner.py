"""Independent local Paper and replay entry point for the 15m ICT playbook."""

import argparse
import hashlib
import hmac
import json
import sqlite3
import time
from bisect import bisect_left, bisect_right
from contextlib import closing
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from urllib.request import Request, urlopen

from .candidate_archive import candidate_archive
from .market_header import brief_header, cost_context, data_health
from .measurements import (
    BRIEF_PROFILES,
    CACHE_FIRST_BRIEF_PROFILE,
    CANDIDATE_CATALOG_PROFILE,
    DELTA_FIELDS,
    ID_FIELDS,
    ID_LIST_FIELDS,
    MARKET_HEADER_PROFILES,
    NATIVE_HISTORY_PROFILES,
    POLICY,
    PRICE_FIELDS,
    PRICING_SESSION_PROFILE,
    PRICING_SESSION_PROFILES,
    STRUCTURE_CONTEXT_PROFILE,
    TIME_FIELDS,
    TIME_MAP_PROFILE,
    VOLATILITY_LOOKBACK_DAYS,
    VOLATILITY_SAMPLES,
    candidate_catalog,
    compare_reference,
    displacement,
    range_coordinate,
    volatility_environment,
)
from .playbook_market import (
    MINUTE,
    NATIVE,
    NATIVE_BACKFILL_INTERVALS,
    NY,
    PUBLIC_CANDLE_LIMIT,
    XYZ,
    Bar,
    aggregate,
    calendar_known,
    candle_snapshot,
    complete_window,
    external_window,
    ny_at,
    ny_background,
    ny_windows,
    window_coverage,
)
from .playbook_paper import Paper, Quote, Script, admit, validate_cost_model
from .pricing_session import internal_context, nonexternal_xyz_mode
from .scenarios import frozen_facts, validate_scenario
from .structure_context import paired_structure, range_context, scheduled_4h_pivots
from .time_map import extract_opening_gaps, teaching_windows, time_references

VERSION = "ict_playbook_paper_v1"
MODEL_CONTRACT = """Use only this frozen brief and the complete named setup.
The 15m structure and its failure anchor are your judgment. The 5m facts refine
timing. A gap, a local extremum, or pair disagreement is a measurement.
Use calendar_background for New York external-session 4h and daily context.
venue_native_background and internal_path retain their separate source clocks.
Coverage counts describe available external minutes. Missing data is unknown.
Record a competing explanation in thesis. Use observe with a precise watch
while important confirmation is outstanding. On a new snapshot reassess
the thesis. For approved provide direction, exact entry and stop, one to three
ordered targets with fractions of initial quantity, and a 15m structure_ref.
Use no_trade for a reasoned decision to stand aside. Cite only supplied IDs.
Copy the snapshot digest. Use an explicit expiry. Runtime failures are recorded
by the host outside this schema. Never calculate quantity or control risk.
For future confirmations use mode=armed with one to three mutually exclusive
scenarios. Explain all five process steps: htf_dol, poi, toi, smt,
displacement_csd. Met steps cite supplied facts; failed steps cannot arm.
Every pending step needs an explicit trigger predicate. Predicate all evaluates
left to right. Bind excursion_reclaim, then use that variable for pair tests,
pre-extreme swings, and gap formation. No bindings inside any/not. Unknown
coverage remains unknown even under not. At most twelve predicate nodes.
Prices use exactly one positive value, frozen ref, or earlier variable plus
an explicit signed offset_ticks. For bar refs use o/h/l/c or low/high/midpoint;
events expose extreme, and gaps near/ce/far. All time values use brief clocks.
arm_start must be at or after delivery; leave time for the reply (up to 120s).
arm_end cannot exceed expires or the session time exit. Grade A+/A/B means
1.0/0.75/0.5 of the frozen base risk; never estimate quantity.
The supported handbook setup is PB-REV-AM. Use confirm_by_llm only when a
final interpretation cannot be declared in advance. Confirmation answers only
approve the exact supplied prices/management/grade or no_trade; no new scenario.
Optional management uses when=target_filled (one-based target_number),
price_beyond (level plus side), or time (at in the same clock domain). Actions
are move_stop (one explicit stop or to_entry), exit_all, cancel (pending only).
The optional review action requests one bounded position-management call after
target_filled, price_beyond, time, or opposite_swing_close (fixed 5m, k=2).
It cannot modify orders itself. Use price_beyond with an explicit threshold
for an approach to a model-selected DOL; code never labels DOL or sets distance.
Stops only tighten; no adds. Scenarios may use prior event price bindings;
direct approved rules require literal bound prices.
"""


def episode_identity(manifest):
    # Observation inputs and the current report clock may grow during the episode.
    policy = {
        key: value
        for key, value in manifest.items()
        if key
        not in (
            "quotes",
            "until",
            "risk_history",
            "risk_stop",
            "economic_snapshots",
            "entry_controls",
        )
    }
    files = (
        Path(__file__).with_name(name)
        for name in (
            "runner.py",
            "playbook_market.py",
            "measurements.py",
            "calendar.py",
            "economic.py",
            "nyfed_calendar.py",
            "playbook_paper.py",
            "host.py",
            "cost.py",
            "supervisor.py",
            "scenarios.py",
            "scenario_engine.py",
            "compact.py",
            "management.py",
            "replay_management.py",
            "time_map.py",
            "structure_context.py",
            "candidate_archive.py",
            "native_backfill.py",
            "market_header.py",
            "pricing_session.py",
        )
    )
    source = {file.name: hashlib.sha256(file.read_bytes()).hexdigest() for file in files}
    return digest({"version": VERSION, "policy": policy, "source": source})


def canonical(value):
    return json.dumps(value, default=str, sort_keys=True, separators=(",", ":"), allow_nan=False)


def transport_json(value):
    """Readable UTF-8 delivery. Historical identity serialization remains unchanged."""
    return json.dumps(
        value,
        default=str,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        ensure_ascii=False,
    )


def ordered_transport_json(value):
    """Cache-First UTF-8 JSON preserving explicit insertion order (no top-level sort_keys)."""
    return json.dumps(
        value,
        default=str,
        sort_keys=False,
        separators=(",", ":"),
        allow_nan=False,
        ensure_ascii=False,
    )


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def clock():
    return time.time_ns() // 1_000_000


def public_info(payload):
    request = Request(
        "https://api.hyperliquid.xyz/info",
        canonical(payload).encode(),
        {"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=15) as response:
        return json.load(response, parse_float=Decimal)


def collect_xyz(start=None, *, accept=None):
    """Persist each accepted market independently and revisit the recent gap window."""
    result = []
    for market in XYZ:
        requested = clock()
        payload = public_info(
            {
                "type": "candleSnapshot",
                "req": {
                    "coin": market,
                    "interval": "1m",
                    "startTime": max(0, (start or 0) - 15 * MINUTE, requested - 5000 * MINUTE),
                    "endTime": requested,
                },
            }
        )
        rows = candle_snapshot(payload, market, requested, clock())
        result.extend(rows if accept is None else accept(rows))
    return result


def collect_xyz_background():
    """Venue-native reference bars, separate from session-aligned 1m facts."""
    result = []
    for market in XYZ:
        for interval, count in (("4h", 36), ("1d", 25)):
            requested = clock()
            payload = public_info(
                {
                    "type": "candleSnapshot",
                    "req": {
                        "coin": market,
                        "interval": interval,
                        "startTime": requested - count * NATIVE[interval],
                        "endTime": requested,
                    },
                }
            )
            result.extend(candle_snapshot(payload, market, requested, clock(), interval))
    return result


def collect_xyz_native(market, interval, previous_end=None):
    if market not in XYZ or interval not in NATIVE_BACKFILL_INTERVALS:
        raise ValueError("unsupported native backfill route")
    requested = clock()
    width = NATIVE[interval]
    start = max(0, (requested // width - PUBLIC_CANDLE_LIMIT) * width)
    if previous_end is not None:
        start = max(start, previous_end - 2 * width)
    payload = public_info(
        {
            "type": "candleSnapshot",
            "req": {"coin": market, "interval": interval, "startTime": start, "endTime": requested},
        }
    )
    rows = candle_snapshot(payload, market, requested, clock(), interval)
    if (
        not rows
        or len(rows) > PUBLIC_CANDLE_LIMIT
        or len({row.id for row in rows}) != len(rows)
        or any(row.start < start or row.start % width for row in rows)
    ):
        raise ValueError("native backfill returned no valid unique closed history")
    return rows


def load_history(path, market, contract, delay_ms):
    """Read Databento CSV for one explicitly mapped, unadjusted contract."""
    import csv

    if market not in ("CME:NQ", "CME:ES") or type(delay_ms) is not int or delay_ms < 0:
        raise ValueError("invalid replay instrument or delay")
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["symbol"] != contract:
                raise ValueError("unexpected contract in historical file")
            stamp = datetime.fromisoformat(row["ts_event"])
            if stamp.tzinfo is None:
                raise ValueError("historical timestamp needs UTC offset")
            start = int(stamp.timestamp() * 1000)
            end = start + MINUTE
            yield Bar(
                market,
                start,
                end,
                end + delay_ms,
                row["open"],
                row["high"],
                row["low"],
                row["close"],
                contract,
                row.get("volume") or None,
            )


def save_bars(path, bars):
    """Preserve first observation time and fail on a conflicting closed candle."""
    accepted = []
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS bars (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        for bar in bars:
            payload = asdict(bar)
            old = db.execute("SELECT payload FROM bars WHERE id=?", (bar.id,)).fetchone()
            if old:
                observed = Bar(**json.loads(old[0]))
                comparison = payload | {"volume": None} if observed.volume is None else payload
                if asdict(observed) | {"known": bar.known} != comparison:
                    raise ValueError(f"conflicting closed candle: {bar.id}")
                accepted.append(observed)
            else:
                db.execute("INSERT INTO bars VALUES (?, ?)", (bar.id, canonical(payload)))
                accepted.append(bar)
    return accepted


def recent_archive(path, now, *, brief_profile=None, native_only=False):
    """Warm a new forward session using originally observed same-source bars."""
    if not path.is_file():
        return ()
    minute_days = VOLATILITY_LOOKBACK_DAYS if brief_profile in BRIEF_PROFILES else 8
    widths = {
        MINUTE: minute_days * 1440 * MINUTE,
        NATIVE["4h"]: 35 * 1440 * MINUTE,
        NATIVE["1d"]: 35 * 1440 * MINUTE,
    }
    if brief_profile in NATIVE_HISTORY_PROFILES:
        if native_only:
            widths = {}
        widths.update(
            {NATIVE[key]: PUBLIC_CANDLE_LIMIT * NATIVE[key] for key in NATIVE_BACKFILL_INTERVALS}
        )
    elif native_only:
        return ()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='bars'"
        ).fetchone():
            return ()
        rows = db.execute(
            "WITH scope(width, earliest) AS (VALUES " + ",".join("(?,?)" for _ in widths) + ") "
            "SELECT payload FROM bars JOIN scope ON "
            "json_extract(payload,'$.end') - json_extract(payload,'$.start')=scope.width "
            "WHERE json_extract(payload,'$.known')<=? AND json_extract(payload,'$.end')>=scope.earliest",
            (*[value for width, age in widths.items() for value in (width, now - age)], now),
        )
        return tuple(Bar(**json.loads(row[0])) for row in rows)


def episode_brief(bars, manifest, asof, *, identity=None):
    from .economic import calendar_at, validate_observations

    observations = manifest.get("economic_snapshots", ())
    validate_observations(observations, policy=manifest.get("economic_policy"))
    calendar = calendar_at(observations, asof)
    historical = tuple(manifest["markets"]) != XYZ
    economic_basis = (
        "observed"
        if calendar and calendar["ready"]
        else "historical_schedule"
        if historical and "economic_events" in manifest
        else "unavailable"
    )
    if calendar and manifest.get("economic_policy") == "issuer_or_nyfed_v1":
        if not calendar["ready"] or asof >= calendar["expires"]:
            economic_basis = "unavailable"
        elif any(
            source.get("method") == "official_relay_download" for source in calendar["sources"]
        ):
            economic_basis = "observed_official_relay"
    result = brief(
        bars,
        tuple(manifest["markets"]),
        asof,
        manifest["sessions"],
        identity or episode_identity(manifest),
        economic_events=[
            *manifest.get("economic_events", ()),
            *(calendar["events"] if calendar else ()),
        ],
        brief_profile=manifest.get("brief_profile"),
        observations={
            "quotes": manifest.get("quotes", ()),
            "entry_controls": manifest.get("entry_controls", ()),
            "cost_model": manifest.get("cost_model"),
            "economic_basis": economic_basis,
            "pricing_calendar_days": manifest.get("pricing_calendar_days", {}),
        },
    )
    if "entry_policy" in manifest:
        result["entry_policy"] = manifest["entry_policy"]
        result["snapshot"] = digest(
            {key: value for key, value in result.items() if key != "snapshot"}
        )
    return result


def brief(
    bars,
    markets,
    asof,
    sessions,
    identity,
    *,
    economic_events=(),
    brief_profile=None,
    observations=None,
):
    """Build a bounded projection over complete bars in explicit venue sessions."""
    if brief_profile is not None and brief_profile not in BRIEF_PROFILES:
        raise ValueError("unknown Brief profile")
    quantize_ratios = brief_profile == CACHE_FIRST_BRIEF_PROFILE
    market_header = brief_profile in MARKET_HEADER_PROFILES
    pricing = brief_profile in PRICING_SESSION_PROFILES
    xyz_pricing = pricing and tuple(markets) == XYZ
    day_modes = (observations or {}).get("pricing_calendar_days", {})
    calendar_days = frozenset(day_modes) if xyz_pricing else None
    native_backfill = brief_profile in NATIVE_HISTORY_PROFILES
    full_catalogue = native_backfill or brief_profile == CANDIDATE_CATALOG_PROFILE
    structure_context = full_catalogue or brief_profile == STRUCTURE_CONTEXT_PROFILE
    time_map = structure_context or brief_profile == TIME_MAP_PROFILE
    if (
        type(asof) is not int
        or asof < 0
        or not sessions
        or any(type(a) is not int or type(b) is not int or a >= b for a, b in sessions)
        or any(a[1] > b[0] for a, b in pairwise(sessions))
    ):
        raise ValueError("brief requires an ordered, nonoverlapping external calendar")
    day = datetime.fromtimestamp(asof / 1000, NY).date()
    windows = teaching_windows(day, asof) if time_map else ny_windows(day)
    local = datetime.fromtimestamp(asof / 1000, NY)
    if any(a <= asof < b for a, b in sessions) and calendar_known(asof, asof + 1, calendar_days):
        session_mode = "external"
    elif xyz_pricing:
        session_mode = nonexternal_xyz_mode(asof, day_modes)
    elif pricing:
        session_mode = "outside_cme_session"
    elif (
        local.weekday() == 5
        or (local.weekday() == 6 and local.hour < 18)
        or (local.weekday() == 4 and local.hour >= 17)
    ):
        session_mode = "internal_weekend"
    elif local.hour == 17:
        session_mode = "internal_maintenance"
    else:
        session_mode = "internal_or_calendar_unverified"
    value = {
        "version": VERSION,
        "identity": identity,
        "asof": asof,
        "clock": day.isoformat(),
        "session_mode": session_mode,
        "ny_time": local.strftime("%H:%M"),
        "windows": windows,
        "markets": {},
        "pair": {},
        "venue_sessions": [span for span in sessions if span[0] <= asof],
    }
    if market_header:
        observations = observations or {}
        value["header"] = brief_header(
            markets, windows, asof, observations.get("economic_basis", "unavailable")
        )
    if economic_events or market_header:
        value["economic_events"] = [
            event
            for event in economic_events
            if event["known"] <= asof
            and datetime.fromtimestamp(event["scheduled"] / 1000, NY).date() == day
        ]
    session_starts = tuple(start for start, _end in sessions)

    def in_external_session(bar):
        # The input calendar is already ordered and nonoverlapping. A closed
        # minute belongs to the interval containing its start only when its
        # end also stays inside. Keep the complete calendar for all other facts.
        index = bisect_right(session_starts, bar.start) - 1
        return (
            index >= 0
            and bar.end <= sessions[index][1]
            and calendar_known(bar.start, bar.end, calendar_days)
        )

    market_paths = {}
    minute_paths = {market: ([], []) for market in markets}
    for bar in bars:
        if bar.market not in minute_paths or bar.end - bar.start != MINUTE or bar.known > asof:
            continue
        external, internal = minute_paths[bar.market]
        (external if in_external_session(bar) else internal).append(bar)

    for market in markets:
        rows, outside = minute_paths[market]
        rows.sort(key=lambda row: row.start)
        outside.sort(key=lambda row: row.start)
        starts = [row.start for row in rows]

        def window_rows(start, end, rows=rows, starts=starts):
            return rows[bisect_left(starts, start) : bisect_left(starts, end)]

        frames = {size: aggregate(rows, size, asof) for size in (5, 15, 60)}
        background = ny_background(
            rows,
            asof,
            sessions,
            daily_limit=(VOLATILITY_LOOKBACK_DAYS + 2)
            if full_catalogue
            else (VOLATILITY_SAMPLES + 1 if brief_profile else 20),
            include_evening=structure_context,
            four_hour_limit=(VOLATILITY_LOOKBACK_DAYS + 2) * 6 if full_catalogue else 32,
            calendar_days=calendar_days,
        )
        if full_catalogue:
            archived_candidates, archive_bars, archive_inventory = candidate_archive(
                frames,
                background,
                sessions,
                asof,
                include_current=market_header,
                calendar_days=calendar_days,
                quantize_ratios=quantize_ratios,
            )
            background["4h"] = background["4h"][-32:]
        if brief_profile:
            volatility, volatility_sources = volatility_environment(
                rows,
                frames,
                background,
                market,
                asof,
                sessions,
                calendar_days=calendar_days,
                quantize_ratios=quantize_ratios,
            )
            background = background | {
                kind: background[kind][-20:] for kind in ("civil_day", "globex_day")
            }
        limits = {5: 24, 15: 48, 60: 48}
        value["markets"][market] = {
            "frames": {"1": [asdict(b) | {"id": b.id} for b in rows[-3:]]}
            | {
                str(size): [asdict(b) | {"id": b.id} for b in frame[-limits[size] :]]
                for size, frame in frames.items()
            },
            "candidates": [
                candidate | {"frame": frame}
                for frame, group in (
                    ("5", frames[5][-24:]),
                    ("15", frames[15][-48:]),
                    ("60", frames[60][-48:]),
                    ("ny_4h", background["4h"]),
                    ("ny_globex_day", background["globex_day"]),
                )
                for candidate in candidate_catalog(
                    group,
                    asof,
                    k=POLICY["pivot_k"],
                    tolerance=Decimal(POLICY["equal_tolerance_points"]),
                    reclaim_bars=POLICY["reclaim_bars"],
                    quantize_ratios=quantize_ratios,
                )
            ],
            "measurements": [
                value | {"frame": frame}
                for frame, group in (
                    ("5", frames[5][-24:]),
                    ("15", frames[15][-48:]),
                    ("60", frames[60][-48:]),
                    ("ny_4h", background["4h"]),
                    ("ny_globex_day", background["globex_day"]),
                )
                for value in displacement(
                    group, asof, POLICY["range_baseline_bars"], quantize_ratios=quantize_ratios
                )
            ],
            "geometry_policy": dict(POLICY),
            "levels": {
                name: (asdict(b) | {"id": b.id} if b else None)
                for name, (start, end) in windows.items()
                if end <= asof
                for b in [
                    external_window(
                        window_rows(start, end),
                        start,
                        end,
                        asof,
                        sessions,
                        calendar_days=calendar_days,
                    )
                ]
            },
            "calendar_background": {
                kind: [asdict(b) | {"id": b.id, "basis": f"ny_{kind}_external"} for b in group]
                for kind, group in background.items()
            },
            "reference_opens": {
                label: {
                    "id": f"open_{label}:{b.id}",
                    "low": str(b.o),
                    "high": str(b.o),
                    "known": b.known,
                    "start": b.start,
                    "end": b.end,
                    "bars": [b.id],
                    "source": "AF10-G11/AP02-K16",
                }
                for label, hour, minute in (
                    ("midnight", 0, 0),
                    ("07_00", 7, 0),
                    ("08_30", 8, 30),
                    ("09_30", 9, 30),
                    ("13_00", 13, 0),
                )
                for at in [ny_at(day, hour, minute)]
                for b in rows
                if b.start == at
            },
            "coverage": {
                name: window_coverage(
                    window_rows(start, end), start, end, asof, sessions, calendar_days=calendar_days
                )
                for name, (start, end) in windows.items()
            },
            "internal_path": [asdict(b) | {"id": b.id} for b in outside[-12:]],
            "completed_sessions": [
                asdict(b) | {"id": b.id}
                for start, end in [s for s in sessions if s[1] <= asof][-5:]
                if (b := complete_window(window_rows(start, end), start, end, asof)) is not None
            ],
            "venue_native_background": {
                interval: [
                    asdict(b)
                    | {"id": f"venue_native_{interval}:{b.id}" if full_catalogue else b.id}
                    for b in sorted(
                        (
                            b
                            for b in bars
                            if b.market == market
                            and b.end - b.start == NATIVE[interval]
                            and b.known <= asof
                        ),
                        key=lambda b: b.start,
                    )[-limit:]
                ]
                for interval, limit in (("4h", 32), ("1d", 20))
            },
        }
        if xyz_pricing:
            value["markets"][market].update(
                internal_context(
                    outside,
                    asof,
                    day_modes,
                    include_candidates=brief_profile == PRICING_SESSION_PROFILE,
                )
            )
            for group in value["markets"][market]["venue_native_background"].values():
                for record in group:
                    record["external_membership"] = (
                        "verified_entire_interval"
                        if calendar_known(record["start"], record["end"], calendar_days)
                        and any(a <= record["start"] < record["end"] <= b for a, b in sessions)
                        else "not_established"
                    )
        elif pricing:
            for record in value["markets"][market]["internal_path"]:
                record["pricing_mode"] = "outside_cme_session"
        if full_catalogue:
            value["markets"][market].update(
                archived_candidates=archived_candidates,
                archive_bars=archive_bars,
                archive_inventory=archive_inventory,
            )
        if market_header:
            value["markets"][market].update(
                data_health=data_health(
                    market, rows, asof, sessions, session_mode, calendar_days=calendar_days
                ),
                cost_context=cost_context(market, markets, asof, observations),
            )
        if native_backfill:
            current = value["markets"][market]
            current["venue_native_history"] = {}
            for interval, limit in (("15m", 24), ("1h", 48)):
                group = sorted(
                    (
                        row
                        for row in bars
                        if row.market == market
                        and row.known <= asof
                        and row.end - row.start == NATIVE[interval]
                    ),
                    key=lambda row: row.start,
                )[-PUBLIC_CANDLE_LIMIT:]
                history = [
                    row.to_record()
                    | {
                        "id": f"venue_native_{interval}:{row.id}",
                        "frame": f"venue_{interval}",
                        "external_membership": (
                            "verified_entire_interval"
                            if in_external_session(row)
                            else "not_established"
                        ),
                    }
                    for row in group
                ]
                current["venue_native_history"][interval] = history
                current["venue_native_background"][interval] = history[-limit:]
        if brief_profile:
            value["markets"][market].update(
                volatility=volatility,
                volatility_sources=[asdict(row) | {"id": row.id} for row in volatility_sources],
            )
        if time_map:
            current = value["markets"][market]
            opens, statuses, points, gaps, reference_source_ids = time_references(
                rows, current, windows, asof, market
            )
            opening_gaps, gap_statuses, gap_source_ids = extract_opening_gaps(
                rows, asof, market, sessions=sessions
            )
            statuses.extend(gap_statuses)
            reference_source_ids.update(gap_source_ids)
            current["reference_opens"].update(opens)
            current.update(
                reference_status=statuses,
                point_facts=points,
                weekend_gaps=gaps,
                opening_gaps=opening_gaps,
            )
        if structure_context:
            four_hour_run, scheduled_pivots = scheduled_4h_pivots(
                background["4h"], asof, sessions, calendar_days=calendar_days
            )
            data = value["markets"][market]
            data["candidates"].extend(scheduled_pivots)
            market_paths[market] = (
                rows,
                starts,
                frames[15],
                {
                    bar.id: bar
                    for group in (rows, *frames.values(), *background.values())
                    for bar in group
                },
            )
            value["markets"][market]["range_context"] = []
        if rows:
            latest = max(rows, key=lambda row: row.end)
            current = value["markets"][market]
            point_by_side = {
                (row["name"], row["side"]): row for row in current.get("point_facts", ())
            }
            current["coordinates"] = [
                range_coordinate(reference, latest, quantize_ratios=quantize_ratios)
                for reference in (
                    *(row for row in current["levels"].values() if row is not None),
                    *current["calendar_background"]["4h"][-1:],
                )
                if reference["contract"] == latest.contract
            ]
            current["reference_comparisons"] = [
                compare_reference(
                    rows[bisect_left(starts, reference["known"]) :],
                    reference,
                    side,
                    frames[15],
                    asof,
                    sessions,
                    point=point_by_side.get((name, side)),
                    calendar_days=calendar_days,
                    contract=reference["contract"],
                    latest_contract=latest.contract,
                    quantize_ratios=quantize_ratios,
                )
                | {"name": name}
                for name, reference in current["levels"].items()
                if reference is not None
                for side in ("high", "low")
            ]
            source_ids = {
                row["first_cross"] for row in current["reference_comparisons"] if row["first_cross"]
            }
            source_ids.update(
                identity for row in current["reference_opens"].values() for identity in row["bars"]
            )
            if time_map:
                source_ids.update(reference_source_ids)
            if structure_context:
                context = range_context(
                    rows,
                    windows,
                    frames,
                    four_hour_run,
                    current,
                    asof,
                    sessions,
                    latest,
                    calendar_days=calendar_days,
                )
                current["range_context"] = context
                current["coordinates"].extend(
                    range_coordinate(reference, latest, quantize_ratios=quantize_ratios)
                    for reference in context
                )
                source_ids.update(identity for row in context for identity in row.get("bars", ()))
            source_ids.update(row.id for row in rows[-120:])
            current["frames"]["1"] = [
                asdict(row) | {"id": row.id} for row in rows if row.id in source_ids
            ]
        else:
            value["markets"][market]["coordinates"] = []
            value["markets"][market]["reference_comparisons"] = []
    left, right = (value["markets"][market]["frames"]["15"] for market in markets)
    prior = {b["start"]: b for b in right}
    for a in left[-8:]:
        if (b := prior.get(a["start"])) is not None and a["end"] == b["end"]:
            value["pair"][str(a["start"])] = {
                "left": a["id"],
                "right": b["id"],
                "left_range": str(a["h"] - a["l"]),
                "right_range": str(b["h"] - b["l"]),
            }
    comparisons = [
        {
            (row["name"], row["kind"]): row
            for row in value["markets"][market]["reference_comparisons"]
        }
        for market in markets
    ]
    value["paired_references"] = [
        {
            "name": name,
            "kind": kind,
            "left": comparisons[0][(name, kind)]["id"],
            "right": comparisons[1][(name, kind)]["id"],
        }
        for name, kind in sorted(comparisons[0].keys() & comparisons[1].keys())
    ]
    if structure_context:
        value["paired_structure_markets"] = list(markets)
        value["paired_structure"] = paired_structure(
            markets,
            value["markets"],
            market_paths,
            asof,
            sessions,
            calendar_days=calendar_days,
            quantize_ratios=quantize_ratios,
        )
        for market, data in value["markets"].items():
            bars_by_id = market_paths[market][3]
            minutes = {row["id"]: row for row in data["frames"]["1"]}
            for fact in data["structure_comparisons"]:
                if (identity := fact["first_cross"]) and identity not in minutes:
                    minutes[identity] = asdict(bars_by_id[identity]) | {"id": identity}
            data["frames"]["1"] = sorted(minutes.values(), key=lambda row: row["start"])
    return value | {"snapshot": digest(value)}


def evidence(bars, market, minutes, start, end, asof, sessions):
    """Return a bounded exact window, pinned to the same observation clock."""
    if not 0 <= start < end <= asof or end - start > 24 * 60 * MINUTE:
        raise ValueError("evidence window outside bounds")
    rows = [
        b
        for b in bars
        if b.market == market
        and b.end - b.start == MINUTE
        and start <= b.start < end
        and b.end <= end
        and b.known <= asof
        and any(a <= b.start and b.end <= z for a, z in sessions)
    ]
    frame = (
        aggregate(rows, minutes, asof)
        if minutes != 1
        else tuple(sorted(rows, key=lambda b: b.start))
    )
    if len(frame) > 300:
        raise ValueError("request a smaller window")
    return [asdict(b) | {"id": b.id} for b in frame]


def read_fact_catalog(frozen, market, *, snapshot, fact_id=None, kind=None, frame=None):
    if (
        frozen.get("snapshot") != snapshot
        or snapshot != digest({key: value for key, value in frozen.items() if key != "snapshot"})
        or market not in frozen["markets"]
    ):
        raise ValueError("fact query differs from the frozen market or snapshot")
    data = frozen["markets"][market]
    groups = [
        *data["frames"].values(),
        data["candidates"],
        data.get("measurements", ()),
        data.get("coordinates", ()),
        data.get("reference_comparisons", ()),
        data.get("volatility", ()),
        data.get("volatility_sources", ()),
        data.get("reference_status", ()),
        data.get("point_facts", ()),
        data.get("weekend_gaps", ()),
        data.get("opening_gaps", ()),
        data.get("range_context", ()),
        data.get("structure_comparisons", ()),
        data.get("archived_candidates", ()),
        data.get("archive_bars", ()),
        data["levels"].values(),
        data.get("reference_opens", {}).values(),
        *data.get("calendar_background", {}).values(),
        data["completed_sessions"],
        *data["venue_native_background"].values(),
        *data.get("venue_native_history", {}).values(),
        (data.get("data_health"), data.get("cost_context")),
        data.get("internal_path", ()),
        data.get("internal_sources", ()),
        data.get("internal_candidates", ()),
    ]
    facts = {}
    for group in groups:
        for record in group:
            if record is None:
                continue
            if record["known"] > frozen["asof"]:
                raise ValueError("fact catalog contains evidence after its cutoff")
            if (
                (fact_id is not None and record["id"] != fact_id)
                or (kind is not None and record.get("kind") != kind)
                or (frame is not None and record.get("frame") != frame)
            ):
                continue
            prior = facts.get(record["id"], {})
            if any(prior[key] != value for key, value in record.items() if key in prior):
                raise ValueError("fact identity is ambiguous within the frozen snapshot")
            facts[record["id"]] = prior | record
    if len(facts) > 300:
        raise ValueError("narrow the fact query to at most 300 records")
    return {"snapshot": snapshot, "market": market, "facts": [facts[key] for key in sorted(facts)]}


def blind_brief(frozen, policy):
    """Mask the model view only. The fill engine always receives original prices."""
    base, secret = policy["clock_origin"], policy["secret"]
    offsets = {key: Decimal(value) for key, value in policy["price_offsets"].items()}
    scales = {key: Decimal(value) for key, value in policy.get("price_scales", {}).items()}
    ticks = {key: Decimal(value) for key, value in policy.get("price_ticks", {}).items()}
    if scales and (
        set(scales) != set(ticks)
        or set(scales) != set(frozen["markets"])
        or any(
            not scale.is_finite()
            or not Decimal("0.85") <= scale <= Decimal("1.15")
            or not ticks[key].is_finite()
            or ticks[key] <= 0
            or not offsets[key].is_finite()
            or offsets[key] % (ticks[key] * scale)
            for key, scale in scales.items()
        )
    ):
        raise ValueError("invalid scaled blind price grid")
    id_map = {}
    masked = {k: frozen[k] for k in ("version",)}
    masked["asof"] = frozen["asof"] - base
    if "session_mode" in frozen:
        masked["session_mode"] = frozen["session_mode"]
    if "entry_policy" in frozen:
        masked["entry_policy"] = frozen["entry_policy"]
    if "header" in frozen:
        masked["header"] = {
            key: frozen["header"][key]
            for key in ("markets", "active_session", "active_cycles", "economic_basis")
        }
        bounds = frozen["header"]["active_bounds"]
        masked["header"]["active_bounds"] = [value - base for value in bounds] if bounds else None
    masked["weekday"] = datetime.fromtimestamp(frozen["asof"] / 1000, NY).weekday()
    masked["ny_time"] = datetime.fromtimestamp(frozen["asof"] / 1000, NY).strftime("%H:%M")
    masked["windows"] = {k: [a - base, b - base] for k, (a, b) in frozen["windows"].items()}
    masked["venue_sessions"] = [[a - base, b - base] for a, b in frozen["venue_sessions"]]
    masked["markets"] = {}
    if "economic_events" in frozen:
        masked["economic_events"] = [
            {
                "kind": event["kind"],
                "ny_time": datetime.fromtimestamp(event["scheduled"] / 1000, NY).strftime("%H:%M"),
            }
            for event in frozen["economic_events"]
        ]
    if scales:
        masked["price_ticks"] = {key: str(ticks[key] * scale) for key, scale in scales.items()}

    def opaque(identity):
        masked_id = hmac.new(secret.encode(), identity.encode(), "sha256").hexdigest()
        id_map[masked_id] = identity
        return masked_id

    def transform(row, market):
        if row is None:
            return None
        value = {key: v for key, v in row.items() if key != "contract"}
        value["id"] = opaque(row["id"])
        for key in TIME_FIELDS:
            if row.get(key) is not None:
                value[key] = row[key] - base
        for key in PRICE_FIELDS:
            if key in row:
                price = Decimal(row[key])
                if (
                    scales
                    and key in ("o", "h", "l", "c", "low", "high", "current_price")
                    and price % ticks[market]
                ):
                    raise ValueError("historical price is outside the registered tick grid")
                shifted = price * scales.get(market, Decimal(1)) + offsets[market]
                if not shifted.is_finite() or shifted <= 0:
                    raise ValueError("blind transform yields an invalid price")
                value[key] = str(shifted)
        for key in DELTA_FIELDS:
            if key in row and row[key] is not None:
                value[key] = str(Decimal(row[key]) * scales.get(market, Decimal(1)))
        for key in ID_LIST_FIELDS:
            if key in row:
                value[key] = [opaque(identity) for identity in row[key]]
        for key in ID_FIELDS:
            if row.get(key):
                value[key] = opaque(row[key])
        return value

    for market, data in frozen["markets"].items():
        masked["markets"][market] = {
            "frames": {
                size: [transform(b, market) for b in frame]
                for size, frame in data["frames"].items()
            },
            "candidates": [transform(b, market) for b in data["candidates"]],
            "measurements": [transform(b, market) for b in data.get("measurements", ())],
            "coordinates": [transform(b, market) for b in data.get("coordinates", ())],
            "reference_comparisons": [
                transform(b, market) for b in data.get("reference_comparisons", ())
            ],
            "geometry_policy": {
                **data.get("geometry_policy", {}),
                "equal_tolerance_points": str(
                    Decimal(data.get("geometry_policy", {}).get("equal_tolerance_points", "0"))
                    * scales.get(market, Decimal(1))
                ),
            },
            "levels": {name: transform(b, market) for name, b in data["levels"].items()},
            "calendar_background": {
                kind: [transform(b, market) for b in rows]
                for kind, rows in data.get("calendar_background", {}).items()
            },
            "reference_opens": {
                name: transform(b, market) for name, b in data.get("reference_opens", {}).items()
            },
            "coverage": data.get("coverage", {}),
            "internal_path": [transform(b, market) for b in data.get("internal_path", ())],
            "completed_sessions": [transform(b, market) for b in data["completed_sessions"]],
            "venue_native_background": {
                interval: [transform(b, market) for b in rows]
                for interval, rows in data["venue_native_background"].items()
            },
        }
        if "volatility" in data:
            masked["markets"][market].update(
                volatility=[transform(row, market) for row in data["volatility"]],
                volatility_sources=[transform(row, market) for row in data["volatility_sources"]],
            )
        for key in (
            "reference_status",
            "point_facts",
            "weekend_gaps",
            "opening_gaps",
            "range_context",
            "structure_comparisons",
            "archived_candidates",
            "archive_bars",
            "internal_sources",
            "internal_candidates",
        ):
            if key in data:
                masked["markets"][market][key] = [transform(row, market) for row in data[key]]
        if "archive_inventory" in data:
            masked["markets"][market]["archive_inventory"] = [
                row | {key: row[key] - base for key in ("start", "end")}
                for row in data["archive_inventory"]
            ]
        if "internal_catalog" in data:
            masked["markets"][market]["internal_catalog"] = [
                row | {key: row[key] - base for key in ("start", "end")}
                for row in data["internal_catalog"]
            ]
        if "venue_native_history" in data:
            masked["markets"][market]["venue_native_history"] = {
                interval: [transform(row, market) for row in rows]
                for interval, rows in data["venue_native_history"].items()
            }
        if "data_health" in data:
            masked["markets"][market]["data_health"] = transform(data["data_health"], market)
            masked["markets"][market]["cost_context"] = transform(
                {
                    key: value
                    for key, value in data["cost_context"].items()
                    if key != "quote_sha256"
                },
                market,
            )
    masked["pair"] = {
        str(int(key) - base): {side: opaque(row[side]) for side in ("left", "right")}
        | {
            f"{side}_range": str(
                Decimal(row[f"{side}_range"]) * scales.get(row[side].split("/", 1)[0], Decimal(1))
            )
            for side in ("left", "right")
        }
        for key, row in frozen["pair"].items()
    }
    if "paired_references" in frozen:
        masked["paired_references"] = [
            row | {"left": opaque(row["left"]), "right": opaque(row["right"])}
            for row in frozen["paired_references"]
        ]
    if "paired_structure" in frozen:
        masked["paired_structure_markets"] = frozen["paired_structure_markets"]
        masked["paired_structure"] = [
            row
            | {key: opaque(row[key]) for key in ("left", "right")}
            | {key: row[key] - base for key in ("formed", "confirmed", "known")}
            for row in frozen["paired_structure"]
        ]
    return masked | {"snapshot": digest(masked)}, id_map


def unblind_script(response, frozen, policy, market):
    masked, id_map = blind_brief(frozen, policy)
    script = Script.model_validate(response)
    if script.snapshot != masked["snapshot"]:
        raise ValueError("blind decision snapshot mismatch")
    value = script.model_dump()
    value["snapshot"] = frozen["snapshot"]
    value["refs"] = [id_map[identity] for identity in script.refs]
    if script.structure_ref:
        value["structure_ref"] = id_map[script.structure_ref]
    value["expires"] += policy["clock_origin"]

    def original(price, price_market=market):
        own_scale = Decimal(policy.get("price_scales", {}).get(price_market, "1"))
        own_offset = Decimal(policy["price_offsets"][price_market])
        tick = policy.get("price_ticks", {}).get(price_market)
        if tick is not None and price % (Decimal(tick) * own_scale):
            raise ValueError("blind decision is outside the published tick grid")
        return (price - own_offset) / own_scale

    for key in ("entry", "stop", "watch", "invalidation"):
        if value[key] is not None:
            value[key] = original(value[key])
    value["targets"] = [
        target | {"price": original(target["price"])} for target in value["targets"]
    ]
    for scenario in value["scenarios"]:
        scenario["structure_ref"] = id_map[scenario["structure_ref"]]
        scenario["arm_start"] += policy["clock_origin"]
        scenario["arm_end"] += policy["clock_origin"]
        for step in scenario["process"]:
            step["refs"] = [id_map[identity] for identity in step["refs"]]

        def restore_prices(node, price_market=market):
            if isinstance(node, dict):
                price_market = node.get("market") or price_market
                if node.get("when") == "time" and node.get("at") is not None:
                    node["at"] += policy["clock_origin"]
                if node.get("ref") is not None:
                    node["ref"] = id_map[node["ref"]]
                if "offset_ticks" in node and node.get("value") is not None:
                    node["value"] = original(node["value"], price_market)
                for child in node.values():
                    restore_prices(child, price_market)
            elif isinstance(node, (list, tuple)):
                for child in node:
                    restore_prices(child, price_market)

        restore_prices(scenario)
    for rule in value["management"]:
        if rule["when"] == "time":
            rule["at"] += policy["clock_origin"]
        for field in ("level", "stop"):
            if rule[field] is not None:
                rule[field]["value"] = original(rule[field]["value"])
    return Script.model_validate(value)


def validate_frozen_script(script, frozen, primary_market, delivered):
    body = {key: value for key, value in frozen.items() if key != "snapshot"}
    if (
        script.snapshot != frozen.get("snapshot")
        or script.snapshot != digest(body)
        or not frozen["asof"] <= delivered < script.expires
    ):
        raise ValueError("decision snapshot mismatch or expired response")
    if script.refs:
        facts = frozen_facts(frozen)
        if any(ref not in facts or facts[ref]["known"] > frozen["asof"] for ref in script.refs):
            raise ValueError("decision cites unavailable evidence")
    if script.mode == "approved":
        structure = {b["id"] for b in frozen["markets"][primary_market]["frames"]["15"]}
        if script.structure_ref not in structure:
            raise ValueError("approved plan requires a primary-market 15m bar anchor")
    for scenario in script.scenarios:
        validate_scenario(scenario, frozen, primary_market, delivered, script.expires)


def run_episode(bars, manifest, decisions, *, counterfactual=False):
    """Replay explicitly delivered decisions through the same Paper policy."""
    if manifest.get("engine") == "scenario_v1":
        from .scenario_engine import run_scenarios

        return run_scenarios(bars, manifest, decisions, counterfactual=counterfactual)
    cost_model = validate_cost_model(manifest.get("cost_model"))
    markets = tuple(manifest["markets"])
    if markets not in (XYZ, ("CME:NQ", "CME:ES")):
        raise ValueError("unsupported paired market")
    sessions = tuple(tuple(item) for item in manifest["sessions"])
    if (
        not sessions
        or any(
            type(start) is not int or type(end) is not int or start >= end
            for start, end in sessions
        )
        or any(a[1] > b[0] for a, b in pairwise(sessions))
    ):
        raise ValueError("invalid venue calendar")
    flatten = manifest["flatten"]
    until = manifest["until"]
    risk_cash = Decimal(manifest["risk_cash"])
    max_loss_cash = Decimal(manifest["max_loss_cash"])
    if (
        type(flatten) is not int
        or flatten % MINUTE
        or not risk_cash.is_finite()
        or type(until) is not int
        or until < 0
        or not max_loss_cash.is_finite()
        or max_loss_cash < risk_cash
        or risk_cash <= 0
        or not any(a <= flatten < b for a, b in sessions)
    ):
        raise ValueError("invalid risk or flatten time")
    identity = episode_identity(manifest)
    primary = sorted(
        (b for b in bars if b.market == markets[0] and b.end - b.start == MINUTE),
        key=lambda b: b.start,
    )
    if len({b.start for b in primary}) != len(primary):
        raise ValueError("ambiguous primary path or contract mapping")
    quotes = sorted((Quote.model_validate(q) for q in manifest["quotes"]), key=lambda q: q.known)
    if len({(q.market, q.known) for q in quotes}) != len(quotes):
        raise ValueError("ambiguous cost inputs")
    if "blind" in manifest:
        tick_set = {q.tick for q in quotes if q.market == markets[0]}
        policy = manifest["blind"]
        offset = Decimal(policy["price_offsets"][markets[0]])
        if "price_scales" in policy:
            if tick_set - {Decimal(policy["price_ticks"][markets[0]])}:
                raise ValueError("blind source and execution cost tick grids differ")
        elif not offset.is_finite() or any(offset % tick for tick in tick_set):
            raise ValueError("execution-market blind offset must preserve the tick grid")
    trade = None
    watch = None
    outcomes = []
    events = []
    cursor = 0
    previous_delivery = -1

    def advance(until):
        nonlocal cursor, watch
        while cursor < len(primary) and primary[cursor].known <= until:
            b = primary[cursor]
            cursor += 1
            if trade is not None:
                trade.advance(b)
            if watch is not None:
                script, delivered = watch
                if b.known >= script.expires:
                    watch = None
                elif b.start >= delivered and b.l <= script.watch <= b.h:
                    events.append(
                        {
                            "event": "review_required",
                            "bar": b.id,
                            "known": b.known,
                            "bar_end": b.end,
                        }
                    )
                    watch = None

    for envelope in decisions:
        delivered, asof = envelope["delivered"], envelope["asof"]
        if any(type(t) is not int for t in (asof, delivered)) or not (
            0 <= asof <= delivered <= until and previous_delivery < delivered
        ):
            raise ValueError("invalid decision clock")
        previous_delivery = delivered
        advance(delivered)
        if envelope.get("failure"):
            events.append(
                {"event": "technical_failure", "at": delivered, "reason": envelope["failure"]}
            )
            continue
        frozen = (
            episode_brief(bars, manifest, asof, identity=identity)
            if manifest.get("brief_profile") in MARKET_HEADER_PROFILES
            else brief(
                bars,
                markets,
                asof,
                sessions,
                identity,
                brief_profile=manifest.get("brief_profile"),
                economic_events=manifest.get("economic_events", ()),
            )
        )
        if "blind" in manifest:
            if markets == XYZ:
                raise ValueError("blind inputs are only allowed on the historical route")
            script = unblind_script(envelope["script"], frozen, manifest["blind"], markets[0])
        else:
            script = Script.model_validate(envelope["script"])
        validate_frozen_script(script, frozen, markets[0], delivered)
        if script.mode == "armed" or script.management:
            raise ValueError("conditional scenarios require manifest engine=scenario_v1")
        events.append({"event": script.mode, "at": delivered, "snapshot": script.snapshot})
        watch = (script, delivered) if script.mode == "observe" else None
        if script.mode == "no_trade" and trade is not None and trade.status == "pending":
            # Closed bars known at delivery were processed first. A minute straddling
            # the cancellation has no observable fill/cancel ordering.
            trade.status = "unknown_path" if delivered >= trade.next_bar else "cancelled"
            trade.events.append(("withdraw_pending", delivered))
        if script.mode != "approved":
            continue
        if envelope.get("admission_failure"):
            events.append({"event": "rejected", "reason": envelope["admission_failure"]})
            continue
        if trade is not None and trade.status in ("pending", "open", "unknown_path"):
            events.append({"event": "rejected", "reason": "existing_exposure_or_unknown"})
            continue
        realized = sum(
            Decimal(row["modeled_net_cash"])
            for row in outcomes + ([trade.report()] if trade is not None else [])
            if row["status"] == "closed"
        )
        if realized - risk_cash < -max_loss_cash:
            events.append({"event": "rejected", "reason": "session_loss_budget"})
            continue
        start = (delivered // MINUTE + 1) * MINUTE
        if (
            start >= min(flatten, script.expires)
            or script.expires > flatten
            or not any(a <= asof <= delivered < start < flatten < b for a, b in sessions)
        ):
            events.append({"event": "rejected", "reason": "outside_session"})
            continue
        if any(
            event["known"] <= delivered
            and min(abs(delivered - event["scheduled"]), abs(start - event["scheduled"]))
            <= 2 * MINUTE
            for event in manifest.get("economic_events", ())
        ):
            events.append({"event": "rejected", "reason": "scheduled_release_entry_window"})
            continue
        last = next((b for b in reversed(primary[:cursor]) if b.end <= delivered), None)
        if last is None or delivered - last.end >= 2 * MINUTE or delivered - asof >= 5 * MINUTE:
            events.append({"event": "rejected", "reason": "stale_primary_path"})
            continue
        quote = next(
            (q for q in reversed(quotes) if q.market == markets[0] and q.known <= delivered), None
        )
        expected_basis = "paper_observed_inputs" if markets == XYZ else "historical_assumption"
        if quote is not None and quote.basis != expected_basis:
            raise ValueError("cost evidence belongs to a different route")
        cost = {}
        reason, accepted = admit(
            script, quote, markets[0], delivered, risk_cash, cost_model=cost_model, evidence=cost
        )
        priced = {"cost": cost} if cost else {}
        if reason:
            events.append({"event": "rejected", "reason": reason, **priced})
            continue
        if trade is not None:
            outcomes.append(trade.report())
        trade = Paper(script, quote, accepted[0], markets[0], last.contract, delivered, flatten)
        events.append(
            {
                "event": "admitted",
                "quantity": str(accepted[0]),
                "estimated_cost_r": str(accepted[1]),
                **priced,
            }
        )
    advance(until)
    if trade is not None:
        if trade.status in ("pending", "open") and until >= trade.next_bar + 2 * MINUTE:
            trade.status = "unknown_path"
            trade.events.append(("missing_path", trade.next_bar))
        outcomes.append(trade.report())
    return {"version": VERSION, "identity": identity, "events": events, "paper": outcomes}


def replay_week(bars, manifest, episodes):
    """A bounded series of distinct historical sessions using original recorded decisions."""
    if not 1 <= len(episodes) <= 5 or tuple(manifest["markets"]) != ("CME:NQ", "CME:ES"):
        raise ValueError("a replay week requires one to five CME sessions")
    days = set()
    results = []
    previous_end = -1
    for episode in episodes:
        start, end = episode["session"]
        day = datetime.fromtimestamp(episode["flatten"] / 1000, NY).date()
        if (
            start < previous_end
            or day in days
            or not start <= episode["flatten"] < end
            or episode["until"] < end
            or [start, end] not in [list(s) for s in manifest["sessions"]]
            or any(not start <= d["asof"] <= d["delivered"] < end for d in episode["decisions"])
        ):
            raise ValueError("invalid, overlapping or unregistered replay session")
        days.add(day)
        previous_end = end
        profile = manifest | {key: episode[key] for key in ("flatten", "until", "quotes")}
        result = run_episode(bars, profile, episode["decisions"])
        results.append({"session": [start, end], "result": result})
        if any(t["status"] in ("pending", "open", "unknown_path") for t in result["paper"]):
            return {"status": "unresolved_path", "episodes": results}
    return {"status": "complete", "episodes": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    capture = sub.add_parser("capture")
    capture.add_argument("store", type=Path)
    load = sub.add_parser("load-cme")
    load.add_argument("store", type=Path)
    load.add_argument("csv", type=Path)
    load.add_argument("market")
    load.add_argument("contract")
    load.add_argument("--delay-ms", type=int, required=True)
    databento = sub.add_parser("load-databento")
    databento.add_argument("store", type=Path)
    databento.add_argument("plan", type=Path)
    for name in ("brief", "evidence", "facts", "paper", "replay", "replay-week"):
        run = sub.add_parser(name)
        run.add_argument("store", type=Path)
        run.add_argument("manifest", type=Path)
        if name in ("brief", "evidence", "facts"):
            run.add_argument("--asof", type=int, required=True)
            if name == "evidence":
                run.add_argument("--market", required=True)
                run.add_argument("--minutes", type=int, required=True)
                run.add_argument("--start", type=int, required=True)
                run.add_argument("--end", type=int, required=True)
            if name == "facts":
                run.add_argument("--snapshot", required=True)
                run.add_argument("--market", required=True)
                run.add_argument("--id", dest="fact_id")
                run.add_argument("--kind")
                run.add_argument("--frame")
        else:
            run.add_argument("decisions", type=Path)
    args = parser.parse_args()
    if args.action == "capture":
        collect_xyz(accept=lambda rows: save_bars(args.store, rows))
        return
    if args.action == "load-cme":
        save_bars(args.store, load_history(args.csv, args.market, args.contract, args.delay_ms))
        return
    if args.action == "load-databento":
        from .cme_import import import_databento

        print(canonical(import_databento(args.store, args.plan)))
        return
    if not args.store.is_file():
        parser.error("bar store does not exist")
    with sqlite3.connect(args.store) as db:
        rows = [Bar(**json.loads(row[0])) for row in db.execute("SELECT payload FROM bars")]
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    markets = tuple(manifest["markets"])
    if args.action == "brief":
        result = episode_brief(rows, manifest, args.asof)
        if "blind" in manifest:
            if markets == XYZ:
                parser.error("blind inputs are only allowed on the historical route")
            result, _ = blind_brief(result, manifest["blind"])
        result = {"contract": MODEL_CONTRACT, "brief": result}
    elif args.action == "facts":
        frozen = episode_brief(rows, manifest, args.asof)
        if "blind" in manifest:
            if markets == XYZ:
                parser.error("blind inputs are only allowed on the historical route")
            frozen, _ = blind_brief(frozen, manifest["blind"])
        result = read_fact_catalog(
            frozen,
            args.market,
            snapshot=args.snapshot,
            fact_id=args.fact_id,
            kind=args.kind,
            frame=args.frame,
        )
    elif args.action == "evidence":
        if "blind" in manifest:
            parser.error("raw evidence is unavailable to a blind task")
        if args.market not in markets:
            parser.error("market outside the requested episode")
        frozen = episode_brief(rows, manifest, args.asof)
        result = {
            "snapshot": frozen["snapshot"],
            "bars": evidence(
                rows,
                args.market,
                args.minutes,
                args.start,
                args.end,
                args.asof,
                manifest["sessions"],
            ),
        }
    else:
        if (markets == XYZ) != (args.action == "paper"):
            parser.error("paper requires XYZ, replay requires CME")
        decisions = json.loads(args.decisions.read_text(encoding="utf-8"))
        result = (
            replay_week(rows, manifest, decisions)
            if args.action == "replay-week"
            else run_episode(rows, manifest, decisions)
        )
    print(canonical(result))


if __name__ == "__main__":
    main()

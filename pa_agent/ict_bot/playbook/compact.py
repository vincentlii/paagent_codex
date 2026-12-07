"""Compact market view and bounded reads over one immutable fact catalog."""

import json
from datetime import datetime
from decimal import Decimal

from pydantic import Field

from .candidate_archive import ARCHIVE_FRAMES
from .measurements import (
    ID_FIELDS,
    ID_LIST_FIELDS,
    RATIO_FIELDS,
    TIME_FIELDS,
    quantize_ratio,
)
from .playbook_market import MINUTE, NY
from .playbook_paper import Contract, Script
from .runner import canonical, digest

PROTOCOL = "ict_xyz_responses_tools_v2"
CACHE_FIRST_PROTOCOL = "ict_xyz_responses_tools_v3"
TOOLS_PROTOCOLS = (PROTOCOL, CACHE_FIRST_PROTOCOL)
MAX_TOOL_CALLS = 6
MAX_PROVIDER_ROUNDS = 4
MAX_TOOL_BYTES = 60_000
HTF_OUTER_CROSSING = {
    "gap_up": "first_below",
    "gap_down": "first_above",
    "local_high": "first_above",
    "local_low": "first_below",
}
ON_DEMAND_CANDIDATE_KINDS = frozenset(
    {"gap_overlap", "low_high_low_close_over", "high_low_high_close_under"}
)
CORE_PD_ARRAY_KINDS = frozenset(
    {"gap_up", "gap_down", "local_high", "local_low", "equal_highs", "equal_lows"}
)
ACTIVE_CANDIDATE_DETAIL_FIELDS = (
    "midpoint",
    "first_overlap",
    "first_midpoint",
    "first_beyond",
    "first_close_beyond",
    "first_above",
    "first_below",
    "first_close_above",
    "first_close_below",
    "max_penetration_from_above",
    "max_penetration_from_below",
    "dominated_left",
    "dominated_right",
    "direction",
    "sequence_bars",
    "overshoot_points",
    "close_excess_points",
    "elapsed_bars",
)
DIGEST_WINDOWS = frozenset(
    {
        "asia",
        "london",
        "am",
        "am1",
        "am2",
        "pm",
        "prior_day",
        "prior_globex_day",
        "prior_civil_day",
        "prior_week",
        "prior_asia",
        "prior_london",
        "prior_am",
        "prior_pm",
    }
)
DIGEST_OPENS = frozenset({"midnight", "07_00", "08_30", "09_30", "13_00", "week"})
CACHE_FIRST_LEGEND = {
    "layout": "Three-block Cache-First envelope: static (cross-day constant) -> session (same-day pre-open HTF/calendar/NWOG/NDOG/levels constant) -> dynamic (intraday snapshot & active structures).",
    "session_times": "Session block times are exact deltas from the NY AM open anchor (07:00 ET), suffixed m or ms.",
    "dynamic_times": "Dynamic block times are exact deltas from asof, suffixed m or ms. Full tool facts retain source milliseconds. '?' is unknown.",
    "bar": ["ref", "start", "end", "open", "high", "low", "close", "known", "volume"],
    "level": ["ref", "low", "high", "known"],
    "open": ["ref", "price", "start", "known"],
    "opening_gaps": [
        "ref",
        "gap_type",
        "low",
        "high",
        "ce",
        "prior_close_price",
        "reopen_price",
        "signed_move_points",
        "known",
        "prior_close_bar",
        "reopen_bar",
    ],
    "weekend_gaps": [
        "ref",
        "prior_close_price",
        "reopen_price",
        "signed_move_points",
        "known",
        "prior_close_bar",
        "reopen_bar",
    ],
    "active_candidates": "Primary market single merged table keyed by frame:kind. Focuses on active unmitigated PD Arrays and recent-window intraday structures; O(N^2) combinations (gap_overlap, low_high_low_close_over, high_low_high_close_under) and stale mitigated history stay available via list_facts/read_facts. All real prices/OHLC/CE are exact Decimals; dimensionless ratios are quantized to 4 decimals (0.0001).",
    "paired_extremes_digest": [
        "category",
        "name",
        "frame",
        "side",
        "formed",
        "both_known",
        "primary_ref",
        "primary_state",
        "primary_first_cross_known",
        "primary_cross_in_ranges",
        "paired_ref",
        "paired_state",
        "paired_first_cross_known",
        "paired_cross_in_ranges",
    ],
    "paired_market_scope": "Paired market first view retains multi-timeframe bars, levels, opens, structure_context (range_context, latest_displacement, volatility), and synchronized paired_extremes_digest. Query secondary paired candidates/details via list_facts(market, frame, kind) and read_facts(ids).",
    "level_map": [
        "ref",
        "window",
        "side",
        "price",
        "distance_current_minus_level",
        "first_cross_ref",
        "cross_state",
        "within_1_5_mean_daily_ranges",
        "point_ref",
        "first_cross_known",
        "observed_close_cross_count",
        "complete_close_cross_count",
    ],
    "volatility": [
        "ref",
        "kind",
        "frame",
        "range_through",
        "range_points",
        "mean_range_points",
        "range_used_or_percentile",
        "sample_count",
        "required_samples",
    ],
    "coordinates": ["ref", "parent", "coordinate_low_to_high"],
    "displacement": [
        "ref",
        "frame",
        "body/range",
        "range/previous_median",
        "consecutive_body_bars",
    ],
    "range_context": ["ref", "name", "kind", "start", "through", "low", "high"],
    "open_positions": ["opening_ref", "name", "current_close_ref", "distance_current_minus_open"],
    "coverage": [
        "window",
        "status",
        "expected_external_minutes",
        "observed_minutes",
        "missing_minutes",
        "contracts",
    ],
    "candidate_archive": [
        "tool_frame",
        "scope",
        "start",
        "end",
        "bars",
        "expected_bars",
        "candidates",
    ],
    "native_history": ["tool_frame", "observed", "first_open", "last_close", "last_known"],
    "refs": "Aliases (F#) bind to this snapshot. Cite only facts delivered in first view or read via list_facts/read_facts.",
    "rows": "Rows use tabs. '?' is unavailable or unobserved through horizon.",
}


def sort_nested(value):
    """Recursively sort dict keys deterministically for stable ordered serialization."""
    if isinstance(value, dict):
        return {key: sort_nested(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [sort_nested(item) for item in value]
    if isinstance(value, tuple):
        return [sort_nested(item) for item in value]
    return value


def _ordered_markets(frozen):
    markets = list(frozen["markets"])
    if not markets:
        return ()
    preferred = None
    for candidate in ("xyz:XYZ100", "CME:NQ"):
        if candidate in frozen["markets"]:
            preferred = candidate
            break
    if preferred is None:
        paired = frozen.get("paired_structure_markets")
        preferred = (
            paired[0] if paired and paired[0] in frozen["markets"] else min(markets)
        )
    others = [m for m in sorted(markets) if m != preferred]
    return (preferred, *others)


def _is_unmitigated(record):
    kind = record.get("kind")
    if kind in HTF_OUTER_CROSSING:
        return record.get(HTF_OUTER_CROSSING[kind]) is None
    if kind == "equal_highs":
        return record.get("first_above") is None
    if kind == "equal_lows":
        return record.get("first_below") is None
    return False


class FactQuery(Contract):
    snapshot: str
    market: str
    ids: tuple[str, ...] = Field(min_length=1, max_length=20)


class FactList(Contract):
    snapshot: str
    market: str
    kind: str
    frame: str
    start: int = Field(strict=True)
    end: int = Field(strict=True)


def schemas():
    return [
        {
            "type": "function",
            "name": name,
            "description": description,
            "strict": True,
            "parameters": contract.model_json_schema(),
        }
        for name, contract, description in (
            (
                "read_facts",
                FactQuery,
                "Read complete facts by their snapshot-local aliases. Navigation references require their own reads.",
            ),
            (
                "list_facts",
                FactList,
                "List compact facts of one exact kind/frame in a bounded known-time window. Use '*' to match any kind or frame. At most 100 rows.",
            ),
        )
    ]


def records(data):
    return (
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
    )


class FrozenCatalogue:
    def __init__(self, frozen, *, cache_first=False):
        if frozen["snapshot"] != digest(
            {key: value for key, value in frozen.items() if key != "snapshot"}
        ):
            raise ValueError("compact source does not match its frozen snapshot")
        self.frozen = frozen
        self.cache_first = bool(cache_first)
        self.market_order = _ordered_markets(frozen)
        self.facts, self.markets = {}, {}
        for market, data in frozen["markets"].items():
            frames = {row["id"]: frame for frame, group in data["frames"].items() for row in group}
            frames.update(
                {
                    row["id"]: "ny_" + frame
                    for frame, group in data.get("calendar_background", {}).items()
                    for row in group
                }
            )
            frames.update(
                {
                    row["id"]: "venue_" + frame
                    for frame, group in data["venue_native_background"].items()
                    for row in group
                }
            )
            for group in records(data):
                for row in group:
                    if row is None:
                        continue
                    identity = row["id"]
                    if identity in frames:
                        row = row | {"frame": frames[identity]}
                    prior = self.facts.get(identity, {})
                    if any(prior[key] != value for key, value in row.items() if key in prior):
                        raise ValueError("ambiguous fact identity in frozen source")
                    if row["known"] > frozen["asof"]:
                        raise ValueError("fact catalog exceeds its cutoff")
                    self.facts[identity] = prior | row
                    self.markets[identity] = market
        # JSON object key order is not evidence. Re-opening a canonical packet
        # must preserve listings and delivery receipts as well as fact values.
        self.facts = dict(sorted(self.facts.items()))
        windows = frozen["windows"]
        am_open = (
            windows["am"][0]
            if "am" in windows
            else min((a for a, _ in windows.values()), default=0)
        )
        self._session_anchor = am_open
        self._preopen_day_cutoff = am_open - 7 * 60 * MINUTE
        self._preopen_4h_cutoff = am_open - 60 * MINUTE
        self._preopen_1h_cutoff = am_open + 60 * MINUTE
        self._preopen_level_cutoff = am_open + 95 * MINUTE
        if self.cache_first:
            session_ids = self._collect_session_fact_ids()
            ordered_ids = sorted(session_ids) + sorted(set(self.facts) - session_ids)
            self.aliases = {identity: f"F{index}" for index, identity in enumerate(ordered_ids, 1)}
        else:
            self.aliases = {
                identity: f"F{index}" for index, identity in enumerate(sorted(self.facts), 1)
            }
        self.identities = {alias: identity for identity, alias in self.aliases.items()}
        self.kind_codes = {
            name: f"K{index}"
            for index, name in enumerate(
                sorted({row.get("kind", "-") for row in self.facts.values()}),
                1,
            )
        }
        self.window_codes = {
            name: f"W{index}" for index, name in enumerate(sorted(frozen["windows"]), 1)
        }
        self.allowed = set()
        self.calls = 0
        self.delivered_bytes = 0
        self.audit = []

    def _session_slices(self, data):
        """Deterministic pre-open HTF slices that stay byte-identical across same-day wakes."""
        windows = self.frozen["windows"]
        ny_day = [
            row
            for row in data.get("calendar_background", {}).get("globex_day", ())
            if row["end"] <= self._preopen_day_cutoff
        ][-18:]
        ny_4h = [
            row
            for row in data.get("calendar_background", {}).get("4h", ())
            if row["end"] <= self._preopen_4h_cutoff
        ][-24:]
        pre_1h = [
            row for row in data["frames"].get("60", ()) if row["end"] <= self._preopen_1h_cutoff
        ][-36:]
        completed = [
            row
            for row in data.get("completed_sessions", ())
            if row["end"] <= self._preopen_day_cutoff
        ][-3:]
        opening_gaps = [
            row
            for row in data.get("opening_gaps", ())
            if row["known"] <= self._preopen_level_cutoff
        ]
        weekend_gaps = [
            row
            for row in data.get("weekend_gaps", ())
            if row["known"] <= self._preopen_level_cutoff
        ]
        preopen_levels = {
            key: row
            for key, row in sorted(data["levels"].items())
            if row is not None and windows.get(key, (0, 0))[1] <= self._preopen_level_cutoff
        }
        preopen_opens = {
            key: row
            for key, row in sorted(data.get("reference_opens", {}).items())
            if row["end"] <= self._preopen_level_cutoff
        }
        return {
            "ny_day": ny_day,
            "ny_4h": ny_4h,
            "1h": pre_1h,
            "completed_sessions": completed,
            "opening_gaps": opening_gaps,
            "weekend_gaps": weekend_gaps,
            "preopen_levels": preopen_levels,
            "preopen_opens": preopen_opens,
        }

    def _collect_session_fact_ids(self):
        session_ids = set()
        primary = self.market_order[0] if self.market_order else None
        for market in self.market_order:
            slices = self._session_slices(self.frozen["markets"][market])
            for group_key in ("ny_day", "ny_4h", "1h", "opening_gaps", "weekend_gaps"):
                for row in slices[group_key]:
                    session_ids.add(row["id"])
                    if group_key in ("opening_gaps", "weekend_gaps"):
                        for src in row.get("bars", ()):
                            if src in self.facts:
                                session_ids.add(src)
            if market == primary:
                for row in slices["completed_sessions"]:
                    session_ids.add(row["id"])
            for row in slices["preopen_levels"].values():
                session_ids.add(row["id"])
            for row in slices["preopen_opens"].values():
                session_ids.add(row["id"])
        return session_ids

    def _session_clock(self, value):
        delta = value - self._session_anchor
        return f"{delta // 60_000}m" if delta % 60_000 == 0 else f"{delta}ms"

    def _bar_line(self, record, *, clock_fn=None, grant=True):
        alias = self.aliases[record["id"]]
        if grant:
            self.allowed.add(record["id"])
        clk = self._clock if clock_fn is None else clock_fn
        pricing_mode = [record["pricing_mode"]] if "pricing_mode" in record else []
        return self._line(
            [
                alias,
                clk(record["start"]),
                clk(record["end"]),
                *(str(record[k]) for k in ("o", "h", "l", "c")),
                clk(record["known"]),
                record.get("volume"),
                *pricing_mode,
            ]
        )

    def _select_active_candidates(self, data):
        """Filter primary-market candidates to active unmitigated PD Arrays + recent intraday structures."""
        asof = self.frozen["asof"]
        recent_cutoff = asof - 3 * 60 * MINUTE
        raw = [
            row
            for row in data["candidates"]
            if row["kind"] not in ON_DEMAND_CANDIDATE_KINDS
        ]
        if "header" in self.frozen:
            raw.extend(
                row
                for row in data.get("archived_candidates", ())
                if row["kind"] not in ON_DEMAND_CANDIDATE_KINDS
                and row["frame"] in ("ny_4h", "ny_globex_day")
                and row["kind"] in HTF_OUTER_CROSSING
                and row.get(HTF_OUTER_CROSSING[row["kind"]]) is None
            )
        selected = []
        recent_caps = {
            "completed_same_direction_open": 6,
            "cross_above_reclaim": 4,
            "cross_below_reclaim": 4,
            "close_over_high": 4,
            "close_under_low": 4,
            "pivot_before_window_low": 2,
            "pivot_before_window_high": 2,
        }
        recent_buckets = {}
        seen_ids = set()
        for row in raw:
            if row["id"] in seen_ids:
                continue
            kind = row["kind"]
            frame = row.get("frame", "-")
            if kind in CORE_PD_ARRAY_KINDS:
                if _is_unmitigated(row) or (
                    frame in ("5", "15")
                    and kind in ("gap_up", "gap_down")
                    and row.get("formed", 0) >= recent_cutoff
                ):
                    selected.append(row)
                    seen_ids.add(row["id"])
            elif kind in recent_caps and frame in ("5", "15") and "archive_start" not in row:
                recent_buckets.setdefault((frame, kind), []).append(row)
        for (_frame, kind), group in sorted(recent_buckets.items()):
            cap = recent_caps[kind]
            ordered = sorted(group, key=lambda r: (r.get("formed", r["known"]), r["id"]))
            for row in ordered[-cap:]:
                if row["id"] not in seen_ids:
                    selected.append(row)
                    seen_ids.add(row["id"])
        return selected

    def _merged_active_candidates(self, candidates):
        """Single deduplicated compact table replacing separate candidates + candidate_details."""
        groups = {}
        for record in candidates:
            self.allowed.add(record["id"])
            groups.setdefault((record.get("frame", "-"), record["kind"]), []).append(record)
        result = {}
        for (frame, kind), group in sorted(groups.items()):
            ordered = sorted(group, key=lambda r: (r.get("formed", r["known"]), r["id"]))
            present_extra = [
                key
                for key in ACTIVE_CANDIDATE_DETAIL_FIELDS
                if any(key in row and row[key] is not None for row in ordered)
            ]
            # For point levels (low == high), omit redundant high/midpoint columns.
            is_zone = any(row["low"] != row["high"] for row in ordered)

            def format_extra(record, key):
                value = record.get(key)
                if value is None:
                    return None
                if key in TIME_FIELDS:
                    return self._clock(value)
                if key in ID_FIELDS:
                    return self._alias(value)
                if key in ID_LIST_FIELDS:
                    return ",".join(self._alias(identity) for identity in value) or "-"
                if key in RATIO_FIELDS:
                    return quantize_ratio(value)
                return value

            cells = []
            for row in ordered:
                cell = {
                    "ref": self._alias(row["id"]),
                    "low": row["low"],
                }
                if is_zone:
                    cell["high"] = row["high"]
                cell["formed"] = self._clock(row.get("formed", row["known"]))
                cell["known"] = self._clock(row["known"])
                for key in present_extra:
                    if not is_zone and key == "midpoint":
                        continue
                    cell[key] = format_extra(row, key)
                cells.append(cell)
            defaults = {
                key: cells[0][key]
                for key in cells[0]
                if key not in ("ref", "low", "high")
                and all(cell[key] == cells[0][key] for cell in cells)
            }
            columns = [key for key in cells[0] if key not in defaults]
            result[f"{frame}:{self.kind_codes[kind]}"] = {
                "defaults": defaults,
                "columns": columns,
                "rows": [self._line(cell[key] for key in columns) for cell in cells],
            }
        return result

    def _paired_extremes_digest(self):
        """Synchronized XYZ100/SP500 extremes & cross-state digest with 4-decimal ratios."""
        frozen = self.frozen
        if "paired_structure" not in frozen:
            return []
        primary = self.market_order[0] if self.market_order else None
        pair_markets = frozen.get("paired_structure_markets", list(self.market_order))
        swap = bool(primary and len(pair_markets) == 2 and pair_markets[0] != primary)
        side_keys = ("right", "left") if swap else ("left", "right")
        rows = []
        for pair in frozen["paired_structure"]:
            left_fact = self.facts[pair[side_keys[0]]]
            right_fact = self.facts[pair[side_keys[1]]]
            states = []
            for fact in (left_fact, right_fact):
                states.append(
                    "crossed"
                    if fact["crossing_observed"]
                    else "not_crossed"
                    if fact["absence_known"]
                    else "unknown"
                )
            disagreement = states[0] != states[1] and "unknown" not in states
            cat = pair["category"]
            name = pair["name"] or ""
            keep = (
                cat == "pivot"
                or disagreement
                or (cat == "window" and name in DIGEST_WINDOWS)
                or (cat == "open" and name in DIGEST_OPENS)
            )
            if not keep:
                continue
            cells = [
                cat,
                name or "-",
                pair["frame"] or "-",
                pair["side"],
                self._clock(pair["formed"]),
                self._clock(pair["known"]),
            ]
            for fact, state in zip((left_fact, right_fact), states, strict=True):
                first_known = fact["first_cross_known"]
                cells.extend(
                    (
                        self._alias(fact["id"]),
                        state,
                        self._clock(first_known) if first_known is not None else None,
                        quantize_ratio(fact["crossing_distance_in_ranges"]),
                    )
                )
                self.allowed.add(fact["id"])
            rows.append(self._line(cells))
        return rows

    def _cache_first_brief(self):
        """Build 3-part Cache-First view: static legend, same-day session block, dynamic snapshot."""
        frozen = self.frozen
        primary = self.market_order[0] if self.market_order else None
        preopen_events = [
            sort_nested(event)
            for event in frozen.get("economic_events", ())
            if event["known"] <= self._preopen_level_cutoff
        ]
        late_events = [
            sort_nested(event)
            for event in frozen.get("economic_events", ())
            if event["known"] > self._preopen_level_cutoff
        ]
        session_markets = {}
        for market in self.market_order:
            data = frozen["markets"][market]
            slices = self._session_slices(data)
            entry = {
                "opening_gaps": [
                    self._line(
                        [
                            self._alias(row["id"]),
                            row["gap_type"],
                            row["low"],
                            row["high"],
                            row["ce"],
                            row["prior_close_price"],
                            row["reopen_price"],
                            row["signed_move_points"],
                            self._session_clock(row["known"]),
                            *(self._alias(key) for key in row["bars"]),
                        ]
                    )
                    for row in slices["opening_gaps"]
                ],
                "weekend_gaps": [
                    self._line(
                        [
                            self._alias(row["id"]),
                            row["prior_close_price"],
                            row["reopen_price"],
                            row["signed_move_points"],
                            self._session_clock(row["known"]),
                            *(self._alias(key) for key in row["bars"]),
                        ]
                    )
                    for row in slices["weekend_gaps"]
                ],
                "preopen_levels": {
                    self.window_codes[key]: self._line(
                        [
                            self._alias(row["id"]),
                            row["l"],
                            row["h"],
                            self._session_clock(row["known"]),
                        ]
                    )
                    for key, row in slices["preopen_levels"].items()
                },
                "preopen_opens": {
                    key: self._line(
                        [
                            self._alias(row["id"]),
                            row["low"],
                            self._session_clock(row["start"]),
                            self._session_clock(row["known"]),
                        ]
                    )
                    for key, row in slices["preopen_opens"].items()
                },
                "htf_bars": {
                    frame_key: [
                        self._bar_line(row, clock_fn=self._session_clock)
                        for row in slices[frame_key]
                    ]
                    for frame_key in ("ny_day", "ny_4h", "1h")
                },
            }
            if market == primary:
                entry["completed_sessions"] = [
                    self._bar_line(row, clock_fn=self._session_clock)
                    for row in slices["completed_sessions"]
                ]
            self.allowed.update(row["id"] for row in slices["opening_gaps"])
            self.allowed.update(row["id"] for row in slices["weekend_gaps"])
            self.allowed.update(row["id"] for row in slices["preopen_levels"].values())
            self.allowed.update(row["id"] for row in slices["preopen_opens"].values())
            session_markets[market] = entry

        session_block = {
            "weekday": frozen.get(
                "weekday", datetime.fromtimestamp(frozen["asof"] / 1000, NY).weekday()
            ),
            "price_ticks": sort_nested(frozen.get("price_ticks", {})),
            **({"entry_policy": frozen["entry_policy"]} if "entry_policy" in frozen else {}),
            "markets_order": list(self.market_order),
            "window_legend": {
                self.window_codes[key]: key for key in sorted(frozen["windows"])
            },
            "economic_events": preopen_events,
            "markets": session_markets,
        }

        common_coverage = {}
        market_values = [frozen["markets"][m] for m in self.market_order]
        if market_values:
            for name, row in market_values[0].get("coverage", {}).items():
                if all(data.get("coverage", {}).get(name) == row for data in market_values):
                    common_coverage[name] = row

        dynamic_markets = {}
        windows = frozen["windows"]
        for market in self.market_order:
            data = frozen["markets"][market]
            is_primary = market == primary
            dyn_bars = {
                "1m": data["frames"].get("1", ())[-3:],
                "5m": data["frames"]["5"][-12:],
                "15m": data["frames"]["15"][-12:],
                "1h": [
                    row for row in data["frames"]["60"] if row["end"] > self._preopen_1h_cutoff
                ],
                "ny_4h": [
                    row
                    for row in data.get("calendar_background", {}).get("4h", ())
                    if row["end"] > self._preopen_4h_cutoff
                ],
            }
            dyn_levels = {
                self.window_codes[key]: self._line(
                    [self._alias(row["id"]), row["l"], row["h"], self._clock(row["known"])]
                )
                for key, row in sorted(data["levels"].items())
                if row is not None and windows.get(key, (0, 0))[1] > self._preopen_level_cutoff
            }
            for key, row in data["levels"].items():
                if row is not None and windows.get(key, (0, 0))[1] > self._preopen_level_cutoff:
                    self.allowed.add(row["id"])
            dyn_opens = {
                key: self._line(
                    [
                        self._alias(row["id"]),
                        row["low"],
                        self._clock(row["start"]),
                        self._clock(row["known"]),
                    ]
                )
                for key, row in sorted(data.get("reference_opens", {}).items())
                if row["end"] > self._preopen_level_cutoff
            }
            for row in data.get("reference_opens", {}).values():
                if row["end"] > self._preopen_level_cutoff:
                    self.allowed.add(row["id"])

            comparisons = data.get("reference_comparisons", ())
            if len({row["normalization_range_points"] for row in comparisons}) > 1:
                raise ValueError("paired references have inconsistent normalization ranges")
            latest_motion = {}
            for row in data.get("measurements", ()):
                latest_motion[row["frame"]] = row
            self.allowed.update(row["id"] for row in latest_motion.values())
            latest_disp_rows = [
                self._line(
                    [
                        self._alias(row["id"]),
                        row["frame"],
                        quantize_ratio(row["body_to_range"]),
                        quantize_ratio(row["range_to_previous_median"]),
                        row["consecutive_body_bars"],
                    ]
                )
                for _, row in sorted(latest_motion.items())
            ]
            vol_rows = []
            if "volatility" in data:
                vol_rows = [
                    self._line(
                        [
                            self.aliases[row["id"]],
                            row["kind"],
                            row["frame"],
                            self._clock(row["through"]) if "through" in row else None,
                            row["range_points"],
                            row.get("mean_range_points"),
                            quantize_ratio(row.get("range_used", row.get("range_percentile"))),
                            row["sample_count"],
                            row["required_samples"],
                        ]
                    )
                    for row in data["volatility"]
                ]
                self.allowed.update(row["id"] for row in data["volatility"])
            range_ctx_rows = []
            if "range_context" in data:
                range_ctx_rows = [
                    self._line(
                        [
                            self._alias(row["id"]),
                            row["name"],
                            row["kind"],
                            self._clock(row["start"]),
                            self._clock(row["through"]),
                            row["low"],
                            row["high"],
                        ]
                    )
                    for row in data["range_context"]
                ]
                self.allowed.update(row["id"] for row in data["range_context"])
            coverage_exc = [
                self._line(
                    [
                        self.window_codes[name],
                        row["status"],
                        row["expected_external_minutes"],
                        row["observed_minutes"],
                        row["missing_minutes"],
                        row["contracts"],
                    ]
                )
                for name, row in sorted(data.get("coverage", {}).items())
                if name not in common_coverage
            ]
            market_view = {
                "bars": {
                    key: [self._bar_line(row) for row in group]
                    for key, group in dyn_bars.items()
                    if group or key in ("1m", "5m", "15m")
                },
                "levels": dyn_levels,
                "opens": dyn_opens,
            }
            if is_primary:
                active = self._select_active_candidates(data)
                market_view["active_candidates"] = self._merged_active_candidates(active)
                market_view["pair_range_points"] = (
                    comparisons[0]["normalization_range_points"] if comparisons else None
                )
                market_view["coordinates"] = [
                    self._line(
                        [
                            self._alias(row["id"]),
                            self._alias(row["parents"][0]),
                            quantize_ratio(row["coordinate_low_to_high"]),
                        ]
                    )
                    for row in data.get("coordinates", ())
                ]
                self.allowed.update(row["id"] for row in data.get("coordinates", ()))
                market_view["latest_displacement"] = latest_disp_rows
                if vol_rows:
                    market_view["volatility"] = vol_rows
                    latest = next(iter(dyn_bars["1m"][-1:]), None)
                    mean = data["volatility"][0]["mean_range_points"]
                    radius = Decimal(mean) * Decimal("1.5") if mean is not None else None
                    map_rows = []
                    for row in sorted(
                        comparisons,
                        key=lambda fact: (Decimal(fact["low"]), fact["name"], fact["kind"]),
                    ):
                        price = Decimal(row["low"])
                        distance = (
                            Decimal(latest["c"]) - price
                            if latest is not None and not row["coverage"].get("contract_roll")
                            else None
                        )
                        state = (
                            "crossed"
                            if row["crossing_observed"]
                            else "not_crossed"
                            if row["absence_known"]
                            else "unknown"
                        )
                        cells = [
                            self._alias(row["id"]),
                            self.window_codes[row["name"]],
                            row["kind"].removeprefix("reference_cross_"),
                            price,
                            distance,
                            self._alias(row["first_cross"]) if row["first_cross"] else None,
                            state,
                            int(abs(distance) <= radius)
                            if radius is not None and distance is not None
                            else None,
                        ]
                        if "point_facts" in data:
                            first_known = row.get("first_cross_known")
                            cells.extend(
                                (
                                    self._alias(row["point"]) if row.get("point") else None,
                                    self._clock(first_known) if first_known is not None else None,
                                    row.get("observed_close_cross_count"),
                                    row.get("close_cross_count"),
                                )
                            )
                        map_rows.append(self._line(cells))
                    self.allowed.update(row["id"] for row in comparisons)
                    market_view["level_map"] = map_rows
                    market_view["level_map_current"] = (
                        self._alias(latest["id"]) if latest is not None else None
                    )
                if "point_facts" in data:
                    latest = dyn_bars["1m"][-1] if dyn_bars["1m"] else None
                    market_view["open_positions"] = [
                        self._line(
                            [
                                self._alias(row["id"]),
                                name,
                                self._alias(latest["id"]),
                                Decimal(latest["c"]) - Decimal(row["low"])
                                if not row.get("distance_unavailable")
                                else None,
                            ]
                        )
                        for name, row in sorted(data["reference_opens"].items())
                        if latest is not None
                        and (name in DIGEST_OPENS or name.startswith("period_"))
                    ]
                    unavailable_status = [
                        self._line(
                            [
                                self._alias(row["id"]),
                                row["name"],
                                self._clock(row["start"]),
                                self._clock(row["end"]),
                                row["status"],
                                row["reason"],
                                self._alias(row["reference"]) if row["reference"] else None,
                            ]
                        )
                        for row in data["reference_status"]
                        if row["status"] != "available"
                    ]
                    if unavailable_status:
                        market_view["reference_status_exceptions"] = unavailable_status
                        self.allowed.update(
                            row["id"]
                            for row in data["reference_status"]
                            if row["status"] != "available"
                        )
                if range_ctx_rows:
                    market_view["range_context"] = range_ctx_rows
                if data.get("internal_path"):
                    market_view["internal_path"] = [
                        self._bar_line(row) for row in data["internal_path"]
                    ]
                if "internal_catalog" in data:
                    market_view["internal_catalog"] = [
                        self._line(
                            [
                                row[key]
                                for key in ("mode", "frame", "start", "end", "bars", "candidates")
                            ]
                        )
                        for row in data["internal_catalog"]
                    ]
                market_view["geometry_policy"] = sort_nested(data.get("geometry_policy", {}))
            else:
                # Paired market (e.g. xyz:SP500): focused structure context only;
                # secondary candidates/details stay on-demand via list_facts/read_facts.
                market_view["structure_context"] = {
                    "range_context": range_ctx_rows,
                    "latest_displacement": latest_disp_rows,
                    "volatility": vol_rows,
                }
                market_view["pair_range_points"] = (
                    comparisons[0]["normalization_range_points"] if comparisons else None
                )
            if "archive_inventory" in data:
                selectors = {frame: name for name, frame in ARCHIVE_FRAMES.items()}
                market_view["candidate_archive"] = [
                    self._line(
                        [
                            selectors[row["frame"]],
                            row["name"],
                            row["start"],
                            row["end"],
                            row["bars"],
                            row["expected_bars"],
                            row["candidates"],
                        ]
                    )
                    for row in data["archive_inventory"]
                ]
            if "venue_native_history" in data:
                market_view["native_history"] = [
                    self._line(
                        [
                            f"venue_{interval}",
                            len(rows),
                            rows[0]["start"] if rows else None,
                            rows[-1]["end"] if rows else None,
                            max(row["known"] for row in rows) if rows else None,
                        ]
                    )
                    for interval, rows in sorted(data["venue_native_history"].items())
                ]
            if coverage_exc:
                market_view["coverage"] = coverage_exc
            if "data_health" in data:
                for key in ("data_health", "cost_context"):
                    identity = data[key]["id"]
                    market_view[key] = sort_nested(self._record(identity))
                    self.allowed.add(identity)
            market_view["catalog_records"] = sum(
                value == market for value in self.markets.values()
            )
            dynamic_markets[market] = market_view

        dynamic_block = {
            "snapshot": frozen["snapshot"],
            "asof": frozen["asof"],
            "ny_time": frozen.get("ny_time"),
            "session_mode": frozen.get("session_mode"),
            **({"header": sort_nested(frozen["header"])} if "header" in frozen else {}),
            "windows": {
                self.window_codes[key]: [self._clock(a), self._clock(b)]
                for key, (a, b) in sorted(frozen["windows"].items())
            },
            "kind_legend": {
                value: key for key, value in sorted(self.kind_codes.items(), key=lambda kv: kv[1])
            },
            "shared_coverage": [
                self._line(
                    [
                        self.window_codes[name],
                        *(
                            row[key]
                            for key in (
                                "status",
                                "expected_external_minutes",
                                "observed_minutes",
                                "missing_minutes",
                                "contracts",
                            )
                        ),
                    ]
                )
                for name, row in sorted(common_coverage.items())
            ],
            **({"late_economic_events": late_events} if late_events else {}),
            "paired_extremes_digest": self._paired_extremes_digest(),
            "markets": dynamic_markets,
        }
        return {
            "legend": CACHE_FIRST_LEGEND,
            "session": session_block,
            "dynamic": dynamic_block,
        }

    def _alias(self, identity):
        return self.aliases.get(identity, "unavailable")

    @staticmethod
    def _line(values):
        return "\t".join("?" if value is None else str(value) for value in values)

    def _clock(self, value):
        delta = value - self.frozen["asof"]
        return f"{delta // 60_000}m" if delta % 60_000 == 0 else f"{delta}ms"

    def _candidate_rows(self, candidates):
        grouped = {}
        for record in candidates:
            self.allowed.add(record["id"])
            fields = (
                record.get("frame", "-"),
                self.kind_codes[record["kind"]],
                record["low"],
                record["high"],
                self._clock(record["known"]),
            )
            grouped.setdefault(fields, []).append(self.aliases[record["id"]])
        rows = {}
        for fields, aliases in grouped.items():
            frame, kind, *values = fields
            rows.setdefault(f"{frame}:{kind}", []).append(self._line([",".join(aliases), *values]))
        return rows

    def _pair_rows(self, comparisons):
        grouped = {}
        for record in comparisons:
            grouped.setdefault(record["name"], {})[record["kind"]] = record
        rows = []
        for name, pair in grouped.items():
            high, low = pair["reference_cross_high"], pair["reference_cross_low"]
            rows.append(
                self._line(
                    [
                        self.window_codes[name],
                        self._alias(high["id"]),
                        self._alias(low["id"]),
                        int(high["crossing_observed"]) + 2 * int(low["crossing_observed"]),
                        int(high["absence_known"]),
                        high["distance_points"],
                        low["distance_points"],
                        self._alias(high["first_cross"]) if high["first_cross"] else "-",
                        self._alias(low["first_cross"]) if low["first_cross"] else "-",
                    ]
                )
            )
        return rows

    def _candidate_details(self, candidates):
        groups = {}
        for record in candidates:
            groups.setdefault((record["kind"], record.get("frame", "-")), []).append(record)
        result = {}
        for (kind, frame), group in groups.items():
            columns = sorted(
                set().union(*(row.keys() for row in group))
                - {
                    "id",
                    "kind",
                    "frame",
                    "low",
                    "high",
                    "known",
                    "bars",
                }
            )

            def field(record, key):
                value = record.get(key)
                if value is None:
                    return None
                if key in TIME_FIELDS:
                    return self._clock(value)
                if key in ID_FIELDS:
                    return self._alias(value)
                if key in ID_LIST_FIELDS:
                    return ",".join(self._alias(identity) for identity in value) or "-"
                return value

            cells = [
                {
                    "ref": self._alias(row["id"]),
                    "source_first": self._alias(row["bars"][0]),
                    "source_last": self._alias(row["bars"][-1]),
                    "source_count": len(row["bars"]),
                    **{key: field(row, key) for key in columns},
                }
                for row in group
            ]
            defaults = {
                key: cells[0][key]
                for key in cells[0]
                if key != "ref" and all(cell[key] == cells[0][key] for cell in cells)
            }
            columns = [key for key in cells[0] if key not in defaults]
            result[f"{frame}:{self.kind_codes[kind]}"] = {
                "defaults": defaults,
                "columns": columns,
                "rows": [self._line(cell[key] for key in columns) for cell in cells],
            }
        return result

    def _summary(self, record, *, grant=True):
        alias = self.aliases[record["id"]]
        if grant:
            self.allowed.add(record["id"])
        pricing_mode = [record["pricing_mode"]] if "pricing_mode" in record else []
        if "o" in record:
            return self._line(
                [
                    alias,
                    self._clock(record["start"]),
                    self._clock(record["end"]),
                    *(str(record[k]) for k in ("o", "h", "l", "c")),
                    self._clock(record["known"]),
                    record.get("volume"),
                    *pricing_mode,
                ]
            )
        return self._line(
            [
                alias,
                record.get("frame", "-"),
                self.kind_codes[record.get("kind", "-")],
                record.get("low"),
                record.get("high"),
                self._clock(record["known"]),
                *pricing_mode,
            ]
        )

    def brief(self):
        """Fixed rows with legends. Full provenance stays available through read_facts."""
        if self.cache_first:
            return self._cache_first_brief()
        frozen = self.frozen
        view = {
            "snapshot": frozen["snapshot"],
            "asof": frozen["asof"],
            "weekday": frozen.get(
                "weekday", datetime.fromtimestamp(frozen["asof"] / 1000, NY).weekday()
            ),
            "price_ticks": frozen.get("price_ticks", {}),
            "ny_time": frozen.get("ny_time"),
            "session_mode": frozen.get("session_mode"),
            **({"entry_policy": frozen["entry_policy"]} if "entry_policy" in frozen else {}),
            "windows": {
                self.window_codes[key]: [self._clock(a), self._clock(b)]
                for key, (a, b) in frozen["windows"].items()
            },
            "window_legend": {value: key for key, value in self.window_codes.items()},
            "kind_legend": {value: key for key, value in self.kind_codes.items()},
            "economic_events": frozen.get("economic_events", []),
            "legend": {
                "bar": ["ref", "start", "end", "open", "high", "low", "close", "known", "volume"],
                "fact": ["ref", "frame", "kind", "low", "high", "known"],
                "candidate": "Keys are frame:kind. Rows: comma-separated equivalent refs, low, high, known. Each ref keeps its own provenance via read_facts.",
                "candidate_details": "Keys are frame:kind. Per-group defaults apply to every row, remaining values use columns. Retains formation/confirmation, interactions, observation horizon and all numeric attributes. '?' is unavailable or no observed interaction through the horizon. Source bounds are navigation; read exact bars when needed. Equal envelopes keep individual histories.",
                "level": ["ref", "low", "high", "known"],
                "refs": "Aliases bind to this snapshot. Query details before claiming facts omitted from a row.",
                "times": "Compact times are exact deltas from asof, suffixed m or ms. Full tool facts retain source milliseconds. '?' is unknown.",
                "rows": "Rows use tabs. Fractions such as 1/3 are exact ratios.",
                "coverage": [
                    "window",
                    "status",
                    "expected_external_minutes",
                    "observed_minutes",
                    "missing_minutes",
                    "contracts",
                ],
                "pair": [
                    "window",
                    "high_ref",
                    "low_ref",
                    "cross_bits_high1_low2",
                    "absence_known",
                    "high_distance_points",
                    "low_distance_points",
                    "first_high_cross_ref",
                    "first_low_cross_ref",
                ],
                "pair_scale": "Divide pair point distances by pair_range_points for each market.",
                "coordinates": [
                    "ref",
                    "parent",
                    "(current-low)/(high-low)",
                ],
                "displacement": [
                    "ref",
                    "frame",
                    "body/range",
                    "range/previous_median",
                    "consecutive_body_bars",
                ],
            },
            "markets": {},
        }
        if "header" in frozen:
            view["header"] = frozen["header"]
        common_coverage = {}
        market_values = list(frozen["markets"].values())
        if market_values:
            for name, row in market_values[0].get("coverage", {}).items():
                if all(data.get("coverage", {}).get(name) == row for data in market_values):
                    common_coverage[name] = row
        view["shared_coverage"] = [
            self._line(
                [
                    self.window_codes[name],
                    *(
                        row[key]
                        for key in (
                            "status",
                            "expected_external_minutes",
                            "observed_minutes",
                            "missing_minutes",
                            "contracts",
                        )
                    ),
                ]
            )
            for name, row in sorted(common_coverage.items())
        ]
        view["legend"]["shared_coverage"] = (
            "Identical coverage for all markets; per-market rows contain only exceptions."
        )
        if any("volatility" in data for data in market_values):
            view["legend"]["volatility"] = {
                "columns": [
                    "ref",
                    "kind",
                    "frame",
                    "range_through",
                    "range_points",
                    "mean_range_points",
                    "range_used_or_percentile",
                    "sample_count",
                    "required_samples",
                ],
                "daily_range_used": "Observed NY 18:00 to 17:00 Globex range through the indicated minute, divided by mean of prior complete external days.",
                "range_percentile": "Fraction of previous complete bars with range <= latest complete bar. Equal ranges count.",
            }
            view["legend"]["level_map"] = {
                "columns": [
                    "ref",
                    "window",
                    "side",
                    "price",
                    "distance_current_minus_level",
                    "first_cross_ref",
                    "cross_state",
                    "within_1_5_mean_daily_ranges",
                ],
                "distance_source": "Latest closed external minute (level_map_current). A missing mean leaves proximity unknown.",
                "order": "Price ascending. All available window levels are retained.",
            }
        if any("point_facts" in data for data in market_values):
            view["legend"]["level_map"]["columns"].extend(
                (
                    "point_ref",
                    "first_cross_known",
                    "observed_close_cross_count",
                    "complete_close_cross_count",
                )
            )
            view["legend"]["point_details"] = [
                "ref",
                "window",
                "side",
                "price",
                "formed_window_close",
                "known",
                "tied_source_bars",
            ]
            view["legend"]["reference_status"] = [
                "ref",
                "name",
                "start",
                "end",
                "status",
                "reason",
                "available_reference",
            ]
            view["legend"]["weekend_gaps"] = [
                "ref",
                "prior_close_price",
                "reopen_price",
                "signed_move_points",
                "known",
                "prior_close_bar",
                "reopen_bar",
            ]
            view["legend"]["opening_gaps"] = [
                "ref",
                "gap_type",
                "low",
                "high",
                "ce",
                "prior_close_price",
                "reopen_price",
                "signed_move_points",
                "known",
                "prior_close_bar",
                "reopen_bar",
            ]
            view["legend"]["open_positions"] = [
                "opening_ref",
                "name",
                "current_close_ref",
                "distance_current_minus_open",
            ]
        if "paired_structure" in frozen:
            view["legend"]["paired_structure"] = {
                "markets": frozen["paired_structure_markets"],
                "columns": [
                    "category",
                    "name",
                    "frame",
                    "side",
                    "formed",
                    "both_known",
                    "left_ref",
                    "left_status",
                    "left_first_cross_known",
                    "left_cross_in_ranges",
                    "right_ref",
                    "right_status",
                    "right_first_cross_known",
                    "right_cross_in_ranges",
                ],
                "basis": "Common observation starts after both anchors are known. Each crossing is scaled by that market's median of twenty 15m ranges.",
            }
            view["legend"]["range_context"] = [
                "ref",
                "name",
                "kind",
                "start",
                "through",
                "low",
                "high",
            ]
            pairs = []
            for pair in frozen["paired_structure"]:
                cells = [
                    pair["category"],
                    pair["name"] or "-",
                    pair["frame"] or "-",
                    pair["side"],
                    self._clock(pair["formed"]),
                    self._clock(pair["known"]),
                ]
                for key in ("left", "right"):
                    fact = self.facts[pair[key]]
                    first_known = fact["first_cross_known"]
                    state = (
                        "crossed"
                        if fact["crossing_observed"]
                        else "not_crossed"
                        if fact["absence_known"]
                        else "unknown"
                    )
                    cells.extend(
                        (
                            self._alias(fact["id"]),
                            state,
                            self._clock(first_known) if first_known is not None else None,
                            fact["crossing_distance_in_ranges"],
                        )
                    )
                    self.allowed.add(fact["id"])
                pairs.append(self._line(cells))
            view["paired_structure"] = pairs
        if any("archive_inventory" in data for data in market_values):
            view["legend"]["candidate_archive"] = {
                "columns": [
                    "tool_frame",
                    "scope",
                    "start",
                    "end",
                    "bars",
                    "expected_bars",
                    "candidates",
                ],
                "query": "Use list_facts with the tool_frame, kind and formation-time bounds in snapshot milliseconds. Archive candidates are available by tool only.",
            }
            if "header" in frozen:
                view["legend"]["candidate_archive"]["query"] = (
                    "The first view includes full candidate rows for the two latest external teaching "
                    "windows in 5m and 15m, identified by archive_start/end. It also includes archived NY 4h "
                    "and Globex-day gaps and pivots whose far edge or extreme has no observed strict crossing "
                    "through the row's horizon. Absence beyond that horizon is unknown. For other archive rows, "
                    "use list_facts with tool_frame, kind and formation-time bounds in snapshot milliseconds."
                )
        if any("venue_native_history" in data for data in market_values):
            view["legend"]["native_history"] = {
                "columns": ["tool_frame", "observed", "first_open", "last_close", "last_known"],
                "query": "Use venue_15m or venue_1h with list_facts and source close-time bounds in snapshot milliseconds. Native bars are separate from external minute-derived structure.",
            }
        if any(
            "internal_catalog" in data
            or any("pricing_mode" in row for row in data["internal_path"])
            for data in market_values
        ):
            view["legend"]["internal_pricing"] = {
                "catalog_columns": [
                    "pricing_mode",
                    "tool_frame",
                    "start",
                    "end",
                    "bars",
                    "candidates",
                ],
                "query": "Internal rows append their pricing mode. This is separate background. Read full "
                "facts with list_facts and read_facts using internal_1m, internal_5m, internal_15m or "
                "internal_1h. Bounds for list_facts are known times, and the catalog time span alone "
                "does not prove continuous coverage. These rows cannot supply executable prices or "
                "satisfy required scenario process evidence.",
            }
            view["legend"]["native_membership"] = (
                "Native bar alias -> external membership. 'verified_entire_interval' means the "
                "whole bar belongs to the verified external calendar. 'not_established' is background "
                "only and cannot supply executable prices or required scenario process evidence."
            )
        for market, data in frozen["markets"].items():
            candidates = data["candidates"]
            if "header" in frozen:
                inventory = data["archive_inventory"]
                first_view = {
                    (row["frame"], row["start"])
                    for frame in ("5", "15")
                    for row in [scope for scope in inventory if scope["frame"] == frame][-2:]
                }
                candidates = candidates + [
                    row
                    for row in data["archived_candidates"]
                    if (row["frame"], row["archive_start"]) in first_view
                    or (
                        row["frame"] in ("ny_4h", "ny_globex_day")
                        and row["kind"] in HTF_OUTER_CROSSING
                        and row[HTF_OUTER_CROSSING[row["kind"]]] is None
                    )
                ]
            bars = {
                "1m": data["frames"].get("1", ())[-3:],
                "5m": data["frames"]["5"][-12:],
                "15m": data["frames"]["15"][-12:],
                "1h": data["frames"]["60"][-48:],
                "ny_4h": data.get("calendar_background", {}).get("4h", ())[-30:],
                "ny_day": data.get("calendar_background", {}).get("globex_day", ())[-20:],
            }
            comparisons = data.get("reference_comparisons", ())
            if len({row["normalization_range_points"] for row in comparisons}) > 1:
                raise ValueError("paired references have inconsistent normalization ranges")
            latest_motion = {}
            for row in data.get("measurements", ()):
                latest_motion[row["frame"]] = row
            view["markets"][market] = {
                "bars": {key: [self._summary(row) for row in group] for key, group in bars.items()},
                "levels": {
                    self.window_codes[key]: self._line(
                        [
                            self._alias(row["id"]),
                            row["l"],
                            row["h"],
                            self._clock(row["known"]),
                        ]
                    )
                    for key, row in data["levels"].items()
                    if row is not None
                },
                "opens": {
                    key: self._summary(row) for key, row in data.get("reference_opens", {}).items()
                },
                "candidates": self._candidate_rows(candidates),
                "candidate_details": self._candidate_details(candidates),
                "venue_native_background": {
                    key: [self._summary(row) for row in group]
                    for key, group in data["venue_native_background"].items()
                },
                "internal_path": [self._summary(row) for row in data.get("internal_path", ())],
                "pair_range_points": comparisons[0]["normalization_range_points"]
                if comparisons
                else None,
                "pair_refs": self._pair_rows(comparisons),
                "coordinates": [
                    self._line(
                        [
                            self._alias(row["id"]),
                            self._alias(row["parents"][0]),
                            f"{Decimal(row['current_price']) - Decimal(row['low'])}/{Decimal(row['high']) - Decimal(row['low'])}"
                            if row["coordinate_low_to_high"] is not None
                            else None,
                        ]
                    )
                    for row in data.get("coordinates", ())
                ],
                "latest_displacement": [
                    self._line(
                        [
                            self._alias(row["id"]),
                            row["frame"],
                            row["body_to_range"],
                            row["range_to_previous_median"],
                            row["consecutive_body_bars"],
                        ]
                    )
                    for row in latest_motion.values()
                ],
                "coverage": [
                    self._line(
                        [
                            self.window_codes[name],
                            row["status"],
                            row["expected_external_minutes"],
                            row["observed_minutes"],
                            row["missing_minutes"],
                            row["contracts"],
                        ]
                    )
                    for name, row in sorted(data.get("coverage", {}).items())
                    if name not in common_coverage
                ],
                "geometry_policy": data.get("geometry_policy", {}),
                "catalog_records": sum(value == market for value in self.markets.values()),
            }
            self.allowed.update(row["id"] for row in comparisons)
            self.allowed.update(row["id"] for row in data["levels"].values() if row is not None)
            self.allowed.update(row["id"] for row in data.get("coordinates", ()))
            self.allowed.update(row["id"] for row in latest_motion.values())
            if "volatility" in data:
                view["markets"][market]["volatility"] = [
                    self._line(
                        [
                            self.aliases[row["id"]],
                            row["kind"],
                            row["frame"],
                            self._clock(row["through"]) if "through" in row else None,
                            row["range_points"],
                            row.get("mean_range_points"),
                            row.get("range_used", row.get("range_percentile")),
                            row["sample_count"],
                            row["required_samples"],
                        ]
                    )
                    for row in data["volatility"]
                ]
                self.allowed.update(row["id"] for row in data["volatility"])
                latest = next(iter(bars["1m"][-1:]), None)
                mean = data["volatility"][0]["mean_range_points"]
                radius = Decimal(mean) * Decimal("1.5") if mean is not None else None
                map_rows = []
                for row in sorted(
                    comparisons, key=lambda fact: (Decimal(fact["low"]), fact["name"], fact["kind"])
                ):
                    price = Decimal(row["low"])
                    distance = (
                        Decimal(latest["c"]) - price
                        if latest is not None and not row["coverage"].get("contract_roll")
                        else None
                    )
                    state = (
                        "crossed"
                        if row["crossing_observed"]
                        else "not_crossed"
                        if row["absence_known"]
                        else "unknown"
                    )
                    cells = [
                        self._alias(row["id"]),
                        self.window_codes[row["name"]],
                        row["kind"].removeprefix("reference_cross_"),
                        price,
                        distance,
                        self._alias(row["first_cross"]) if row["first_cross"] else None,
                        state,
                        int(abs(distance) <= radius)
                        if radius is not None and distance is not None
                        else None,
                    ]
                    if "point_facts" in data:
                        first_known = row.get("first_cross_known")
                        cells.extend(
                            (
                                self._alias(row["point"]) if row.get("point") else None,
                                self._clock(first_known) if first_known is not None else None,
                                row.get("observed_close_cross_count"),
                                row.get("close_cross_count"),
                            )
                        )
                    map_rows.append(self._line(cells))
                view["markets"][market]["level_map"] = map_rows
                view["markets"][market]["level_map_current"] = (
                    self._alias(latest["id"]) if latest is not None else None
                )
            if "point_facts" in data:
                latest = bars["1m"][-1] if bars["1m"] else None
                view["markets"][market]["open_positions"] = [
                    self._line(
                        [
                            self._alias(row["id"]),
                            name,
                            self._alias(latest["id"]),
                            Decimal(latest["c"]) - Decimal(row["low"])
                            if not row.get("distance_unavailable")
                            else None,
                        ]
                    )
                    for name, row in sorted(data["reference_opens"].items())
                    if latest is not None
                ]
                view["markets"][market]["point_details"] = [
                    self._line(
                        [
                            self._alias(row["id"]),
                            self.window_codes[row["name"]],
                            row["side"],
                            row["low"],
                            self._clock(row["formed"]),
                            self._clock(row["known"]),
                            len(row["bars"]),
                        ]
                    )
                    for row in data["point_facts"]
                ]
                view["markets"][market]["reference_status"] = [
                    self._line(
                        [
                            self._alias(row["id"]),
                            row["name"],
                            self._clock(row["start"]),
                            self._clock(row["end"]),
                            row["status"],
                            row["reason"],
                            self._alias(row["reference"]) if row["reference"] else None,
                        ]
                    )
                    for row in data["reference_status"]
                ]
                view["markets"][market]["weekend_gaps"] = [
                    self._line(
                        [
                            self._alias(row["id"]),
                            row["prior_close_price"],
                            row["reopen_price"],
                            row["signed_move_points"],
                            self._clock(row["known"]),
                            *(self._alias(key) for key in row["bars"]),
                        ]
                    )
                    for row in data["weekend_gaps"]
                ]
                view["markets"][market]["opening_gaps"] = [
                    self._line(
                        [
                            self._alias(row["id"]),
                            row["gap_type"],
                            row["low"],
                            row["high"],
                            row["ce"],
                            row["prior_close_price"],
                            row["reopen_price"],
                            row["signed_move_points"],
                            self._clock(row["known"]),
                            *(self._alias(key) for key in row["bars"]),
                        ]
                    )
                    for row in data.get("opening_gaps", ())
                ]
                self.allowed.update(row["id"] for row in data["point_facts"])
                self.allowed.update(row["id"] for row in data["reference_status"])
                self.allowed.update(row["id"] for row in data["weekend_gaps"])
                self.allowed.update(row["id"] for row in data.get("opening_gaps", ()))
            if "range_context" in data:
                view["markets"][market]["range_context"] = [
                    self._line(
                        [
                            self._alias(row["id"]),
                            row["name"],
                            row["kind"],
                            self._clock(row["start"]),
                            self._clock(row["through"]),
                            row["low"],
                            row["high"],
                        ]
                    )
                    for row in data["range_context"]
                ]
                self.allowed.update(row["id"] for row in data["range_context"])
            if "archive_inventory" in data:
                selectors = {frame: name for name, frame in ARCHIVE_FRAMES.items()}
                view["markets"][market]["candidate_archive"] = [
                    self._line(
                        [
                            selectors[row["frame"]],
                            row["name"],
                            row["start"],
                            row["end"],
                            row["bars"],
                            row["expected_bars"],
                            row["candidates"],
                        ]
                    )
                    for row in data["archive_inventory"]
                ]
            if "internal_catalog" in data:
                view["markets"][market]["native_membership"] = {
                    self._alias(row["id"]): row["external_membership"]
                    for group in data["venue_native_background"].values()
                    for row in group
                }
                view["markets"][market]["internal_catalog"] = [
                    self._line(
                        [
                            row[key]
                            for key in ("mode", "frame", "start", "end", "bars", "candidates")
                        ]
                    )
                    for row in data["internal_catalog"]
                ]
            if "venue_native_history" in data:
                view["markets"][market]["native_history"] = [
                    self._line(
                        [
                            f"venue_{interval}",
                            len(rows),
                            rows[0]["start"] if rows else None,
                            rows[-1]["end"] if rows else None,
                            max(row["known"] for row in rows) if rows else None,
                        ]
                    )
                    for interval, rows in sorted(data["venue_native_history"].items())
                ]
            if "data_health" in data:
                for key in ("data_health", "cost_context"):
                    identity = data[key]["id"]
                    view["markets"][market][key] = self._record(identity)
                    self.allowed.add(identity)
        return view

    def _record(self, identity):
        row = self.facts[identity]
        result = row | {"id": self.aliases[identity]}
        for key in ID_LIST_FIELDS:
            if key in row:
                result[key] = [self._alias(value) for value in row[key]]
        for key in ID_FIELDS:
            if row.get(key):
                result[key] = self._alias(row[key])
        if self.cache_first:
            for key in RATIO_FIELDS:
                if key in result and result[key] is not None:
                    result[key] = quantize_ratio(result[key])
        return result

    def call(self, name, arguments):
        self.calls += 1
        if self.calls > MAX_TOOL_CALLS:
            raise ValueError("fact tool attempt budget exhausted")
        selected = []
        try:
            if len(arguments.encode()) > 16_000:
                raise ValueError("fact arguments are too large")
            parsed = json.loads(arguments)
            query = (
                FactQuery.model_validate(parsed)
                if name == "read_facts"
                else FactList.model_validate(parsed)
            )
            if (
                name not in ("read_facts", "list_facts")
                or query.snapshot != self.frozen["snapshot"]
                or query.market not in self.frozen["markets"]
            ):
                raise ValueError("tool request differs from the frozen source")
            if name == "read_facts":
                for alias in query.ids:
                    identity = self.identities.get(alias)
                    if identity is None or self.markets[identity] != query.market:
                        raise ValueError("unknown fact alias or wrong market")
                    selected.append(identity)
                payload = {
                    "snapshot": query.snapshot,
                    "facts": [self._record(key) for key in selected],
                }
            else:
                kinds = {code: name for name, code in self.kind_codes.items()}
                kind = kinds.get(query.kind, query.kind)
                frames = {"1m": "1", "5m": "5", "15m": "15", "1h": "60", "ny_day": "ny_globex_day"}
                archive = query.frame in ARCHIVE_FRAMES
                frame = ARCHIVE_FRAMES.get(query.frame, frames.get(query.frame, query.frame))
                market = self.frozen["markets"][query.market]
                native = (
                    market.get("venue_native_history", {}).get(frame.removeprefix("venue_"))
                    if frame.startswith("venue_")
                    else None
                )
                scopes = market.get("archive_inventory", ())
                archive_starts = [row["start"] for row in scopes if row["frame"] == frame]
                if kind != "*" and kind not in self.kind_codes:
                    raise ValueError("unknown frozen fact kind")
                if archive and not archive_starts:
                    raise ValueError("unknown archive scope")
                if (
                    native is None
                    and not archive
                    and frame != "*"
                    and frame not in {row.get("frame") for row in self.facts.values()}
                ):
                    raise ValueError("unknown frozen frame")
                if native is not None:
                    first = native[0]["start"] if native else self.frozen["asof"]
                    time_key = "end"
                elif archive:
                    first = min(archive_starts)
                    time_key = "formed"
                else:
                    first = min(row["known"] for row in self.facts.values())
                    time_key = "known"
                if not first <= query.start <= query.end <= self.frozen["asof"]:
                    raise ValueError("list window is outside the frozen cutoff")
                selected = [
                    key
                    for key, row in self.facts.items()
                    if self.markets[key] == query.market
                    and ("archive_start" in row) == archive
                    and query.start <= row.get(time_key, row["known"]) <= query.end
                    and kind in ("*", row.get("kind"))
                    and frame in ("*", row.get("frame"))
                ]
                if len(selected) > 100:
                    raise ValueError("narrow the listing to at most 100 facts")
                payload = {
                    "snapshot": query.snapshot,
                    "rows": [self._summary(self.facts[key], grant=False) for key in selected],
                }
            encoded = canonical(payload)
            if (
                len(encoded.encode()) > 20_000
                or self.delivered_bytes + len(encoded.encode()) > MAX_TOOL_BYTES
            ):
                raise ValueError("fact result exceeds the tool delivery budget")
        except ValueError:
            encoded = canonical({"error": "invalid_or_oversized_frozen_fact_request"})
            selected = []
        if self.delivered_bytes + len(encoded.encode()) > MAX_TOOL_BYTES:
            raise ValueError("fact delivery budget exhausted")
        self.delivered_bytes += len(encoded.encode())
        self.allowed.update(selected)
        self.audit.append(
            {
                "tool": name,
                "arguments_sha256": digest(arguments),
                "result_sha256": digest(encoded),
                "arguments": arguments,
                "output": encoded,
                "delivered": [self.aliases[key] for key in selected],
            }
        )
        return encoded

    def resolve_management(self, raw):
        from .management import ManagementDecision

        decision = ManagementDecision.model_validate(raw)
        refs = [self.identities.get(ref, ref) for ref in decision.refs]
        if any(ref not in self.allowed for ref in refs):
            raise ValueError("management cites an unread fact")
        return decision.model_dump() | {"refs": refs}

    def resolve(self, raw):
        script = Script.model_validate(raw)

        def identity(value):
            original = self.identities.get(value, value)
            if original not in self.allowed:
                raise ValueError("decision cites an unread fact")
            return original

        result = script.model_dump()
        result["refs"] = [identity(value) for value in script.refs]
        if script.structure_ref is not None:
            result["structure_ref"] = identity(script.structure_ref)
        for scenario in result["scenarios"]:
            scenario["structure_ref"] = identity(scenario["structure_ref"])
            for step in scenario["process"]:
                step["refs"] = [identity(value) for value in step["refs"]]

            def resolve_prices(value):
                if isinstance(value, dict):
                    if value.get("windows"):
                        window_names = {alias: name for name, alias in self.window_codes.items()}
                        value["windows"] = [window_names.get(key, key) for key in value["windows"]]
                    if value.get("ref") is not None:
                        value["ref"] = identity(value["ref"])
                    for child in value.values():
                        resolve_prices(child)
                elif isinstance(value, (list, tuple)):
                    for child in value:
                        resolve_prices(child)

            resolve_prices(scenario)
        return result

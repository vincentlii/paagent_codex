"""Matched references share a causal start and preserve independent market coverage."""

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal

from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, ny_at
from pa_agent.ict_bot.playbook.runner import blind_brief, brief, canonical, transport_json
from tests.unit.test_ict_time_map import bar


def test_paired_open_uses_common_known_clock_and_never_fills_missing_market():
    start = ny_at(date(2026, 11, 6), 7)
    stop = start + 4 * MINUTE
    primary = [bar(start + i * MINUTE, high="105", close="103") for i in range(4)]
    peer = [
        replace(bar(start, known=start + 2 * MINUTE), market=XYZ[1], contract=XYZ[1]),
        replace(bar(start + 2 * MINUTE, high="100"), market=XYZ[1], contract=XYZ[1]),
    ]
    frozen = brief(
        primary + peer, XYZ, stop, [[start, stop]], "fixture", brief_profile="structure_context_v1"
    )
    pair = next(
        row
        for row in frozen["paired_structure"]
        if row["name"] == "07_00" and row["side"] == "high"
    )
    catalog = FrozenCatalogue(frozen)
    left, right = (catalog.facts[pair[key]] for key in ("left", "right"))
    assert pair["known"] == start + 2 * MINUTE
    assert left["first_cross"] == primary[2].id
    assert left["first_cross_known"] == start + 3 * MINUTE
    assert right["first_cross"] is None and not right["absence_known"]
    masked, _ = blind_brief(
        frozen,
        {
            "clock_origin": start,
            "secret": "fixture",
            "price_ticks": dict.fromkeys(XYZ, "1"),
            "price_offsets": dict.fromkeys(XYZ, "11"),
            "price_scales": dict.fromkeys(XYZ, "1.10"),
        },
    )
    view = FrozenCatalogue(masked).brief()
    assert view["paired_structure"] and masked["paired_structure"][0]["known"] < stop
    assert all("unavailable" not in row for row in view["paired_structure"])
    restored = FrozenCatalogue(json.loads(canonical(masked))).brief()
    assert transport_json(view) == transport_json(restored)
    assert restored["legend"]["paired_structure"]["markets"] == list(XYZ)


def test_active_and_confirmed_swing_ranges_keep_source_ids_and_incomplete_paths_unknown():
    start = ny_at(date(2026, 11, 6), 0)
    cutoff = start + 7 * 60 * MINUTE + 15 * MINUTE
    highs = [101, 102, 110, 103, 102, 101, 102, 104]
    lows = [98, 97, 96, 95, 90, 94, 96, 97]
    primary = [
        bar(
            t,
            high=str(highs[(t - start) // (60 * MINUTE)]),
            low=str(lows[(t - start) // (60 * MINUTE)]),
        )
        for t in range(start, cutoff, MINUTE)
    ]
    peer = [replace(row, market=XYZ[1], contract=XYZ[1]) for row in primary]
    frozen = brief(
        primary + peer,
        XYZ,
        cutoff,
        [[start, cutoff + 60 * MINUTE]],
        "fixture",
        brief_profile="structure_context_v1",
    )
    data = frozen["markets"][XYZ[0]]
    by_name = {row["name"]: row for row in data["range_context"]}
    assert by_name["am"]["through"] == cutoff
    assert by_name["am"]["end"] == cutoff
    assert by_name["am1.1"]["through"] == cutoff
    swing = by_name["swing_60"]
    assert (swing["low"], swing["high"]) == ("90", "110") and len(swing["parents"]) == 2
    catalog = FrozenCatalogue(frozen)
    assert all(key in catalog.facts for key in swing["parents"])
    coordinates = {row["parents"][0]: row for row in data["coordinates"]}
    assert Decimal(coordinates[swing["id"]]["coordinate_low_to_high"]) == Decimal("0.5")
    assert any(
        row["category"] == "pivot" and row["frame"] == "60" for row in frozen["paired_structure"]
    )
    assert any(
        row["category"] == "window" and row["name"] == "london"
        for row in frozen["paired_structure"]
    )
    gapped = brief(
        primary[:-2] + primary[-1:] + peer,
        XYZ,
        cutoff,
        [[start, cutoff + 60 * MINUTE]],
        "fixture",
        brief_profile="structure_context_v1",
    )
    assert "am" not in {row["name"] for row in gapped["markets"][XYZ[0]]["range_context"]}


def test_ny_4h_includes_short_slot_and_scheduled_closure_but_breaks_at_missing_slot():
    thursday, friday = date(2026, 11, 5), date(2026, 11, 6)
    wednesday = date(2026, 11, 4)
    start = ny_at(wednesday, 18)
    boundary = ny_at(thursday, 17)
    reopen = ny_at(thursday, 18)
    cutoff = ny_at(friday, 6)
    sessions = [[start, boundary], [reopen, cutoff]]
    ends = [
        ny_at(wednesday, 22),
        ny_at(thursday, 2),
        ny_at(thursday, 6),
        ny_at(thursday, 10),
        ny_at(thursday, 14),
        boundary,
        ny_at(thursday, 22),
        ny_at(friday, 2),
        cutoff,
    ]
    highs = [101, 102, 103, 104, 110, 102, 101, 103, 102]
    lows = [98, 97, 96, 95, 94, 90, 95, 96, 97]
    rows = [
        bar(t, high=str(highs[index]), low=str(lows[index]))
        for left, right in sessions
        for t in range(left, right, MINUTE)
        for index, finish in enumerate(ends)
        if t < finish and (index == 0 or t >= ends[index - 1])
    ]
    frozen = brief(rows, XYZ, cutoff, sessions, "fixture", brief_profile="structure_context_v1")
    ranges = frozen["markets"][XYZ[0]]["range_context"]
    swing = next(row for row in ranges if row["name"] == "swing_ny_4h")
    assert (swing["low"], swing["high"], swing["known"]) == ("90", "110", ny_at(friday, 2))
    assert swing["start"] == ny_at(thursday, 14)
    rows = [row for row in rows if row.start != reopen]
    frozen = brief(rows, XYZ, cutoff, sessions, "fixture", brief_profile="structure_context_v1")
    assert all(row["name"] != "swing_ny_4h" for row in frozen["markets"][XYZ[0]]["range_context"])

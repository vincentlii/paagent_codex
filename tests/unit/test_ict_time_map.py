"""Source-bound teaching windows and openings retain their actual arrival clocks."""

import json
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar, ny_at
from pa_agent.ict_bot.playbook.runner import blind_brief, canonical, episode_brief


def freeze(rows, sessions, at):
    return episode_brief(
        rows,
        {"markets": XYZ, "sessions": sessions, "brief_profile": "time_map_v1"},
        at,
        identity="engineering",
    )


def bar(at, *, opening="100", high="101", low="99", close="100", known=None, contract=None):
    return Bar(
        XYZ[0],
        at,
        at + MINUTE,
        at + MINUTE if known is None else known,
        opening,
        high,
        low,
        close,
        contract or XYZ[0],
    )


def test_previous_four_periods_cycle_opens_and_tied_extrema_are_complete_and_readable():
    day = date(2026, 11, 6)
    start, finish = ny_at(day - timedelta(days=2), 18), ny_at(day, 12)
    rows = [bar(at) for at in range(start, finish, MINUTE)]
    frozen = freeze(rows, [[start, finish]], finish)
    data = frozen["markets"][XYZ[0]]
    for name in ("asia", "london", "am", "pm"):
        assert data["levels"]["prior_" + name] is not None
    opened = data["reference_opens"]["cycle_am1"]
    assert opened["start"] == ny_at(day, 7) and opened["known"] == ny_at(day, 7, 1)
    assert data["reference_opens"]["cycle_am1.1"]["low"] == "100"
    assert "cycle_asia1" not in data["reference_opens"]
    point = next(
        row for row in data["point_facts"] if row["name"] == "am1" and row["side"] == "high"
    )
    assert point["formed"] == ny_at(day, 8, 30)
    assert len(point["bars"]) == 90
    assert point["known"] >= point["formed"]
    catalog = FrozenCatalogue(frozen)
    view = catalog.brief()["markets"][XYZ[0]]
    assert view["point_details"] and view["reference_status"]
    assert any(
        row.split("\t")[1:] == ["cycle_am1", view["level_map_current"], "0"]
        for row in view["open_positions"]
    )
    detail = json.loads(
        catalog.call(
            "read_facts",
            canonical(
                {
                    "snapshot": frozen["snapshot"],
                    "market": XYZ[0],
                    "ids": [catalog.aliases[point["id"]]],
                }
            ),
        )
    )["facts"][0]
    assert len(detail["bars"]) == 90 and all(
        alias in catalog.identities for alias in detail["bars"]
    )
    future = bar(finish, high="99999", known=finish + MINUTE)
    assert freeze([*rows, future], [[start, finish]], finish) == frozen


def test_weekly_open_and_weekend_gap_cross_dst_and_wait_for_actual_opening_receipt():
    friday, sunday = date(2026, 10, 30), date(2026, 11, 1)
    closing, opening = ny_at(friday, 16, 59), ny_at(sunday, 18)
    observed = opening + 3 * MINUTE
    rows = [
        bar(closing),
        bar(opening, opening="110", high="111", low="109", close="110", known=observed),
    ]
    sessions = [[closing, closing + MINUTE], [opening, opening + 60 * MINUTE]]
    early = freeze(rows, sessions, opening + MINUTE)["markets"][XYZ[0]]
    assert "week" not in early["reference_opens"] and not early["weekend_gaps"]
    assert any(
        row["name"] == "weekend_gap" and row["status"] == "unavailable"
        for row in early["reference_status"]
    )
    frozen = freeze(rows, sessions, observed)
    data = frozen["markets"][XYZ[0]]
    gap = data["weekend_gaps"][0]
    assert data["reference_opens"]["week"]["known"] == observed
    assert gap["known"] == observed and gap["signed_move_points"] == "10"
    assert opening - (closing + MINUTE) == 50 * 60 * MINUTE
    masked, _ = blind_brief(
        frozen,
        {
            "secret": "engineering",
            "clock_origin": opening,
            "price_scales": dict.fromkeys(XYZ, "1.10"),
            "price_offsets": dict.fromkeys(XYZ, "11"),
            "price_ticks": dict.fromkeys(XYZ, "1"),
        },
    )
    hidden = masked["markets"][XYZ[0]]["weekend_gaps"][0]
    assert Decimal(hidden["prior_close_price"]) == 121
    assert Decimal(hidden["reopen_price"]) == 132
    assert Decimal(hidden["signed_move_points"]) == 11
    assert hidden["known"] == 3 * MINUTE
    assert FrozenCatalogue(masked).brief()["markets"][XYZ[0]]["weekend_gaps"]


def test_missing_open_and_contract_roll_do_not_create_weekend_price_facts():
    friday, sunday = date(2026, 10, 30), date(2026, 11, 1)
    closing, opening = ny_at(friday, 16, 59), ny_at(sunday, 18)
    sessions = [[closing, closing + MINUTE], [opening, opening + 60 * MINUTE]]
    missing = freeze([bar(closing), bar(opening + MINUTE)], sessions, opening + 2 * MINUTE)[
        "markets"
    ][XYZ[0]]
    assert "week" not in missing["reference_opens"] and not missing["weekend_gaps"]
    rolled = freeze(
        [bar(closing, contract="old"), bar(opening, contract="new")],
        sessions,
        opening + MINUTE,
    )["markets"][XYZ[0]]
    assert not rolled["weekend_gaps"]
    assert (
        next(row for row in rolled["reference_status"] if row["name"] == "weekend_gap")["reason"]
        == "contract_roll"
    )


@pytest.mark.parametrize("day,missing", [(8, "london"), (9, "prior_london")])
def test_spring_dst_does_not_fabricate_a_nonexistent_window(day, missing):
    start = ny_at(date(2026, 3, day), 7)
    frozen = freeze([bar(start)], [[start, start + MINUTE]], start + MINUTE)
    assert missing not in frozen["windows"]
    assert all(row["name"] != missing for row in frozen["markets"][XYZ[0]]["point_facts"])


def test_level_interactions_respect_receipt_time_and_incomplete_close_counts():
    day = date(2026, 11, 6)
    start = ny_at(day, 7)
    formed = start + 30 * MINUTE
    known = formed + 2 * MINUTE + 1
    rows = [bar(at) for at in range(start, formed, MINUTE)]
    rows[-1] = bar(formed - MINUTE, known=known)
    rows.extend(bar(formed + offset * MINUTE, high="104", close="103") for offset in (0, 3, 5))
    asof = formed + 6 * MINUTE
    data = freeze(rows, [[start, asof]], asof)["markets"][XYZ[0]]
    fact = next(
        row
        for row in data["reference_comparisons"]
        if row["name"] == "am1.1" and row["kind"] == "reference_cross_high"
    )
    assert fact["first_cross"] == rows[-2].id
    assert fact["first_cross_known"] == rows[-2].known
    assert fact["observed_close_cross_count"] == 2
    assert fact["close_cross_count"] is None
    assert fact["crossing_distance_points"] == "3"
    point = next(
        row for row in data["point_facts"] if row["name"] == "am1.1" and row["side"] == "high"
    )
    assert fact["point"] == point["id"] and point["known"] == known


@pytest.mark.parametrize("late_reference", [False, True])
def test_cme_roll_preserves_old_observations_but_stops_reference_comparisons(late_reference):
    from pa_agent.ict_bot.playbook.replay_source import CME

    day = date(2026, 3, 12)
    start = ny_at(day, 7)
    formed = start + 30 * MINUTE
    cutoff = formed + 3 * MINUTE
    old = [bar(at, contract="NQH6") for at in range(start, formed, MINUTE)]
    old.append(bar(formed, low="98", close="98", contract="NQH6"))
    new = [
        bar(at, opening="200", high="202", low="199", close="201", contract="NQM6")
        for at in range(formed + MINUTE, cutoff, MINUTE)
    ]
    primary = [replace(row, market=CME[0]) for row in old + new]
    peer = [replace(row, market=CME[1], contract="ESH6") for row in old + new]
    if late_reference:
        primary[29] = replace(primary[29], known=cutoff)
    frozen = episode_brief(
        primary + peer,
        {"markets": CME, "sessions": [[start, cutoff]], "brief_profile": "pricing_sessions_v1"},
        cutoff,
        identity="contract-roll",
    )
    data = frozen["markets"][CME[0]]
    level = data["levels"]["am1.1"]
    assert level["contract"] == "NQH6"
    references = {
        row["kind"]: row for row in data["reference_comparisons"] if row["name"] == "am1.1"
    }
    high, low = (references[f"reference_cross_{side}"] for side in ("high", "low"))
    assert high["first_cross"] is None and high["close_cross_count"] is None
    assert high["coverage"]["status"] == "conflicting_or_roll"
    assert high["known"] == cutoff
    assert low["first_cross"] == (None if late_reference else primary[30].id)
    assert low["observed_close_cross_count"] == (0 if late_reference else 1)
    assert low["distance_points"] is None
    assert not any(level["id"] in row["parents"] for row in data["coordinates"])
    paired = next(
        row
        for row in frozen["paired_structure"]
        if row["category"] == "window" and row["name"] == "am1.1" and row["side"] == "high"
    )
    other = frozen["markets"][CME[1]]
    right = next(row for row in other["structure_comparisons"] if row["id"] == paired["right"])
    if late_reference:
        assert not right["crossing_observed"] and right["close_cross_count"] is None
    else:
        assert right["crossing_observed"] and right["close_cross_count"] == 2

    masked, _ = blind_brief(
        frozen,
        {"clock_origin": start, "secret": "fixture", "price_offsets": dict.fromkeys(CME, "0")},
    )
    catalogue = FrozenCatalogue(masked)
    view = catalogue.brief()["markets"][CME[0]]
    rows = [row.split("\t") for row in view["level_map"]]
    window = catalogue.window_codes["am1.1"]
    assert next(row for row in rows if row[1:3] == [window, "high"])[4:7] == ["?", "?", "unknown"]
    assert next(row.split("\t") for row in view["open_positions"] if "\t07_00\t" in row)[-1] == "?"

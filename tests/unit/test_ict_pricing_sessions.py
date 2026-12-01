"""Verified closures and their geometry stay outside the execution evidence path."""

import json
from datetime import date, timedelta

import pytest

from pa_agent.ict_bot.playbook.calendar import observed_xyz_calendar
from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar, ny_at
from pa_agent.ict_bot.playbook.runner import (
    blind_brief,
    canonical,
    episode_brief,
    save_bars,
    transport_json,
)
from pa_agent.ict_bot.playbook.scenarios import Scenario, validate_scenario
from pa_agent.ict_bot.playbook.supervisor import session_settings
from tests.unit.test_ict_scenarios import scenario_inputs
from tests.unit.test_ict_time_map import bar


def test_holiday_geometry_is_frozen_as_background_and_cannot_price_a_scenario():
    day = date(2026, 4, 3)
    closed = ny_at(day, 9, 15)
    cutoff = ny_at(day, 10)
    calendar = observed_xyz_calendar()
    manifest, _ = session_settings(
        {
            "calendar": calendar,
            "brief_profile": "pricing_sessions_v1",
            "risk": {"risk_cash": "1", "max_loss_cash": "2"},
            "cost_policy": {},
        },
        day.isoformat(),
    )
    rows = [bar(t) for t in range(closed - 30 * MINUTE, closed, MINUTE)] + [
        bar(t, opening="200", high="201", low="199", close="200")
        if t >= closed + 10 * MINUTE
        else bar(t)
        for t in range(closed, cutoff, MINUTE)
    ]
    frozen = episode_brief(rows, manifest, cutoff, identity="pricing")
    assert frozen["session_mode"] == "internal_holiday"
    market = frozen["markets"][XYZ[0]]
    assert all(row["end"] <= closed for row in market["frames"]["15"])
    assert all(row["pricing_mode"] == "internal_holiday" for row in market["internal_path"])
    gap = next(
        row
        for row in market["internal_candidates"]
        if row["kind"] == "gap_up" and row["frame"] == "internal_5m"
    )
    assert gap["pricing_mode"] == "internal_holiday"
    catalogue = FrozenCatalogue(frozen)
    assert all(catalogue.facts[key]["start"] >= closed for key in gap["bars"])
    assert catalogue.brief()["markets"][XYZ[0]]["internal_catalog"]
    query = {"market": XYZ[0], "snapshot": frozen["snapshot"]}
    listing = json.loads(
        catalogue.call(
            "list_facts",
            canonical(
                query
                | {
                    "kind": "gap_up",
                    "frame": "internal_5m",
                    "start": closed,
                    "end": cutoff,
                }
            ),
        )
    )
    alias = catalogue.aliases[gap["id"]]
    assert any(
        line.startswith(alias + "\t") and line.endswith("\tinternal_holiday")
        for line in listing["rows"]
    )
    source = catalogue.facts[gap["bars"][0]]
    (retrieved,) = json.loads(
        catalogue.call(
            "read_facts",
            canonical(
                query
                | {
                    "ids": [catalogue.aliases[source["id"]]],
                }
            ),
        )
    )["facts"]
    assert retrieved["pricing_mode"] == "internal_holiday"
    assert len(retrieved["bars"]) == 5 and all(
        key in catalogue.identities for key in retrieved["bars"]
    )
    assert (
        episode_brief(
            [*rows, bar(cutoff, opening="500", high="501", low="499", close="500")],
            manifest,
            cutoff,
            identity="pricing",
        )
        == frozen
    )
    masked, identities = blind_brief(
        frozen,
        {
            "clock_origin": cutoff,
            "secret": "fixture",
            "price_offsets": dict.fromkeys(XYZ, "11"),
            "price_scales": dict.fromkeys(XYZ, "1.10"),
            "price_ticks": dict.fromkeys(XYZ, "1"),
        },
    )
    masked_catalog = FrozenCatalogue(masked)
    view = masked_catalog.brief()
    assert transport_json(view) == transport_json(
        FrozenCatalogue(json.loads(canonical(masked))).brief()
    )
    transformed = next(
        row
        for row in masked["markets"][XYZ[0]]["internal_candidates"]
        if identities[row["id"]] == gap["id"]
    )
    assert transformed["pricing_mode"] == gap["pricing_mode"] and transformed["confirmed"] <= 0
    assert str(cutoff) not in canonical(view) and "2026-04-03" not in canonical(view)

    _, _, _, envelope = scenario_inputs()
    raw = envelope["script"]["scenarios"][0]
    anchor = market["frames"]["15"][-1]["id"]
    raw.update(structure_ref=anchor, arm_start=cutoff + 1, arm_end=cutoff + MINUTE)
    for step in raw["process"]:
        if step["refs"]:
            step["refs"] = [anchor]
    raw["order"]["targets"][0]["at"] = {"ref": gap["id"], "field": "high"}
    with pytest.raises(ValueError, match="background only"):
        validate_scenario(Scenario.model_validate(raw), frozen, XYZ[0], cutoff, cutoff + MINUTE)

    from pa_agent.ict_bot.playbook.management import (
        ManagementDecision,
        position_context,
        validate_decision,
    )

    context = position_context(
        position="fixture",
        direction="long",
        entry="100",
        stop="90",
        remaining="1",
        tick="1",
        target="110",
        targets=0,
        opened=closed,
        basis="modeled_paper",
    )
    decision = ManagementDecision(
        snapshot=frozen["snapshot"],
        position=context["position"],
        revision=context["revision"],
        action="tighten_stop",
        stop="95",
        refs=[gap["id"]],
        rationale="fixture",
    )
    with pytest.raises(ValueError, match="background only"):
        validate_decision(
            decision, {"brief": frozen, "management": context, "deadline": cutoff + MINUTE}, cutoff
        )


def test_archive_uses_verified_holidays_and_real_elapsed_minutes_at_dst(tmp_path):
    from pa_agent.ict_bot.playbook.capture_coverage import coverage

    calendar = observed_xyz_calendar()
    path = tmp_path / "archive.sqlite"
    save_bars(path, [])

    def counts(day, hour=0, until_hour=0):
        start = ny_at(day, hour)
        end = ny_at(day if until_hour else day + timedelta(days=1), until_hour)
        report = coverage(path, calendar, start, end, checked=end, max_delay_ms=MINUTE)
        assert report["protocol"] == "ict_public_archive_coverage_v2"
        return report["totals"][XYZ[0]]

    assert counts(date(2026, 3, 8)) == {"internal_weekend:missing": 1020, "external:missing": 360}
    assert counts(date(2026, 11, 1)) == {"internal_weekend:missing": 1140, "external:missing": 360}
    assert counts(date(2026, 11, 26), 12, 19) == {
        "external:missing": 120,
        "internal_holiday:missing": 300,
    }
    assert counts(date(2026, 11, 25), 17, 18) == {"internal_maintenance:missing": 60}
    assert counts(date(2026, 12, 25)) == {"internal_holiday:missing": 1440}
    assert counts(date(2027, 1, 4)) == {"calendar_unverified:missing": 1440}


def test_unknown_calendar_day_breaks_globex_windows_and_crossing_absence():
    day = date(2026, 11, 9)
    calendar = observed_xyz_calendar()
    calendar["days"].pop("2026-11-08")
    manifest, _ = session_settings(
        {
            "calendar": calendar,
            "brief_profile": "pricing_sessions_v1",
            "risk": {"risk_cash": "1", "max_loss_cash": "2"},
            "cost_policy": {},
        },
        day.isoformat(),
    )
    start, end = ny_at(day - timedelta(days=1), 18), ny_at(day, 17)
    rows = [bar(t) for t in range(start, end, MINUTE)]
    data = episode_brief(rows, manifest, end, identity="missing")["markets"][XYZ[0]]
    assert not any(row["start"] == start for row in data["calendar_background"]["globex_day"])
    assert not any(row["start"] == start for row in data["range_context"])
    assert data["coverage"]["asia"]["status"] == "calendar_unverified"
    assert data["levels"]["asia"] is None


def test_nonexternal_native_background_cannot_supply_price_or_met_process():
    from copy import deepcopy

    day = date(2026, 11, 9)
    at = ny_at(day, 10)
    start = at - 30 * MINUTE
    calendar = observed_xyz_calendar()
    manifest, _ = session_settings(
        {
            "calendar": calendar,
            "brief_profile": "pricing_sessions_v1",
            "risk": {"risk_cash": "1", "max_loss_cash": "2"},
            "cost_policy": {},
        },
        day.isoformat(),
    )
    saturday = ny_at(day - timedelta(days=2), 12)
    native = Bar(XYZ[0], saturday, saturday + 15 * MINUTE, at, "150", "160", "140", "150", XYZ[0])
    frozen = episode_brief(
        [*[bar(t) for t in range(start, at, MINUTE)], native], manifest, at, identity="native"
    )
    market = frozen["markets"][XYZ[0]]
    reference = market["venue_native_history"]["15m"][0]["id"]
    catalog = FrozenCatalogue(frozen)
    assert (
        catalog.brief()["markets"][XYZ[0]]["native_membership"][catalog.aliases[reference]]
        == "not_established"
    )
    anchor = market["frames"]["15"][-1]["id"]
    _, _, _, original = scenario_inputs()
    raw = deepcopy(original["script"]["scenarios"][0])
    raw.update(structure_ref=anchor, arm_start=at + 1, arm_end=at + MINUTE)
    for step in raw["process"]:
        if step["refs"]:
            step["refs"] = [anchor]
    raw["order"]["targets"][0]["at"] = {"ref": reference, "field": "high"}
    with pytest.raises(ValueError, match="background only"):
        validate_scenario(Scenario.model_validate(raw), frozen, XYZ[0], at, at + MINUTE)
    raw["order"]["targets"][0]["at"] = {"value": "160"}
    raw["process"][0]["refs"] = [reference]
    with pytest.raises(ValueError, match="background only"):
        validate_scenario(Scenario.model_validate(raw), frozen, XYZ[0], at, at + MINUTE)


def test_unknown_date_retains_a_break_in_scheduled_pivots_and_archived_geometry():
    from pa_agent.ict_bot.playbook.candidate_archive import candidate_archive
    from pa_agent.ict_bot.playbook.structure_context import scheduled_4h_pivots

    tuesday, thursday = date(2026, 11, 10), date(2026, 11, 12)
    spans = [
        (ny_at(tuesday, a), ny_at(tuesday, b)) for a, b in ((2, 6), (6, 10), (10, 14), (14, 17))
    ]
    spans.append((ny_at(thursday, 2), ny_at(thursday, 6)))
    rows = [
        Bar(XYZ[0], start, end, end, "100", high, "99", "100", XYZ[0])
        for (start, end), high in zip(spans, ("101", "102", "110", "103", "101"), strict=True)
    ]
    sessions = [[spans[0][0], spans[-2][1]], list(spans[-1])]
    asof = spans[-1][1]
    days = {tuesday.isoformat(), thursday.isoformat()}
    assert any(row["kind"] == "local_high" for row in scheduled_4h_pivots(rows, asof, sessions)[1])
    assert not scheduled_4h_pivots(rows, asof, sessions, calendar_days=days)[1]
    archived, _, _ = candidate_archive(
        {5: [], 15: [], 60: []}, {"4h": rows, "globex_day": []}, sessions, asof, calendar_days=days
    )
    assert not any(row["kind"] == "local_high" for row in archived)

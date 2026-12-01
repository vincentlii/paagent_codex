"""The model sees only market and quote observations available at its cutoff."""

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, ny_at
from pa_agent.ict_bot.playbook.runner import blind_brief, canonical, episode_brief
from tests.unit.test_ict_time_map import bar


def test_header_fixes_both_clocks_session_and_causal_quote_and_blinds_point_units():
    at = ny_at(date(2026, 11, 9), 8, 31)
    rows = [bar(at - i * MINUTE) for i in range(5, 0, -1)]
    quote = {
        "market": XYZ[0],
        "known": at - 2,
        "expires": at + 5000,
        "basis": "paper_observed_inputs",
        "bid": "100",
        "ask": "101",
        "maker": "0.0001",
        "taker": "0.0002",
        "slippage": "1",
        "funding_per_unit": "0",
        "depth_quantity": "1000",
        "tick": "1",
        "lot": "1",
        "multiplier": "1",
        "min_notional": "1",
    }
    manifest = {
        "markets": XYZ,
        "sessions": [[at - 20 * MINUTE, at + 30 * MINUTE]],
        "brief_profile": "market_header_v1",
        "cost_model": "expected_p035_v1",
        "quotes": [quote, quote | {"known": at + 1, "ask": "105"}],
    }
    frozen = episode_brief(rows, manifest, at, identity="header")
    assert frozen["header"]["active_session"] == "am"
    assert frozen["header"]["active_cycles"] == ["am2", "am2.1"]
    assert frozen["header"]["active_bounds"] == [at - 91 * MINUTE, at + 179 * MINUTE]
    assert frozen["header"]["utc_cutoff"] == "2026-11-09T13:31:00.000+00:00"
    assert frozen["header"]["ny_cutoff"] == "2026-11-09T08:31:00.000-05:00"
    primary = frozen["markets"][XYZ[0]]
    assert primary["data_health"]["status"] == "fresh"
    assert primary["cost_context"]["spread_points"] == "1"
    assert frozen["markets"][XYZ[1]]["cost_context"]["status"] == "unavailable"
    assert frozen["markets"][XYZ[1]]["data_health"]["status"] == "missing"
    view = FrozenCatalogue(frozen).brief()
    assert view["markets"][XYZ[0]]["cost_context"]["spread_points"] == "1"
    assert view["markets"][XYZ[0]]["data_health"]["reference"].startswith("F")
    masked, _ = blind_brief(
        frozen,
        {
            "clock_origin": at,
            "secret": "fixture",
            "price_ticks": dict.fromkeys(XYZ, "1"),
            "price_offsets": dict.fromkeys(XYZ, "11"),
            "price_scales": dict.fromkeys(XYZ, "1.10"),
        },
    )
    cost = masked["markets"][XYZ[0]]["cost_context"]
    assert Decimal(cost["spread_points"]) == Decimal("1.10")
    assert cost["maker_rate"] == "0.0001" and cost["quote_known"] == -2
    assert "quote_sha256" not in cost and "utc_cutoff" not in masked["header"]
    assert masked["header"]["active_bounds"] == [-91 * MINUTE, 179 * MINUTE]
    assert str(at) not in canonical(masked["header"])
    blocked = episode_brief(
        rows,
        manifest
        | {
            "entry_controls": [{"known": at, "reason": "fee_terms_changed"}],
        },
        at,
        identity="header",
    )["markets"][XYZ[0]]["cost_context"]
    assert blocked["status"] == "blocked" and blocked["spread_points"] is None
    stale = episode_brief(rows, manifest | {"quotes": [quote]}, at + 5000, identity="header")
    assert stale["markets"][XYZ[0]]["cost_context"]["status"] == "stale"
    conflicting = [bar(rows[0].start, contract="other"), *rows]
    assert (
        episode_brief(conflicting, manifest, at, identity="header")["markets"][XYZ[0]][
            "data_health"
        ]["status"]
        == "incomplete"
    )
    assert json.loads(canonical(masked))["snapshot"] == masked["snapshot"]


@pytest.mark.parametrize("profile", ["market_header_v1", "pricing_sessions_v1"])
def test_host_replays_original_header_when_a_new_quote_arrives_before_delivery(tmp_path, profile):
    from pa_agent.ict_bot.playbook.host import Host
    from pa_agent.ict_bot.playbook.playbook_paper import Quote
    from pa_agent.ict_bot.playbook.runner import run_episode
    from tests.unit.test_ict_playbook_p0 import inputs

    rows, config, reply = inputs()
    origin = ny_at(date(2026, 11, 9), 8, 30)
    rows = [
        replace(row, start=row.start + origin, end=row.end + origin, known=row.known + origin)
        for row in rows
    ]
    at = reply["asof"] + origin
    manifest = {key: value for key, value in config.items() if key not in ("quotes", "until")} | {
        "brief_profile": profile,
        "sessions": [[a + origin, b + origin] for a, b in config["sessions"]],
        "flatten": config["flatten"] + origin,
    }
    if profile == "pricing_sessions_v1":
        manifest["pricing_calendar_days"] = {"2026-11-09": "regular"}
    path = tmp_path / "session.sqlite"
    host = Host(path, manifest, opening=at, teaching="fixture", max_tasks=1)
    original_quote = config["quotes"][0]
    first = Quote.model_validate(
        original_quote
        | {
            "known": original_quote["known"] + origin,
            "expires": original_quote["expires"] + origin,
        }
    )
    host.ingest([row for row in rows if row.known <= at], first, now=at)
    host.step(at)
    task, packet = host.claim(now=at + 1)
    original = packet["brief"]
    assert original["markets"][XYZ[0]]["cost_context"]["spread_points"] == "1"
    latest = first.model_copy(update={"known": at + 2, "ask": Decimal(202)})
    host.ingest((), latest, now=at + 2)
    response = {
        "snapshot": original["snapshot"],
        "mode": "no_trade",
        "thesis": "fixture",
        "refs": [original["markets"][XYZ[0]]["cost_context"]["id"]],
        "expires": at + MINUTE,
    }
    host.receive(task, delivered=at + 3, raw=response)
    result = host.step(at + 3)
    reopened = Host(path, manifest, opening=at, teaching="fixture", max_tasks=1)
    assert reopened.step(at + 3) == result
    replay = run_episode(
        rows,
        manifest | {"quotes": [first.model_dump(), latest.model_dump()], "until": at + 3},
        [{"asof": at, "delivered": at + 3, "script": response}],
    )
    assert replay == result

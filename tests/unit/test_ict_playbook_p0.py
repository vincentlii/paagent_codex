from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar, candle_snapshot
from pa_agent.ict_bot.playbook.runner import (
    blind_brief,
    brief,
    episode_identity,
    run_episode,
    save_bars,
)


def fixture_release(profile, budget, *, protocol=None):
    """Install an engineering-only approval in this test's isolated temporary root."""
    from pa_agent.ict_bot.playbook.compact import PROTOCOL
    from pa_agent.ict_bot.playbook.releases import Releases

    profile["model_batch"] = profile.get("model_batch", {}) | {
        "model": "fixture",
        "max_output_tokens": 128,
        "timeout_seconds": 30,
        "protocol": protocol or PROTOCOL,
    }
    registry = Releases(budget / "playbook-releases.sqlite")
    candidate = registry.candidate(profile)
    registry.publish(
        candidate["approval"]
        | {
            "approved": True,
            "reviewer": "engineering fixture",
            "rationale": "No real model or venue enabled.",
        }
    )
    profile["release"] = candidate["settings_binding"]


def inputs(*, slippage="1"):
    m = MINUTE
    rows = [
        Bar(
            market,
            i * m,
            (i + 1) * m,
            (i + 1) * m,
            "200",
            "201",
            "199" if i != 17 else "179",
            "200",
            market,
        )
        for market in XYZ
        for i in range(24)
    ]
    config = {
        "markets": list(XYZ),
        "sessions": [[0, 60 * m]],
        "flatten": 30 * m,
        "until": 24 * m,
        "risk_cash": "220",
        "max_loss_cash": "440",
        "quotes": [
            {
                "market": XYZ[0],
                "known": 15 * m,
                "expires": 16 * m,
                "basis": "paper_observed_inputs",
                "bid": "200",
                "ask": "201",
                "maker": "0",
                "taker": "0",
                "slippage": slippage,
                "funding_per_unit": "0",
                "depth_quantity": "1000",
                "tick": "1",
                "lot": "1",
                "multiplier": "1",
                "min_notional": "1",
            }
        ],
    }
    cutoff = 15 * m
    packet = brief(rows, XYZ, cutoff, config["sessions"], episode_identity(config))
    anchor = packet["markets"][XYZ[0]]["frames"]["15"][0]["id"]
    response = {
        "asof": cutoff,
        "delivered": cutoff + 1,
        "script": {
            "snapshot": packet["snapshot"],
            "mode": "approved",
            "thesis": "fixture",
            "refs": [anchor],
            "structure_ref": anchor,
            "expires": 25 * m,
            "direction": "long",
            "entry": "200",
            "stop": "180",
            "targets": [{"price": "240", "fraction": "1"}],
        },
    }
    return rows, config, response


def test_ict_playbook_paper_handoff_and_cost_gate():
    rows, cfg, reply = inputs()
    result = run_episode(rows, cfg, [reply])
    (trade,) = result["paper"]
    assert [event[0] for event in trade["events"]] == [
        "entry_assumption",
        "stop_conservative_assumption",
    ]
    assert f"/{16 * MINUTE}/" in trade["events"][0][1]
    assert Decimal(trade["modeled_net_r"]) == Decimal("-1.05")
    rows, cfg, reply = inputs(slippage="3")
    rejected = run_episode(rows, cfg, [reply])
    assert not rejected["paper"]
    assert rejected["events"][-1]["reason"] == "cost_over_0.1R"


def test_ict_playbook_cutoff_and_missing_path():
    rows, cfg, reply = inputs()
    early = [b for b in rows if b.known <= reply["asof"]]
    assert brief(early, XYZ, reply["asof"], cfg["sessions"], "fixture") == brief(
        rows, XYZ, reply["asof"], cfg["sessions"], "fixture"
    )
    rows = [b for b in rows if (b.market, b.start) != (XYZ[0], 17 * MINUTE)]
    (trade,) = run_episode(rows, cfg, [reply])["paper"]
    assert trade["status"] == "unknown_path"
    assert trade["modeled_net_r"] is None


def test_new_york_background_has_causal_anchors_and_explicit_missing_windows():
    from dataclasses import replace
    from datetime import date, datetime, timedelta

    from pa_agent.ict_bot.playbook.playbook_market import NY, geometry, ny_at, ny_windows
    from pa_agent.ict_bot.playbook.runner import read_fact_catalog

    day = date(2026, 11, 4)
    start = ny_at(day - timedelta(days=1), 18)
    end = ny_at(day, 17)
    rows = [
        Bar(market, t, t + MINUTE, t + MINUTE, "200", "201", "199", "200", market, "1")
        for market in XYZ
        for t in range(start, end, MINUTE)
    ]
    packet = brief(rows, XYZ, end + 1, [[start, end]], "fixture")
    primary = packet["markets"][XYZ[0]]
    background = primary["calendar_background"]
    assert [(b["end"] - b["start"]) // MINUTE for b in background["4h"]] == [240] * 5 + [180]
    assert background["4h"][0]["start"] == start
    assert background["globex_day"][0]["end"] == end
    assert background["globex_day"][0]["volume"] == 1380
    entry = read_fact_catalog(
        packet,
        XYZ[0],
        snapshot=packet["snapshot"],
        fact_id=background["globex_day"][0]["id"],
    )
    assert len(entry["facts"]) == 1 and entry["facts"][0]["basis"] == "ny_globex_day_external"
    assert primary["reference_opens"]["08_30"]["known"] == ny_at(day, 8, 31)
    assert primary["coverage"]["am"]["missing_minutes"] == 0
    (comparison,) = [
        row
        for row in primary["reference_comparisons"]
        if row["name"] == "am" and row["kind"] == "reference_cross_high"
    ]
    assert comparison["absence_known"] and not comparison["crossing_observed"]
    assert any(row["name"] == "am" for row in packet["paired_references"])
    missing = [b for b in rows if b.start != ny_at(day, 8, 30)]
    incomplete = brief(missing, XYZ, end + 1, [[start, end]], "fixture")["markets"][XYZ[0]]
    assert "08_30" not in incomplete["reference_opens"]
    assert incomplete["coverage"]["am"]["missing_minutes"] == 1
    assert len(incomplete["calendar_background"]["4h"]) == 5
    assert not incomplete["calendar_background"]["globex_day"]
    assert not any(row["name"] == "am" for row in incomplete["reference_comparisons"])
    assert ny_at(date(2026, 3, 8), 2, 30) is None
    assert "london" not in ny_windows(date(2026, 3, 8))
    for date_value in (date(2026, 3, 9), date(2026, 11, 2)):
        windows = ny_windows(date_value)
        assert all(datetime.fromtimestamp(t / 1000, NY).hour == 10 for t in windows["macro_am2_a"])
        assert windows["macro_am2_a"] != windows["macro_am2_b"]
    source = [
        replace(rows[i], h=str(value)) for i, value in enumerate((201, 202, 205, 204, 203, 208))
    ]
    assert not list(geometry(source[:4], source[3].known))
    (pivot,) = geometry(source[:5], source[4].known)
    assert pivot["kind"] == "local_high" and pivot["known"] == source[4].known
    assert pivot["formed"] == source[2].end
    assert list(geometry(source, source[4].known)) == [pivot]


def test_observed_xyz_calendar_keeps_sunday_context_and_early_closes():
    from datetime import date

    import pytest

    from pa_agent.ict_bot.playbook.calendar import observed_xyz_calendar
    from pa_agent.ict_bot.playbook.playbook_market import ny_at
    from pa_agent.ict_bot.playbook.supervisor import session_settings

    calendar = observed_xyz_calendar()
    settings = {
        "calendar": calendar,
        "risk": {"risk_cash": "1", "max_loss_cash": "2"},
        "cost_policy": {},
    }
    manifest, opening = session_settings(settings, "2026-11-02")
    assert opening == ny_at(date(2026, 11, 2), 8, 45)
    sunday_start = ny_at(date(2026, 11, 1), 18)
    assert any(start == sunday_start for start, _ in manifest["sessions"])
    assert session_settings(settings, "2026-11-01") is None
    assert session_settings(settings, "2026-12-25") is None
    thanksgiving, _ = session_settings(settings, "2026-11-26")
    assert thanksgiving["flatten"] == ny_at(date(2026, 11, 26), 12, 50)
    friday, _ = session_settings(settings, "2026-11-27")
    assert friday["flatten"] == ny_at(date(2026, 11, 27), 13, 5)
    assert session_settings(settings, "2027-01-04") is None
    cal_2027 = observed_xyz_calendar(2027)
    assert cal_2027["year"] == 2027
    with pytest.raises(ValueError, match="no observed"):
        observed_xyz_calendar(2028)


def test_neutral_candidate_catalog_has_confirmed_sequences_and_no_future_leakage():
    from dataclasses import replace

    from pa_agent.ict_bot.playbook.measurements import (
        candidate_catalog,
        displacement,
        range_coordinate,
    )

    duration = 5 * MINUTE

    def bar(index, low, high, close=None):
        return Bar(
            XYZ[0],
            index * duration,
            (index + 1) * duration,
            (index + 1) * duration,
            str(low + 1),
            str(high),
            str(low),
            str(high - 1 if close is None else close),
            "fixture",
        )

    highs = (11, 12, 15, 13, 12, 15, 13, 12, 16, 13, 18, 13, 12)
    rows = [bar(i, high - 3, high, 16 if i == 8 else None) for i, high in enumerate(highs)]
    rows[-1] = replace(rows[-1], c=rows[-1].l)
    result = candidate_catalog(rows, rows[-1].known)
    kinds = {row["kind"] for row in result}
    assert {
        "equal_highs",
        "cross_above_reclaim",
        "close_over_high",
        "pivot_before_window_high",
        "low_high_low_close_over",
        "completed_same_direction_open",
    } <= kinds
    assert all(row["known"] <= rows[-1].known for row in result)
    before = candidate_catalog(rows, rows[9].known)
    assert not any(row["kind"] == "low_high_low_close_over" for row in before)
    spike = replace(rows[-1], start=13 * duration, end=14 * duration, known=14 * duration, h="999")
    assert candidate_catalog([*rows, spike], rows[-1].known) == result
    gaps = [bar(0, 10, 12), bar(1, 12, 15), bar(2, 14, 16), bar(3, 13, 15), bar(4, 11, 13)]
    overlaps = [
        row for row in candidate_catalog(gaps, gaps[-1].known) if row["kind"] == "gap_overlap"
    ]
    assert len(overlaps) == 1 and (overlaps[0]["low"], overlaps[0]["high"]) == ("13", "14")
    assert not any(
        row["kind"] == "gap_overlap"
        for row in candidate_catalog([*gaps[:3], gaps[4]], gaps[-1].known)
    )
    path = [bar(index, 9, 12) for index in range(21)]
    motion = displacement(path, path[-1].known)[-1]
    assert motion["range_to_previous_median"] == "1" and motion["consecutive_body_bars"] == 21
    coordinate = range_coordinate(
        {"id": "fixture", "l": "10", "h": "14", "known": 0}, replace(path[-1], c="12")
    )
    assert coordinate["coordinate_low_to_high"] == "0.5" and coordinate["quarter"] == "11"


def test_ict_playbook_first_observation_and_inflight_candle(tmp_path):
    payload = [
        {
            "s": XYZ[0],
            "i": "1m",
            "t": 0,
            "T": MINUTE - 1,
            "o": "200",
            "h": "201",
            "l": "199",
            "c": "200",
        }
    ]
    assert not candle_snapshot(payload, XYZ[0], MINUTE - 1, MINUTE + 1)
    rows = candle_snapshot(payload, XYZ[0], MINUTE, MINUTE + 1)
    path = tmp_path / "bars.db"
    save_bars(path, rows)
    save_bars(path, candle_snapshot([payload[0] | {"v": "10"}], XYZ[0], MINUTE, MINUTE + 100))
    import sqlite3

    with sqlite3.connect(path) as db:
        (row,) = db.execute("SELECT payload FROM bars").fetchall()
    assert f'"known":{MINUTE + 1}' in row[0]
    assert '"volume":null' in row[0]


def test_ict_playbook_blind_replay_recovers_original_order_prices():
    from dataclasses import replace

    rows, cfg, reply = inputs()
    markets = ("CME:NQ", "CME:ES")
    rows = [replace(b, market=markets[XYZ.index(b.market)], contract="fixture") for b in rows]
    cfg["markets"] = list(markets)
    cfg["quotes"][0].update(market=markets[0], basis="historical_assumption")
    cfg["blind"] = {
        "clock_origin": 0,
        "secret": "fixture",
        "price_offsets": {
            markets[0]: "500",
            markets[1]: "200",
        },
    }
    packet = brief(rows, markets, reply["asof"], cfg["sessions"], episode_identity(cfg))
    masked, _ = blind_brief(packet, cfg["blind"])
    anchor = masked["markets"][markets[0]]["frames"]["15"][0]["id"]
    assert "clock" not in masked
    reply["script"].update(
        snapshot=masked["snapshot"],
        entry="700",
        stop="680",
        refs=[anchor],
        structure_ref=anchor,
        targets=[{"price": "740", "fraction": "1"}],
    )
    (trade,) = run_episode(rows, cfg, [reply])["paper"]
    assert trade["events"][-1][2] == "179"


def test_playbook_study_freezes_first_attempt_and_process(tmp_path):
    import hashlib

    import pytest

    from pa_agent.ict_bot.playbook.research import Assessment, Case, Study, Teaching

    rows, cfg, reply = inputs()
    frozen = brief(rows, XYZ, reply["asof"], cfg["sessions"], episode_identity(cfg))
    teaching = Teaching("fixture teaching\n", hashlib.sha256(b"fixture teaching\n").hexdigest())
    study = Study(
        tmp_path / "study.sqlite",
        {
            "model": "fixture",
            "teaching_sha256": teaching.sha256,
            "data_sha256": "fixture",
            "protocol": "fixture",
            "profile_sha256": "fixture",
        },
    )
    case = Case(
        episode="case-1",
        arm="forward",
        market_basis="xyz_forward",
        asof=reply["asof"],
        deadline=reply["delivered"] + 1000,
        snapshot=frozen["snapshot"],
    )
    case_id = study.register(case, frozen, teaching, "fixture contract")
    study.record_attempt(case_id, delivered=reply["delivered"], raw=reply["script"])
    with pytest.raises(ValueError, match="immutable"):
        study.record_attempt(case_id, delivered=reply["delivered"] + 1, failure="timeout")
    result = run_episode(rows, cfg, study.decisions(case.episode))
    with pytest.raises(ValueError, match="process assessment"):
        study.record_outcome(case_id, result)
    study.review(
        case_id,
        Assessment(
            evidence="supported",
            application="sound",
            revision="not_applicable",
            rationale="fixture",
        ),
    )
    study.record_outcome(case_id, result)
    assert study.coverage()["forward:outcome"] == 1


@pytest.mark.parametrize("brief_profile", ["market_header_v1", "pricing_sessions_v1"])
def test_replay_split_pins_holdout_and_masks_model_delivery(tmp_path, brief_profile):
    import hashlib
    import json
    from dataclasses import replace
    from datetime import datetime

    import pytest

    from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
    from pa_agent.ict_bot.playbook.model import TOOLS_PROTOCOL, runtime_identity
    from pa_agent.ict_bot.playbook.playbook_market import NY
    from pa_agent.ict_bot.playbook.playbook_paper import Script
    from pa_agent.ict_bot.playbook.replay_model import ReplayBatch, ReplayModel
    from pa_agent.ict_bot.playbook.replay_source import ReplaySource, read_replay_store
    from pa_agent.ict_bot.playbook.research import Assessment, ReplayStudies, Teaching
    from pa_agent.ict_bot.playbook.runner import digest
    from pa_agent.ict_bot.research_batch import state_identity

    registry = ReplayStudies(tmp_path / "historical")
    teaching = Teaching("fixture teaching", hashlib.sha256(b"fixture teaching").hexdigest())
    rows, cfg, reply = inputs()
    origin = int(datetime(2026, 3, 5, 9, 30, tzinfo=NY).timestamp() * 1000)
    markets = ("CME:NQ", "CME:ES")
    mapping = dict(zip(XYZ, markets, strict=True))
    history = [
        replace(
            bar,
            market=mapping[bar.market],
            contract=mapping[bar.market],
            start=origin + bar.start,
            end=origin + bar.end,
            known=origin + bar.known,
        )
        for bar in rows
    ]
    asof = origin + reply["asof"]
    store = tmp_path / "cme.sqlite"
    save_bars(store, history)
    data_sha256, _ = read_replay_store(store)
    episode = "internal-date-2026-03-05"
    end = origin + 24 * MINUTE
    quote = cfg["quotes"][0] | {
        "market": markets[0],
        "basis": "historical_assumption",
        "expected_funding_per_unit": "0",
        "known": asof,
        "expires": asof + MINUTE,
    }
    manifest = {
        "markets": list(markets),
        "sessions": [[origin, end]],
        "brief_profile": brief_profile,
        "cost_model": "expected_p035_v1",
        "risk_cash": "220",
        "max_loss_cash": "440",
        "days": {
            episode: {
                "session": [origin, end],
                "flatten": end - MINUTE,
                "until": end,
                "decisions": [[asof, asof + 1000], [asof + MINUTE, asof + MINUTE + 1000]],
                "quotes": [quote],
                "economic_events": [
                    {"kind": "CPI", "known": origin, "scheduled": asof + 7 * MINUTE},
                    {"kind": "FOMC", "known": asof + MINUTE, "scheduled": asof + 8 * MINUTE},
                ],
            }
        },
        "blind": {
            "secret": "fixture-with-32-or-more-bytes-secret",
            "price_offsets": dict.fromkeys(markets, "1000"),
            "price_ticks": dict.fromkeys(markets, "1"),
        },
    }
    profile = {
        "model": "fixture",
        "teaching_sha256": teaching.sha256,
        "data_sha256": data_sha256,
        "protocol": TOOLS_PROTOCOL,
        "profile_sha256": "a" * 64,
        "historical_split": "holdout",
        "replay_manifest_sha256": digest(manifest),
    }
    with pytest.raises(ValueError, match="not been authorized"):
        registry.open(profile)
    registry.authorize_holdout(profile)
    with pytest.raises(ValueError, match="already reserved"):
        ReplayStudies(registry.root).authorize_holdout(profile | {"profile_sha256": "b" * 64})
    study = registry.open(profile)
    with pytest.raises(ValueError, match="manifest differs"):
        ReplaySource(study, store, manifest | {"risk_cash": "1"}, episode)
    source = ReplaySource(study, store, manifest, episode)
    case_id, failed_case = source.register(teaching)
    packet = registry.open(profile).packet(case_id)
    assert packet["brief"]["markets"][markets[0]]["volatility"][0]["sample_count"] == 0
    assert packet["brief"]["markets"][markets[0]]["reference_status"]
    assert packet["brief"]["paired_structure_markets"] == list(markets)
    assert packet["brief"]["markets"][markets[0]]["archive_inventory"]
    assert packet["brief"]["header"]["economic_basis"] == "historical_schedule"
    assert "ny_cutoff" not in packet["brief"]["header"]
    assert packet["brief"]["markets"][markets[0]]["cost_context"]["admission_cost_ready"]
    assert set(packet) == {
        "brief",
        "teaching",
        "contract",
        "decision_window_ms",
        "execution_context",
    }
    assert (
        packet["execution_context"]["flatten"]
        == source.config["flatten"] - source.config["blind"]["clock_origin"]
    )
    assert packet["brief"]["asof"] < 7 * 1440 * MINUTE
    assert packet["decision_window_ms"] == 1000
    frozen = packet["brief"]
    assert frozen["economic_events"] == [{"kind": "CPI", "ny_time": "09:52"}]
    anchor = frozen["markets"][markets[0]]["frames"]["15"][0]["id"]
    scale = Decimal(source.config["blind"]["price_scales"][markets[0]])
    offset = Decimal(source.config["blind"]["price_offsets"][markets[0]])

    def masked_price(price):
        return str(price * scale + offset)

    script = reply["script"] | {
        "snapshot": frozen["snapshot"],
        "refs": [anchor],
        "structure_ref": anchor,
        "entry": masked_price(200),
        "stop": masked_price(180),
        "targets": [{"price": masked_price(240), "fraction": "1"}],
        "expires": frozen["asof"] + 7 * MINUTE,
    }
    catalogue = FrozenCatalogue(frozen)
    catalogue.brief()
    alias = catalogue.aliases[anchor]
    response_script = script | {"refs": [alias], "structure_ref": alias}
    wall_time = int(datetime(2026, 11, 4, 9, 30, tzinfo=NY).timestamp() * 1000)
    batch = ReplayBatch.model_validate(
        {
            "batch_id": "fixture",
            "approved_for_execution": True,
            "cohort": study.cohort,
            "root_sha256": state_identity(registry.root),
            "runtime_sha256": runtime_identity(),
            "model": "fixture",
            "case_ids": [case_id, failed_case],
            "starts_ms": wall_time - 1,
            "ends_ms": wall_time + MINUTE,
            "max_daily_calls": 2,
            "max_daily_tokens": 2000,
            "max_input_bytes": 100_000,
            "max_output_tokens": 128,
            "max_reported_tokens": 1000,
            "timeout_seconds": 30,
        }
    )
    calls = []

    def send(request, timeout, key):
        assert {tool["name"] for tool in request["tools"]} == {"read_facts", "list_facts"}
        assert request["store"] is False and key == "fixture"
        assert 0 < timeout <= 1
        assert episode not in request["input"] and str(asof) not in request["input"]
        calls.append(request)
        if len(calls) > 1:
            raise KeyboardInterrupt
        return {
            "status": "completed",
            "usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(response_script)}],
                }
            ],
        }

    ticks = iter((0, 1_000_000, 2_000_000))
    readonly = ReplayStudies(registry.root, create=False).open(profile, existing_only=True)
    model = ReplayModel(
        readonly,
        registry.root,
        batch,
        now=lambda: wall_time,
        monotonic=lambda: next(ticks),
        send=send,
    )
    before = readonly.path.read_bytes()
    assert model.preflight()["cases"] == 2
    assert readonly.path.read_bytes() == before
    candidate = ReplayModel(
        readonly, registry.root, batch.model_copy(update={"approved_for_execution": False})
    )
    with pytest.raises(ValueError, match="explicit approval"):
        candidate.run_next("fixture")
    assert model.run_next("fixture")["state"] == "timely_decision"
    assert Script.model_validate(study.review_packet(case_id)["first_decision"]) == (
        Script.model_validate(script)
    )
    with pytest.raises(KeyboardInterrupt):
        model.run_next("fixture")
    restarted = ReplayModel(readonly, registry.root, batch, now=lambda: wall_time, send=send)
    assert restarted.run_next("fixture") == {"state": "unresolved_call"}
    assert study.coverage()["holdout:unresolved_provider"] == 1
    assert restarted.close_unknown(failed_case)["state"] == "technical_failure"
    assert restarted.run_next("fixture") == {"state": "technical_failure"}
    assert len(calls) == 2
    with pytest.raises(ValueError, match="process reviews"):
        source.run()
    study.review(
        case_id,
        Assessment(
            evidence="supported",
            application="sound",
            revision="not_applicable",
            rationale="fixture",
        ),
    )
    report = source.run()
    assert report["result"]["paper"][0]["events"][-1][2] == "179"
    admitted = next(event for event in report["result"]["events"] if event["event"] == "admitted")
    assert (
        admitted["cost"]["entry_cost_r"] == "0.0575"
        and admitted["cost"]["model"] == "expected_p035_v1"
    )
    assert any(event["event"] == "technical_failure" for event in report["result"]["events"])
    assert ReplaySource(registry.open(profile), store, manifest, episode).run() == report
    save_bars(store, [replace(history[0], start=origin - MINUTE, end=origin, known=origin)])
    with pytest.raises(ValueError, match="data differs"):
        ReplaySource(study, store, manifest, episode)


@pytest.mark.parametrize("expire_in_signer", [False, True])
def test_p2_entry_expired_before_send_releases_claim_without_a_fill(tmp_path, expire_in_signer):
    from types import SimpleNamespace

    from pa_agent.ict_bot.playbook.execution import AccountView, ExecutionPolicy, Ledger
    from pa_agent.ict_bot.playbook.playbook_paper import Quote, Script
    from pa_agent.ict_bot.playbook.venue import SignedTransport

    rows, cfg, reply = inputs()
    frozen = brief(rows, XYZ, reply["asof"], cfg["sessions"], episode_identity(cfg))
    t = reply["delivered"]
    policy = ExecutionPolicy(
        account="0x" + "a" * 40,
        market=XYZ[0],
        network="testnet",
        max_notional="10000",
        risk_cash="220",
        max_account_age_ms=5000,
    )
    account = AccountView(
        account=policy.account,
        market=policy.market,
        network=policy.network,
        known=t,
        complete=True,
        position=0,
        available_margin="10000",
        open_orders=(),
    )
    path = tmp_path / "execution.sqlite"
    ledger = Ledger(path, policy)
    plan, body = ledger.prepare(
        Script.model_validate(reply["script"]),
        Quote.model_validate(cfg["quotes"][0]),
        account,
        frozen=frozen,
        now=t,
        delivered=t,
        asset=110_000,
        stop_limit=Decimal(179),
        initial_margin=Decimal("0.1"),
    )
    deadline = body["valid_until"]
    ledger_clock = iter((t, t if expire_in_signer else deadline, deadline))
    signer_clock = iter((t, deadline))

    def no_post(*_):
        pytest.fail("the expired action reached the network")

    transport = SignedTransport(
        tmp_path / "nonces.sqlite",
        policy,
        wallet=SimpleNamespace(address="0x" + "b" * 40),
        asset=110_000,
        approved=True,
        now=lambda: next(signer_clock),
        sign=lambda *_: {"fixture": True},
        post=no_post,
    )
    assert ledger.submit_once(
        plan, clock=lambda: next(ledger_clock), account=account, transport=transport
    ) == ("not_sent", "not_sent")
    reopened = Ledger(path, policy)
    assert reopened.current() is None and reopened.accounting_contexts() == []
    with pytest.raises(ValueError, match="already been taken"):
        reopened.take_once(plan, now=t, account=account)


@pytest.mark.parametrize("additional_fill", [0, 1, "expired_repair"])
def test_playbook_execution_restart_blocks_resubmit_and_checks_partial_protection(
    tmp_path, additional_fill
):
    import pytest

    from pa_agent.ict_bot.playbook.execution import AccountView, ExecutionPolicy, Ledger, OrderView
    from pa_agent.ict_bot.playbook.playbook_paper import Quote, Script

    rows, cfg, reply = inputs()
    frozen = brief(rows, XYZ, reply["asof"], cfg["sessions"], episode_identity(cfg))
    t = reply["delivered"]
    policy = ExecutionPolicy(
        account="0x" + "a" * 40,
        market=XYZ[0],
        network="testnet",
        max_notional="10000",
        risk_cash="220",
        max_account_age_ms=5000,
    )
    account = AccountView(
        account=policy.account,
        market=policy.market,
        network=policy.network,
        known=t,
        complete=True,
        position="0",
        available_margin="10000",
        open_orders=(),
    )
    path = tmp_path / "execution.sqlite"
    ledger = Ledger(path, policy)
    plan, body = ledger.prepare(
        Script.model_validate(reply["script"]),
        Quote.model_validate(cfg["quotes"][0]),
        account,
        frozen=frozen,
        now=t,
        delivered=t,
        asset=110_000,
        stop_limit=Decimal(179),
        initial_margin=Decimal("0.1"),
    )

    class LostReceipt:
        def submit(self, action, *, expires_after):
            assert action == body["action"] and expires_after > t + 1
            raise TimeoutError("fixture")

    transport = LostReceipt()
    transport.account, transport.network = policy.account, policy.network
    assert ledger.submit_once(
        plan,
        clock=lambda: t + 1,
        account=account,
        transport=transport,
    ) == ("unknown", "unknown")
    action = body["action"]
    entry, stop = action["orders"]
    restarted = Ledger(path, policy)
    with pytest.raises(ValueError, match="already been taken"):
        restarted.take_once(plan, now=t + 2, account=account)
    parent = OrderView(
        client_id=entry["c"],
        state="open",
        quantity=entry["s"],
        filled="2",
        reduce_only=False,
        is_buy=True,
    )
    native_stop = OrderView(
        client_id=stop["c"],
        state="open",
        quantity=stop["s"],
        filled="0",
        reduce_only=True,
        is_buy=False,
        trigger_price="180",
    )
    restarted.request_entry_withdrawal(
        plan, known=t + 2, source="fixture-frozen-invalidation", reason="declared_invalidation"
    )
    with pytest.raises(ValueError, match="cannot be rewritten"):
        restarted.request_entry_withdrawal(
            plan, known=t + 3, source="fixture-frozen-invalidation", reason="declared_invalidation"
        )
    flat_parent = parent.model_copy(update={"filled": Decimal(0)})
    waiting = account.model_copy(update={"known": t + 2, "open_orders": (flat_parent, native_stop)})
    restarted.reconcile(plan, waiting, flat_parent, now=t + 2)
    assert restarted.prepare_management(plan, waiting, now=t + 2)[1]["operation"] == "cancel_entry"
    partial = account.model_copy(
        update={"known": t + 3, "position": Decimal(2), "open_orders": (parent, native_stop)}
    )
    assert restarted.reconcile(plan, partial, parent, now=t + 3) == "protection_required"
    later = partial.model_copy(
        update={
            "known": t + 4,
            "open_orders": (
                parent,
                native_stop.model_copy(update={"trigger_active": True}),
            ),
        }
    )
    assert restarted.reconcile(plan, later, parent, now=t + 4) == "protected_partial_entry"
    quote = Quote.model_validate(
        cfg["quotes"][0]
        | {
            "known": t + 4,
            "public_evidence": {"mark_price": "200"},
        }
    )
    repair_id, repair = restarted.prepare_management(plan, later, now=t + 4, quote=quote)
    assert repair["operation"] == "repair_stop"
    (order,) = repair["action"]["orders"]
    assert (repair["action"]["grouping"], order["r"], order["s"]) == ("na", True, "2")

    if additional_fill == "expired_repair":
        from types import SimpleNamespace

        def no_submit(*_, **__):
            pytest.fail("an expired repair must never reach transport")

        transport = SimpleNamespace(
            account=policy.account, network=policy.network, submit=no_submit
        )
        deadline = repair["valid_until"]
        clock = iter((t + 4, deadline))
        assert (
            restarted.submit_management_once(
                repair_id, later, clock=lambda: next(clock), transport=transport
            )
            == "expired_before_send"
        )
        reopened = Ledger(path, policy)
        assert reopened.current()["independent_stops"] == ()
        later = later.model_copy(update={"known": deadline})
        reopened.reconcile(plan, later, parent, now=deadline)
        fresh = quote.model_copy(update={"known": deadline, "expires": deadline + 5000})
        new_id, new_repair = reopened.prepare_management(plan, later, now=deadline, quote=fresh)
        assert new_id != repair_id and new_repair["operation"] == "repair_stop"
        return

    class LostRepairReceipt:
        def submit(self, action, *, expires_after):
            assert action == repair["action"] and expires_after > t + 4
            raise TimeoutError("fixture")

    repair_transport = LostRepairReceipt()
    repair_transport.account, repair_transport.network = policy.account, policy.network
    assert (
        restarted.submit_management_once(
            repair_id, later, clock=lambda: t + 4, transport=repair_transport
        )
        == "unknown"
    )
    reopened = Ledger(path, policy)
    assert reopened.prepare_management(plan, later, now=t + 4, quote=quote) is None
    with pytest.raises(ValueError, match="already claimed"):
        reopened.submit_management_once(
            repair_id, later, clock=lambda: t + 4, transport=repair_transport
        )
    confirmed = OrderView(
        client_id=order["c"],
        state="open",
        quantity="2",
        filled="0",
        reduce_only=True,
        is_buy=False,
        trigger_price="180",
        trigger_active=True,
    )
    position = Decimal(2 + additional_fill)
    parent = parent.model_copy(update={"filled": position})
    observed = partial.model_copy(
        update={"known": t + 5, "position": position, "open_orders": (parent, confirmed)}
    )
    now = t + 5
    state = reopened.reconcile(plan, observed, parent, now=now)
    if additional_fill:
        assert state == "protection_required"
        next_stop_id, next_stop = reopened.prepare_management(plan, observed, now=now, quote=quote)
        assert next_stop_id != repair_id and next_stop["operation"] == "repair_stop"
        (replacement,) = next_stop["action"]["orders"]
        assert replacement["s"] == "3" and replacement["r"] is True

        class LostSecondRepairReceipt:
            account, network = policy.account, policy.network

            def submit(self, action, *, expires_after):
                assert action == next_stop["action"] and expires_after > t + 5
                raise TimeoutError("fixture")

        assert (
            reopened.submit_management_once(
                next_stop_id, observed, clock=lambda: t + 5, transport=LostSecondRepairReceipt()
            )
            == "unknown"
        )
        reopened = Ledger(path, policy)
        still_short = observed.model_copy(update={"known": t + 6})
        assert reopened.reconcile(plan, still_short, parent, now=t + 6) == "protection_required"
        assert reopened.prepare_management(plan, still_short, now=t + 6, quote=quote) is None
        now = t + 7
        covering_stop = confirmed.model_copy(
            update={"client_id": replacement["c"], "quantity": position}
        )
        observed = observed.model_copy(
            update={"known": now, "open_orders": (parent, confirmed, covering_stop)}
        )
        state = reopened.reconcile(plan, observed, parent, now=now)
    assert state == "protected_partial_entry"
    _, cancel = reopened.prepare_management(plan, observed, now=now)
    assert cancel["operation"] == "cancel_entry"
    assert cancel["action"] == {
        "type": "cancelByCloid",
        "cancels": [{"asset": 110000, "cloid": parent.client_id}],
    }


def test_p2_signed_wire_and_nonce_survive_reopen(tmp_path):
    import json
    from types import SimpleNamespace

    import pytest

    from pa_agent.ict_bot.playbook.execution import ExecutionPolicy, protected_order
    from pa_agent.ict_bot.playbook.playbook_paper import Script
    from pa_agent.ict_bot.playbook.runner import canonical
    from pa_agent.ict_bot.playbook.venue import SignedTransport

    _, _, reply = inputs()
    account = "0x" + "a" * 40
    wallet = SimpleNamespace(address=account)
    policy = ExecutionPolicy(
        account=account,
        market=XYZ[0],
        network="testnet",
        max_notional="10000",
        risk_cash="220",
        max_account_age_ms=5000,
    )
    path = tmp_path / "venue.sqlite"
    action = protected_order(
        "fixture", Script.model_validate(reply["script"]), Decimal(2), 110000, Decimal(179)
    )
    signed = []
    posted = []

    def sign(_wallet, body, vault, nonce, expiry, mainnet):
        assert _wallet is wallet and vault is None and mainnet is False
        assert list(body["orders"][0]) == ["a", "b", "p", "s", "r", "t", "c"]
        signed.append((body, nonce, expiry))
        return {"fixture": nonce}

    def post(url, payload, timeout):
        assert url == "https://api.hyperliquid-testnet.xyz/exchange" and timeout > 0
        assert payload["action"] is signed[-1][0]
        assert payload["expiresAfter"] == signed[-1][2]
        posted.append(payload["nonce"])
        return {"status": "ok"}

    def connect(approved):
        return SignedTransport(
            path,
            policy,
            wallet=wallet,
            asset=110000,
            approved=approved,
            now=lambda: 1000,
            sign=sign,
            post=post,
        )

    with pytest.raises(ValueError, match="approval"):
        connect(False)
    persisted = json.loads(canonical(action))
    connect(True).submit(persisted, expires_after=2000)
    connect(True).submit(persisted, expires_after=2000)
    assert posted == [1000, 1001]
    with pytest.raises(ValueError, match="unsupported venue action"):
        connect(True).submit({"type": "scheduleCancel"}, expires_after=2000)


@pytest.mark.parametrize("declared,rejected_repairs", [(False, 0), (True, 0), (False, 33)])
def test_p2_host_recovers_reduces_and_tightens_with_continuous_protection(
    tmp_path, declared, rejected_repairs
):
    import pytest

    from pa_agent.ict_bot.playbook.account import AccountSource, order_status
    from pa_agent.ict_bot.playbook.cashbook import Cashbook, RiskLimits, closed_trade
    from pa_agent.ict_bot.playbook.execution import ExecutionPolicy
    from pa_agent.ict_bot.playbook.execution_host import ExecutionHost
    from pa_agent.ict_bot.playbook.execution_service import ExecutionService
    from pa_agent.ict_bot.playbook.playbook_paper import Quote, Script

    rows, cfg, reply = inputs()
    t = reply["delivered"]
    current = t
    frozen = brief(rows, XYZ, reply["asof"], cfg["sessions"], episode_identity(cfg))
    script = Script.model_validate(
        reply["script"]
        | {
            "break_even_after_first": True,
            "management": (
                [
                    {"when": "target_filled", "action": "move_stop", "stop": {"value": "201"}},
                    {"when": "time", "at": 29 * MINUTE, "action": "exit_all"},
                ]
                if declared
                else []
            ),
            "targets": [{"price": "240", "fraction": "0.5"}, {"price": "260", "fraction": "0.5"}],
        }
    )
    policy = ExecutionPolicy(
        account="0x" + "a" * 40,
        market=XYZ[0],
        network="testnet",
        max_notional="10000",
        risk_cash="220",
        max_account_age_ms=5000,
    )
    orders = {}
    fills = []
    position = "0"
    sent = []
    rejected_stops = []
    defer_position = False

    def get_info(url, payload, timeout):
        assert url.endswith("/info") and timeout > 0
        kind = payload["type"]
        if kind == "perpDexs":
            return [None, {"name": "xyz"}]
        if kind == "meta":
            return {"universe": [{"name": XYZ[0]}, {"name": XYZ[1]}]}
        assert payload["user"] == policy.account
        if kind == "userAbstraction":
            return "disabled"
        if kind == "clearinghouseState":
            return {
                "time": current,
                "withdrawable": "10000",
                "assetPositions": [
                    {"type": "oneWay", "position": {"coin": XYZ[0], "szi": position}}
                ],
            }
        if kind == "frontendOpenOrders":
            return [row for row, status in orders.values() if status in ("open", "waitingForFill")]
        if kind == "userFillsByTime":
            return [
                row for row in fills if payload["startTime"] <= row["time"] <= payload["endTime"]
            ]
        if kind == "userFunding":
            return []
        result = orders.get(payload["oid"])
        if result is None:
            return {"status": "unknownOid"}
        row, status = result
        return {"status": "order", "order": {"order": row, "status": status}}

    class Transport:
        account, network = policy.account, policy.network

        def submit(self, action, *, expires_after):
            nonlocal position
            assert expires_after > current
            sent.append(action)
            if action["type"] == "cancelByCloid":
                target = action["cancels"][0]["cloid"]
                row, _ = orders[target]
                orders[target] = (row, "canceled")
                if not row["reduceOnly"]:
                    attached = sent[0]["orders"][1]["c"]
                    child, _ = orders[attached]
                    orders[attached] = (child, "canceled")
            else:
                for order in action["orders"]:
                    reduce = order["r"]
                    stop = order["t"].get("trigger")
                    ioc = order["t"] == {"limit": {"tif": "Ioc"}}
                    status = "open"
                    before = position
                    filled = Decimal(0)
                    if ioc:
                        filled = Decimal(order["s"]) if current >= 30 * MINUTE else Decimal(1)
                        remaining = str(Decimal(order["s"]) - filled)
                        status = "canceled" if remaining != "0" else "filled"
                        if not defer_position:
                            position = str(Decimal(position) - filled)
                    elif stop:
                        remaining = order["s"]
                        if action["grouping"] == "normalTpsl":
                            status = "waitingForFill"
                    else:
                        remaining = str(Decimal(order["s"]) - 4)
                        position = "4"
                        filled = Decimal(4)
                    orders[order["c"]] = (
                        {
                            "coin": XYZ[0],
                            "cloid": order["c"],
                            "oid": len(orders) + 1,
                            "side": "B" if order["b"] else "A",
                            "origSz": order["s"],
                            "sz": remaining,
                            "reduceOnly": reduce,
                            "isTrigger": bool(stop),
                            "orderType": "Stop Market" if stop else "Limit",
                            "triggerPx": stop["triggerPx"] if stop else "0",
                        },
                        status,
                    )
                    if filled:
                        fills.append(
                            {
                                "coin": XYZ[0],
                                "oid": orders[order["c"]][0]["oid"],
                                "tid": len(fills) + 1,
                                "time": current,
                                "side": "B" if order["b"] else "A",
                                "sz": str(filled),
                                "px": order["p"],
                                "fee": "0.1",
                                "feeToken": "USDC",
                                "startPosition": before,
                            }
                        )
            return {"status": "ok"}

    def now():
        return current

    source = AccountSource(policy, now=now, post=get_info)

    def host():
        return ExecutionHost(tmp_path, policy, source, Transport(), approved=True, now=now)

    def quote(bid="200", ask="201"):
        return Quote.model_validate(
            cfg["quotes"][0]
            | {
                "known": current,
                "expires": current + MINUTE,
                "bid": bid,
                "ask": ask,
                "public_evidence": {"mark_price": bid},
            }
        )

    with host() as first:
        with pytest.raises(RuntimeError, match="already_running"):
            host()
        first.prepare(
            script,
            quote(),
            frozen=frozen,
            delivered=t,
            asset=110000,
            stop_limit=Decimal(179),
            initial_margin=Decimal("0.1"),
            flatten=30 * MINUTE,
        )
        assert first.step()["state"] == "entry_paused"
        current += 5
        assert first.step(permit_entry=True)["state"] == "submitted_unknown"
    with host() as restarted:
        for _ in range(rejected_repairs):
            current += 5
            assert restarted.step(quote())["operation"] == "repair_stop"
            (order,) = sent.pop()["orders"]
            key = order["c"]
            row, _ = orders[key]
            orders[key] = (row, "badTriggerPxRejected")
            rejected_stops.append(key)
    with host() as restarted:
        current += 5
        assert restarted.step(quote(), stopping=lambda: True)["operation"] == "repair_stop"
        if rejected_stops:
            unseen = sent[-1]["orders"][0]["c"]
            assert restarted.ledger.current()["independent_stops"] == (unseen,)
        current += 5
        assert restarted.step(quote())["operation"] == "cancel_entry"
        current += 5
        assert restarted.step(quote())["state"] == "protected"
        current += 5
        defer_position = True
        assert restarted.step(quote("240", "241"))["operation"] == "reduce_target:0"
        (target,) = sent[-1]["orders"]
        assert (target["r"], target["b"], target["s"], target["p"]) == (True, False, "2", "240")
        protection = sent[1]["orders"][0]["c"]
        assert orders[protection][1] == "open"
        current += 5
        with pytest.raises(ValueError, match="position has not reflected"):
            restarted.step(quote("240", "241"))
    with host() as restarted:
        defer_position = False
        position = "3"
        current += 5
        assert restarted.step(quote("240", "241")) == {"state": "protected"}
        assert len(sent) == 4
        current += 15_000
        assert restarted.step(quote("240", "241"))["operation"] == "reduce_target:0"
        assert sent[-1]["orders"][0]["s"] == "1"
        current += 5
        assert restarted.step(quote("240", "241"))["operation"] == "tighten_stop"
        (tightened,) = sent[-1]["orders"]
        assert (tightened["s"], tightened["t"]["trigger"]["triggerPx"]) == (
            "2",
            "201" if declared else "200",
        )
        assert orders[protection][1] == "open"
    with host() as restarted:
        current += 5
        assert restarted.step(quote("240", "241"))["operation"] == "cancel_looser_stop"
        assert orders[tightened["c"]][1] == "open"
        assert orders[protection][1] == "canceled"
        current = 30 * MINUTE
        assert restarted.step(quote("225", "226"))["operation"] == (
            "reduce_rule:1" if declared else "reduce_time"
        )
        (flatten_order,) = sent[-1]["orders"]
        assert (flatten_order["s"], flatten_order["p"], flatten_order["t"]) == (
            "2",
            "224",
            {"limit": {"tif": "Ioc"}},
        )
        assert orders[tightened["c"]][1] == "open"
        current += 5
        assert restarted.step(quote())["operation"] == "cancel_flat_stop"
        current += 5
        records = []
        service = ExecutionService(restarted, None, None, None, paused=lambda: False, now=now)
        service.stopping = True
        service.run(sleep=lambda _: None, emit=lambda record, **_: records.append(record))
        assert records == [
            '{"draining":true,"state":"terminal"}',
            '{"draining":true,"state":"flat"}',
        ]
        current += 5
        (context,) = restarted.ledger.accounting_contexts()
        assert set(rejected_stops) <= set(context["order_ids"])
        outcome = source.settlement(context)
        assert Decimal(outcome["net_cash"]) == Decimal("127.6")
        extended = [*fills[:-1], fills[-1] | {"time": 61 * MINUTE}]
        observed = {
            key: order_status({"status": "order", "order": {"order": row, "status": status}})
            for key, (row, status) in orders.items()
        }
        with pytest.raises(ValueError, match="funding coverage"):
            closed_trade(context, observed, extended, [])
        funding = [
            {
                "time": 60 * MINUTE,
                "hash": "fixture",
                "delta": {"coin": XYZ[0], "type": "funding", "szi": "2", "usdc": "-1"},
            }
        ]
        funded = closed_trade(context, observed, extended, funding)
        assert Decimal(funded["net_cash"]) == Decimal("126.6")
        book = Cashbook(restarted.ledger.path, RiskLimits(version="a" * 64), Decimal(220))
        book.record(context["id"], outcome)
        book.record(context["id"], outcome)
        assert book.admit(current) is None
        assert book.recorded() == {context["id"]}
        fills[-1]["sz"] = "1"
        with pytest.raises(ValueError, match="explain"):
            source.settlement(context)
    assert len(sent) == 9


@pytest.mark.parametrize("sign", [1, -1])
def test_p2_crossed_partial_stop_reduces_then_cancels_only_when_flat(tmp_path, sign):
    from types import SimpleNamespace

    from pa_agent.ict_bot.playbook.account import AccountReading
    from pa_agent.ict_bot.playbook.execution import AccountView, ExecutionPolicy, OrderView
    from pa_agent.ict_bot.playbook.execution_host import ExecutionHost
    from pa_agent.ict_bot.playbook.playbook_paper import Quote, Script

    rows, cfg, reply = inputs()
    frozen = brief(rows, XYZ, reply["asof"], cfg["sessions"], episode_identity(cfg))
    short = {"direction": "short", "stop": "220", "targets": [{"price": "160", "fraction": "1"}]}
    script = Script.model_validate(reply["script"] | (short if sign == -1 else {}))
    delivered = now = reply["delivered"]
    policy = ExecutionPolicy(
        account="0x" + "a" * 40,
        market=XYZ[0],
        network="testnet",
        max_notional="10000",
        risk_cash="220",
        max_account_age_ms=5000,
    )
    base_account = AccountView(
        account=policy.account,
        market=XYZ[0],
        network=policy.network,
        known=now,
        complete=True,
        position="0",
        available_margin="10000",
        open_orders=(),
    )
    account, parent, settled = base_account, None, ()
    source = SimpleNamespace(
        policy=policy,
        entry_asset=lambda: 110000,
        read=lambda *_: AccountReading(account, parent, settled),
    )
    sent = []

    def submit(action, *, expires_after):
        assert now < expires_after
        sent.append(action)
        return {"status": "ok"}

    transport = SimpleNamespace(account=policy.account, network=policy.network, submit=submit)

    def owner():
        return ExecutionHost(tmp_path, policy, source, transport, approved=True, now=lambda: now)

    def quote(bid, *, depth=1000):
        return Quote.model_validate(
            cfg["quotes"][0]
            | {
                "known": now,
                "expires": now + 1000,
                "bid": str(bid),
                "ask": str(bid + 1),
                "depth_quantity": str(depth),
                "public_evidence": {"mark_price": str(bid)},
            },
        )

    with owner() as host:
        host.prepare(
            script,
            quote(200 if sign == 1 else 199),
            frozen=frozen,
            delivered=delivered,
            asset=110000,
            stop_limit=script.stop - sign,
            initial_margin=Decimal("0.1"),
        )
        now += 1
        assert host.step(permit_entry=True)["state"] == "submitted_unknown"
    entry, attached = sent[0]["orders"]
    parent = OrderView(
        client_id=entry["c"],
        state="open",
        quantity=entry["s"],
        filled="2",
        reduce_only=False,
        is_buy=sign == 1,
    )
    inactive_stop = OrderView(
        client_id=attached["c"],
        state="open",
        quantity=attached["s"],
        filled="0",
        reduce_only=True,
        is_buy=sign == -1,
        trigger_price=script.stop,
    )

    def observe(position, *, parent_fill=None, exit_fill=None, action=None, elapsed=1):
        nonlocal now, account, parent, settled
        now += elapsed
        if parent_fill is not None:
            parent = parent.model_copy(update={"filled": Decimal(parent_fill)})
        account = base_account.model_copy(
            update={
                "known": now,
                "position": Decimal(position * sign),
                "open_orders": (parent, inactive_stop),
            },
        )
        settled = (
            ()
            if action is None
            else (
                OrderView(
                    client_id=action["c"],
                    state="filled" if Decimal(action["s"]) == exit_fill else "cancelled",
                    quantity=action["s"],
                    filled=str(exit_fill),
                    reduce_only=True,
                    is_buy=sign == -1,
                ),
            )
        )

    crossed = int(script.stop) - sign
    observe(2)
    with owner() as host:
        assert host.step() == {"state": "protection_required"}
        observe(2)
        assert host.step(quote(crossed, depth=1)).get("operation") == "reduce_unprotected"
    (first,) = sent[-1]["orders"]
    assert (first["r"], first["b"], first["s"], first["t"]) == (
        True,
        sign == -1,
        "1",
        {"limit": {"tif": "Ioc"}},
    )
    observe(3, parent_fill=3)
    with owner() as host:
        # While the IOC outcome is unknown, no retry or cancellation may leave the host.
        assert host.step(quote(crossed)) == {"state": "protection_required"}
        assert len(sent) == 2
        # An acknowledged fill with a stale position must also wait, even with a new parent fill.
        observe(3, action=first, exit_fill=1)
        with pytest.raises(ValueError, match="position has not reflected"):
            host.step(quote(crossed))

    observe(2, action=first, exit_fill=1, elapsed=15000)
    with owner() as host:
        # The recovered mark does not erase the durable stop breach.
        assert host.step(quote(int(script.stop) + sign)).get("operation") == "reduce_unprotected"
    (second,) = sent[-1]["orders"]
    assert second["r"] and second["s"] == "2"
    observe(0, action=second, exit_fill=2)
    with owner() as host:
        assert now < script.expires
        assert host.step()["operation"] == "cancel_entry"
    assert sent[-1] == {
        "type": "cancelByCloid",
        "cancels": [{"asset": 110000, "cloid": entry["c"]}],
    }

    # A fill racing the cancellation remains part of this intent.
    observe(1, parent_fill=4, elapsed=15000)
    parent = parent.model_copy(update={"state": "cancelled"})
    account = account.model_copy(update={"open_orders": ()})
    with owner() as host:
        assert host.step(quote(int(script.stop) + sign))["operation"] == "reduce_unprotected"
    (late_exit,) = sent[-1]["orders"]
    assert late_exit["r"] and late_exit["s"] == "1"


def test_execution_risk_limits_reserve_loss_budget_and_latch_version_stop(tmp_path):
    from datetime import datetime

    from pa_agent.ict_bot.playbook.cashbook import Cashbook, RiskLimits
    from pa_agent.ict_bot.playbook.playbook_market import NY

    now = int(datetime(2026, 11, 5, 10, tzinfo=NY).timestamp() * 1000)
    day = 1440 * MINUTE

    def book(name, returns, **limits):
        result = Cashbook(
            tmp_path / (name + ".sqlite"), RiskLimits(version="a" * 64, **limits), Decimal(1)
        )
        for index, (net, offset) in enumerate(returns):
            result.record(
                str(index), {"traded": True, "net_cash": str(net), "closed_at": now - offset}
            )
        return result

    assert book("empty", []).admit(now) is None
    assert book("daily_boundary", [(-1, 0)]).admit(now) is None
    assert book("daily", [(-2, 0)]).admit(now) == "daily_loss_budget"
    assert book("weekly_boundary", [(-4, day)]).admit(now) is None
    assert book("weekly", [(-5, day)]).admit(now) == "weekly_loss_budget"
    assert book("two_losses", [("-0.1", 0)] * 2).admit(now) is None
    assert book("streak", [("-0.1", 0)] * 3).admit(now) == "consecutive_loss_stop"
    assert book("yesterday_streak", [("-0.1", day)] * 3).admit(now) is None
    assert book("below_drawdown", [("-14.999", 14 * day)]).admit(now) is None
    drawdown = book("drawdown", [(-15, day)])
    assert drawdown.admit(now) == "version_drawdown_stop"
    assert drawdown.admit(now + 14 * day) == "version_drawdown_stop"
    expectation = book("expectation", [("-0.1", offset * day) for offset in range(1, 41)])
    assert expectation.admit(now) == "version_expectation_stop"
    assert (
        book("insufficient_samples", [("-0.1", offset * day) for offset in range(1, 40)]).admit(now)
        is None
    )
    varied = [("-0.1" if offset % 2 else "0.1", offset * day) for offset in range(1, 41)]
    assert book("nonnegative_upper_bound", varied).admit(now) is None


def test_playbook_host_runs_session_and_recovers_received_decision(tmp_path):
    from datetime import datetime

    from pa_agent.ict_bot.playbook.host import Host
    from pa_agent.ict_bot.playbook.playbook_market import NY
    from pa_agent.ict_bot.playbook.playbook_paper import Quote

    start = int(datetime(2026, 11, 4, 9, 30, tzinfo=NY).timestamp() * 1000)
    m = MINUTE
    end = start + 390 * m
    opening = start + 15 * m
    manifest = {
        "markets": list(XYZ),
        "sessions": [[start, end]],
        "flatten": end - m,
        "risk_cash": "220",
        "max_loss_cash": "440",
    }
    path = tmp_path / "host.sqlite"

    def restart():
        return Host(path, manifest, opening=opening, teaching="fixture teaching", max_tasks=2)

    def bars(first, last):
        return [
            Bar(
                market,
                start + i * m,
                start + (i + 1) * m,
                start + (i + 1) * m,
                "200",
                "201",
                "179" if i == 23 else "199",
                "200",
                market,
            )
            for market in XYZ
            for i in range(first, last)
        ]

    host = restart()
    host.ingest(bars(0, 15), None, now=opening)
    host.step(opening)
    task, packet = host.claim(now=opening)
    host.receive(
        task,
        delivered=opening + 1,
        raw={
            "snapshot": packet["brief"]["snapshot"],
            "mode": "observe",
            "thesis": "fixture watch",
            "refs": [],
            "watch": "200",
            "expires": opening + 6 * m,
        },
    )
    trigger = start + 20 * m
    host.ingest(bars(15, 20), None, now=trigger)
    assert host.step(trigger)["events"][-1]["event"] == "review_required"
    task, packet = host.claim(now=trigger)
    host = restart()
    assert host.claim(now=trigger) is None
    known = trigger + 1
    quote = Quote.model_validate(
        inputs()[1]["quotes"][0] | {"known": known, "expires": trigger + m}
    )
    host.ingest((), quote, now=known)
    frozen = packet["brief"]
    anchor = frozen["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    host.receive(
        task,
        delivered=known,
        raw={
            "snapshot": frozen["snapshot"],
            "mode": "approved",
            "thesis": "fixture approval",
            "refs": [anchor],
            "structure_ref": anchor,
            "expires": start + 25 * m,
            "direction": "long",
            "entry": "200",
            "stop": "180",
            "targets": [{"price": "240", "fraction": "1"}],
        },
    )
    # Simulate exit after durable response, before installing the Paper plan.
    host = restart()
    assert host.step(known)["paper"][0]["status"] == "pending"
    for i in range(20, 390):
        now = start + (i + 1) * m
        host.ingest(bars(i, i + 1), None, now=now)
        # The full day is ingested; report at fill, stop and session end.
        if i in (21, 23, 389):
            result = host.step(now)
    (trade,) = result["paper"]
    assert trade["status"] == "closed"
    assert [event[0] for event in trade["events"]] == [
        "entry_assumption",
        "stop_conservative_assumption",
    ]
    assert host.status()["tasks"] == {"received": 2}
    assert restart().step(end) == result


def test_playbook_public_cost_changes_and_stale_book_are_rejected():
    import pytest

    from pa_agent.ict_bot.playbook.cost import CostPolicy, from_public, market_observation

    policy = CostPolicy(
        valid_until=10000,
        growth_mode="enabled",
        deployer_fee_scale="1",
        maker="0.00003",
        taker="0.00009",
        min_notional="10",
        multiplier="1",
        max_spread="2",
        slippage_points="2",
        funding_rate_stress="0.0001",
        funding_periods=2,
        price_tick="1",
        max_age_ms=3000,
        max_mark_oracle_bps="50",
    )
    book = {
        "coin": XYZ[0],
        "time": 1000,
        "levels": [
            [{"px": "200", "sz": "3"}, {"px": "196", "sz": "99"}],
            [{"px": "201", "sz": "4"}],
        ],
    }
    asset = {"name": XYZ[0], "growthMode": "enabled", "deployerFeeScale": "1", "szDecimals": 4}
    meta = [{"universe": [asset]}, [{"funding": "0", "markPx": "201", "oraclePx": "201"}]]
    quote = from_public(policy, book, meta, 1200)
    assert quote.depth_quantity == 3 and quote.expires == 4000
    assert quote.funding_per_unit > 0
    with pytest.raises(ValueError, match="stale"):
        from_public(policy, book, meta, 4000)
    asset["growthMode"] = "disabled"
    with pytest.raises(ValueError, match="terms changed"):
        from_public(policy, book, meta, 1200)
    management, _, _ = market_observation(
        policy.model_copy(update={"valid_until": 1100}),
        book,
        meta,
        1200,
        management=True,
    )
    assert management.expires == 4000 and management.slippage == Decimal(2)


def test_compact_model_reads_only_frozen_facts_and_preserves_round_receipts(tmp_path):
    import json
    import sqlite3
    from contextlib import closing

    import pytest

    from pa_agent.ict_bot.playbook.compact import PROTOCOL, FrozenCatalogue
    from pa_agent.ict_bot.playbook.model import ApprovedModel, Batch, runtime_identity
    from pa_agent.ict_bot.playbook.runner import MODEL_CONTRACT, digest
    from pa_agent.ict_bot.research_batch import state_identity
    from pa_agent.ict_bot.research_budget import HISTORY_SHA256
    from pa_agent.ict_bot.wake import WakePolicy, WakeStore

    rows, cfg, reply = inputs()
    frozen = brief(rows, XYZ, reply["asof"], cfg["sessions"], episode_identity(cfg))
    catalog = FrozenCatalogue(frozen)
    catalog.brief()
    detail = frozen["markets"][XYZ[0]]["measurements"][0]["id"]
    anchor = reply["script"]["structure_ref"]
    alias, anchor_alias = catalog.aliases[detail], catalog.aliases[anchor]
    draft = reply["script"] | {"refs": [anchor_alias, alias], "structure_ref": anchor_alias}
    with pytest.raises(ValueError, match="unread"):
        catalog.resolve(draft)
    failed = catalog.call(
        "read_facts", json.dumps({"snapshot": "wrong", "market": XYZ[0], "ids": [alias]})
    )
    assert "error" in failed
    with pytest.raises(ValueError, match="unread"):
        catalog.resolve(draft)
    budget = tmp_path / "original"
    path = budget / "observations.sqlite"
    WakeStore(path, "original", WakePolicy())
    state, profile = tmp_path / "paper", {"teaching": "fixture"}
    fixture_release(profile, budget)
    now = reply["delivered"]
    batch = Batch.model_validate(
        {
            "protocol": PROTOCOL,
            "approved_for_execution": True,
            "batch_id": "tools",
            "state_sha256": state_identity(state),
            "budget_root_sha256": state_identity(budget),
            "profile_sha256": digest(profile),
            "runtime_sha256": runtime_identity(),
            "history_sha256": HISTORY_SHA256,
            "model": "fixture",
            "starts_ms": now - 1,
            "ends_ms": now + MINUTE,
            "max_tasks": 1,
            "max_input_bytes": 100_000,
            "max_output_tokens": 128,
            "max_reported_tokens": 1000,
            "timeout_seconds": 30,
        }
    )
    packet = {
        "brief": frozen,
        "version": profile["release"],
        "teaching": "fixture",
        "wake": "opening",
        "deadline": now + MINUTE,
        "contract": MODEL_CONTRACT,
    }
    requests = []

    def send(request, timeout, key):
        assert request["store"] is False and request["parallel_tool_calls"] is False
        assert 0 < timeout <= 30 and key == "fixture"
        requests.append(request)
        if len(requests) == 1:
            output = [
                {"type": "reasoning", "id": "rs", "summary": [], "encrypted_content": "opaque"},
                {
                    "type": "function_call",
                    "id": "fc",
                    "call_id": "read1",
                    "name": "read_facts",
                    "arguments": json.dumps(
                        {"snapshot": frozen["snapshot"], "market": XYZ[0], "ids": [alias]}
                    ),
                },
            ]
        else:
            assert any(item.get("encrypted_content") == "opaque" for item in request["input"])
            tool = next(
                item for item in request["input"] if item.get("type") == "function_call_output"
            )
            assert json.loads(tool["output"])["facts"][0]["id"] == alias
            output = [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(draft)}],
                }
            ]
        return {
            "status": "completed",
            "usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
            "output": output,
        }

    model = ApprovedModel(batch, state, budget, profile, "fixture", now=lambda: now, send=send)
    result = model(packet)
    assert result.raw["refs"] == [anchor, detail] and result.usage["total_tokens"] == 300
    assert result.audit["provider_rounds"] == 2 and len(result.audit["tools"]) == 1
    assert model(packet).failure == "model_attempt_already_claimed"
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM ict_playbook_round").fetchone()[0] == 3
        assert db.execute("SELECT COUNT(*) FROM ict_wake_job").fetchone()[0] == 1


def test_approved_model_uses_original_budget_and_does_not_retry(tmp_path):
    import json
    import sqlite3
    from contextlib import closing
    from dataclasses import replace
    from datetime import datetime

    import pytest

    from pa_agent.ict_bot.playbook.execution_service import Approval, ForwardReceiptSource
    from pa_agent.ict_bot.playbook.host import Host
    from pa_agent.ict_bot.playbook.model import PROTOCOL, ApprovedModel, Batch, runtime_identity
    from pa_agent.ict_bot.playbook.playbook_market import NY
    from pa_agent.ict_bot.playbook.runner import digest
    from pa_agent.ict_bot.playbook.supervisor import session_settings
    from pa_agent.ict_bot.research_batch import state_identity
    from pa_agent.ict_bot.research_budget import HISTORY_SHA256, missing_history_slots
    from pa_agent.ict_bot.wake import WakePolicy, WakeStore

    original = tmp_path / "original"
    path = original / "observations.sqlite"
    WakeStore(path, "original", WakePolicy())
    state = tmp_path / "forward"
    state.mkdir()
    rows, _, reply = inputs()
    start = int(datetime(2026, 11, 4, 9, 30, tzinfo=NY).timestamp() * 1000)
    day = "2026-11-04"
    opening = start + reply["asof"]
    profile = {
        "teaching": "fixture",
        "cost_policy": {},
        "risk": {"risk_cash": "220", "max_loss_cash": "440"},
        "calendar": {
            "source": "fixture",
            "verified_at": day,
            "days": {
                day: {
                    "opening": opening,
                    "flatten": start + 30 * MINUTE,
                    "sessions": [[start, start + 60 * MINUTE]],
                }
            },
        },
    }
    fixture_release(profile, original, protocol=PROTOCOL)
    manifest, _ = session_settings(profile, day)
    session_root = state / "approved-sessions" / profile["release"]["release_id"]
    session_root.mkdir(parents=True)
    session = session_root / f"session-{day}.sqlite"
    host = Host(session, manifest, opening=opening, teaching="fixture", max_tasks=2)
    host.observe_calendar(
        {
            "ready": True,
            "missing_sources": [],
            "events": [],
            "start": start,
            "end": start + 60 * MINUTE,
            "expires": start + 60 * MINUTE,
            "sources": [{"source": name, "known": opening} for name in ("bls", "bea", "fed")],
        },
        now=opening,
    )
    host.ingest(
        [
            replace(row, start=start + row.start, end=start + row.end, known=start + row.known)
            for row in rows
            if row.known <= reply["asof"]
        ],
        None,
        now=opening,
    )
    host.step(opening)
    task, packet = host.claim(now=opening)
    anchor = packet["brief"]["markets"][XYZ[0]]["frames"]["15"][0]["id"]
    reply["script"].update(
        snapshot=packet["brief"]["snapshot"],
        refs=[anchor],
        structure_ref=anchor,
        expires=start + reply["script"]["expires"],
    )
    now = start + reply["delivered"]
    plan = {
        "protocol": PROTOCOL,
        "approved_for_execution": False,
        "batch_id": "fixture",
        "state_sha256": state_identity(state),
        "budget_root_sha256": state_identity(original),
        "profile_sha256": digest(profile),
        "runtime_sha256": runtime_identity(),
        "history_sha256": HISTORY_SHA256,
        "model": "fixture",
        "starts_ms": now - 10,
        "ends_ms": now + MINUTE,
        "max_tasks": 2,
        "max_input_bytes": 100000,
        "max_output_tokens": 128,
        "max_reported_tokens": 1000,
        "timeout_seconds": 30,
    }
    with pytest.raises(ValueError, match="approved batch"):
        ApprovedModel(Batch.model_validate(plan), state, original, profile, "fixture")
    calls = []

    def send(request, timeout, key):
        assert request["tools"] == [] and request["store"] is False and key == "fixture"
        assert 0 < timeout <= 30
        calls.append(request)
        return {
            "status": "completed",
            "usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(reply["script"])}],
                }
            ],
        }

    batch = Batch.model_validate(plan | {"approved_for_execution": True})
    model = ApprovedModel(batch, state, original, profile, "fixture", now=lambda: now, send=send)
    first = model(packet)
    assert first.raw == reply["script"] and first.usage["total_tokens"] == 150
    approval = Approval.model_validate(
        {
            "policy": {
                "account": "0x" + "a" * 40,
                "market": XYZ[0],
                "network": "testnet",
                "max_notional": "10000",
                "risk_cash": "220",
                "max_account_age_ms": 5000,
            },
            "signer": "0x" + "b" * 40,
            "asset": 110000,
            "owner_root_sha256": "a" * 64,
            "batch_sha256": digest(batch.model_dump()),
            "task": task,
            "entry_until": batch.ends_ms,
            "approved_for_exchange": False,
        }
    )
    receipts = ForwardReceiptSource(approval, state, profile, batch, original)
    assert receipts.read(now) is None
    host.receive(task, delivered=now + 1, raw=first.raw)
    entry = receipts.read(now + 1)
    assert entry.delivered == now + 1 and entry.script.entry == Decimal(200)
    following = ForwardReceiptSource(
        approval.model_copy(update={"task": None, "follow_batch": True}),
        state,
        profile,
        batch,
        original,
    )
    assert following.read(now + 1) == entry
    assert model(packet).failure == "model_attempt_already_claimed"
    assert len(calls) == 1
    with closing(sqlite3.connect(path)) as db:
        assert len(missing_history_slots(db)) == 7
        assert db.execute("SELECT outcome FROM ict_wake_job").fetchall() == [
            ("playbook_budget_debit",)
        ]
    with closing(sqlite3.connect(session)) as db, db:
        db.execute(
            "UPDATE receipts SET body=json_set(body, '$.raw.entry', '199') WHERE task=?", (task,)
        )
    with pytest.raises(ValueError, match="lineage"):
        receipts.read(now + 1)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM ict_research_carryover")
    assert model._claim("b" * 64, packet) == (None, "original_research_history_inconsistent")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM ict_wake_job").fetchone()[0] == 1

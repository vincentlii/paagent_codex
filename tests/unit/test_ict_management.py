"""Bounded event-driven management decisions cannot add or widen exposure."""

from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.management import (
    ManagementDecision,
    paper_context,
    validate_decision,
)
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar
from pa_agent.ict_bot.playbook.playbook_paper import Quote, Script
from pa_agent.ict_bot.playbook.runner import brief, episode_identity
from pa_agent.ict_bot.playbook.scenario_engine import Session


def inputs():
    rows = [
        Bar(
            market,
            i * MINUTE,
            (i + 1) * MINUTE,
            (i + 1) * MINUTE,
            "100",
            "102" if i < 20 else "112",
            "98",
            "101",
            market,
        )
        for market in XYZ
        for i in range(35)
    ]
    quote = Quote(
        market=XYZ[0],
        known=15 * MINUTE,
        expires=40 * MINUTE,
        basis="paper_observed_inputs",
        bid="100",
        ask="101",
        maker="0",
        taker="0",
        slippage="0",
        funding_per_unit="0",
        depth_quantity="1000",
        tick="1",
        lot="1",
        multiplier="1",
        min_notional="1",
    )
    manifest = {
        "engine": "scenario_v1",
        "markets": list(XYZ),
        "sessions": [[0, 60 * MINUTE]],
        "flatten": 40 * MINUTE,
        "until": 35 * MINUTE,
        "risk_cash": "110",
        "max_loss_cash": "200",
        "quotes": [quote.model_dump()],
    }
    frozen = brief(rows, XYZ, 15 * MINUTE, manifest["sessions"], episode_identity(manifest))
    anchor = frozen["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    script = Script(
        snapshot=frozen["snapshot"],
        mode="approved",
        thesis="engineering",
        refs=[anchor],
        structure_ref=anchor,
        expires=30 * MINUTE,
        direction="long",
        entry="100",
        stop="90",
        targets=[{"price": "110", "fraction": "0.5"}, {"price": "120", "fraction": "0.5"}],
        management=[{"when": "target_filled", "target_number": 1, "action": "review"}],
    )
    session = Session(rows, manifest)
    session.receive(
        {"asof": 15 * MINUTE, "delivered": 15 * MINUTE + 1, "script": script.model_dump()}
    )
    return rows, manifest, session


def test_management_event_occurs_once_after_known_first_target_and_survives_checkpoint():
    rows, manifest, session = inputs()
    assert not any(
        event["event"] == "management_required" for event in session.report(20 * MINUTE)["events"]
    )
    report = session.report(21 * MINUTE)
    events = [event for event in report["events"] if event["event"] == "management_required"]
    assert len(events) == 1 and events[0]["known"] == 21 * MINUTE
    assert events[0]["context"]["basis"] == "modeled_paper"
    assert not {"modeled_net_r", "net_cash", "fees", "gross"} & events[0]["context"].keys()
    restored, _ = Session.restore(rows, manifest, session.checkpoint([]), [])
    assert (
        len(
            [
                event
                for event in restored.report(23 * MINUTE)["events"]
                if event["event"] == "management_required"
            ]
        )
        == 1
    )


def test_management_reply_binds_current_position_and_cannot_widen_or_add():
    _, _, session = inputs()
    session.report(21 * MINUTE)
    context = paper_context(session.trade)
    frozen = session.frozen(21 * MINUTE)
    ref = frozen["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    packet = {"brief": frozen, "management": context, "deadline": 21 * MINUTE + 90000}
    raw = {
        "snapshot": frozen["snapshot"],
        "position": context["position"],
        "revision": context["revision"],
        "action": "tighten_stop",
        "stop": "95",
        "refs": [ref],
        "rationale": "engineering structure",
    }
    validate_decision(ManagementDecision.model_validate(raw), packet, 21 * MINUTE + 1)
    with pytest.raises(ValueError, match="widen"):
        validate_decision(
            ManagementDecision.model_validate(raw | {"stop": "89"}), packet, 21 * MINUTE + 1
        )
    with pytest.raises(ValueError):
        ManagementDecision.model_validate(raw | {"action": "add"})
    session.receive(
        {
            "asof": 21 * MINUTE,
            "delivered": 21 * MINUTE + 1,
            "management": raw,
            "context": context,
            "deadline": packet["deadline"],
        }
    )
    assert session.trade.stop == Decimal(95)
    with pytest.raises(ValueError, match=r"position|revision"):
        validate_decision(
            ManagementDecision.model_validate(raw),
            packet | {"management": paper_context(session.trade)},
            21 * MINUTE + 2,
        )


def test_host_queues_one_separate_management_task_and_recovers_delivered_result(tmp_path):
    from pa_agent.ict_bot.playbook.host import Host

    rows, manifest, seed = inputs()
    config = {key: value for key, value in manifest.items() if key not in ("quotes", "until")}

    def reopen():
        return Host(
            tmp_path / "session.sqlite",
            config,
            opening=15 * MINUTE,
            teaching="engineering",
            max_tasks=3,
        )

    host = reopen()
    host.ingest(
        [bar for bar in rows if bar.known <= 15 * MINUTE],
        Quote.model_validate(manifest["quotes"][0]),
        now=15 * MINUTE,
    )
    host.step(15 * MINUTE)
    first_task, _first = host.claim(now=15 * MINUTE + 1)
    host.receive(
        first_task,
        delivered=15 * MINUTE + 2,
        raw=seed.trade.script.model_dump(),
    )
    host.ingest([bar for bar in rows if bar.known <= 21 * MINUTE], None, now=21 * MINUTE)
    host.step(21 * MINUTE)
    task, packet = host.claim(now=21 * MINUTE + 1)
    assert task != first_task and packet["management"]["basis"] == "modeled_paper"
    assert packet["management_trigger"]["kind"] == "target_filled"
    assert packet["deadline"] <= 21 * MINUTE + 90000
    assert "net_cash" not in str(packet)
    raw = {
        "snapshot": packet["brief"]["snapshot"],
        "position": packet["management"]["position"],
        "revision": packet["management"]["revision"],
        "action": "exit_all",
        "stop": None,
        "refs": [],
        "rationale": "engineering invalidation",
    }
    host.receive(task, delivered=21 * MINUTE + 2, raw=raw)
    host = reopen()
    host.ingest([bar for bar in rows if bar.known <= 23 * MINUTE], None, now=23 * MINUTE)
    report = host.step(23 * MINUTE)
    assert report["paper"][0]["status"] == "closed"
    assert any(event["event"] == "management_applied" for event in report["events"])


def test_management_tool_call_uses_bounded_schema_and_original_management_budget(tmp_path):
    import json
    import sqlite3
    from contextlib import closing

    from pa_agent.ict_bot.playbook.compact import PROTOCOL
    from pa_agent.ict_bot.playbook.management import CONTRACT
    from pa_agent.ict_bot.playbook.model import ApprovedModel, Batch, runtime_identity
    from pa_agent.ict_bot.playbook.releases import Releases
    from pa_agent.ict_bot.playbook.runner import digest
    from pa_agent.ict_bot.research_batch import state_identity
    from pa_agent.ict_bot.research_budget import HISTORY_SHA256
    from pa_agent.ict_bot.wake import WakePolicy, WakeStore

    _, _, session = inputs()
    session.report(21 * MINUTE)
    context = paper_context(session.trade)
    now = 21 * MINUTE + 1
    budget, state = tmp_path / "budget", tmp_path / "paper"
    WakeStore(budget / "observations.sqlite", "fixture", WakePolicy())
    profile = {
        "teaching": "fixture",
        "model_batch": {
            "model": "fixture",
            "protocol": PROTOCOL,
            "max_output_tokens": 128,
            "timeout_seconds": 30,
        },
    }
    releases = Releases(budget / "playbook-releases.sqlite")
    candidate = releases.candidate(profile)
    releases.publish(
        candidate["approval"]
        | {"approved": True, "reviewer": "fixture", "rationale": "No external calls"}
    )
    profile["release"] = candidate["settings_binding"]
    batch = Batch(
        protocol=PROTOCOL,
        approved_for_execution=True,
        batch_id="fixture",
        state_sha256=state_identity(state),
        budget_root_sha256=state_identity(budget),
        profile_sha256=digest(profile),
        runtime_sha256=runtime_identity(),
        history_sha256=HISTORY_SHA256,
        model="fixture",
        starts_ms=now - 1,
        ends_ms=now + 120000,
        max_tasks=2,
        max_input_bytes=100000,
        max_output_tokens=128,
        max_reported_tokens=1000,
        timeout_seconds=30,
    )
    packet = {
        "brief": session.frozen(21 * MINUTE),
        "management": context,
        "teaching": "fixture",
        "wake": "manage:fixture",
        "deadline": now + 80000,
        "contract": CONTRACT,
        "version": profile["release"],
    }
    raw = {
        "snapshot": packet["brief"]["snapshot"],
        "position": context["position"],
        "revision": context["revision"],
        "action": "hold",
        "stop": None,
        "refs": [],
        "rationale": "frozen invalidation has not occurred",
    }
    calls = []

    def send(request, *_):
        calls.append(request)
        schema = request["text"]["format"]["schema"]
        assert schema["properties"]["action"]["enum"] == ["hold", "tighten_stop", "exit_all"]
        assert "entry" not in schema["properties"] and "quantity" not in schema["properties"]
        return {
            "status": "completed",
            "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(raw)}],
                }
            ],
        }

    model = ApprovedModel(batch, state, budget, profile, "fixture", now=lambda: now, send=send)
    result = model(packet)
    assert result.raw["action"] == "hold" and not result.admission_failure
    assert model(packet).failure == "model_attempt_already_claimed" and len(calls) == 1
    with closing(sqlite3.connect(budget / "observations.sqlite")) as db:
        debit = json.loads(db.execute("SELECT payload FROM ict_wake_job").fetchone()[0])
        assert debit["scheduling_context"]["budget_kind"] == "management"


@pytest.mark.parametrize("late,changed", [(True, False), (False, True)])
def test_late_or_stale_management_cannot_cancel_original_protection(late, changed):
    _, _, session = inputs()
    session.report(21 * MINUTE)
    context = paper_context(session.trade)
    frozen = session.frozen(21 * MINUTE)
    if changed:
        session.trade.stop = Decimal(96)
    raw = {
        "snapshot": frozen["snapshot"],
        "position": context["position"],
        "revision": context["revision"],
        "action": "exit_all",
        "stop": None,
        "refs": [],
        "rationale": "fixture",
    }
    session.receive(
        {
            "asof": 21 * MINUTE,
            "delivered": 21 * MINUTE + (90000 if late else 1),
            "management": raw,
            "context": context,
            "deadline": 21 * MINUTE + 90000,
        }
    )
    assert not session.trade.queued_exit and session.trade.status == "open"
    assert session.trade.stop == Decimal(96 if changed else 90)
    assert session.events[-1]["event"] == "management_rejected"


def test_native_entry_does_not_silently_treat_modeled_review_as_actual_authority(tmp_path):
    from pa_agent.ict_bot.playbook.execution import AccountView, ExecutionPolicy, Ledger

    rows, manifest, seed = inputs()
    at = 15 * MINUTE + 1
    policy = ExecutionPolicy(
        account="0x" + "a" * 40,
        market=XYZ[0],
        network="testnet",
        max_notional="10000",
        risk_cash="110",
        max_account_age_ms=5000,
    )
    account = AccountView(
        account=policy.account,
        market=policy.market,
        network=policy.network,
        known=at,
        complete=True,
        position="0",
        available_margin="10000",
        open_orders=(),
    )
    ledger = Ledger(tmp_path / "execution.sqlite", policy)
    with pytest.raises(ValueError, match="native management review adapter"):
        ledger.prepare(
            seed.trade.script,
            Quote.model_validate(manifest["quotes"][0]),
            account,
            frozen=brief(rows, XYZ, 15 * MINUTE, manifest["sessions"], episode_identity(manifest)),
            now=at,
            delivered=at,
            asset=110000,
            stop_limit=Decimal(89),
            initial_margin=Decimal("0.1"),
        )
    assert ledger.current() is None


def test_opposite_five_minute_swing_review_waits_for_complete_known_close():
    from pa_agent.ict_bot.playbook.management import review_due
    from pa_agent.ict_bot.playbook.scenarios import ManagementRule

    _, _, session = inputs()
    rule = ManagementRule(when="opposite_swing_close", action="review")
    lows = [100, 98, 90, 95, 96, 85]
    rows = [
        Bar(
            XYZ[0],
            i * MINUTE,
            (i + 1) * MINUTE,
            (i + 1) * MINUTE + (MINUTE if i == 29 else 0),
            str(lows[i // 5] + 2),
            str(lows[i // 5] + 5),
            str(lows[i // 5]),
            str(lows[i // 5] + 1),
            XYZ[0],
        )
        for i in range(30)
    ]
    assert review_due(rule, session.trade.script, rows, 30 * MINUTE, 25 * MINUTE, 0) is None
    event = review_due(rule, session.trade.script, rows, 31 * MINUTE, 25 * MINUTE, 0)
    assert event["kind"] == "opposite_swing_close" and event["known"] == 31 * MINUTE
    assert event["tf"] == 5 and event["k"] == 2
    assert review_due(rule, session.trade.script, rows, 31 * MINUTE, 30 * MINUTE, 0) is None


def test_review_time_and_level_thresholds_are_declared_and_ignore_preposition_prices():
    from pa_agent.ict_bot.playbook.management import review_due
    from pa_agent.ict_bot.playbook.scenarios import ManagementRule

    rows, _, session = inputs()
    rows = [bar for bar in rows if bar.market == XYZ[0]]
    rule = ManagementRule(when="price_beyond", action="review", level={"value": "110"}, side="up")
    assert review_due(rule, session.trade.script, rows, 20 * MINUTE, 17 * MINUTE, 0) is None
    assert (
        review_due(rule, session.trade.script, rows, 21 * MINUTE, 17 * MINUTE, 0)["known"]
        == 21 * MINUTE
    )
    assert review_due(rule, session.trade.script, rows, 21 * MINUTE, 22 * MINUTE, 0) is None
    clock = ManagementRule(when="time", action="review", at=22 * MINUTE)
    assert review_due(clock, session.trade.script, rows, 22 * MINUTE - 1, 17 * MINUTE, 0) is None
    assert (
        review_due(clock, session.trade.script, rows, 22 * MINUTE, 17 * MINUTE, 0)["at"]
        == 22 * MINUTE
    )

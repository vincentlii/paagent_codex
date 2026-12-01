from dataclasses import replace
from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar
from pa_agent.ict_bot.playbook.playbook_paper import Script
from pa_agent.ict_bot.playbook.runner import brief, episode_brief, episode_identity, run_episode
from pa_agent.ict_bot.playbook.scenarios import (
    MORNING_REVERSAL,
    MORNING_REVERSAL_V2,
    Conditions,
    Predicate,
    Scenario,
    validate_scenario,
)


def morning_inputs(entry_policy=MORNING_REVERSAL):
    rows, config, _, envelope = scenario_inputs()
    config["entry_policy"] = entry_policy
    frozen = episode_brief(rows, config, envelope["asof"])
    envelope["script"]["snapshot"] = frozen["snapshot"]
    scenario = envelope["script"]["scenarios"][0]
    chain = scenario["trigger"]["children"]
    for market, predicate in ((XYZ[0], "pair_beyond"), (XYZ[1], "pair_not_beyond")):
        reference = frozen["markets"][market]["frames"]["5"][5]["id"]
        condition = {
            "pred": predicate,
            "market": market,
            "side": "down",
            "level": {"ref": reference, "field": "low"},
            "during": "sweep",
        }
        if market == XYZ[0]:
            chain[1] = condition
        else:
            chain.insert(2, condition)
    return rows, config, frozen, envelope


def test_morning_smt_requires_two_markets_and_complete_observations():
    rows, config, _, envelope = morning_inputs()
    assert run_episode(rows, config, [envelope])["activations"]
    missing = [b for b in rows if not (b.market == XYZ[1] and b.start == 52 * MINUTE)]
    assert not run_episode(missing, config, [envelope])["activations"]
    pair_test = envelope["script"]["scenarios"][0]["trigger"]["children"][2]
    pair_test["market"] = XYZ[0]
    pair_test["level"] = envelope["script"]["scenarios"][0]["trigger"]["children"][1]["level"]
    with pytest.raises(ValueError, match="pending SMT requires"):
        run_episode(rows, config, [envelope])


def test_morning_negative_predicate_preserves_unknown_with_gap():
    rows, _, frozen, envelope = morning_inputs()
    scenario = Scenario.model_validate(envelope["script"]["scenarios"][0])
    predicate = Predicate.model_validate(
        {"pred": "not", "children": [{"pred": "touched", "level": {"value": "95"}}]}
    )
    missing = [b for b in rows if not (b.market == XYZ[0] and b.start == 52 * MINUTE)]
    for actual, expected in ((rows, False), (missing, None)):
        conditions = Conditions(actual, frozen, XYZ[0], Decimal(1), delivered=envelope["delivered"])
        assert conditions.evaluate(predicate, scenario, 60 * MINUTE)[0] is expected


def test_morning_met_smt_checks_causal_two_market_bar_references():
    rows, config, _, envelope = morning_inputs()
    frozen = episode_brief(rows, config, 55 * MINUTE)
    raw = envelope["script"]["scenarios"][0]
    raw["arm_start"] = 56 * MINUTE
    step = next(item for item in raw["process"] if item["step"] == "smt")
    old = [frozen["markets"][market]["frames"]["5"][5]["id"] for market in XYZ]
    observed = [frozen["markets"][market]["frames"]["5"][-1]["id"] for market in XYZ]
    step.update(status="met", refs=[*old, *observed])
    validate_scenario(Scenario.model_validate(raw), frozen, XYZ[0], 55 * MINUTE, 95 * MINUTE)
    step["refs"][-1] = frozen["markets"][XYZ[1]]["frames"]["5"][-2]["id"]
    with pytest.raises(ValueError, match="same contiguous comparison interval"):
        validate_scenario(Scenario.model_validate(raw), frozen, XYZ[0], 55 * MINUTE, 95 * MINUTE)


def test_morning_host_receipt_cannot_approve_without_trigger():
    from pa_agent.ict_bot.playbook.host import decision_envelope

    rows, config, frozen, envelope = morning_inputs()
    anchor = envelope["script"]["refs"][0]
    raw = {
        "snapshot": frozen["snapshot"],
        "mode": "approved",
        "thesis": "fixture",
        "refs": [anchor],
        "structure_ref": anchor,
        "expires": 85 * MINUTE,
        "direction": "long",
        "entry": "106",
        "stop": "89",
        "targets": [{"price": "140", "fraction": "1"}],
    }
    assert (
        decision_envelope(
            {"brief": frozen, "wake": "opening", "deadline": 46 * MINUTE},
            engine="scenario_v1",
            raw=raw,
            failure=None,
            admission_failure=None,
            delivered=envelope["delivered"],
        )["failure"]
        == "invalid_decision"
    )
    direct = envelope | {"script": raw}
    assert not run_episode(rows, config, [direct])["paper"]
    assert run_episode(rows, config, [direct], counterfactual=True)["paper"]


@pytest.mark.parametrize("clock_only", [False, True])
def test_new_morning_receipt_rejects_an_armed_scenario_without_market_invalidation(clock_only):
    from pa_agent.ict_bot.playbook.host import decision_envelope

    for policy, accepted in ((MORNING_REVERSAL, True), (MORNING_REVERSAL_V2, False)):
        rows, config, frozen, envelope = morning_inputs(policy)
        raw = envelope["script"]
        if clock_only:
            window = next(iter(frozen["windows"]))
            raw["scenarios"][0]["invalidation"] = [{"pred": "time_in", "windows": [window]}]
        received = decision_envelope(
            {"brief": frozen, "wake": "opening", "deadline": 46 * MINUTE},
            engine="scenario_v1",
            raw=raw,
            failure=None,
            admission_failure=None,
            delivered=envelope["delivered"],
        )
        if accepted:
            assert "script" in received
        else:
            assert received["failure"] == "invalid_decision"
            with pytest.raises(ValueError, match="market invalidation"):
                run_episode(rows, config, [envelope])


@pytest.mark.parametrize("policy", [MORNING_REVERSAL, MORNING_REVERSAL_V2])
def test_morning_invalidation_survives_paper_fill_and_checkpoint(policy):
    from pa_agent.ict_bot.playbook.scenario_engine import Session

    rows, config, _, envelope = morning_inputs(policy)
    envelope["script"]["scenarios"][0]["invalidation"] = [
        {"pred": "touched", "level": {"value": "130"}, "tf": 5}
    ]
    for touches_entry in (True, False):
        bars = (
            rows
            if touches_entry
            else [
                replace(b, l=Decimal(107))
                if b.market == XYZ[0] and 70 * MINUTE <= b.start < 75 * MINUTE
                else b
                for b in rows
            ]
        )
        session = Session(bars, config)
        session.receive(envelope)
        session.advance(74 * MINUTE)
        resumed, _ = Session.restore(bars, config, session.checkpoint([envelope]), [envelope])
        report = resumed.report(80 * MINUTE)
        (signal,) = [x for x in report["events"] if x["event"] == "conditional_entry_withdrawn"]
        assert signal["activation_at"] == 65 * MINUTE
        assert signal["paper_pending_cancelled"] is not touches_entry
        assert report["paper"][0]["status"] == ("closed" if touches_entry else "cancelled")


def scenario_inputs():
    ranges = [(101, 104)] * 6 + [
        (103, 110),
        (102, 108),
        (101, 106),
        (101, 105),
        (90, 104),
        (103, 112),
        (108, 116),
        (108, 117),
        (104, 110),
        (108, 142),
        (120, 125),
    ]
    rows = []
    for market in XYZ:
        for i in range(len(ranges) * 5):
            low, high = ranges[i // 5] if market == XYZ[0] else (101, 105)
            close = 109 if i // 5 == 11 and market == XYZ[0] else high - 1
            rows.append(
                Bar(
                    market,
                    i * MINUTE,
                    (i + 1) * MINUTE,
                    (i + 1) * MINUTE,
                    str((Decimal(low) + high) / 2),
                    str(high),
                    str(low),
                    str(close),
                    market,
                )
            )
    config = {
        "engine": "scenario_v1",
        "markets": list(XYZ),
        "sessions": [[0, 120 * MINUTE]],
        "flatten": 100 * MINUTE,
        "until": 85 * MINUTE,
        "risk_cash": "170",
        "max_loss_cash": "340",
        "quotes": [
            {
                "market": XYZ[0],
                "known": 45 * MINUTE,
                "expires": 100 * MINUTE,
                "basis": "paper_observed_inputs",
                "bid": "114",
                "ask": "115",
                "maker": "0",
                "taker": "0",
                "slippage": "1",
                "funding_per_unit": "0",
                "depth_quantity": "1000",
                "tick": "1",
                "lot": "1",
                "multiplier": "1",
                "min_notional": "1",
            }
        ],
    }
    frozen = brief(rows, XYZ, 45 * MINUTE, config["sessions"], episode_identity(config))
    anchor = frozen["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    scenario = {
        "scenario_id": "AF10_fixture",
        "setup_ref": "PB-REV-AM",
        "direction": "long",
        "thesis": "Engineering fixture, not a historical author example.",
        "structure_ref": anchor,
        "process": [
            {
                "step": step,
                "status": "pending" if step in ("smt", "displacement_csd") else "met",
                "refs": [] if step in ("smt", "displacement_csd") else [anchor],
                "rationale": "fixture",
            }
            for step in ("htf_dol", "poi", "toi", "smt", "displacement_csd")
        ],
        "arm_start": 46 * MINUTE,
        "arm_end": 90 * MINUTE,
        "trigger": {
            "pred": "all",
            "children": [
                {
                    "pred": "excursion_reclaim",
                    "level": {"value": "100"},
                    "side": "down",
                    "bind": "sweep",
                },
                {
                    "pred": "pair_not_beyond",
                    "market": XYZ[1],
                    "level": {"value": "100"},
                    "side": "down",
                    "during": "sweep",
                },
                {"pred": "close_beyond_swing", "swing_from": "sweep", "side": "up", "bind": "csd"},
                {"pred": "gap_formed", "during": "csd", "side": "up", "bind": "gap"},
            ],
        },
        "order": {
            "entry": {"variable": "gap", "field": "ce"},
            "stop": {"variable": "sweep", "field": "extreme", "offset_ticks": -1},
            "targets": [{"at": {"value": "140"}, "fraction": "1"}],
            "valid_bars": 6,
        },
        "grade": "A+",
    }
    envelope = {
        "asof": 45 * MINUTE,
        "delivered": 45 * MINUTE + 1,
        "script": {
            "snapshot": frozen["snapshot"],
            "mode": "armed",
            "thesis": "fixture",
            "refs": [anchor],
            "expires": 95 * MINUTE,
            "scenarios": [scenario],
        },
    }
    return rows, config, frozen, envelope


def test_future_conditions_bind_first_causal_events_and_execute_without_model():
    rows, config, _, envelope = scenario_inputs()
    result = run_episode(rows, config, [envelope])
    (activation,) = result["activations"]
    assert activation["at"] == 65 * MINUTE
    assert activation["script"]["entry"] == Decimal(106)
    assert activation["script"]["stop"] == Decimal(89)
    assert activation["bindings"]["sweep"]["end"] == 55 * MINUTE
    assert activation["bindings"]["csd"]["end"] == 65 * MINUTE
    assert activation["bindings"]["gap"]["ce"] == "106"
    (trade,) = result["paper"]
    assert trade["status"] == "closed" and Decimal(trade["modeled_net_r"]) == Decimal(2)
    early = run_episode(rows, config | {"until": 64 * MINUTE}, [envelope])
    assert not early["paper"] and not early["activations"]
    assert run_episode(rows, config, [envelope]) == result


@pytest.mark.parametrize("grade,quantity", [("A+", "9"), ("A", "7"), ("B", "4")])
def test_scenario_risk_grade_sizes_down_to_the_original_lot(grade, quantity):
    rows, config, _, envelope = scenario_inputs()
    envelope["script"]["scenarios"][0]["grade"] = grade
    report = run_episode(rows, config, [envelope])
    (admitted,) = [event for event in report["events"] if event["event"] == "admitted"]
    assert admitted["quantity"] == quantity


@pytest.mark.parametrize("retired", [64, 66])
@pytest.mark.parametrize("reason", ["release_not_active", "batch_stopped"])
def test_model_authority_stop_blocks_future_entry_but_preserves_protection(retired, reason):
    rows, config, _, envelope = scenario_inputs()
    config["entry_controls"] = [{"known": retired * MINUTE, "reason": reason}]
    result = run_episode(rows, config, [envelope])
    if retired == 64:
        assert not result["paper"] and not result["activations"]
        assert any(item.get("reason") == reason for item in result["events"])
    else:
        assert result["paper"][0]["status"] == "closed"
        assert Decimal(result["paper"][0]["modeled_net_r"]) == 2


@pytest.mark.parametrize("revision", [False, True])
def test_calendar_revision_gates_new_triggers_but_expiry_preserves_existing_trade(
    tmp_path, revision
):
    import json
    import sqlite3
    from contextlib import closing

    from pa_agent.ict_bot.playbook.execution_service import ForwardReceiptSource
    from pa_agent.ict_bot.playbook.host import Host
    from pa_agent.ict_bot.playbook.playbook_paper import Quote
    from pa_agent.ict_bot.playbook.runner import digest
    from pa_agent.ict_bot.playbook.scenario_engine import Session

    rows, config, _, envelope = scenario_inputs()
    config = config | {"economic_required": True}
    manifest = {key: value for key, value in config.items() if key not in ("quotes", "until")}
    path = tmp_path / "session.sqlite"

    def reopen():
        return Host(path, manifest, opening=45 * MINUTE, teaching="fixture", max_tasks=3)

    first = {
        "ready": True,
        "missing_sources": [],
        "events": [],
        "start": 0,
        "end": 120 * MINUTE,
        "expires": 66 * MINUTE + 1,
        "sources": [{"source": name, "known": 44 * MINUTE} for name in ("bls", "bea", "fed")],
    }
    host = reopen()
    host.observe_calendar(first, now=44 * MINUTE)
    host.ingest(
        [b for b in rows if b.known <= 45 * MINUTE],
        Quote.model_validate(config["quotes"][0]),
        now=45 * MINUTE,
    )
    host.step(45 * MINUTE)
    task, packet = host.claim(now=45 * MINUTE + 1)
    script = envelope["script"] | {"snapshot": packet["brief"]["snapshot"]}
    host.receive(task, delivered=45 * MINUTE + 2, raw=script)
    host.ingest([b for b in rows if b.known <= 60 * MINUTE], None, now=60 * MINUTE)
    host.step(60 * MINUTE)
    if revision:
        amended = first | {
            "expires": 100 * MINUTE,
            "events": [{"kind": "CPI", "known": 63 * MINUTE, "scheduled": 65 * MINUTE}],
        }
        host.observe_calendar(amended, now=63 * MINUTE)
        with pytest.raises(ValueError, match="backdate"):
            host.observe_calendar(first | {"ready": False}, now=60 * MINUTE)
    host = reopen()
    host.ingest([b for b in rows if b.known <= 65 * MINUTE], None, now=65 * MINUTE)
    result = host.step(65 * MINUTE)
    with closing(sqlite3.connect(path)) as db:
        economic = Host.economic_inputs(db)
        frozen = json.loads(
            db.execute("SELECT packet FROM tasks WHERE id=?", (task,)).fetchone()[0]
        )
    reconstructed = Session(rows, config | {"economic_snapshots": economic}).frozen(45 * MINUTE)
    assert digest(reconstructed) == digest(frozen["brief"])
    if revision:
        assert not result["paper"]
        assert any(
            event.get("reason") == "scheduled_release_entry_window" for event in result["events"]
        )
        assert (
            ForwardReceiptSource.calendar_block(path, manifest, 65 * MINUTE)
            == "scheduled_release_entry_window"
        )
    else:
        assert result["activations"]
        verified = ForwardReceiptSource.conditional_receipt(
            path, task, packet["brief"], manifest, 65 * MINUTE + 1
        )
        assert verified[0].entry == 106
        host = reopen()
        host.ingest([b for b in rows if b.known <= 80 * MINUTE], None, now=80 * MINUTE)
        result = host.step(80 * MINUTE)
        assert result["economic_calendar"]["entry_block"] == "economic_calendar_unavailable"
        assert result["paper"][0]["status"] == "closed"
        assert Decimal(result["paper"][0]["modeled_net_r"]) == 2
        assert (
            ForwardReceiptSource.calendar_block(path, manifest, 80 * MINUTE)
            == "economic_calendar_unavailable"
        )


def test_pair_absence_with_missing_minute_stays_unknown_even_under_not():
    rows, _, frozen, envelope = scenario_inputs()
    scenario = Scenario.model_validate(envelope["script"]["scenarios"][0])
    filtered = [b for b in rows if not (b.market == XYZ[1] and b.start == 52 * MINUTE)]
    conditions = Conditions(filtered, frozen, XYZ[0], Decimal(1), delivered=envelope["delivered"])
    assert conditions.evaluate(scenario.trigger, scenario, 65 * MINUTE)[0] is None
    leaf = scenario.trigger.children[1]
    bindings = {"sweep": {"start": 50 * MINUTE, "end": 55 * MINUTE}}
    negated = leaf.__class__(pred="not", children=(leaf,))
    assert conditions._eval(negated, scenario, 65 * MINUTE, bindings, []) is None


def test_condition_schema_rejects_forward_bindings_and_uncovered_process():
    _, _, _, envelope = scenario_inputs()
    raw = envelope["script"]["scenarios"][0]
    original = Scenario.model_validate(raw)
    assert Scenario.model_validate(original.model_dump()) == original
    with pytest.raises(ValueError, match="future or unbound"):
        Scenario.model_validate(
            raw
            | {"trigger": {"pred": "all", "children": list(reversed(raw["trigger"]["children"]))}}
        )
    steps = [
        step | {"status": "pending", "refs": []} if step["step"] == "htf_dol" else step
        for step in raw["process"]
    ]
    with pytest.raises(ValueError, match="not covered"):
        Scenario.model_validate(raw | {"process": steps})
    with pytest.raises(ValueError, match="failed process"):
        Scenario.model_validate(
            raw
            | {
                "process": [
                    step | {"status": "failed"} if step["step"] == "poi" else step
                    for step in raw["process"]
                ]
            }
        )
    with pytest.raises(ValueError):
        Script.model_validate(envelope["script"] | {"scenarios": []})


def test_conservative_new_engine_resolves_gap_and_does_not_block_following_plan():
    rows, config, _, envelope = scenario_inputs()
    rows = [b for b in rows if not (b.market == XYZ[0] and b.start == 70 * MINUTE)]
    result = run_episode(rows, config, [envelope])
    (trade,) = result["paper"]
    assert trade["status"] == "closed" and trade["resolved_conservative"]
    assert Decimal(trade["modeled_net_r"]) <= -1
    assert not result["armed"]


def test_host_checkpoint_restores_pending_conditions_and_activation_lineage(tmp_path):
    import json
    import sqlite3
    from contextlib import closing

    from pa_agent.ict_bot.playbook.execution_service import ForwardReceiptSource
    from pa_agent.ict_bot.playbook.host import Host
    from pa_agent.ict_bot.playbook.playbook_paper import Quote
    from pa_agent.ict_bot.playbook.runner import canonical

    rows, config, frozen, envelope = scenario_inputs()
    manifest = {key: value for key, value in config.items() if key not in ("quotes", "until")}
    path = tmp_path / "session.sqlite"

    def reopen():
        return Host(
            path, manifest, opening=45 * MINUTE, teaching="engineering fixture", max_tasks=3
        )

    host = reopen()
    host.ingest(
        [b for b in rows if b.known <= 45 * MINUTE],
        Quote.model_validate(config["quotes"][0]),
        now=45 * MINUTE,
    )
    host.step(45 * MINUTE)
    task, packet = host.claim(now=45 * MINUTE + 1)
    assert packet["brief"]["snapshot"] == frozen["snapshot"]
    host.receive(task, delivered=45 * MINUTE + 2, raw=envelope["script"])
    host.ingest([b for b in rows if b.known <= 60 * MINUTE], None, now=60 * MINUTE)
    assert host.step(60 * MINUTE)["armed"] == ["AF10_fixture"]
    host = reopen()
    host.ingest([b for b in rows if b.known <= 65 * MINUTE], None, now=65 * MINUTE)
    result = host.step(65 * MINUTE)
    assert result["activations"][0]["at"] == 65 * MINUTE
    verified = ForwardReceiptSource.conditional_receipt(
        path, task, frozen, manifest, 65 * MINUTE + 1
    )
    assert verified[0].entry == 106
    host = reopen()
    host.ingest([b for b in rows if b.known <= 80 * MINUTE], None, now=80 * MINUTE)
    actual = host.step(80 * MINUTE)
    with closing(sqlite3.connect(path)) as db:
        decisions = [
            json.loads(row[0])
            for row in db.execute("SELECT envelope FROM tasks WHERE envelope IS NOT NULL")
        ]
        assert db.execute("SELECT COUNT(*) FROM scenario_events").fetchone()[0] == len(
            actual["events"]
        )
    expected = run_episode(rows, config | {"until": 80 * MINUTE}, decisions)
    assert canonical(actual) == canonical(expected)


def test_condition_trigger_waits_for_actual_quote_arrival_and_confirmation_cannot_change_order():
    from pa_agent.ict_bot.playbook.host import validate_confirmation

    rows, config, _, envelope = scenario_inputs()
    original = config["quotes"][0]
    delayed = config | {
        "quotes": [original | {"expires": 65 * MINUTE}, original | {"known": 65 * MINUTE + 500}]
    }
    result = run_episode(
        rows,
        delayed,
        [
            envelope
            | {
                "script": envelope["script"]
                | {
                    "snapshot": brief(
                        rows, XYZ, 45 * MINUTE, config["sessions"], episode_identity(delayed)
                    )["snapshot"]
                }
            }
        ],
    )
    assert result["activations"][0]["at"] == 65 * MINUTE + 500
    order = Script.model_validate(result["activations"][0]["script"])
    validate_confirmation(order, order.model_dump())
    with pytest.raises(ValueError, match="changed"):
        validate_confirmation(order.model_copy(update={"entry": Decimal(105)}), order.model_dump())


@pytest.mark.parametrize("entry_policy", [None, MORNING_REVERSAL_V2])
@pytest.mark.parametrize("invalidate_during_call", [True, False])
def test_forward_confirmation_keeps_trigger_and_invalidation_across_restart(
    tmp_path, invalidate_during_call, entry_policy
):
    from dataclasses import replace

    from pa_agent.ict_bot.playbook.execution_service import ForwardReceiptSource
    from pa_agent.ict_bot.playbook.host import Host
    from pa_agent.ict_bot.playbook.playbook_paper import Quote

    if entry_policy:
        rows, config, _, envelope = morning_inputs(entry_policy)
        config["entry_until"] = 90 * MINUTE
    else:
        rows, config, _, envelope = scenario_inputs()
    config["confirmation_policy"] = "trigger_snapshot_v1"
    manifest = {key: value for key, value in config.items() if key not in ("quotes", "until")}
    path = tmp_path / "session-1969-12-31.sqlite"
    scenario = envelope["script"]["scenarios"][0]
    scenario["confirm_by_llm"] = True
    scenario["invalidation"] = [
        {
            "pred": "close_beyond",
            "side": "up",
            "level": {"value": "115" if invalidate_during_call else "130"},
        }
    ]
    trigger = 65 * MINUTE
    if invalidate_during_call:
        trigger = 69 * MINUTE + 30_000
        rows = [
            replace(bar, known=trigger) if bar.market == XYZ[0] and bar.end == 65 * MINUTE else bar
            for bar in rows
        ]

    def reopen():
        return Host(path, manifest, opening=45 * MINUTE, teaching="fixture", max_tasks=3)

    def observe(host, now):
        host.ingest([bar for bar in rows if bar.known <= now], None, now=now)
        return host.step(now)

    host = reopen()
    host.ingest(
        [bar for bar in rows if bar.known <= 45 * MINUTE],
        Quote.model_validate(config["quotes"][0]),
        now=45 * MINUTE,
    )
    host.step(45 * MINUTE)
    task, packet = host.claim(now=45 * MINUTE)
    if entry_policy:
        assert "must include a market-based invalidation" in packet["contract"]
    host.receive(
        task,
        delivered=45 * MINUTE + 1,
        raw=envelope["script"]
        | {
            "snapshot": packet["brief"]["snapshot"],
        },
    )
    ready = observe(host, trigger + 5_000)
    (event,) = [row for row in ready["events"] if row["event"] == "confirmation_required"]
    assert event["known"] == trigger
    host = reopen()
    confirmation_task, confirmation = host.claim(now=trigger + 5_000)
    assert confirmation["brief"]["asof"] == trigger
    assert confirmation["confirmation_event"] == event["id"]
    assert confirmation["confirmation_trigger"]["paired_5m_end"] == 65 * MINUTE
    reply = event["expected"] | {"snapshot": confirmation["brief"]["snapshot"]}
    if invalidate_during_call:
        invalidated = observe(host, 70 * MINUTE)
        assert any(row["event"] == "confirmation_invalidated" for row in invalidated["events"])
        delivered = 70 * MINUTE + 1
    else:
        delivered = trigger + 15_000
    host.receive(confirmation_task, delivered=delivered, raw=reply)
    assert (
        ForwardReceiptSource.conditional_receipt(
            path,
            confirmation_task,
            confirmation["brief"],
            manifest,
            delivered,
            confirmation_event=event["id"],
        )
        is None
    )
    host = reopen()
    result = observe(host, delivered)
    verified = ForwardReceiptSource.conditional_receipt(
        path,
        confirmation_task,
        confirmation["brief"],
        manifest,
        delivered,
        confirmation_event=event["id"],
    )
    if invalidate_during_call:
        assert verified is None and not result["paper"]
    else:
        assert verified[0].entry == 106 and verified[2] == delivered
        import json
        from copy import deepcopy

        from pa_agent.ict_bot.playbook.patches import rebind_confirmation, revalidate
        from pa_agent.ict_bot.playbook.runner import canonical
        from pa_agent.ict_bot.playbook.scenario_engine import Session

        rebuilt = Session(rows, config)
        rebuilt.identity = "e" * 64
        opening = rebuilt.frozen(45 * MINUTE)
        rebuilt.receive(
            envelope | {"script": envelope["script"] | {"snapshot": opening["snapshot"]}}
        )
        rebuilt.advance(trigger)
        old = {
            "packet": confirmation,
            "receipt": {
                "raw": reply,
                "failure": None,
                "admission_failure": None,
                "delivered": delivered,
            },
        }
        updated = deepcopy(old)
        updated["packet"]["brief"] = rebuilt.frozen(trigger)
        bindings = rebind_confirmation(old, updated, rebuilt, result)
        bindings[confirmation["brief"]["snapshot"]] = updated["packet"]["brief"]["snapshot"]
        rebuilt.receive(
            revalidate(updated, updated["packet"]["brief"], manifest, bindings=bindings)
        )
        assert rebuilt.activations[0]["script"]["entry"] == verified[0].entry
        changed = json.loads(canonical(old))
        changed["packet"]["confirmation"]["stop"] = "88"
        with pytest.raises(ValueError, match="original event"):
            rebind_confirmation(changed, deepcopy(changed), rebuilt, result)
        host = reopen()
        final = observe(host, 80 * MINUTE)
        assert final["paper"][0]["status"] == "closed"
        (invalid,) = [
            row for row in final["events"] if row["event"] == "confirmed_entry_invalidated"
        ]
        assert invalid["confirmation_event"] == event["id"] and invalid["at"] == 80 * MINUTE
        source = object.__new__(ForwardReceiptSource)
        source.sessions = tmp_path
        assert source.withdrawal(confirmation_task, reply["expires"], 80 * MINUTE) == {
            "known": 80 * MINUTE,
            "source": invalid["id"],
            "reason": "declared_invalidation",
        }
        assert (
            ForwardReceiptSource.conditional_receipt(
                path,
                confirmation_task,
                confirmation["brief"],
                manifest,
                80 * MINUTE,
                confirmation_event=event["id"],
            )
            is None
        )


def test_compact_view_retains_individual_candidate_histories_and_bar_availability():
    from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
    from pa_agent.ict_bot.playbook.measurements import ID_FIELDS, ID_LIST_FIELDS, TIME_FIELDS
    from pa_agent.ict_bot.playbook.runner import canonical

    rows, config, _, _ = scenario_inputs()
    packet = brief(rows, XYZ, 80 * MINUTE, config["sessions"], "quality-parity-fixture")
    catalog = FrozenCatalogue(packet)
    view = catalog.brief()
    assert canonical(view) == canonical(FrozenCatalogue(packet).brief())
    checked = 0
    for market, data in packet["markets"].items():
        decoded = {}
        for table in view["markets"][market]["candidate_details"].values():
            for line in table["rows"]:
                values = {
                    key: str(value) if value is not None else "?"
                    for key, value in table["defaults"].items()
                }
                values.update(zip(table["columns"], line.split("\t"), strict=True))
                decoded[values["ref"]] = values
        for record in data["candidates"]:
            detail = decoded[catalog.aliases[record["id"]]]
            for key, value in record.items():
                if key in ("id", "kind", "frame", "low", "high", "known", "bars"):
                    continue
                expected = (
                    "?"
                    if value is None
                    else (
                        catalog._clock(value)
                        if key in TIME_FIELDS
                        else catalog._alias(value)
                        if key in ID_FIELDS
                        else ",".join(catalog._alias(identity) for identity in value) or "-"
                        if key in ID_LIST_FIELDS
                        else str(value)
                    )
                )
                assert detail[key] == expected
                checked += 1
        latest = view["markets"][market]["bars"]["1m"][-1].split("\t")
        assert latest[7] == catalog._clock(data["frames"]["1"][-1]["known"])
    assert checked > 50


def diagnostic_inputs(
    tmp_path,
    *,
    with_london=False,
    complete_path=None,
    confirmation=False,
    second_cutoff=None,
    delayed_trigger=False,
    afternoon_replan=False,
    entry_policy=None,
):
    import hashlib
    from dataclasses import replace
    from datetime import date, datetime

    from pa_agent.ict_bot.playbook.diagnostics import DiagnosticPlan
    from pa_agent.ict_bot.playbook.model import runtime_identity
    from pa_agent.ict_bot.playbook.playbook_market import NY
    from pa_agent.ict_bot.playbook.replay_source import ReplaySource, read_replay_store
    from pa_agent.ict_bot.playbook.research import ReplayStudies, Teaching
    from pa_agent.ict_bot.playbook.runner import canonical, digest, save_bars
    from pa_agent.ict_bot.research_batch import state_identity

    rows, cfg, _, _ = scenario_inputs()
    opening_hour, opening_minute = (12, 15) if afternoon_replan else (9, 30)
    start = int(datetime(2023, 1, 4, opening_hour, opening_minute, tzinfo=NY).timestamp() * 1000)
    markets = ("CME:NQ", "CME:ES")
    mapping = dict(zip(XYZ, markets, strict=True))
    history = [
        replace(
            b,
            market=mapping[b.market],
            contract=mapping[b.market],
            start=b.start + start,
            end=b.end + start,
            known=b.known + start,
        )
        for b in rows
    ]
    session_start = start
    if with_london:
        session_start = int(datetime(2023, 1, 4, 0, tzinfo=NY).timestamp() * 1000)
        history.extend(
            Bar(market, t, t + MINUTE, t + MINUTE, "103", "105", "101", "103", market)
            for market in markets
            for t in range(session_start, start, MINUTE)
        )
    if complete_path:
        history.extend(
            Bar(market, t, t + MINUTE, t + MINUTE, "103", "105", "101", "103", market)
            for market in markets
            for t in range(start + 85 * MINUTE, start + 120 * MINUTE, MINUTE)
        )
    store = tmp_path / "cme.sqlite"
    if delayed_trigger:
        history = [
            replace(bar, known=bar.known + MINUTE)
            if bar.market == markets[0] and bar.end == start + 65 * MINUTE
            else bar
            for bar in history
        ]
    save_bars(store, history)
    end = start + 120 * MINUTE
    cutoff = start + 45 * MINUTE
    quote = cfg["quotes"][0] | {
        "market": markets[0],
        "basis": "historical_assumption",
        "known": cutoff,
        "expires": end,
    }
    manifest = {
        "markets": list(markets),
        "sessions": [[session_start, end]],
        "risk_cash": "170",
        "max_loss_cash": "340",
        "days": {
            "episode": {
                "session": [session_start, end],
                "flatten": end - MINUTE,
                "until": end,
                "quotes": [quote],
                "decisions": [[cutoff, cutoff + 1000]],
            }
        },
        "blind": {
            "secret": "fixture-recall-secret-32-bytes-or-more",
            "price_offsets": dict.fromkeys(markets, "1000"),
            "price_ticks": dict.fromkeys(markets, "0.5"),
        },
    }
    if confirmation:
        manifest["confirmation_policy"] = "trigger_snapshot_v1"
    if afternoon_replan:
        manifest["afternoon_replan_policy"] = "ny_1315_v1"
    if entry_policy:
        manifest["entry_policy"] = entry_policy
    if second_cutoff is not None:
        second = start + second_cutoff * MINUTE
        manifest["days"]["episode"]["decisions"].append([second, second + 1000])
    teaching = Teaching("fixture", hashlib.sha256(b"fixture").hexdigest())
    root = tmp_path / "registry"
    study = ReplayStudies(root).open(
        {
            "historical_split": "development",
            "model": "fixture",
            "teaching_sha256": teaching.sha256,
            "protocol": "ict_xyz_responses_tools_v2"
            if confirmation or afternoon_replan
            else "fixture",
            "profile_sha256": "a" * 64,
            "data_sha256": read_replay_store(store)[0],
            "replay_manifest_sha256": digest(manifest),
        }
    )
    source = ReplaySource(study, store, manifest, "episode")
    case_id = source.register(teaching)[0]
    now = int(datetime(2026, 11, 5, 9, tzinfo=NY).timestamp() * 1000)
    plan = DiagnosticPlan(
        protocol="ict_replay_diagnostics_v1",
        roles=("consistency_2", "consistency_3", "recall"),
        date_options=(date(2023, 1, 4), date(2023, 1, 11)),
        batch_id="diagnostic",
        approved_for_execution=True,
        cohort=study.cohort,
        root_sha256=state_identity(root),
        runtime_sha256=runtime_identity(),
        model="fixture",
        case_ids=(case_id,),
        starts_ms=now - 1000,
        ends_ms=now + 60000,
        max_daily_calls=5,
        max_daily_tokens=10000,
        max_input_bytes=500000,
        max_output_tokens=1000,
        max_reported_tokens=2000,
        timeout_seconds=1,
    )
    packet = study.packet(case_id)
    raw = {
        "snapshot": packet["brief"]["snapshot"],
        "mode": "no_trade",
        "thesis": "fixture",
        "refs": [],
        "expires": packet["brief"]["asof"] + 10 * MINUTE,
    }
    if complete_path is not None:
        (tmp_path / "manifest.json").write_text(canonical(manifest), encoding="utf-8")
    return study, root, source, case_id, now, plan, raw


def test_blind_replay_freezes_the_same_morning_invalidation_policy(tmp_path):
    study, _, source, case_id, *_ = diagnostic_inputs(tmp_path, entry_policy=MORNING_REVERSAL_V2)
    packet = study.packet(case_id)
    assert packet["brief"]["entry_policy"] == MORNING_REVERSAL_V2
    assert "must include a market-based invalidation" in packet["contract"]
    assert source.config["entry_until"] == source.config["flatten"]


def test_diagnostic_panel_preregisters_independent_judgments_without_replacing_primary(tmp_path):
    import json

    from pa_agent.ict_bot.playbook.diagnostics import Diagnostics
    from pa_agent.ict_bot.playbook.research import Assessment

    study, root, source, case_id, now, plan, raw = diagnostic_inputs(tmp_path)
    requests = []

    def send(request, timeout, key):
        assert timeout > 0
        requests.append(request)
        result = (
            {"guessed_date": None, "rationale": "no date recalled"}
            if request["text"]["format"]["name"] == "ict_recall_probe"
            else raw
        )
        return {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(result)}],
                }
            ],
            "usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
        }

    diagnostic = Diagnostics(study, root, plan, now=lambda: now, send=send)
    assert diagnostic.preflight()["calls"] == 3
    diagnostic.register()
    original_clock = source.cutoffs[0][0]
    study.record_attempt(case_id, delivered=original_clock + 1, raw=raw)
    study.review(
        case_id,
        Assessment(
            evidence="supported",
            application="sound",
            revision="not_applicable",
            rationale="fixture",
        ),
    )
    with pytest.raises(ValueError, match="diagnostics"):
        source.run()
    assert [diagnostic.run_next("fixture")["state"] for _ in range(3)] == ["valid"] * 3
    assert diagnostic.run_next("fixture")["state"] == "complete"
    with pytest.raises(ValueError, match=r"diagnostic.*final"):
        source.run()
    report = diagnostic.report()
    assert report["complete"] and report["disagreeing_cases"] == 0
    assert report["probe_week_count"] == 1 and not report["blinding_rejected"]
    assert len(requests) == 3 and all(
        "first_decision" not in request["input"] for request in requests
    )
    assert study.decisions("episode")[0]["script"] == raw
    assert source.run()["result"]["paper"] == []


def test_diagnostic_interruption_is_shared_with_primary_budget_and_never_retried(tmp_path):
    from contextlib import closing

    from pa_agent.ict_bot.playbook.diagnostics import Diagnostics
    from pa_agent.ict_bot.playbook.replay_model import ReplayBatch, ReplayModel
    from pa_agent.ict_bot.playbook.research_calls import daily_usage

    study, root, _, case_id, now, plan, _ = diagnostic_inputs(tmp_path)
    sends = []

    def interrupted(*args):
        sends.append(1)
        raise SystemExit("fixture crash after send")

    diagnostic = Diagnostics(study, root, plan, now=lambda: now, send=interrupted)
    diagnostic.register()
    with pytest.raises(SystemExit):
        diagnostic.run_next("fixture")
    assert diagnostic.run_next("fixture")["state"] == "unresolved_call"
    primary = ReplayBatch.model_validate(
        {key: value for key, value in plan.model_dump().items() if key in ReplayBatch.model_fields}
    )
    assert (
        ReplayModel(study, root, primary, now=lambda: now, send=interrupted).run_next("fixture")[
            "state"
        ]
        == "unresolved_call"
    )
    diagnostic.stop()
    diagnostic.close_unknown(case_id, "consistency_2")
    assert diagnostic.run_next("fixture")["state"] == "diagnostic_panel_stopped"
    with closing(study.connect(readonly=True)) as db:
        assert daily_usage(db, now - 1, now + 1) == (1, 2000)
    assert (
        sends == [1]
        and not diagnostic.report()["finalized"]
        and not diagnostic.report()["complete"]
    )


def test_recall_test_uses_predeclared_weekday_conditioned_chance():
    from pa_agent.ict_bot.playbook.diagnostics import tail_probability

    assert tail_probability([Decimal("0.5")] * 8, 8) == Decimal("0.00390625")
    assert tail_probability([Decimal("0.5")] * 8, 0) == 1
    assert tail_probability([Decimal("0.1"), Decimal("0.5")], 2) == Decimal("0.05")


def test_preregistered_controls_match_primary_latency_and_never_choose_by_returns(tmp_path):
    from pa_agent.ict_bot.playbook.baselines import Baselines
    from pa_agent.ict_bot.playbook.research import Assessment
    from pa_agent.ict_bot.playbook.runner import canonical

    study, _, source, case_id, _, _, raw = diagnostic_inputs(tmp_path, with_london=True)
    baseline = Baselines(study)
    binding = baseline.register([case_id], seed="fixed-test-control-seed-with-32-bytes")
    assert "seed" not in binding
    with pytest.raises(ValueError, match="immutable"):
        baseline.register([case_id], seed="different-test-control-seed-32-bytes")
    study.record_attempt(case_id, delivered=source.cutoffs[0][0] + 1, raw=raw)
    study.review(
        case_id,
        Assessment(
            evidence="supported",
            application="sound",
            revision="not_applicable",
            rationale="fixture",
        ),
    )
    result = baseline.run(source)
    assert result["universe_count"] == 1 and result["random_selected_count"] == 0
    assert result["results"]["random_skip"]["paper"] == []
    assert any(event["event"] == "armed" for event in result["results"]["mechanical_all"]["events"])
    assert canonical(baseline.run(source)) == canonical(result)
    assert not result["selection_uses_pnl"]


def test_missing_control_context_remains_unavailable_instead_of_zero_return(tmp_path):
    from pa_agent.ict_bot.playbook.baselines import Baselines
    from pa_agent.ict_bot.playbook.research import Assessment

    study, _, source, case_id, _, _, raw = diagnostic_inputs(tmp_path)
    baseline = Baselines(study)
    baseline.register([case_id])
    study.record_attempt(case_id, delivered=source.cutoffs[0][0] + 1, raw=raw)
    study.review(
        case_id,
        Assessment(
            evidence="supported",
            application="sound",
            revision="not_applicable",
            rationale="fixture",
        ),
    )
    assert baseline.run(source)["state"] == "control_data_unavailable"
    assert not baseline.run(source)["counted_as_zero"]


@pytest.mark.parametrize(
    "outcome",
    [
        "approved",
        "declined",
        "changed",
        "late",
        "next_cutoff",
        "invalidated",
        "busy",
        "equal_cutoff",
        "delayed",
    ],
)
def test_historical_confirmation_binds_trigger_and_first_reply(tmp_path, outcome):
    import json
    from contextlib import closing

    from pa_agent.ict_bot.playbook.baselines import Baselines
    from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
    from pa_agent.ict_bot.playbook.releases import capture_study
    from pa_agent.ict_bot.playbook.replay_comparison import comparison
    from pa_agent.ict_bot.playbook.replay_model import ReplayBatch, ReplayModel, blind_request
    from pa_agent.ict_bot.playbook.research import Assessment

    next_cutoff = outcome == "next_cutoff"
    busy = outcome == "busy"
    equal_cutoff = outcome == "equal_cutoff"
    delayed = outcome == "delayed"
    study, root, source, primary, now, plan, _ = diagnostic_inputs(
        tmp_path,
        confirmation=True,
        second_cutoff={"busy": 64, "equal_cutoff": 65, "next_cutoff": 66}.get(outcome),
        delayed_trigger=delayed,
        with_london=True,
        complete_path=True,
    )
    controls = Baselines(study)
    with closing(study.connect(readonly=True)) as db:
        cases = [row[0] for row in db.execute("SELECT id FROM cases ORDER BY asof")]
    controls.register(cases)
    start = source.cutoffs[0][0] - 45 * MINUTE
    blind = source.config["blind"]
    packet = study.packet(primary)
    original = scenario_inputs()[3]["script"]
    scenario = original["scenarios"][0]
    anchor = packet["brief"]["markets"]["CME:NQ"]["frames"]["15"][-1]["id"]
    base = blind["clock_origin"]
    scenario |= {
        "confirm_by_llm": True,
        "structure_ref": anchor,
        "arm_start": start + scenario["arm_start"] - base,
        "arm_end": start + scenario["arm_end"] - base,
    }
    for step in scenario["process"]:
        if step["refs"]:
            step["refs"] = [anchor]
    pair = scenario["trigger"]["children"][1]
    pair["market"] = "CME:ES"

    def price(value, market):
        return str(
            Decimal(value) * Decimal(blind["price_scales"][market])
            + Decimal(blind["price_offsets"][market])
        )

    scenario["trigger"]["children"][0]["level"]["value"] = price("100", "CME:NQ")
    pair["level"]["value"] = price("100", "CME:ES")
    scenario["order"]["targets"][0]["at"]["value"] = price("140", "CME:NQ")
    if outcome == "invalidated":
        scenario["invalidation"] = [
            {"pred": "close_beyond", "side": "up", "level": {"value": price("115", "CME:NQ")}}
        ]
    raw = original | {
        "snapshot": packet["brief"]["snapshot"],
        "refs": [anchor],
        "expires": start + original["expires"] - base,
    }
    assessment = Assessment(
        evidence="supported", application="sound", revision="not_applicable", rationale="fixture"
    )
    if next_cutoff:
        later_only = ReplayBatch.model_validate(
            plan.model_dump(include=set(ReplayBatch.model_fields)) | {"case_ids": (cases[1],)}
        )
        assert ReplayModel(study, root, later_only, now=lambda: now).management_gate() == {
            "state": "prior_analysis_attempt_required",
            "case_id": primary,
        }
    study.record_attempt(primary, delivered=source.cutoffs[0][0] + 1, raw=raw)
    study.review(primary, assessment)
    trigger = start + (66 if delayed else 65) * MINUTE
    if busy:
        assert source.next_management(source._teaching()) == {
            "state": "analysis_attempt_required",
            "case_id": cases[1],
        }
        study.record_attempt(
            cases[1], delivered=trigger + 5_000, failure="fixture_timeout", source=source
        )
    pending = source.next_management(source._teaching())
    if equal_cutoff:
        assert pending["state"] == "confirmation_skipped"
        assert pending["reason"] == "confirmation_dispatch_deadline_exhausted"
        later = study.packet(cases[1])["brief"]
        study.record_attempt(
            cases[1],
            delivered=trigger + 1,
            raw={
                "snapshot": later["snapshot"],
                "mode": "no_trade",
                "refs": [],
                "expires": later["asof"] + MINUTE,
                "thesis": "next predeclared plan",
            },
            source=source,
        )
        study.review(cases[1], assessment)
        report = source.run()
        assert not report["result"]["paper"]
        (receipt,) = report["confirmations"].values()
        assert receipt["failure"] == "confirmation_dispatch_deadline_exhausted"
        return
    assert pending["state"] == "confirmation_ready"
    identity = pending["case_id"]
    assert source.next_management(source._teaching()) == pending
    with pytest.raises(ValueError, match="confirmation_ready"):
        source.run()
    confirmation = study.packet(identity)
    assert confirmation["brief"]["asof"] == trigger - base
    assert confirmation["confirmation_trigger"]["known"] == trigger - base
    assert confirmation["confirmation_trigger"]["bindings"]["sweep"]["extreme"] == price(
        "90", "CME:NQ"
    )
    assert confirmation["decision_window_ms"] == {"next_cutoff": 60_000, "busy": 84_999}.get(
        outcome, 90_000
    )
    batch = ReplayBatch.model_validate(
        plan.model_dump(include=set(ReplayBatch.model_fields))
        | {"case_ids": (identity,), "timeout_seconds": 30}
    )
    with closing(study.connect(readonly=True)) as db:
        stored = study._packet(db, identity)
        request = blind_request(study, batch, identity, stored)
        if not (next_cutoff or busy):
            assert controls.selection(db)[0]["case_ids"] == [primary]
    stored["private_replay"]["confirmation"]["stop"] = "999"
    with pytest.raises(ValueError, match="differs from the frozen trigger"):
        blind_request(study, batch, identity, stored)
    assert blind["secret"] not in request["input"] and str(trigger) not in request["input"]
    assert len(confirmation["confirmation_trigger"]["recent_5m"]["CME:NQ"]) == 24
    structure = confirmation["brief"]["markets"]["CME:NQ"]["frames"]["15"][-1]["id"]
    reply = confirmation["confirmation"] | {
        "snapshot": confirmation["brief"]["snapshot"],
        "mode": "approved",
        "refs": [structure],
        "structure_ref": structure,
        "thesis": "engineering confirmation",
    }
    if outcome == "changed":
        reply["stop"] = price("88", "CME:NQ")
    if outcome in ("declined", "busy"):
        reply = {key: reply[key] for key in ("snapshot", "expires", "thesis")} | {
            "mode": "no_trade",
            "refs": [],
        }
    delivered = trigger + {"late": 90_000, "next_cutoff": 60_000}.get(outcome, 15_000)
    if next_cutoff:
        later = batch.model_copy(update={"case_ids": (cases[1],), "batch_id": "later"})

        def unexpected(*_args):
            pytest.fail("later model must not be called yet")

        assert (
            ReplayModel(study, root, later, now=lambda: now, send=unexpected).run_next("fixture")[
                "state"
            ]
            == "confirmation_source_required"
        )
        gated = ReplayModel(
            study, root, later, now=lambda: now, send=unexpected, sources=lambda _: source
        ).run_next("fixture")
        assert gated["state"] == "confirmation_batch_required" and gated["case_id"] == identity
        assert gated["candidate_batch"]["approved_for_execution"] is False
        later_packet = study.packet(cases[1])["brief"]
        later_reply = {
            "snapshot": later_packet["snapshot"],
            "mode": "no_trade",
            "thesis": "next predeclared plan",
            "refs": [],
            "expires": later_packet["asof"] + MINUTE,
        }
        with pytest.raises(ValueError, match="replay frontier"):
            study.record_attempt(cases[1], delivered=delivered + 1, raw=later_reply, source=source)
    if outcome == "approved":
        catalog = FrozenCatalogue(confirmation["brief"])
        alias = catalog.aliases[structure]
        provider_reply = reply | {"refs": [alias], "structure_ref": alias}

        def send(outbound, timeout, _key):
            assert outbound["input"][0]["content"] == request["input"] and timeout == 30
            return {
                "status": "completed",
                "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": json.dumps(provider_reply)}],
                    }
                ],
            }

        model = ReplayModel(
            study,
            root,
            batch,
            now=lambda: now,
            send=send,
            monotonic=iter((0, 15_000_000_000)).__next__,
        )
        assert model.run_next("fixture")["state"] == "timely_decision"
    else:
        study.record_attempt(identity, delivered=delivered, raw=reply)
    if next_cutoff:
        study.record_attempt(cases[1], delivered=delivered + 1, raw=later_reply, source=source)
        study.review(cases[1], assessment)
    if outcome in ("approved", "declined", "invalidated", "busy", "delayed"):
        study.review(identity, assessment)
    report = source.run()
    assert source.run() == report
    assert bool(report["result"]["paper"]) == (outcome in ("approved", "invalidated", "delayed"))
    if outcome in ("approved", "delayed"):
        (admitted,) = [row for row in report["result"]["events"] if row["event"] == "admitted"]
        assert admitted["at"] == delivered
    elif outcome == "invalidated":
        assert report["result"]["paper"][0]["status"] == "cancelled"
        assert any(
            event["event"] == "conditional_entry_withdrawn" for event in report["result"]["events"]
        )
    elif outcome not in ("declined", "busy"):
        assert [
            row["reason"]
            for row in report["result"]["events"]
            if row["event"] == "technical_failure"
        ] == ["late" if outcome in ("late", "next_cutoff") else "invalid_decision"]
    evidence = capture_study(study.path)
    assert evidence["completed_episodes"] == int(
        outcome in ("approved", "declined", "invalidated", "delayed")
    )
    if busy:
        with pytest.raises(ValueError, match="requires every original primary judgment"):
            controls.run(source)
        return
    controls.run(source)
    result = comparison(
        study,
        tmp_path / "cme.sqlite",
        json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8")),
    )
    assert result["primary_case_count"] == len(cases)
    assert (result["paired"] is not None) == (
        outcome in ("approved", "declined", "invalidated", "delayed")
    )
    if outcome == "approved":
        assert result["paired"]["arms"]["primary"]["grades"]["A+"]["count"] == 1


@pytest.mark.parametrize(("complete_path", "trade"), [(True, False), (False, False), (True, True)])
def test_comparison_distinguishes_closed_zero_fills_and_missing_source(
    tmp_path, complete_path, trade
):
    import json

    from pa_agent.ict_bot.playbook.baselines import Baselines
    from pa_agent.ict_bot.playbook.replay_comparison import comparison
    from pa_agent.ict_bot.playbook.research import Assessment

    study, _, source, case_id, _, _, raw = diagnostic_inputs(
        tmp_path, with_london=True, complete_path=complete_path
    )
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    store = tmp_path / "cme.sqlite"
    controls = Baselines(study)
    controls.register([case_id])
    if trade:
        frozen = study.packet(case_id)["brief"]
        blind = source.config["blind"]
        market = "CME:NQ"
        anchor = frozen["markets"][market]["frames"]["15"][-1]["id"]
        scale = Decimal(blind["price_scales"][market])
        offset = Decimal(blind["price_offsets"][market])
        raw |= {
            "mode": "approved",
            "direction": "long",
            "grade": "A",
            "entry": str(101 * scale + offset),
            "stop": str(80 * scale + offset),
            "targets": [{"price": str(120 * scale + offset), "fraction": "1"}],
            "structure_ref": anchor,
            "refs": [anchor],
        }
    study.record_attempt(case_id, delivered=source.cutoffs[0][0] + 1, raw=raw)
    study.review(
        case_id,
        Assessment(
            evidence="supported",
            application="sound",
            revision="not_applicable",
            rationale="fixture",
        ),
    )
    primary = source.run()["result"]
    before_controls = comparison(study, store, manifest)
    assert before_controls["paired"] is None
    assert "control_reports_missing" in before_controls["episodes"][0]["issues"]
    control = controls.run(source)
    original = study.path.read_bytes()
    report = comparison(study, store, manifest)
    assert study.path.read_bytes() == original
    assert report["diagnostics"]["state"] == "not_registered"
    if trade:
        assert report["state"] == "complete"
        (closed,) = primary["paper"]
        assert closed["status"] == "closed"
        arms = report["paired"]["arms"]
        grades = arms["primary"]["grades"]
        assert grades["A"]["count"] == 1 and grades["A+"]["count"] == 0
        assert grades["A"]["mean_net_r"] == Decimal(closed["modeled_net_r"])
        expected_net = Decimal(closed["modeled_net_cash"]) / Decimal(170)
        assert arms["primary"]["mean_net_base_r_per_episode"] == expected_net
        for arm in ("mechanical_all", "random_skip"):
            baseline_net = sum(
                Decimal(row["modeled_net_cash"])
                for row in control["results"][arm]["paper"]
                if row["status"] == "closed"
            ) / Decimal(170)
            assert (
                report["paired"][f"primary_minus_{arm}_mean_base_r"] == expected_net - baseline_net
            )
        assert grades["A"]["mean_estimated_entry_cost_r"] > 0
    elif complete_path:
        assert report["state"] == "complete"
        assert report["paired"]["primary_minus_mechanical_all_mean_base_r"] == Decimal(0)
        assert report["paired"]["arms"]["primary"]["zero_fill_episodes"] == 1
        assert report["paired"]["arms"]["primary"]["closed"]["mean_net_r"] is None
    else:
        assert report["state"] == "incomplete"
        assert report["paired"] is None
        assert "minute_coverage_incomplete" in report["episodes"][0]["issues"]
    with pytest.raises(ValueError, match="manifest"):
        comparison(study, store, manifest | {"risk_cash": "999"})


def test_touch_and_same_bar_break_even_are_explicit_conservative_assumptions():
    from pa_agent.ict_bot.playbook.playbook_paper import Quote
    from pa_agent.ict_bot.playbook.scenario_engine import ConservativePaper

    _, cfg, frozen, _ = scenario_inputs()
    anchor = frozen["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    plan = Script(
        snapshot=frozen["snapshot"],
        mode="approved",
        thesis="fixture",
        refs=(anchor,),
        structure_ref=anchor,
        expires=90 * MINUTE,
        direction="long",
        entry="106",
        stop="89",
        targets=({"price": "120", "fraction": "0.5"}, {"price": "140", "fraction": "0.5"}),
        break_even_after_first=True,
    )
    quote = Quote.model_validate(cfg["quotes"][0])
    trade = ConservativePaper(plan, quote, Decimal(2), XYZ[0], XYZ[0], 65 * MINUTE, 100 * MINUTE)

    def bar(i, low, high):
        return Bar(
            XYZ[0],
            i * MINUTE,
            (i + 1) * MINUTE,
            (i + 1) * MINUTE,
            str((Decimal(low) + high) / 2),
            str(high),
            str(low),
            str(high - 1),
            XYZ[0],
        )

    trade.advance(bar(66, 106, 115))
    assert trade.status == "pending" and trade.events[-1][0] == "entry_touch_no_fill"
    trade.advance(bar(67, 105, 115))
    assert trade.status == "open"
    trade.advance(bar(68, 105, 121))
    assert trade.status == "closed" and trade.remaining == 0
    assert trade.events[-1][0] == "same_bar_break_even_conservative"
    assert trade.report()["resolved_conservative"]


def test_compact_window_aliases_and_independent_market_blind_prices_resolve():
    from dataclasses import replace

    from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
    from pa_agent.ict_bot.playbook.runner import blind_brief, unblind_script

    rows, cfg, _, envelope = scenario_inputs()
    markets = ("CME:NQ", "CME:ES")
    mapping = dict(zip(XYZ, markets, strict=True))
    rows = [replace(row, market=mapping[row.market], contract=mapping[row.market]) for row in rows]
    frozen = brief(rows, markets, envelope["asof"], cfg["sessions"], "fixture")
    policy = {
        "clock_origin": 0,
        "secret": "fixture-32-or-more-bytes-secret",
        "price_offsets": {markets[0]: "1100", markets[1]: "900"},
        "price_scales": {markets[0]: "1.1", markets[1]: "0.9"},
        "price_ticks": dict.fromkeys(markets, "0.5"),
    }
    masked, _ = blind_brief(frozen, policy)
    catalog = FrozenCatalogue(masked)
    view = catalog.brief()
    assert view["weekday"] == masked["weekday"] and view["price_ticks"] == masked["price_ticks"]
    anchor = masked["markets"][markets[0]]["frames"]["15"][-1]["id"]
    raw = Script.model_validate(envelope["script"]).model_dump()
    raw["snapshot"] = masked["snapshot"]
    raw["refs"] = [catalog.aliases[anchor]]
    scenario = raw["scenarios"][0]
    scenario["structure_ref"] = catalog.aliases[anchor]
    for step in scenario["process"]:
        step["refs"] = [catalog.aliases[anchor]] if step["refs"] else []
    # Literal prices use the market of their predicate, not the primary scale.
    children = scenario["trigger"]["children"]
    children[0]["level"]["value"] = Decimal(1210)
    children[1]["market"] = markets[1]
    children[1]["level"]["value"] = Decimal(990)
    scenario["order"]["targets"][0]["at"]["value"] = Decimal(1254)
    window = next(iter(catalog.window_codes))
    children = (*children, {"pred": "time_in", "windows": [catalog.window_codes[window]]})
    scenario["trigger"]["children"] = children
    resolved = catalog.resolve(raw)
    assert resolved["scenarios"][0]["trigger"]["children"][-1]["windows"] == [window]
    restored = unblind_script(resolved, frozen, policy, markets[0])
    predicates = restored.scenarios[0].trigger.children
    assert predicates[0].level.value == 100 and predicates[1].level.value == 100
    assert restored.scenarios[0].order.targets[0].at.value == 140


def test_declared_management_tightens_then_exits_at_next_observable_open():
    from pa_agent.ict_bot.playbook.playbook_paper import Quote
    from pa_agent.ict_bot.playbook.scenario_engine import ConservativePaper

    _, cfg, frozen, _ = scenario_inputs()
    anchor = frozen["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    raw = {
        "snapshot": frozen["snapshot"],
        "mode": "approved",
        "thesis": "fixture",
        "refs": [anchor],
        "structure_ref": anchor,
        "expires": 90 * MINUTE,
        "direction": "long",
        "entry": "106",
        "stop": "89",
        "targets": [{"price": "120", "fraction": "0.5"}, {"price": "140", "fraction": "0.5"}],
        "management": [
            {"when": "target_filled", "action": "move_stop", "stop": {"value": "110"}},
            {"when": "time", "at": 70 * MINUTE, "action": "exit_all"},
        ],
    }
    trade = ConservativePaper(
        Script.model_validate(raw),
        Quote.model_validate(cfg["quotes"][0]),
        Decimal(2),
        XYZ[0],
        XYZ[0],
        65 * MINUTE,
        100 * MINUTE,
    )

    def bar(i, low, high):
        return Bar(
            XYZ[0],
            i * MINUTE,
            (i + 1) * MINUTE,
            (i + 1) * MINUTE,
            str((Decimal(low) + high) / 2),
            str(high),
            str(low),
            str(high - 1),
            XYZ[0],
        )

    trade.advance(bar(66, 105, 115))
    trade.advance(bar(67, 111, 121))
    assert trade.stop == 110 and trade.remaining == 1
    trade.advance(bar(68, 111, 116))
    trade.advance(bar(69, 111, 116))
    assert trade.status == "open" and trade.queued_exit
    trade.advance(bar(70, 111, 116))
    assert trade.status == "closed" and trade.events[-1][0] == "declared_exit"
    assert trade.done_rules == [0, 1]
    with pytest.raises(ValueError, match="widen"):
        Script.model_validate(
            raw
            | {
                "management": [
                    {
                        "when": "time",
                        "at": 70 * MINUTE,
                        "action": "move_stop",
                        "stop": {"value": "88"},
                    }
                ]
            }
        )


def test_declared_cancel_keeps_already_filled_position_protected():
    from pa_agent.ict_bot.playbook.playbook_paper import Quote
    from pa_agent.ict_bot.playbook.scenario_engine import ConservativePaper

    _, cfg, frozen, _ = scenario_inputs()
    anchor = frozen["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    raw = {
        "snapshot": frozen["snapshot"],
        "mode": "approved",
        "thesis": "fixture",
        "refs": [anchor],
        "structure_ref": anchor,
        "expires": 90 * MINUTE,
        "direction": "long",
        "entry": "106",
        "stop": "89",
        "targets": [{"price": "140", "fraction": "1"}],
        "management": [{"when": "time", "at": 67 * MINUTE, "action": "cancel"}],
    }
    for low, expected in ((106, "cancelled"), (105, "open")):
        trade = ConservativePaper(
            Script.model_validate(raw),
            Quote.model_validate(cfg["quotes"][0]),
            Decimal(2),
            XYZ[0],
            XYZ[0],
            65 * MINUTE,
            100 * MINUTE,
        )
        trade.advance(
            Bar(
                XYZ[0], 66 * MINUTE, 67 * MINUTE, 67 * MINUTE, "110", "115", str(low), "114", XYZ[0]
            )
        )
        assert trade.status == expected and trade.stop == 89


def test_native_price_management_uses_causal_trade_bars_and_latches(tmp_path):
    import sqlite3
    from contextlib import closing

    from pa_agent.ict_bot.playbook.execution import (
        AccountView,
        ExecutionPolicy,
        Ledger,
        OrderView,
        declared_management,
    )
    from pa_agent.ict_bot.playbook.playbook_paper import Quote
    from pa_agent.ict_bot.playbook.runner import canonical

    _, cfg, _, _ = scenario_inputs()
    policy = ExecutionPolicy(
        account="0x" + "a" * 40,
        market=XYZ[0],
        network="testnet",
        max_notional="10000",
        risk_cash="170",
        max_account_age_ms=5000,
    )
    path = tmp_path / "execution.sqlite"
    ledger = Ledger(path, policy)
    script = Script(
        snapshot="fixture",
        mode="approved",
        thesis="fixture",
        refs=("anchor",),
        structure_ref="anchor",
        expires=90 * MINUTE,
        direction="long",
        entry="106",
        stop="89",
        targets=({"price": "140", "fraction": "1"},),
        management=(
            {
                "when": "price_beyond",
                "level": {"value": "120"},
                "side": "up",
                "action": "move_stop",
                "stop": {"value": "110"},
            },
        ),
    )
    now = 20 * MINUTE
    quote = Quote.model_validate(
        cfg["quotes"][0]
        | {"known": now, "expires": now + MINUTE, "public_evidence": {"mark_price": "150"}}
    )
    account = AccountView(
        account=policy.account,
        market=XYZ[0],
        network="testnet",
        known=now,
        complete=True,
        position="2",
        available_margin="10000",
        open_orders=(),
    )
    parent = OrderView(
        client_id="0x" + "b" * 32,
        state="filled",
        quantity="2",
        filled="2",
        reduce_only=False,
        is_buy=True,
    )
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "INSERT INTO intents VALUES ('intent',?,'protected')",
            (canonical({"script": script.model_dump()}),),
        )
        db.execute(
            "INSERT INTO execution_events(intent,kind,body) VALUES ('intent','submit_claim',?)",
            (canonical({"at": 3 * MINUTE}),),
        )
        db.execute(
            "INSERT INTO execution_events(intent,kind,body) VALUES ('intent','reconcile',?)",
            (canonical({"account": account.model_dump() | {"known": 4 * MINUTE}}),),
        )
        assert (
            declared_management(db, "intent", script, parent, account, quote, now, Decimal(89))[2]
            is None
        )
    old = Bar(XYZ[0], 2 * MINUTE, 3 * MINUTE, now, "110", "150", "100", "120", XYZ[0])
    ledger.observe_management_prices("intent", [old], now=now)
    with closing(sqlite3.connect(path)) as db, db:
        assert (
            declared_management(db, "intent", script, parent, account, quote, now, Decimal(89))[2]
            is None
        )
    observed = Bar(XYZ[0], 5 * MINUTE, 6 * MINUTE, now, "110", "125", "100", "120", XYZ[0])
    ledger.observe_management_prices("intent", [observed], now=now)
    with closing(sqlite3.connect(path)) as db, db:
        assert declared_management(db, "intent", script, parent, account, quote, now, Decimal(89))[
            2
        ] == (0, Decimal(110))
        reverted = quote.model_copy(update={"public_evidence": {"mark_price": "100"}})
        assert declared_management(
            db, "intent", script, parent, account, reverted, now, Decimal(89)
        )[2] == (0, Decimal(110))
        assert (
            declared_management(db, "intent", script, parent, account, quote, now, Decimal(112))[2]
            is None
        )
    with pytest.raises(ValueError, match="changed"):
        from dataclasses import replace

        ledger.observe_management_prices("intent", [replace(observed, h=Decimal(126))], now=now)


def test_risk_math_reserves_grade_and_preserves_week_and_drawdown_history():
    from datetime import datetime

    from pa_agent.ict_bot.playbook.playbook_market import NY
    from pa_agent.ict_bot.playbook.risk import RiskLimits, risk_gate

    def at(day):
        return int(datetime(2026, 11, day, 16, tzinfo=NY).timestamp() * 1000)

    limits = RiskLimits(version="a" * 64)

    def closed(day, cash):
        return {"traded": True, "closed_at": at(day), "net_cash": str(cash)}

    assert risk_gate([closed(5, -150)], limits, Decimal(100), at(5), reserve=Decimal("0.5")) is None
    assert risk_gate([closed(5, -150)], limits, Decimal(100), at(5)) == "daily_loss_budget"
    week = [closed(day, -150) for day in (2, 3, 4)]
    assert risk_gate(week, limits, Decimal(100), at(5)) == "weekly_loss_budget"
    assert risk_gate(week, limits, Decimal(100), at(5), reserve=Decimal("0.5")) is None
    assert risk_gate(week, limits, Decimal(100), at(9)) is None
    assert (
        risk_gate([closed(2, -1500), closed(3, 1600)], limits, Decimal(100), at(9))
        == "version_drawdown_stop"
    )
    with pytest.raises(ValueError, match="precedes"):
        risk_gate([closed(5, 100)], limits, Decimal(100), at(5) - 1)


def test_paper_risk_recovers_closed_reports_and_latches_version_stop(tmp_path):
    import sqlite3
    from contextlib import closing
    from datetime import datetime

    from pa_agent.ict_bot.playbook.paper_risk import PaperRiskBook
    from pa_agent.ict_bot.playbook.playbook_market import NY
    from pa_agent.ict_bot.playbook.runner import canonical

    now = int(datetime(2026, 11, 5, 16, tzinfo=NY).timestamp() * 1000)
    state = tmp_path / "sessions"
    state.mkdir()
    path = state / "session-2026-11-05.sqlite"
    report = {
        "identity": "fixture",
        "paper": [
            {
                "status": "closed",
                "closed_at": now - i * MINUTE,
                "modeled_net_cash": "-1",
                "resolved_conservative": True,
            }
            for i in range(40)
        ],
    }
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE host_profile(id INTEGER PRIMARY KEY,body TEXT)")
        db.execute("CREATE TABLE host_state(id INTEGER PRIMARY KEY,report TEXT)")
        db.execute(
            "INSERT INTO host_profile VALUES (1,?)", (canonical({"risk_version": "a" * 64}),)
        )
        db.execute("INSERT INTO host_state VALUES (1,?)", (canonical(report),))
    book = PaperRiskBook(state / "risk", "a" * 64, "100")
    book.sync(state, now=now)
    book.sync(state, now=now)
    restored = PaperRiskBook(state / "risk", "a" * 64, "100")
    assert restored.history("2026-11-06")["risk_stop"] == "version_expectation_stop"
    assert len(restored.history("2026-11-06")["risk_history"]) == 40
    assert restored.history("2026-11-05")["risk_history"] == []
    changed = report | {
        "paper": [report["paper"][0] | {"modeled_net_cash": "100"}, *report["paper"][1:]]
    }
    with pytest.raises(ValueError, match="changed"):
        restored.record(path.name, changed, now=now)


def test_replay_risk_advances_chronologically_and_keeps_control_returns_separate(tmp_path):
    import json
    import sqlite3
    from contextlib import closing
    from types import SimpleNamespace

    from pa_agent.ict_bot.playbook.paper_risk import prior_replay_history

    path = tmp_path / "research.sqlite"
    study = SimpleNamespace(connect=lambda **_: sqlite3.connect(path))
    with closing(study.connect()) as db, db:
        db.execute("CREATE TABLE cases(episode TEXT,asof INTEGER)")
        db.execute("CREATE TABLE replay_reports(episode TEXT PRIMARY KEY,payload TEXT)")
        db.execute("CREATE TABLE baseline_reports(episode TEXT PRIMARY KEY,body TEXT)")
        db.executemany("INSERT INTO cases VALUES (?,?)", [("earlier", 100), ("current", 200)])
    with pytest.raises(ValueError, match="preceding"):
        prior_replay_history(study, "current")
    trade = {"status": "closed", "closed_at": 150, "modeled_net_cash": "-10"}
    with closing(study.connect()) as db, db:
        db.execute(
            "INSERT INTO replay_reports VALUES (?,?)",
            ("earlier", json.dumps({"result": {"paper": [trade]}})),
        )
        db.execute(
            "INSERT INTO baseline_reports VALUES (?,?)",
            (
                "earlier",
                json.dumps(
                    {
                        "results": {
                            "mechanical_all": {"paper": [trade | {"modeled_net_cash": "-50"}]},
                            "random_skip": {"paper": []},
                        }
                    }
                ),
            ),
        )
    assert prior_replay_history(study, "current")[0]["net_cash"] == "-10"
    assert prior_replay_history(study, "current", arm="mechanical_all")[0]["net_cash"] == "-50"
    assert prior_replay_history(study, "current", arm="random_skip") == []
    assert prior_replay_history(study, "earlier") == []
    with closing(study.connect()) as db, db:
        db.execute(
            "UPDATE replay_reports SET payload=?",
            (json.dumps({"result": {"paper": [trade | {"closed_at": 201}]}}),),
        )
    with pytest.raises(ValueError, match="unknown"):
        prior_replay_history(study, "current")


def test_budget_changes_do_not_reset_strategy_risk_and_model_does_not_receive_returns():
    from types import SimpleNamespace

    from pa_agent.ict_bot.playbook.compact import PROTOCOL
    from pa_agent.ict_bot.playbook.model import request_for
    from pa_agent.ict_bot.playbook.runner import MODEL_CONTRACT
    from pa_agent.ict_bot.playbook.supervisor import strategy_version

    settings = {
        "risk": {"risk_cash": "170"},
        "teaching": "fixture",
        "model_batch": {"model": "fixture", "max_tasks": 3, "starts_ms": 1},
    }
    assert strategy_version(settings) == strategy_version(
        settings | {"model_batch": {"model": "fixture", "max_tasks": 12, "starts_ms": 99}}
    )
    assert strategy_version(settings) != strategy_version(
        settings | {"model_batch": {"model": "another-model"}}
    )
    rows, cfg, frozen, _ = scenario_inputs()
    history = [{"traded": True, "closed_at": 1, "net_cash": "-123.4567"}]
    same = brief(
        rows,
        XYZ,
        frozen["asof"],
        cfg["sessions"],
        episode_identity(cfg | {"risk_history": history}),
    )
    normal = brief(rows, XYZ, frozen["asof"], cfg["sessions"], episode_identity(cfg))
    assert same == normal
    request = request_for(
        SimpleNamespace(
            protocol=PROTOCOL, model="fixture", max_input_bytes=500000, max_output_tokens=1000
        ),
        {
            "brief": same,
            "teaching": "fixture",
            "contract": MODEL_CONTRACT,
            "wake": "opening",
            "deadline": frozen["asof"] + 120000,
        },
    )
    assert all(value not in request["input"] for value in ("risk_history", "net_cash", "-123.4567"))

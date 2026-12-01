"""Historical management freezes causal state without revealing dates or future prices."""

import hashlib
from dataclasses import replace
from datetime import datetime
from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.playbook_market import MINUTE, NY, XYZ, Bar
from pa_agent.ict_bot.playbook.replay_source import CME, ReplaySource, read_replay_store
from pa_agent.ict_bot.playbook.research import Assessment, ReplayStudies, Teaching
from pa_agent.ict_bot.playbook.runner import canonical, digest, save_bars
from tests.unit.test_ict_management import inputs


def setup_replay(
    tmp_path,
    *,
    second=False,
    controls=False,
    review_when="target_filled",
    second_minute=25,
    stop_after_target=False,
    profile_options=None,
    primary_attempt=True,
    registry_root=None,
    complete_path=False,
    roll_minute=None,
):
    rows, config, seed = inputs()
    start = int(datetime(2023, 1, 4, 9, 30, tzinfo=NY).timestamp() * 1000)
    mapping = dict(zip(XYZ, CME, strict=True))
    bars = [
        replace(
            bar,
            market=mapping[bar.market],
            contract=mapping[bar.market],
            start=bar.start + start,
            end=bar.end + start,
            known=bar.known + start,
        )
        for bar in rows
    ]
    session_start = start - 570 * MINUTE if complete_path else start
    if complete_path:
        bars.extend(
            Bar(market, at, at + MINUTE, at + MINUTE, "100", "102", "98", "101", market)
            for market in CME
            for at in (
                *range(session_start, start, MINUTE),
                *range(start + 35 * MINUTE, start + 60 * MINUTE, MINUTE),
            )
        )
    if stop_after_target:
        bars = [replace(bar, l="89") if bar.start == start + 21 * MINUTE else bar for bar in bars]
    if roll_minute is not None:
        bars = [
            replace(bar, contract="ESH3" if bar.start < start + roll_minute * MINUTE else "ESM3")
            if bar.market == "CME:ES"
            else bar
            for bar in bars
        ]
    store = tmp_path / "cme.sqlite"
    save_bars(store, bars)
    quote = config["quotes"][0] | {
        "market": CME[0],
        "basis": "historical_assumption",
        "known": start + 15 * MINUTE,
        "expires": start + 45 * MINUTE,
    }
    manifest = {
        "engine": "scenario_v1",
        "markets": list(CME),
        "sessions": [[session_start, start + 60 * MINUTE]],
        "risk_cash": "110",
        "max_loss_cash": "220",
        "days": {
            "episode": {
                "session": [session_start, start + 60 * MINUTE],
                "flatten": start + 40 * MINUTE,
                "until": start + 60 * MINUTE,
                "quotes": [quote],
                "decisions": [[start + 15 * MINUTE, start + 15 * MINUTE + 90000]],
            }
        },
        "blind": {
            "secret": "fixture-management-secret-at-least-32-bytes",
            "price_offsets": dict.fromkeys(CME, "10000"),
            "price_ticks": dict.fromkeys(CME, "1"),
        },
    }
    teaching = Teaching("engineering", hashlib.sha256(b"engineering").hexdigest())
    if second:
        manifest["days"]["episode"]["decisions"].append(
            [start + second_minute * MINUTE, start + second_minute * MINUTE + 90000]
        )
    root = registry_root or tmp_path / "registry"
    study = ReplayStudies(root).open(
        {
            "historical_split": "development",
            "model": "fixture",
            "protocol": "ict_xyz_responses_tools_v2",
            "teaching_sha256": teaching.sha256,
            "profile_sha256": "a" * 64,
            "data_sha256": read_replay_store(store)[0],
            "replay_manifest_sha256": digest(manifest),
        }
        | (profile_options or {})
    )
    source = ReplaySource(study, store, manifest, "episode")
    if complete_path:
        (tmp_path / "manifest.json").write_text(canonical(manifest), encoding="utf-8")
    case_ids = source.register(teaching)
    primary = case_ids[0]
    if controls:
        from pa_agent.ict_bot.playbook.baselines import Baselines

        Baselines(study).register(case_ids, seed="fixture-management-controls-fixed-32-bytes")
    packet = study.packet(primary)
    blind = source.config["blind"]
    scale, offset = Decimal(blind["price_scales"][CME[0]]), Decimal(blind["price_offsets"][CME[0]])
    raw = seed.trade.script.model_dump()
    ref = packet["brief"]["markets"][CME[0]]["frames"]["15"][-1]["id"]
    raw |= {
        "snapshot": packet["brief"]["snapshot"],
        "refs": [ref],
        "structure_ref": ref,
        "expires": start + 30 * MINUTE - blind["clock_origin"],
        "entry": Decimal(100) * scale + offset,
        "stop": Decimal(90) * scale + offset,
        "targets": [
            {"price": Decimal(price) * scale + offset, "fraction": Decimal("0.5")}
            for price in (110, 120)
        ],
    }
    if review_when == "time":
        raw["management"] = [
            {"when": "time", "at": start + 21 * MINUTE - blind["clock_origin"], "action": "review"}
        ]
    elif review_when == "price_beyond":
        raw["management"] = [
            {
                "when": "price_beyond",
                "level": {"value": Decimal(110) * scale + offset},
                "side": "up",
                "action": "review",
            }
        ]
    if primary_attempt:
        study.record_attempt(primary, delivered=start + 15 * MINUTE + 1, raw=raw)
    return study, source, teaching, primary, start, root


@pytest.mark.parametrize("next_role", ["primary", "diagnostic"])
def test_replay_registry_keeps_closed_unknown_usage_across_cohorts(tmp_path, next_role):
    from pa_agent.ict_bot.playbook.diagnostics import DiagnosticPlan, Diagnostics
    from pa_agent.ict_bot.playbook.model import runtime_identity
    from pa_agent.ict_bot.playbook.replay_model import ReplayBatch, ReplayModel
    from pa_agent.ict_bot.research_batch import state_identity

    root = tmp_path / "registry"
    prior_path, next_path = tmp_path / "first", tmp_path / "second"
    prior_path.mkdir()
    next_path.mkdir()
    prior, prior_source, _, prior_case, _, _ = setup_replay(
        prior_path, primary_attempt=False, registry_root=root
    )
    study, source, _, case, _, _ = setup_replay(
        next_path,
        primary_attempt=False,
        registry_root=root,
        profile_options={"profile_sha256": "b" * 64},
    )
    now = 1793854800000

    def batch_values(cohort, case_id):
        return {
            "batch_id": "engineering-replay",
            "approved_for_execution": True,
            "cohort": cohort,
            "root_sha256": state_identity(root),
            "runtime_sha256": runtime_identity(),
            "model": "fixture",
            "case_ids": [case_id],
            "starts_ms": now - 1,
            "ends_ms": now + 120000,
            "max_daily_calls": 2,
            "max_daily_tokens": 1500,
            "max_input_bytes": 500000,
            "max_output_tokens": 128,
            "max_reported_tokens": 1000,
            "timeout_seconds": 30,
        }

    original = ReplayModel(
        prior,
        root,
        ReplayBatch.model_validate(batch_values(prior.cohort, prior_case)),
        now=lambda: now,
        sources=lambda _: prior_source,
        send=lambda *_: {"status": "incomplete"},
    )
    first = original.run_next("engineering")
    assert first["state"] == "technical_failure" and first["usage"] is None
    calls = []

    def count_send(*_):
        calls.append(True)
        return {"status": "incomplete"}

    values = batch_values(study.cohort, case)
    if next_role == "primary":
        candidate = ReplayModel(
            study,
            root,
            ReplayBatch.model_validate(values),
            now=lambda: now,
            sources=lambda _: source,
            send=count_send,
        )
    else:
        plan = DiagnosticPlan.model_validate(
            values
            | {"protocol": "ict_replay_diagnostics_v1", "roles": ["consistency_2", "consistency_3"]}
        )
        candidate = Diagnostics(study, root, plan, now=lambda: now, send=count_send)
        candidate.register()
    assert candidate.run_next("engineering")["state"] == "daily_budget_exhausted"
    assert not calls


@pytest.mark.parametrize("trigger", ["time", "price_beyond"])
def test_replay_management_trigger_provenance_uses_only_transformed_clocks_and_ids(
    tmp_path, trigger
):
    study, source, teaching, primary, start, _root = setup_replay(tmp_path, review_when=trigger)
    review(study, primary)
    identity = source.next_management(teaching)["case_id"]
    packet = study.packet(identity)
    event = packet["management_trigger"]
    assert event["kind"] == trigger
    base = source.config["blind"]["clock_origin"]
    assert event["at" if trigger == "time" else "known"] == start + 21 * MINUTE - base
    if trigger == "price_beyond":
        assert len(event["bar"]) == 64 and "/" not in event["bar"]
    assert str(start + 21 * MINUTE) not in str(packet)


def review(study, case):
    study.review(
        case,
        Assessment(
            evidence="supported",
            application="sound",
            revision="appropriate",
            rationale="engineering",
        ),
    )


def test_replay_management_is_generated_once_after_review_and_masks_all_position_prices(tmp_path):
    study, source, teaching, primary, start, _root = setup_replay(tmp_path)
    assert source.next_management(teaching) == {
        "state": "process_review_required",
        "case_ids": [primary],
    }
    review(study, primary)
    result = source.next_management(teaching)
    assert result["state"] == "management_ready"
    case_id = result["case_id"]
    assert source.next_management(teaching) == result
    packet = study.packet(case_id)
    context = packet["management"]
    original_clock = start + 21 * MINUTE
    assert packet["brief"]["asof"] == original_clock - source.config["blind"]["clock_origin"]
    assert context["entry"] != "100" and context["stop"] != "90"
    assert Decimal(context["remaining"]) == 5 and context["target_completed"] == 1
    assert context["opened"] < packet["brief"]["asof"] < 7 * 1440 * MINUTE
    assert "2023-01-04" not in str(packet) and str(original_clock) not in str(packet)
    assert "modeled_net_cash" not in str(packet)
    # The public packet contains only the transformed position identity/revision.
    with study.connect(readonly=True) as db:
        private = study._packet(db, case_id)["private_replay"]
    assert context["position"] != private["original_management"]["position"]
    assert context["revision"] != private["original_management"]["revision"]
    assert packet["management_trigger"]["kind"] == "target_filled"
    assert source.next_management(teaching)["case_id"] == case_id
    with pytest.raises(ValueError, match="management"):
        source.run()


def test_blinded_management_answer_uses_same_engine_and_cannot_retroactively_exit(tmp_path):
    study, source, teaching, primary, start, _root = setup_replay(tmp_path)
    review(study, primary)
    case_id = source.next_management(teaching)["case_id"]
    packet = study.packet(case_id)
    raw = {
        "snapshot": packet["brief"]["snapshot"],
        "position": packet["management"]["position"],
        "revision": packet["management"]["revision"],
        "action": "exit_all",
        "stop": None,
        "refs": [],
        "rationale": "engineering exit",
    }
    study.record_attempt(case_id, delivered=start + 21 * MINUTE + 10, raw=raw)
    assert study.review_packet(case_id)["first_decision"] == raw
    review(study, case_id)
    assert source.next_management(teaching)["state"] == "no_management_due"
    report = source.run()
    events = report["result"]["events"]
    assert any(event["event"] == "management_applied" for event in events)
    trade = report["result"]["paper"][0]
    assert trade["status"] == "closed"
    assert len(study.decisions("episode")) == 2
    assert source.run() == report


def test_comparison_keeps_rejected_management_incomplete_in_both_domains(tmp_path):
    from pa_agent.ict_bot.playbook.replay_comparison import arm_outcome

    study, source, teaching, primary, start, _root = setup_replay(tmp_path, stop_after_target=True)
    review(study, primary)
    identity = source.next_management(teaching)["case_id"]
    packet = study.packet(identity)
    study.record_attempt(
        identity,
        delivered=start + 22 * MINUTE + 1,
        raw={
            "snapshot": packet["brief"]["snapshot"],
            "position": packet["management"]["position"],
            "revision": packet["management"]["revision"],
            "action": "hold",
            "stop": None,
            "refs": [],
            "rationale": "The original position closes during this valid first reply.",
        },
    )
    review(study, identity)
    result = source.run()["result"]
    assert result["paper"][0]["status"] == "closed"
    assert any(event["event"] == "management_rejected" for event in result["events"])
    recorded_reviews = {
        "manage:" + event["id"]: {}
        for event in result["events"]
        if event["event"] == "management_required"
    }
    historical, _ = arm_outcome(result, {}, {})
    forward, _ = arm_outcome(result, {}, {}, reviews=recorded_reviews)
    assert "management_rejected" in historical["issues"]
    assert historical["issues"] == forward["issues"]


@pytest.mark.parametrize("missing", ["management_process", "primary_process", "management_case"])
def test_comparison_rechecks_original_judgments_without_rewriting_old_reports(tmp_path, missing):
    from contextlib import closing

    from pa_agent.ict_bot.playbook.baselines import Baselines
    from pa_agent.ict_bot.playbook.replay_comparison import comparison
    from pa_agent.ict_bot.playbook.runner import canonical, run_episode

    study, source, teaching, primary, start, _root = setup_replay(
        tmp_path, controls=True, complete_path=True
    )
    review(study, primary)
    manager = source.next_management(teaching)["case_id"]
    packet = study.packet(manager)
    study.record_attempt(
        manager,
        delivered=start + 21 * MINUTE + 10,
        raw={
            "snapshot": packet["brief"]["snapshot"],
            "position": packet["management"]["position"],
            "revision": packet["management"]["revision"],
            "action": "exit_all",
            "stop": None,
            "refs": [],
            "rationale": "Fixture for original-report integrity.",
        },
    )
    review(study, manager)
    original = source.run()
    Baselines(study).run(source)
    manifest = {
        "engine": "scenario_v1",
        "markets": list(CME),
        "sessions": source.config["sessions"],
        "risk_cash": "110",
        "max_loss_cash": "220",
        "days": {
            "episode": {
                "session": source.config["sessions"][0],
                "flatten": source.config["flatten"],
                "until": source.config["until"],
                "quotes": source.config["quotes"],
                "decisions": source.cutoffs,
            }
        },
        "blind": {
            "secret": "fixture-management-secret-at-least-32-bytes",
            "price_offsets": dict.fromkeys(CME, "10000"),
            "price_ticks": dict.fromkeys(CME, "1"),
        },
    }
    assert digest(manifest) == study.profile["replay_manifest_sha256"]
    assert comparison(study, tmp_path / "cme.sqlite", manifest)["state"] == "complete"
    with closing(study.connect()) as db, db:
        if missing != "management_case":
            # Engineering fault injection into this test-owned database only.
            db.execute(
                "DELETE FROM records WHERE case_id=? AND stage='process'",
                (primary if missing == "primary_process" else manager,),
            )
        else:
            first = [row for row in study.decisions("episode", db=db) if "script" in row]
            unhandled = run_episode(source.bars, source.config, first)
            db.execute("DELETE FROM records WHERE case_id=?", (manager,))
            db.execute("DELETE FROM cases WHERE id=?", (manager,))
            db.execute(
                "UPDATE replay_reports SET payload=? WHERE episode='episode'",
                (canonical(original | {"result": unhandled}),),
            )
    before = study.path.read_bytes()
    report = comparison(study, tmp_path / "cme.sqlite", manifest)
    assert study.path.read_bytes() == before
    assert report["state"] == "incomplete" and report["paired"] is None
    expected = (
        "primary:management_required" if missing == "management_case" else "process_review_missing"
    )
    assert expected in report["episodes"][0]["issues"]


@pytest.mark.parametrize(
    ("roll_minute", "expected"), [(14, "complete"), (15, "incomplete"), (26, "incomplete")]
)
def test_comparison_excludes_contract_changes_after_the_opening_snapshot(
    tmp_path, roll_minute, expected
):
    import json

    from pa_agent.ict_bot.playbook.baselines import Baselines
    from pa_agent.ict_bot.playbook.postmortem import historical_postmortem
    from pa_agent.ict_bot.playbook.replay_comparison import comparison

    study, source, _teaching, primary, _, _ = setup_replay(
        tmp_path, controls=True, complete_path=True, primary_attempt=False, roll_minute=roll_minute
    )
    frozen = study.packet(primary)["brief"]
    study.record_attempt(
        primary,
        delivered=source.cutoffs[0][0] + 1,
        raw={
            "mode": "no_trade",
            "snapshot": frozen["snapshot"],
            "thesis": "fixture",
            "refs": [],
            "expires": frozen["asof"] + MINUTE,
        },
    )
    review(study, primary)
    source.run()
    Baselines(study).run(source)
    manifest = json.loads((tmp_path / "manifest.json").read_bytes())
    store = tmp_path / "cme.sqlite"
    original = study.path.read_bytes()
    report = comparison(study, store, manifest)
    assert report["state"] == expected
    coverage = report["episodes"][0]["minute_coverage"]["CME:ES"]
    assert coverage["expected"] == coverage["known_by_report"]
    postmortem = historical_postmortem(study, store, manifest, "episode")
    if expected == "incomplete":
        assert report["paired"] is None
        assert "execution_contract_roll" in report["episodes"][0]["issues"]
        assert coverage["execution_contracts"] == ["ESH3", "ESM3"]
        assert postmortem["state"] == "source_incomplete"
    else:
        assert report["paired"] is not None
        assert postmortem["state"] == "complete"
    assert study.path.read_bytes() == original


def test_management_model_preflight_and_budget_use_original_replay_call_store(tmp_path):
    import json

    from pa_agent.ict_bot.playbook.model import runtime_identity
    from pa_agent.ict_bot.playbook.replay_model import ReplayBatch, ReplayModel, blind_request
    from pa_agent.ict_bot.playbook.research_calls import daily_usage
    from pa_agent.ict_bot.research_batch import state_identity

    study, source, teaching, primary, _start, root = setup_replay(tmp_path)
    review(study, primary)
    case_id = source.next_management(teaching)["case_id"]
    now = 1793854800000
    batch = ReplayBatch(
        batch_id="management",
        approved_for_execution=True,
        cohort=study.cohort,
        root_sha256=state_identity(root),
        runtime_sha256=runtime_identity(),
        model="fixture",
        case_ids=(case_id,),
        starts_ms=now - 1,
        ends_ms=now + 120000,
        max_daily_calls=4,
        max_daily_tokens=10000,
        max_input_bytes=500000,
        max_output_tokens=128,
        max_reported_tokens=1000,
        timeout_seconds=1,
    )
    packet = study.packet(case_id)
    raw = {
        "snapshot": packet["brief"]["snapshot"],
        "position": packet["management"]["position"],
        "revision": packet["management"]["revision"],
        "action": "hold",
        "stop": None,
        "refs": [],
        "rationale": "engineering hold",
    }
    requests = []

    def send(request, *args):
        requests.append(request)
        assert request["text"]["format"]["schema"]["properties"]["action"]["enum"] == [
            "hold",
            "tighten_stop",
            "exit_all",
        ]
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

    model = ReplayModel(study, root, batch, now=lambda: now, send=send)
    assert model.preflight()["cases"] == 1
    assert model.run_next("fixture")["state"] == "timely_decision"
    assert model.run_next("fixture")["state"] == "complete"
    with study.connect(readonly=True) as db:
        assert daily_usage(db, now - 1, now + 1) == (1, 15)
        frozen = study._packet(db, case_id)
    assert len(requests) == 1
    broken = json.loads(json.dumps(frozen))
    broken["private_replay"]["management"]["remaining"] = "999"
    with pytest.raises(ValueError, match="management"):
        blind_request(study, batch, case_id, broken)


def test_future_analysis_cannot_step_over_management_or_expand_its_approved_batch(tmp_path):
    import json

    from pa_agent.ict_bot.playbook.model import runtime_identity
    from pa_agent.ict_bot.playbook.replay_model import ReplayBatch, ReplayModel
    from pa_agent.ict_bot.research_batch import state_identity

    study, source, _teaching, primary, _start, root = setup_replay(tmp_path, second=True)
    review(study, primary)
    with study.connect(readonly=True) as db:
        secondary = [row[0] for row in db.execute("SELECT id FROM cases ORDER BY asof")][-1]
    now = 1793854800000
    batch = ReplayBatch(
        batch_id="future",
        approved_for_execution=True,
        cohort=study.cohort,
        root_sha256=state_identity(root),
        runtime_sha256=runtime_identity(),
        model="fixture",
        case_ids=(secondary,),
        starts_ms=now - 1,
        ends_ms=now + 120000,
        max_daily_calls=4,
        max_daily_tokens=10000,
        max_input_bytes=500000,
        max_output_tokens=128,
        max_reported_tokens=1000,
        timeout_seconds=1,
    )
    calls = []

    def send(request, *args):
        calls.append(request)
        case_id = request["text"]["format"]["name"]
        if "management" in case_id:
            with study.connect(readonly=True) as db:
                identity = db.execute(
                    "SELECT id FROM cases WHERE json_type(payload,'$.private_replay.management') IS NOT NULL"
                ).fetchone()[0]
            packet = study.packet(identity)
            raw = {
                "snapshot": packet["brief"]["snapshot"],
                "position": packet["management"]["position"],
                "revision": packet["management"]["revision"],
                "action": "hold",
                "stop": None,
                "refs": [],
                "rationale": "engineering",
            }
        else:
            packet = study.packet(secondary)
            raw = {
                "snapshot": packet["brief"]["snapshot"],
                "mode": "no_trade",
                "thesis": "engineering",
                "refs": [],
                "expires": packet["brief"]["asof"] + MINUTE,
            }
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

    assert (
        ReplayModel(study, root, batch, now=lambda: now, send=send).run_next("fixture")["state"]
        == "management_source_required"
    )
    model = ReplayModel(
        study, root, batch, now=lambda: now, send=send, sources=lambda episode: source
    )
    blocked = model.run_next("fixture")
    assert blocked["state"] == "management_batch_required" and not calls
    assert not blocked["candidate_batch"]["approved_for_execution"]
    assert tuple(blocked["candidate_batch"]["case_ids"]) == (blocked["case_id"],)
    assert blocked["candidate_batch"]["ends_ms"] == batch.ends_ms
    manager = ReplayModel(
        study,
        root,
        batch.model_copy(update={"batch_id": "manager", "case_ids": (blocked["case_id"],)}),
        now=lambda: now,
        send=send,
    )
    assert manager.run_next("fixture")["state"] == "timely_decision"
    assert model.run_next("fixture")["state"] == "process_review_required"
    review(study, blocked["case_id"])
    assert model.run_next("fixture")["state"] == "timely_decision"
    assert len(calls) == 2


@pytest.mark.parametrize("action", ["tighten_stop", "late", "widen"])
def test_management_price_restoration_and_late_or_widened_answers_keep_original_protection(
    tmp_path, action
):
    from pa_agent.ict_bot.playbook.scenario_engine import Session

    study, source, teaching, primary, start, _root = setup_replay(tmp_path)
    review(study, primary)
    identity = source.next_management(teaching)["case_id"]
    packet = study.packet(identity)
    policy = source.config["blind"]
    scale, offset = (
        Decimal(policy["price_scales"][CME[0]]),
        Decimal(policy["price_offsets"][CME[0]]),
    )
    raw = {
        "snapshot": packet["brief"]["snapshot"],
        "position": packet["management"]["position"],
        "revision": packet["management"]["revision"],
        "action": "tighten_stop",
        "stop": Decimal(89 if action == "widen" else 95) * scale + offset,
        "refs": [packet["brief"]["markets"][CME[0]]["frames"]["15"][-1]["id"]],
        "rationale": "engineering structure",
    }
    study.record_attempt(
        identity, delivered=start + 21 * MINUTE + (90000 if action == "late" else 10), raw=raw
    )
    if action == "tighten_stop":
        review(study, identity)
    session = Session(source.bars, source.config)
    for envelope in study.decisions("episode"):
        session.receive(envelope)
    session.report(start + 23 * MINUTE)
    assert session.trade.stop == (95 if action == "tighten_stop" else 90)
    assert any(
        event["event"]
        == ("management_applied" if action == "tighten_stop" else "technical_failure")
        for event in session.events
    )
    assert source.next_management(teaching)["state"] == "no_management_due"


def test_management_does_not_change_registered_control_universe_or_reuse_primary_call_slots(
    tmp_path,
):
    import json

    from pa_agent.ict_bot.playbook.baselines import Baselines

    study, source, teaching, primary, start, _root = setup_replay(tmp_path, controls=True)
    review(study, primary)
    identity = source.next_management(teaching)["case_id"]
    with study.connect(readonly=True) as db:
        panel, _selected, _attempts = Baselines(study).selection(db)
    assert panel["case_ids"] == [primary]
    with pytest.raises(ValueError, match="management"):
        Baselines(study).run(source)
    study.record_attempt(
        identity, delivered=start + 21 * MINUTE + 1, failure="management_resources_unavailable"
    )
    with study.connect(readonly=True) as db:
        attempt = json.loads(
            db.execute(
                "SELECT payload FROM records WHERE case_id=? AND stage='attempt'", (identity,)
            ).fetchone()[0]
        )
    assert attempt["status"] == "technical_failure"
    assert source.next_management(teaching)["state"] == "no_management_due"


@pytest.mark.parametrize("late", [False, True])
def test_replay_management_dispatch_waits_for_inflight_reply_and_never_renews_event_deadline(
    tmp_path, late
):
    study, source, teaching, primary, start, _root = setup_replay(
        tmp_path, second=True, second_minute=21
    )
    review(study, primary)
    pending = source.next_management(teaching)
    assert pending["state"] == "analysis_attempt_required"
    packet = study.packet(pending["case_id"])
    delivered = start + 21 * MINUTE + (90000 if late else 100)
    study.record_attempt(
        pending["case_id"],
        delivered=delivered,
        raw={
            "snapshot": packet["brief"]["snapshot"],
            "mode": "no_trade",
            "thesis": "engineering",
            "refs": [],
            "expires": packet["brief"]["asof"] + 10 * MINUTE,
        },
    )
    if not late:
        review(study, pending["case_id"])
    manager = source.next_management(teaching)
    if late:
        assert manager["state"] == "management_skipped"
        with study.connect(readonly=True) as db:
            packet = study._packet(db, manager["case_id"])
        assert packet["case"]["deadline"] == start + 21 * MINUTE + 90000
        assert source.next_management(teaching)["state"] == "no_management_due"
        report = source.run()
        assert (
            sum(event["event"] == "technical_failure" for event in report["result"]["events"]) == 2
        )
    else:
        with study.connect(readonly=True) as db:
            packet = study._packet(db, manager["case_id"])
        assert packet["case"]["asof"] == delivered + 1
        assert packet["case"]["deadline"] == start + 21 * MINUTE + 90000


def test_replay_management_closed_during_another_call_is_recorded_without_a_new_model_attempt(
    tmp_path,
):
    study, source, teaching, primary, start, _root = setup_replay(
        tmp_path, second=True, second_minute=21, stop_after_target=True
    )
    review(study, primary)
    secondary = source.next_management(teaching)["case_id"]
    packet = study.packet(secondary)
    study.record_attempt(
        secondary,
        delivered=start + 21 * MINUTE + 70000,
        raw={
            "snapshot": packet["brief"]["snapshot"],
            "mode": "no_trade",
            "thesis": "engineering",
            "refs": [],
            "expires": packet["brief"]["asof"] + 10 * MINUTE,
        },
    )
    review(study, secondary)
    result = source.next_management(teaching)
    assert result["state"] == "management_skipped"
    assert result["reason"] == "management_event_changed_before_dispatch"
    assert source.next_management(teaching)["state"] == "no_management_due"
    assert source.run()["result"]["paper"][0]["status"] == "closed"

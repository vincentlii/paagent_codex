"""Recorded-answer patch equivalence and retained version statistics, no external calls."""

import json
import sqlite3
from contextlib import closing
from datetime import date
from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.host import Host
from pa_agent.ict_bot.playbook.paper_risk import PaperRiskBook
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar, ny_at
from pa_agent.ict_bot.playbook.playbook_paper import Quote
from pa_agent.ict_bot.playbook.releases import Releases
from pa_agent.ict_bot.playbook.supervisor import approved_session_root, session_settings


def approved(candidate):
    return candidate["approval"] | {
        "approved": True,
        "reviewer": "engineering fixture",
        "rationale": "No actual release or account enabled.",
    }


def test_patch_capture_preserves_unprocessed_entry_fence(tmp_path, monkeypatch):
    from pa_agent.ict_bot.playbook.patches import read_session
    from pa_agent.ict_bot.playbook.runner import run_episode

    _, _, _, host, _, _ = original_session(tmp_path, monkeypatch, executable=False)
    known = host.manifest["flatten"] + 250
    host.observe_entry_gate("fee_terms_changed", now=known, before_advance=True)
    result = host.step(known)
    captured = read_session(host.path)
    assert captured["entry_controls"][-1] == {
        "known": known,
        "reason": "fee_terms_changed",
        "unprocessed_after": host.manifest["flatten"],
    }
    replayed = run_episode(
        [Bar(**row) for row in captured["bars"]],
        captured["manifest"]
        | {
            key: captured[key]
            for key in ("quotes", "economic_snapshots", "entry_controls", "until")
        },
        [task["envelope"] for task in captured["tasks"] if task["envelope"]],
    )
    assert replayed == {key: value for key, value in result.items() if key != "economic_calendar"}


def original_session(
    tmp_path, monkeypatch, *, executable=True, tools=False, management=False, afternoon=False
):
    from pa_agent.ict_bot.playbook import model
    from pa_agent.ict_bot.research_batch import state_identity
    from pa_agent.ict_bot.research_budget import HISTORY_SHA256
    from pa_agent.ict_bot.wake import WakePolicy, WakeStore

    runtime = ["a" * 64]
    monkeypatch.setattr(model, "runtime_identity", lambda: runtime[0])
    registry = Releases(tmp_path / "budget" / "playbook-releases.sqlite")
    day = date(2026, 11, 4)
    start = ny_at(day, 12, 45) if afternoon else ny_at(day, 9, 30)
    opening, flatten = start + 15 * MINUTE, start + (40 if afternoon else 30) * MINUTE
    settings = {
        "teaching": "engineering unchanged teaching",
        "cost_policy": {},
        "risk": {"risk_cash": "220", "max_loss_cash": "440"},
        "model_batch": {
            "model": "fixture",
            "max_output_tokens": 128,
            "timeout_seconds": 30,
            "protocol": model.TOOLS_PROTOCOL if tools else model.PROTOCOL,
        },
        "calendar": {
            "source": "engineering",
            "verified_at": day.isoformat(),
            "days": {
                day.isoformat(): {
                    "opening": opening,
                    "flatten": flatten,
                    "sessions": [[start, start + 60 * MINUTE]],
                }
            },
        },
    }
    if afternoon:
        settings["afternoon_replan_policy"] = "ny_1315_v1"
    first = registry.candidate(settings)
    registry.publish(approved(first))
    settings["release"] = first["settings_binding"]
    state = tmp_path / "paper"
    root = approved_session_root(state, first["release_id"])
    root.mkdir(parents=True)
    manifest, _ = session_settings(settings, day.isoformat())
    host = Host(
        root / f"session-{day.isoformat()}.sqlite",
        manifest,
        opening=opening,
        teaching=settings["teaching"],
        max_tasks=2 if management or afternoon else 1,
    )
    rows = [
        Bar(
            market,
            start + i * MINUTE,
            start + (i + 1) * MINUTE,
            start + (i + 1) * MINUTE,
            "200",
            "201",
            "179" if i == 17 and not management else "199",
            "200",
            market,
        )
        for market in XYZ
        for i in range(40 if afternoon else 24)
    ]
    quote = Quote(
        market=XYZ[0],
        known=opening,
        expires=start + 16 * MINUTE,
        basis="paper_observed_inputs",
        bid="200",
        ask="201",
        maker="0",
        taker="0",
        slippage="1",
        funding_per_unit="0",
        depth_quantity="1000",
        tick="1",
        lot="1",
        multiplier="1",
        min_notional="1",
    )
    host.observe_calendar(
        {
            "ready": True,
            "missing_sources": [],
            "events": [],
            "start": start,
            "end": start + 60 * MINUTE,
            "expires": start + 60 * MINUTE,
            "sources": [{"source": source, "known": opening} for source in ("bls", "bea", "fed")],
        },
        now=opening,
    )
    host.observe_entry_gate(None, now=opening)
    host.ingest([row for row in rows if row.known <= opening], quote, now=opening)
    host.step(opening)
    task, packet = host.claim(now=opening + 1)
    anchor = packet["brief"]["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    raw = {
        "snapshot": packet["brief"]["snapshot"],
        "mode": "approved",
        "thesis": "engineering",
        "direction": "long",
        "entry": "200",
        "stop": "180",
        "targets": [{"price": "240", "fraction": "1"}],
        "refs": [anchor],
        "structure_ref": anchor,
        "expires": start + 25 * MINUTE,
    }
    if not executable:
        raw = {
            "snapshot": packet["brief"]["snapshot"],
            "mode": "no_trade",
            "thesis": "engineering",
            "refs": [],
            "expires": start + 25 * MINUTE,
        }
    if management:
        raw["management"] = [{"when": "time", "at": start + 20 * MINUTE, "action": "review"}]
    budget = tmp_path / "budget"
    WakeStore(budget / "observations.sqlite", "engineering", WakePolicy())
    batch = model.Batch(
        protocol=settings["model_batch"]["protocol"],
        approved_for_execution=True,
        batch_id="engineering",
        state_sha256=state_identity(state),
        budget_root_sha256=state_identity(budget),
        profile_sha256=model.digest(settings),
        runtime_sha256=runtime[0],
        history_sha256=HISTORY_SHA256,
        model="fixture",
        starts_ms=opening,
        ends_ms=flatten,
        max_tasks=2 if management or afternoon else 1,
        max_input_bytes=200000,
        max_output_tokens=128,
        max_reported_tokens=1000,
        timeout_seconds=30,
    )

    from pa_agent.ict_bot.playbook.compact import FrozenCatalogue

    catalog = FrozenCatalogue(packet["brief"])
    catalog.brief()
    calls = []

    def send(*_):
        calls.append(True)
        if tools and len(calls) == 1:
            return {
                "status": "completed",
                "usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
                "output": [
                    {
                        "type": "function_call",
                        "call_id": "engineering-read",
                        "name": "read_facts",
                        "arguments": json.dumps(
                            {
                                "snapshot": raw["snapshot"],
                                "market": XYZ[0],
                                "ids": [catalog.aliases[anchor]],
                            }
                        ),
                    }
                ],
            }
        delivered = (
            raw | {"refs": [catalog.aliases[anchor]], "structure_ref": catalog.aliases[anchor]}
            if tools and "structure_ref" in raw
            else raw
        )
        return {
            "status": "completed",
            "usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(delivered)}],
                }
            ],
        }

    now = [opening + 2]
    provider = model.ApprovedModel(
        batch, state, budget, settings, "engineering-key", now=lambda: now[0], send=send
    )
    returned = provider(packet)
    assert (
        model.Script.model_validate(returned.raw) == model.Script.model_validate(raw)
        and returned.failure is None
    )
    host.receive(task, delivered=opening + 3, raw=returned.raw)
    if afternoon:
        at = manifest["afternoon_replan"]
        host.ingest(
            [row for row in rows if row.known <= at],
            quote.model_copy(update={"known": at, "expires": flatten}),
            now=at,
        )
        host.step(at)
        replan, packet = host.claim(now=at + 1)
        raw = {
            "snapshot": packet["brief"]["snapshot"],
            "mode": "no_trade",
            "thesis": "engineering afternoon",
            "refs": [],
            "expires": flatten,
        }
        now[0] = at + 2
        answer = provider(packet)
        assert answer.raw and not answer.failure
        host.receive(replan, delivered=at + 3, raw=answer.raw)
    if management:
        at = start + 20 * MINUTE
        host.ingest([row for row in rows if row.known <= at], None, now=at)
        host.step(at)
        manager, packet = host.claim(now=at + 1)
        context = packet["management"]
        raw = {
            "snapshot": packet["brief"]["snapshot"],
            "position": context["position"],
            "revision": context["revision"],
            "action": "exit_all",
            "stop": None,
            "refs": [],
            "rationale": "engineering timed exit",
        }
        now[0] = at + 2
        answer = provider(packet)
        assert answer.raw == raw and not answer.failure
        host.receive(manager, delivered=at + 3, raw=answer.raw)
    host.ingest(rows, None, now=flatten)
    result = host.step(flatten)
    if executable:
        assert result["paper"][0]["status"] == "closed"
    return registry, settings, first, host, state, runtime


@pytest.mark.parametrize("tools", [False, True])
def test_afternoon_patch_checks_current_instructions_and_preserves_prior_answer_binding(
    tmp_path, monkeypatch, tools
):
    from pa_agent.ict_bot.playbook import host, runner, scenario_engine

    store, settings, _, _, state, runtime = original_session(
        tmp_path, monkeypatch, afternoon=True, tools=tools
    )
    captured = store.capture_patch(state, settings)
    runtime[0] = "b" * 64
    original_identity = runner.episode_identity

    def patched_identity(manifest):
        return runner.digest(
            {"original": original_identity(manifest), "engineering_identity": "patched"}
        )

    monkeypatch.setattr(runner, "episode_identity", patched_identity)
    monkeypatch.setattr(scenario_engine, "episode_identity", patched_identity)
    assert store.verify_patch(captured, settings)
    instructions = host.REPLAN_INSTRUCTIONS
    monkeypatch.setattr(
        host,
        "REPLAN_INSTRUCTIONS",
        host.REPLAN_INSTRUCTIONS + " Different afternoon decision contract.",
    )
    with pytest.raises(ValueError, match=r"model instructions|afternoon"):
        store.verify_patch(captured, settings)
    monkeypatch.setattr(host, "REPLAN_INSTRUCTIONS", instructions)
    original_material = host.replan_material

    def changed_history(*args):
        value = json.loads(json.dumps(original_material(*args)))
        value["replan_history"][0]["decision"]["thesis"] += " Different prior opinion."
        return value

    monkeypatch.setattr(host, "replan_material", changed_history)
    with pytest.raises(ValueError, match="model instructions"):
        store.verify_patch(captured, settings)


@pytest.mark.parametrize("tools", [False, True])
def test_management_patch_rebinds_only_opaque_ids_after_reconstructing_actual_paper_state(
    tmp_path, monkeypatch, tools
):
    from pa_agent.ict_bot.playbook import runner, scenario_engine

    store, settings, _first, _host, state, runtime = original_session(
        tmp_path, monkeypatch, management=True, tools=tools
    )
    capture = store.capture_patch(state, settings)
    runtime[0] = "b" * 64
    original_identity = runner.episode_identity

    def patched_identity(manifest):
        return runner.digest(
            {"original": original_identity(manifest), "engineering_identity": "patched"}
        )

    monkeypatch.setattr(runner, "episode_identity", patched_identity)
    monkeypatch.setattr(scenario_engine, "episode_identity", patched_identity)
    proof = store.verify_patch(capture, settings)
    with closing(store.connect(readonly=True)) as db:
        result = store._get(db, "evidence", proof)
    assert result["equivalent"]


@pytest.mark.parametrize("drift", ["quantity", "cause"])
def test_management_patch_cannot_hide_numeric_state_or_trigger_drift(tmp_path, monkeypatch, drift):
    from pa_agent.ict_bot.playbook import management, runner

    store, settings, _first, _host, state, runtime = original_session(
        tmp_path, monkeypatch, management=True, tools=True
    )
    capture = store.capture_patch(state, settings)
    runtime[0] = "b" * 64
    if drift == "quantity":
        original = management.paper_context

        def changed(trade):
            context = original(trade)
            context["remaining"] = str(Decimal(context["remaining"]) + 1)
            context["revision"] = runner.digest(
                {k: v for k, v in context.items() if k != "revision"}
            )
            return context

        monkeypatch.setattr(management, "paper_context", changed)
    else:
        original = management.review_due

        def changed(*args):
            event = original(*args)
            return event | {"kind": "altered_cause"} if event else event

        monkeypatch.setattr(management, "review_due", changed)
    with pytest.raises(ValueError, match=r"management.*(quantity|cause)"):
        store.verify_patch(capture, settings)


def test_patch_revalidates_original_malformed_identity_as_failure_without_repairing_it():
    from pa_agent.ict_bot.playbook.patches import revalidate

    task = {
        "packet": {"brief": {"snapshot": "old", "asof": 1}, "deadline": 100},
        "receipt": {
            "raw": {"snapshot": {}, "position": [], "revision": {}},
            "failure": None,
            "admission_failure": None,
            "delivered": 2,
        },
    }
    result = revalidate(
        task, {"snapshot": "new", "asof": 1}, {"engine": "scenario_v1"}, bindings={"old": "new"}
    )
    assert result["failure"] == "invalid_decision"
    assert task["receipt"]["raw"]["snapshot"] == {}


def test_verified_patch_retains_paper_statistics_and_old_stop_latch(tmp_path, monkeypatch):
    store, settings, first, host, state, runtime = original_session(tmp_path, monkeypatch)
    capture = store.capture_patch(state, settings)
    runtime[0] = "b" * 64
    proof = store.verify_patch(capture, settings)
    candidate = store.candidate(
        settings, parent=first["release_id"], kind="patch", evidence=[proof]
    )
    assert candidate["settings_binding"]["statistics_version"] == first["release_id"]
    assert candidate["settings_binding"]["release_id"] != first["release_id"]
    store.publish(approved(candidate))
    patched = settings | {"release": candidate["settings_binding"]}
    assert store.require(patched).statistics_version == first["release_id"]
    now = host.manifest["flatten"] + 1
    old = PaperRiskBook(state / "approved-sessions" / "risk", first["release_id"], "220")
    old.sync(host.path.parent, now=now)
    with closing(sqlite3.connect(old.path)) as db, db:
        db.execute("INSERT INTO version_stop VALUES (1,'version_drawdown_stop')")
    combined = PaperRiskBook(state / "risk", first["release_id"], "220")
    combined.sync(state, now=now)
    history = combined.history("2026-11-05")
    assert len(history["risk_history"]) == 1
    assert Decimal(history["risk_history"][0]["net_cash"]) < 0
    assert history["risk_stop"] == "version_drawdown_stop"
    assert old.path.is_file() and host.path.is_file()


def test_patch_refuses_strategy_change_and_numeric_execution_drift(tmp_path, monkeypatch):
    from pa_agent.ict_bot.playbook import patches

    store, settings, _, _, state, runtime = original_session(tmp_path, monkeypatch)
    capture = store.capture_patch(state, settings)
    runtime[0] = "b" * 64
    with pytest.raises(ValueError, match="settings, teaching or model"):
        store.verify_patch(capture, settings | {"teaching": "changed"})
    original = patches.run_episode

    def altered(*args):
        result = original(*args)
        for event in result["events"]:
            if event["event"] == "admitted":
                event["quantity"] = str(Decimal(event["quantity"]) + 1)
        return result

    monkeypatch.setattr(patches, "run_episode", altered)
    with pytest.raises(ValueError, match="changes orders"):
        store.verify_patch(capture, settings)


def test_patch_publish_rechecks_original_source_and_does_not_rewrite_capture(tmp_path, monkeypatch):
    store, settings, first, host, state, runtime = original_session(tmp_path, monkeypatch)
    capture = store.capture_patch(state, settings)
    runtime[0] = "b" * 64
    proof = store.verify_patch(capture, settings)
    candidate = store.candidate(
        settings, parent=first["release_id"], kind="patch", evidence=[proof]
    )
    with closing(sqlite3.connect(host.path)) as db, db:
        db.execute("UPDATE host_state SET clock=clock+1")
    with pytest.raises(ValueError, match="changed after patch capture"):
        store.publish(approved(candidate))
    with closing(store.connect(readonly=True)) as db:
        original = store._get(db, "evidence", capture)
        assert original["sessions"][0]["inputs"]["until"] == host.manifest["flatten"]


def test_patch_cannot_use_only_no_order_days_or_a_live_host(tmp_path, monkeypatch):
    from pa_agent.ict_bot.playbook.supervisor import exclusive_host

    store, settings, _, _, state, _ = original_session(tmp_path, monkeypatch, executable=False)
    with exclusive_host(state), pytest.raises(RuntimeError, match="another Paper host"):
        store.capture_patch(state, settings)
    with pytest.raises(ValueError, match="no-order-only"):
        store.capture_patch(state, settings)


def test_native_patch_generation_reuses_cashbook_and_its_persistent_stop(tmp_path):
    from types import SimpleNamespace

    from pa_agent.ict_bot.playbook.cashbook import Cashbook, RiskLimits
    from pa_agent.ict_bot.playbook.execution import AccountView, ExecutionPolicy
    from pa_agent.ict_bot.playbook.execution_host import ExecutionHost

    policy = ExecutionPolicy(
        account="0x" + "a" * 40,
        market=XYZ[0],
        network="testnet",
        max_notional="10000",
        risk_cash="100",
        max_account_age_ms=5000,
    )
    account = AccountView(
        account=policy.account,
        market=policy.market,
        network=policy.network,
        known=60001,
        complete=True,
        position="0",
        available_margin="10000",
        open_orders=(),
    )
    source = SimpleNamespace(policy=policy, read=lambda: SimpleNamespace(account=account))
    transport = SimpleNamespace(account=policy.account, network=policy.network)
    with ExecutionHost(
        tmp_path,
        policy,
        source,
        transport,
        approved=True,
        now=lambda: 60001,
        version="a" * 64,
        statistics_version="a" * 64,
    ) as host:
        original_path = host.cashbook_path
        book = Cashbook(original_path, RiskLimits(version="a" * 64), Decimal(100))
        book.record(
            "engineering-outcome", {"traded": True, "net_cash": "-1600", "closed_at": 60000}
        )
        assert book.admit(60001) == "version_drawdown_stop"
    with ExecutionHost(
        tmp_path,
        policy,
        source,
        transport,
        approved=True,
        now=lambda: 60001,
        version="b" * 64,
        statistics_version="a" * 64,
    ) as successor:
        assert successor.cashbook_path == original_path
        same = Cashbook(successor.cashbook_path, RiskLimits(version="a" * 64), Decimal(100))
        assert same.admit(60001) == "version_drawdown_stop"
        assert same.recorded() == {"engineering-outcome"}


def test_patch_checks_compact_request_and_recorded_tool_delivery(tmp_path, monkeypatch):
    from pa_agent.ict_bot.playbook import model
    from pa_agent.ict_bot.playbook.compact import FrozenCatalogue

    store, settings, _, _, state, runtime = original_session(tmp_path, monkeypatch, tools=True)
    capture = store.capture_patch(state, settings)
    runtime[0] = "b" * 64
    assert store.verify_patch(capture, settings)
    original_request = model.request_for

    def changed_request(*args):
        request = original_request(*args)
        request["instructions"] += " Changed role semantics."
        return request

    monkeypatch.setattr(model, "request_for", changed_request)
    with pytest.raises(ValueError, match="model instructions"):
        store.verify_patch(capture, settings)
    monkeypatch.setattr(model, "request_for", original_request)
    original_call = FrozenCatalogue.call

    def changed_delivery(self, *args):
        value = json.loads(original_call(self, *args))
        value["unapproved_extra_fact"] = "fixture"
        return json.dumps(value)

    monkeypatch.setattr(FrozenCatalogue, "call", changed_delivery)
    with pytest.raises(ValueError, match="model instructions"):
        store.verify_patch(capture, settings)

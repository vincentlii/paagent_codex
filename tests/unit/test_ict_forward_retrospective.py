"""The scheduled forward reviewer sees process before modeled outcomes."""

import json
import sys
from contextlib import closing
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.host import Host
from pa_agent.ict_bot.playbook.model import ApprovedModel, Batch, runtime_identity
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar, ny_at
from pa_agent.ict_bot.playbook.playbook_paper import Quote
from pa_agent.ict_bot.playbook.runner import digest
from pa_agent.ict_bot.playbook.supervisor import approved_session_root, session_settings
from pa_agent.ict_bot.research_batch import state_identity
from pa_agent.ict_bot.research_budget import HISTORY_SHA256
from pa_agent.ict_bot.wake import WakePolicy, WakeStore
from tests.unit.test_ict_playbook_p0 import fixture_release
from tests.unit.test_ict_scenarios import scenario_inputs


def prepared_session(tmp_path, *, before_opening=None, with_london=False, with_afternoon=False):
    day = date(2026, 11, 4)
    start = ny_at(day, 12, 15) if with_afternoon else ny_at(day, 9, 30)
    due = ny_at(day, 16, 15)
    opening, flatten = start + 45 * MINUTE, start + 100 * MINUTE
    bars, config, _, envelope = scenario_inputs()
    bars += [
        Bar(market, t, t + MINUTE, t + MINUTE, "103", "105", "101", "103", market)
        for market in XYZ
        for t in range(85 * MINUTE, 102 * MINUTE, MINUTE)
    ]
    bars = [
        replace(bar, start=bar.start + start, end=bar.end + start, known=bar.known + start)
        for bar in bars
    ]
    sessions = [[start, start + 120 * MINUTE]]
    if with_london:
        london = [ny_at(day, 2, 30), ny_at(day, 7)]
        sessions.insert(0, london)
        bars += [
            Bar(market, t, t + MINUTE, t + MINUTE, "100", "150", "95", "100", market)
            for market in XYZ
            for t in range(*london, MINUTE)
        ]
    budget, paper = tmp_path / "budget", tmp_path / "paper"
    WakeStore(budget / "observations.sqlite", "engineering", WakePolicy())
    settings = {
        "engine": "scenario_v1",
        "retrospective_policy": "ny_1615_v1",
        "retrospective_max_daily_tokens": 40000,
        "teaching": "complete fixture teaching",
        "cost_policy": {"valid_until": flatten},
        "risk": {"risk_cash": "170", "max_loss_cash": "340"},
        "calendar": {
            "source": "engineering",
            "verified_at": day.isoformat(),
            "days": {
                day.isoformat(): {
                    "opening": opening,
                    "flatten": flatten,
                    "sessions": sessions,
                },
            },
        },
    }
    if with_afternoon:
        settings["afternoon_replan_policy"] = "ny_1315_v1"
    fixture_release(settings, budget)
    manifest, _ = session_settings(settings, day.isoformat())
    root = approved_session_root(paper, settings["release"]["release_id"])
    if before_opening is not None:
        before_opening(paper, settings, budget, opening)
    root.mkdir(parents=True, exist_ok=True)
    host = Host(
        root / f"session-{day}.sqlite",
        manifest,
        opening=opening,
        teaching=settings["teaching"],
        max_tasks=3,
    )
    host.observe_calendar(
        {
            "ready": True,
            "missing_sources": [],
            "events": [],
            "start": start,
            "end": start + 120 * MINUTE,
            "expires": start + 120 * MINUTE,
            "sources": [{"source": name, "known": opening} for name in ("bls", "bea", "fed")],
        },
        now=opening,
    )
    quote = Quote.model_validate(config["quotes"][0] | {"known": opening, "expires": flatten})
    host.ingest([row for row in bars if row.known <= opening], quote, now=opening)
    host.step(opening)
    task, packet = host.claim(now=opening + 1)
    anchor = packet["brief"]["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    script = envelope["script"]
    scene = script["scenarios"][0]
    scene |= {
        "structure_ref": anchor,
        "arm_start": start + scene["arm_start"],
        "arm_end": start + scene["arm_end"],
    }
    for process in scene["process"]:
        if process["refs"]:
            process["refs"] = [anchor]
    script |= {
        "snapshot": packet["brief"]["snapshot"],
        "refs": [anchor],
        "expires": start + script["expires"],
        "scenarios": [scene, scene | {"scenario_id": "second_original"}],
    }
    batch = Batch(
        protocol=settings["model_batch"]["protocol"],
        approved_for_execution=True,
        batch_id="forward-retrospective",
        state_sha256=state_identity(paper),
        budget_root_sha256=state_identity(budget),
        profile_sha256=digest(settings),
        runtime_sha256=runtime_identity(),
        history_sha256=HISTORY_SHA256,
        model="fixture",
        starts_ms=opening,
        ends_ms=ny_at(day, 17),
        max_tasks=3,
        max_input_bytes=500000,
        max_output_tokens=128,
        max_reported_tokens=40000,
        timeout_seconds=30,
    )
    return host, task, packet, script, bars, opening, due, batch, paper, budget, settings


def test_operator_reads_first_answer_with_its_original_evidence_before_outcomes(
    tmp_path, monkeypatch, capsys
):
    from pa_agent.ict_bot.playbook.operator import main

    host, task, packet, _, _, opening, *_ = prepared_session(tmp_path)
    args = ["operator", "review-first-answers", str(host.path)]
    monkeypatch.setattr(sys, "argv", args)
    main()
    (pending,) = json.loads(capsys.readouterr().out)["tasks"]
    assert pending["task"] == task and pending["state"] == "claimed"
    assert pending["delivered"] is None and pending["failure"] is None

    invalid_answer = {"mode": "armed", "thesis": "missing executable scenario"}
    delivered = opening + 2
    host.receive(task, delivered=delivered, raw=invalid_answer)
    before = host.path.read_bytes()
    monkeypatch.setattr(sys, "argv", [*args, "--task", task])
    main()
    review = json.loads(capsys.readouterr().out)
    assert review["delivered"] == delivered and review["failure"] == "invalid_decision"
    assert review["first_answer"] == invalid_answer
    assert digest(review["original_packet"]) == digest(packet) == task
    assert "paper" not in review and "postmortem" not in review
    assert host.path.read_bytes() == before


@pytest.mark.parametrize(
    "mode",
    [
        "complete",
        "interrupted",
        "input_over_budget",
        "too_few_slots",
        "outcome_over_budget",
        "wrong_provider_approval",
        "waiting_model",
    ],
)
def test_forward_review_freezes_process_then_outcomes_on_the_original_budget(
    tmp_path, monkeypatch, mode
):
    from pa_agent.ict_bot.playbook import forward_review
    from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
    from pa_agent.ict_bot.playbook.forward_review import ForwardReview, drafts, review_usage
    from pa_agent.ict_bot.playbook.supervisor import Supervisor

    host, task, packet, script, bars, opening, due, batch, paper, budget, settings = (
        prepared_session(tmp_path)
    )
    now = [opening + 2]
    schemas = []
    monkeypatch.setattr(
        forward_review,
        "review_input_tokens",
        lambda request: (
            40000
            if (
                mode == "input_over_budget"
                or (
                    mode == "outcome_over_budget"
                    and request["text"]["format"]["name"] == "ict_postmortem_hypotheses"
                )
            )
            else 200
        ),
    )

    def send(request, _timeout, _key):
        name = request["text"]["format"]["name"]
        schemas.append(name)
        body = json.loads(request["input"][0]["content"])
        if name == "ict_playbook_script":
            catalogue = FrozenCatalogue(packet["brief"])

            def alias(value):
                if isinstance(value, dict):
                    return {key: alias(item) for key, item in value.items()}
                if isinstance(value, list):
                    return [alias(item) for item in value]
                return catalogue.aliases.get(value, value) if isinstance(value, str) else value

            raw = alias(script)
        elif name == "ict_process_assessment":
            assert body["first_decision"]["mode"] == "armed"
            assert body["teaching"] == "complete fixture teaching"
            assert {"postmortem", "paper", "risk_history", "hypotheses"}.isdisjoint(body)
            assert body["brief"]["snapshot"] == packet["brief"]["snapshot"]
            if mode == "interrupted":
                raise SystemExit("simulated owner loss after dispatch")
            raw = {
                "evidence": "supported",
                "application": "sound",
                "revision": "not_applicable",
                "rationale": "frozen before result",
            }
        else:
            with closing(model.connect()) as db:
                (process,) = db.execute(
                    "SELECT result FROM ict_playbook_attempt WHERE task <> ? AND result IS NOT NULL",
                    (task,),
                ).fetchone()
                assert json.loads(process)["raw"]["rationale"] == "frozen before result"
            evidence = body["postmortem"]
            assert Decimal(evidence["paper"][0]["modeled_net_r"]) == 2
            assert evidence["scenarios"][1]["counterfactual"]["state"] == "closed_diagnostic"
            assert "modeled_net_cash" not in json.dumps(body)
            raw = {"hypotheses": []}
        return {
            "status": "completed",
            "usage": {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(raw)}],
                }
            ],
        }

    if mode == "too_few_slots":
        batch = batch.model_copy(update={"max_tasks": 2})
    model = ApprovedModel(batch, paper, budget, settings, "fixture", now=lambda: now[0], send=send)
    decision = model(packet)
    assert decision.raw and not decision.admission_failure
    host.receive(task, delivered=now[0] + 1, raw=decision.raw)
    host.ingest(bars, None, now=due - 1)
    host.step(due - 1)
    review = ForwardReview(model)
    now[0] = due - 1
    service = Supervisor(
        host, lambda _: [], None, lambda: now[0], decide=model, retrospective=review
    )
    assert service.review_tick()["state"] == "not_due"
    now[0] = due
    host.step(due)
    if mode == "wrong_provider_approval":
        altered = batch.model_copy(update={"state_sha256": "a" * 64}).model_dump()
        from pa_agent.ict_bot.playbook.runner import canonical

        with closing(model.connect()) as db, db:
            db.execute(
                "UPDATE ict_playbook_batch_config SET body=? WHERE id=?",
                (
                    canonical(altered),
                    batch.batch_id,
                ),
            )
            db.execute(
                "UPDATE ict_playbook_batch SET sha=? WHERE id=?",
                (
                    digest(altered),
                    batch.batch_id,
                ),
            )
        try:
            with pytest.raises(ValueError, match="approval identity differs"):
                review.advance(host.path)
            assert schemas == ["ict_playbook_script"]
        finally:
            service.close()
        return
    denied = model(packet | {"management": {}, "deadline": batch.ends_ms})
    assert denied.failure == "batch_or_task_outside_window"
    if mode == "too_few_slots":
        try:
            assert service.review_tick(wait=True) == {
                "state": "blocked",
                "reason": "insufficient_slots_for_retrospective",
            }
            assert schemas == ["ict_playbook_script"]
        finally:
            service.close()
        return
    if mode == "input_over_budget":
        try:
            assert service.review_tick(wait=True) == {
                "state": "blocked",
                "reason": "retrospective_input_token_budget_exceeded",
                "estimated_input_tokens": 40000,
                "remaining_review_tokens": 40000,
            }
            assert schemas == ["ict_playbook_script"]
            assert model.public_status()["claimed"] == 1
        finally:
            service.close()
        return
    if mode == "interrupted":
        try:
            with pytest.raises(SystemExit):
                review.advance(host.path)
            recovered = ForwardReview(model)
            recovered.recover()
            assert recovered.advance(host.path) == {
                "state": "review_failed",
                "reason": "interrupted_retrospective_outcome_unknown",
            }
            with closing(model.connect()) as db:
                assert review_usage(db, "2026-11-04") == 40000
            assert schemas == ["ict_playbook_script", "ict_process_assessment"]
            assert model.public_status()["claimed"] == 2
        finally:
            service.close()
        return
    if mode == "waiting_model":
        original_execute = model._execute
        from pa_agent.ict_bot.playbook.model import ModelResult

        monkeypatch.setattr(
            model,
            "_execute",
            lambda *_args, **_kwargs: ModelResult(failure="prior_model_attempt_unresolved"),
        )
        assert service.review_tick(wait=True)["state"] == "waiting_model"
        assert schemas == ["ict_playbook_script"]
        monkeypatch.setattr(model, "_execute", original_execute)
    try:
        if mode == "outcome_over_budget":
            assert (
                service.review_tick(wait=True)["reason"]
                == "retrospective_input_token_budget_exceeded"
            )
            sealed = drafts(model.path, model.release.release_id, "2026-11-04", batch.state_sha256)
            assert sealed["state"] == "report_sealed" and sealed["postmortem_sha256"]
            assert schemas == ["ict_playbook_script", "ict_process_assessment"]
            return
        else:
            assert service.review_tick(wait=True)["state"] == "complete"
            assert ForwardReview(model).advance(host.path)["state"] == "complete"
    finally:
        service.close()
    original = model.path.read_bytes()
    sealed = drafts(model.path, model.release.release_id, "2026-11-04", batch.state_sha256)
    assert sealed["state"] == "hypotheses_drafted" and sealed["hypotheses"] == ()
    assert sealed["usage"]["total_tokens"] == 110
    assert sealed["postmortem"]["source_clock"]["observed_through"] == due
    assert sealed["postmortem_sha256"] == digest(sealed["postmortem"])
    assert drafts(model.path, model.release.release_id, "2026-11-04", "0" * 64) == {
        "state": "not_run"
    }
    assert model.path.read_bytes() == original
    assert schemas == ["ict_playbook_script", "ict_process_assessment", "ict_postmortem_hypotheses"]
    assert model.public_status()["claimed"] == 3
    assert host.status()["tasks"] == {"received": 1}


def test_two_original_forward_judgments_keep_their_own_snapshot_during_outcome_review(
    tmp_path, monkeypatch
):
    from pa_agent.ict_bot.playbook import forward_review
    from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
    from pa_agent.ict_bot.playbook.forward_review import ForwardReview

    host, task, packet, _, bars, opening, due, batch, paper, budget, settings = prepared_session(
        tmp_path
    )
    batch = batch.model_copy(update={"max_tasks": 5})
    monkeypatch.setattr(forward_review, "review_input_tokens", lambda _request: 200)
    now = [opening + 2]
    originals, primary_calls, outcome_calls = [packet], [], []

    def send(request, _timeout, _key):
        name = request["text"]["format"]["name"]
        body = json.loads(request["input"][0]["content"])
        if name == "ict_playbook_script":
            raw = {
                "snapshot": body["brief"]["snapshot"],
                "mode": "no_trade" if primary_calls else "observe",
                "thesis": "original first judgment",
                "refs": [],
                "expires": now[0] + 20 * MINUTE,
            }
            if not primary_calls:
                raw["watch"] = "103"
            primary_calls.append(raw)
        elif name == "ict_process_assessment":
            assert "review_cases" not in body and "postmortem" not in body
            assert body["first_decision"]["mode"] in ("observe", "no_trade")
            raw = {
                "evidence": "supported",
                "application": "sound",
                "revision": "not_applicable",
                "rationale": "independent original snapshot assessment",
            }
        else:
            outcome_calls.append(request)
            assert len(body["review_cases"]) == 2 and len(body["postmortem"]["process"]) == 2
            if len(outcome_calls) == 1:
                later = originals[1]["brief"]
                anchor = later["markets"][XYZ[0]]["frames"]["15"][-1]
                return {
                    "status": "completed",
                    "usage": {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
                    "output": [
                        {
                            "type": "function_call",
                            "call_id": "original-second-case",
                            "name": "read_facts",
                            "arguments": json.dumps(
                                {
                                    "snapshot": later["snapshot"],
                                    "market": XYZ[0],
                                    "ids": [FrozenCatalogue(later).aliases[anchor["id"]]],
                                }
                            ),
                        }
                    ],
                }
            value = json.loads(request["input"][-1]["output"])
            assert value["snapshot"] == originals[1]["brief"]["snapshot"]
            raw = {"hypotheses": []}
        return {
            "status": "completed",
            "usage": {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(raw)}],
                }
            ],
        }

    model = ApprovedModel(batch, paper, budget, settings, "fixture", now=lambda: now[0], send=send)
    first = model(packet)
    assert first.raw and not first.admission_failure
    host.receive(task, delivered=now[0] + 1, raw=first.raw)
    now[0] = opening + 5 * MINUTE
    host.ingest([row for row in bars if row.known <= now[0]], None, now=now[0])
    host.step(now[0])
    second_task, second_packet = host.claim(now=now[0] + 1)
    originals.append(second_packet)
    now[0] += 2
    second = model(second_packet)
    assert second.raw and not second.admission_failure
    host.receive(second_task, delivered=now[0] + 1, raw=second.raw)
    now[0] = due
    host.ingest(bars, None, now=now[0])
    host.step(now[0])
    review = ForwardReview(model)
    assert review.advance(host.path)["state"] == "process_assessed"
    assert review.advance(host.path)["state"] == "process_assessed"
    assert review.advance(host.path)["state"] == "hypotheses_drafted"
    assert review.advance(host.path)["state"] == "complete"
    assert len(outcome_calls) == 2 and model.public_status()["claimed"] == 5
    assert host.status()["tasks"] == {"received": 2}

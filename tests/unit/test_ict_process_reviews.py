"""Automatic process assessments see only the original blinded decision."""

import json
from contextlib import closing

import pytest

from pa_agent.ict_bot.playbook.research_calls import daily_usage, unresolved
from tests.unit.test_ict_scenarios import diagnostic_inputs


@pytest.mark.parametrize("tools", [False, True])
def test_process_review_freezes_assessment_before_replay_and_shares_budget(tmp_path, tools):
    from pa_agent.ict_bot.playbook.process_reviews import ProcessReviewPlan, ProcessReviews

    study, root, source, case_id, now, diagnostic, raw = diagnostic_inputs(
        tmp_path, confirmation=tools
    )
    study.record_attempt(case_id, delivered=source.cutoffs[0][0] + 1, raw=raw)
    plan = ProcessReviewPlan.model_validate(
        diagnostic.model_dump(include=set(ProcessReviewPlan.model_fields))
        | {"protocol": "ict_process_review_v1", "batch_id": "process"}
    )
    requests = []
    assessment = {
        "evidence": "supported",
        "application": "sound",
        "revision": "not_applicable",
        "rationale": "Frozen process evidence only.",
    }

    def send(request, _timeout, _key):
        requests.append(request)
        payload = request["input"]
        if isinstance(payload, list):
            payload = payload[0]["content"]
        body = json.loads(payload)
        assert body["first_decision"]["mode"] == "no_trade"
        assert body["delivery_elapsed_ms"] == 1
        assert {"paper", "outcome", "risk_history", "postmortem"}.isdisjoint(body)
        assert str(source.cutoffs[0][0]) not in payload
        assert request["text"]["format"]["name"] == "ict_process_assessment"
        return {
            "status": "completed",
            "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {"type": "output_text", "text": json.dumps(assessment)},
                    ],
                }
            ],
        }

    model = ProcessReviews(study, root, plan, now=lambda: now, send=send)
    original = study.path.read_bytes()
    assert model.preflight()["eligible_cases"] == 1
    assert study.path.read_bytes() == original
    with pytest.raises(ValueError, match="process"):
        source.run()
    assert model.run_next("fixture")["state"] == "process_assessed"
    assert model.run_next("fixture")["state"] == "complete"
    with closing(study.connect(readonly=True)) as db:
        assert daily_usage(db, now - 1, now + 1) == (1, 15)
        assert (
            json.loads(
                db.execute(
                    "SELECT payload FROM records WHERE case_id=? AND stage='process'", (case_id,)
                ).fetchone()[0]
            )
            == assessment
        )
    assert len(requests) == 1
    assert source.run()["result"]["paper"] == []
    assert model.run_next("fixture")["state"] == "complete"


def test_process_review_that_expires_during_preparation_reserves_no_call(tmp_path, monkeypatch):
    from pa_agent.ict_bot.playbook.process_reviews import ProcessReviewPlan, ProcessReviews

    study, root, source, case_id, now, diagnostic, raw = diagnostic_inputs(tmp_path)
    study.record_attempt(case_id, delivered=source.cutoffs[0][0] + 1, raw=raw)
    plan = ProcessReviewPlan.model_validate(
        diagnostic.model_dump(include=set(ProcessReviewPlan.model_fields))
        | {"protocol": "ict_process_review_v1", "batch_id": "process"}
    )

    def send(*_args):
        pytest.fail("expired review reached the model")

    model = ProcessReviews(study, root, plan, now=lambda: now, send=send)
    build = model.request

    def slow_request(*args):
        nonlocal now
        request = build(*args)
        now = plan.ends_ms
        return request

    monkeypatch.setattr(model, "request", slow_request)
    assert model.run_next("fixture")["state"] == "outside_batch"
    with closing(study.connect(readonly=True)) as db:
        assert daily_usage(db, plan.starts_ms, plan.ends_ms) == (0, 0)


def test_compact_preflight_counts_the_actual_wrapped_request(tmp_path):
    from pa_agent.ict_bot.playbook.process_reviews import ProcessReviewPlan, ProcessReviews
    from pa_agent.ict_bot.playbook.runner import transport_json

    study, root, source, case_id, now, diagnostic, raw = diagnostic_inputs(
        tmp_path, confirmation=True
    )
    raw["thesis"] = "Original frozen rationale. " * 200
    study.record_attempt(case_id, delivered=source.cutoffs[0][0] + 1, raw=raw)
    plan = ProcessReviewPlan.model_validate(
        diagnostic.model_dump(include=set(ProcessReviewPlan.model_fields))
        | {"protocol": "ict_process_review_v1", "batch_id": "process"}
    )
    initial = ProcessReviews(study, root, plan)
    with closing(study.connect(readonly=True)) as db:
        packet = study._packet(db, case_id)
    original = initial.request(case_id, packet, {"raw": raw, "delivered": source.cutoffs[0][0] + 1})
    bounded = plan.model_copy(update={"max_input_bytes": len(transport_json(original).encode())})
    model = ProcessReviews(study, root, bounded, now=lambda: now)
    with pytest.raises(ValueError, match="complete process review exceeds"):
        model.preflight()
    with pytest.raises(ValueError, match="complete process review exceeds"):
        model.run_next("fixture")
    with closing(study.connect(readonly=True)) as db:
        assert daily_usage(db, now - 1, now + 1) == (0, 0)


def test_nonobject_response_seals_failure_and_keeps_unknown_usage_reserved(tmp_path):
    from pa_agent.ict_bot.playbook.process_reviews import ProcessReviewPlan, ProcessReviews

    study, root, source, case_id, now, diagnostic, raw = diagnostic_inputs(tmp_path)
    study.record_attempt(case_id, delivered=source.cutoffs[0][0] + 1, raw=raw)
    plan = ProcessReviewPlan.model_validate(
        diagnostic.model_dump(include=set(ProcessReviewPlan.model_fields))
        | {"protocol": "ict_process_review_v1", "batch_id": "process"}
    )
    model = ProcessReviews(study, root, plan, now=lambda: now, send=lambda *_args: [])
    assert model.run_next("fixture")["state"] == "review_failed"
    with closing(study.connect(readonly=True)) as db:
        assert not unresolved(db)
        assert daily_usage(db, now - 1, now + 1) == (1, plan.max_reported_tokens)
        assert json.loads(db.execute("SELECT body FROM process_review_rounds").fetchone()[0]) == []


def test_publish_replay_and_late_manual_review_enforce_blinding(tmp_path):
    from pa_agent.ict_bot.playbook.research import Assessment
    from pa_agent.ict_bot.playbook.runner import canonical

    study, _, source, case_id, _, _, raw = diagnostic_inputs(tmp_path)
    study.record_attempt(case_id, delivered=source.cutoffs[0][0] + 1, raw=raw)
    outcome = {"episode": source.episode}
    with pytest.raises(ValueError, match="process reviews before replay"):
        study.publish_replay(source.episode, outcome)
    with closing(study.connect()) as db, db:
        # An older database could have been published without its process review.
        db.execute("INSERT INTO replay_reports VALUES(?,?)", (source.episode, canonical(outcome)))
    with pytest.raises(ValueError, match="precede outcome revelation"):
        study.review(
            case_id,
            Assessment(
                evidence="supported",
                application="sound",
                revision="not_applicable",
                rationale="An outcome has already been revealed.",
            ),
        )


def test_interrupted_process_review_blocks_other_calls_and_never_retries(tmp_path):
    from pa_agent.ict_bot.playbook.process_reviews import ProcessReviewPlan, ProcessReviews

    study, root, source, case_id, now, diagnostic, raw = diagnostic_inputs(tmp_path)
    study.record_attempt(case_id, delivered=source.cutoffs[0][0] + 1, raw=raw)
    plan = ProcessReviewPlan.model_validate(
        diagnostic.model_dump(include=set(ProcessReviewPlan.model_fields))
        | {"protocol": "ict_process_review_v1", "batch_id": "process"}
    )
    called = []

    def interrupted(*_args):
        called.append(1)
        raise SystemExit("fixture interruption after claim")

    model = ProcessReviews(study, root, plan, now=lambda: now, send=interrupted)
    with pytest.raises(SystemExit):
        model.run_next("fixture")
    with closing(study.connect(readonly=True)) as db:
        assert unresolved(db)
    from pa_agent.ict_bot.playbook.research import Assessment

    manual = Assessment(
        evidence="supported",
        application="sound",
        revision="not_applicable",
        rationale="Independent manual assessment.",
    )
    with pytest.raises(ValueError, match="owns this process review"):
        study.review(case_id, manual)
    assert model.run_next("fixture")["state"] == "unresolved_call"
    model.close_unknown(case_id)
    assert model.run_next("fixture")["state"] == "review_failed"
    with closing(study.connect(readonly=True)) as db:
        assert not unresolved(db)
        assert daily_usage(db, now - 1, now + 1) == (1, plan.max_reported_tokens)
        assert db.execute("SELECT 1 FROM records WHERE stage='process'").fetchone() is None
    assert called == [1]
    study.review(case_id, manual)
    assert model.run_next("fixture")["state"] == "complete"


@pytest.mark.parametrize("tools", [False, True])
def test_postmortem_model_reads_sealed_evidence_and_only_emits_drafts(tmp_path, tools):
    from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
    from pa_agent.ict_bot.playbook.model import runtime_identity
    from pa_agent.ict_bot.playbook.postmortem import historical_postmortem
    from pa_agent.ict_bot.playbook.process_reviews import PostmortemReviewPlan, ProcessReviews
    from pa_agent.ict_bot.playbook.runner import digest
    from pa_agent.ict_bot.research_batch import state_identity
    from tests.unit.test_ict_postmortem import registered_scenarios

    study, source, case_id, manifest = registered_scenarios(tmp_path, compact=tools)
    frozen = study.packet(case_id)["brief"]
    anchor = frozen["markets"]["CME:NQ"]["frames"]["15"][-1]
    alias = FrozenCatalogue(frozen).aliases[anchor["id"]]
    store = tmp_path / "cme.sqlite"
    root = study.path.parent
    now = 1_793_862_000_000
    settings = {
        "protocol": "ict_postmortem_review_v1",
        "batch_id": "postmortem",
        "approved_for_execution": True,
        "cohort": study.cohort,
        "root_sha256": state_identity(root),
        "runtime_sha256": runtime_identity(),
        "model": study.profile["model"],
        "case_ids": (case_id,),
        "starts_ms": now - 1,
        "ends_ms": now + 60_000,
        "max_daily_calls": 3,
        "max_daily_tokens": 5000,
        "max_input_bytes": 500000,
        "max_output_tokens": 128,
        "max_reported_tokens": 1000,
        "timeout_seconds": 5,
        "report_sha256": "0" * 64,
    }
    sent = []
    hypotheses = {
        "hypotheses": [
            {
                "title": "Check alternative priorities",
                "observation": "One isolated competitor met the original conditions.",
                "proposed_change": "Test a separate priority rule on a new cohort.",
                "falsifier": "No improvement on the reserved evaluation cases.",
            }
        ]
    }

    def send(request, _timeout, _key):
        sent.append(request)
        payload = request["input"]
        if isinstance(payload, list):
            payload = payload[0]["content"]
        packet = json.loads(payload)
        report = packet["postmortem"]
        assert report["process_assessments"][0]["process"]["application"] == "sound"
        assert report["scenario_attribution"][1]["isolated"]["state"] == "closed_diagnostic"
        assert report["original_trade_outcomes"][0]["modeled_net_r"] == "2.0"
        assert str(source.cutoffs[0][0]) not in payload
        assert "modeled_net_cash" not in payload
        assert bool(request["tools"]) == tools
        if tools and len(sent) == 1:
            return {
                "status": "completed",
                "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
                "output": [
                    {
                        "type": "function_call",
                        "call_id": "provenance",
                        "name": "read_facts",
                        "arguments": json.dumps(
                            {"snapshot": frozen["snapshot"], "market": "CME:NQ", "ids": [alias]}
                        ),
                    }
                ],
            }
        if tools:
            provenance = json.loads(request["input"][-1]["output"])["facts"][0]
            assert provenance["id"] == alias and provenance["c"] == anchor["c"]
        return {
            "status": "completed",
            "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {"type": "output_text", "text": json.dumps(hypotheses)},
                    ],
                }
            ],
        }

    def runner(plan):
        return ProcessReviews(
            study,
            root,
            PostmortemReviewPlan(**plan),
            source=(store, manifest),
            now=lambda: now,
            send=send,
        )

    with pytest.raises(ValueError, match="published replay"):
        runner(settings).preflight()
    source.run()
    with pytest.raises(ValueError, match="frozen report"):
        runner(settings).run_next("fixture")
    sealed = historical_postmortem(study, store, manifest, source.episode)
    model = runner(settings | {"report_sha256": digest(sealed)})
    old = study.path.read_bytes()
    assert model.preflight()["report_sha256"] == digest(sealed)
    assert study.path.read_bytes() == old and not sent
    assert model.run_next("fixture")["state"] == "hypotheses_drafted"
    assert model.run_next("fixture")["state"] == "complete"
    assert list(model.drafts()["hypotheses"]) == hypotheses["hypotheses"]
    assert len(sent) == (2 if tools else 1)
    assert historical_postmortem(study, store, manifest, source.episode) == sealed
    with closing(study.connect(readonly=True)) as db:
        assert daily_usage(db, now - 1, now + 1) == (1, 30 if tools else 15)
        assert db.execute("SELECT 1 FROM sqlite_schema WHERE name='hypotheses'").fetchone() is None


def test_process_review_cli_receives_full_context_and_freezes_review(tmp_path, monkeypatch):
    from pa_agent.agent_runtime.codex_worker import CodexCliWorker
    from pa_agent.ict_bot.playbook.model import runtime_identity
    from pa_agent.ict_bot.playbook.process_reviews import ProcessReviewPlan, ProcessReviews
    from pa_agent.ict_bot.research_batch import state_identity
    from tests.unit.test_ict_cli_transport import fake_process, setup
    from tests.unit.test_ict_replay_management import setup_replay

    template, _, _ = setup(tmp_path)
    work = tmp_path / "historical"
    work.mkdir()
    study, _, _, case_id, _, root = setup_replay(
        work,
        profile_options={
            "transport": template.transport.model_dump(),
            "reasoning_effort": "xhigh",
        },
    )
    now = 1_793_862_000_000
    plan = ProcessReviewPlan(
        protocol="ict_process_review_v1",
        batch_id="cli-process-review",
        approved_for_execution=True,
        cohort=study.cohort,
        root_sha256=state_identity(root),
        runtime_sha256=runtime_identity(),
        model=study.profile["model"],
        case_ids=(case_id,),
        starts_ms=now - 1,
        ends_ms=now + 60_000,
        max_daily_calls=3,
        max_daily_tokens=5000,
        max_input_bytes=500000,
        max_output_tokens=128,
        max_reported_tokens=1000,
        timeout_seconds=5,
        transport=template.transport,
        reasoning_effort="xhigh",
    )
    calls = []
    monkeypatch.setattr(
        CodexCliWorker, "_run_owned_process", staticmethod(fake_process(calls=calls))
    )
    model = ProcessReviews(study, root, plan, now=lambda: now)
    assert model.run_next(None)["state"] == "process_assessed"
    assert model.run_next(None)["state"] == "complete" and len(calls) == 1
    with closing(study.connect(readonly=True)) as db:
        assert daily_usage(db, now - 1, now + 1) == (1, 330)
        stored = json.loads(db.execute("SELECT receipt FROM process_review_calls").fetchone()[0])
        assert stored["audit"]["evidence"]["context_reads"] == 1
        assert stored["raw"]["application"] == "sound"


def test_historical_outcome_keeps_both_original_blind_snapshots(tmp_path):
    from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
    from pa_agent.ict_bot.playbook.postmortem import historical_postmortem
    from pa_agent.ict_bot.playbook.process_reviews import PostmortemReviewPlan, ProcessReviews
    from pa_agent.ict_bot.playbook.research import Assessment
    from pa_agent.ict_bot.playbook.runner import digest

    study, root, source, primary, now, diagnostic, raw = diagnostic_inputs(
        tmp_path, complete_path=True, second_cutoff=60, confirmation=True
    )
    with closing(study.connect(readonly=True)) as db:
        ids = [row[0] for row in db.execute("SELECT id FROM cases ORDER BY asof")]
    for identity in ids:
        packet = study.packet(identity)
        with closing(study.connect(readonly=True)) as db:
            original = study._packet(db, identity)
        study.record_attempt(
            identity,
            delivered=original["case"]["asof"] + 1,
            source=source,
            raw=raw
            | {
                "snapshot": packet["brief"]["snapshot"],
                "expires": packet["brief"]["asof"] + 60000,
            },
        )
        study.review(
            identity,
            Assessment(
                evidence="supported",
                application="sound",
                revision="not_applicable",
                rationale="Original frozen snapshot.",
            ),
        )
    source.run()
    manifest = json.loads((tmp_path / "manifest.json").read_bytes())
    store = tmp_path / "cme.sqlite"
    sealed = historical_postmortem(study, store, manifest, source.episode)
    plan = PostmortemReviewPlan.model_validate(
        diagnostic.model_dump(include=set(PostmortemReviewPlan.model_fields))
        | {
            "protocol": "ict_postmortem_review_v1",
            "batch_id": "two-originals",
            "report_sha256": digest(sealed),
            "case_ids": (primary,),
        }
    )
    sent = []

    def send(request, _timeout, _key):
        sent.append(request)
        text = request["input"][0]["content"]
        body = json.loads(text)
        assert [row["case_id"] for row in body["review_cases"]] == ids
        assert len({row["snapshot"] for row in body["review_cases"]}) == 2
        assert all(str(cutoff) not in text for cutoff, _ in source.cutoffs)
        if len(sent) == 1:
            later = study.packet(ids[1])["brief"]
            anchor = later["markets"]["CME:NQ"]["frames"]["15"][-1]
            return {
                "status": "completed",
                "usage": {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
                "output": [
                    {
                        "type": "function_call",
                        "call_id": "later-original",
                        "name": "read_facts",
                        "arguments": json.dumps(
                            {
                                "snapshot": later["snapshot"],
                                "market": "CME:NQ",
                                "ids": [FrozenCatalogue(later).aliases[anchor["id"]]],
                            }
                        ),
                    }
                ],
            }
        assert (
            json.loads(request["input"][-1]["output"])["snapshot"]
            == body["review_cases"][1]["snapshot"]
        )
        return {
            "status": "completed",
            "usage": {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": '{"hypotheses":[]}'}],
                }
            ],
        }

    model = ProcessReviews(study, root, plan, source=(store, manifest), now=lambda: now, send=send)
    assert model.run_next("fixture")["state"] == "hypotheses_drafted"
    assert model.run_next("fixture")["state"] == "complete" and len(sent) == 2

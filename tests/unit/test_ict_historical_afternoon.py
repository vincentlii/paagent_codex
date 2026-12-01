"""Historical afternoon context freezes before any later outcomes become visible."""

import json
from contextlib import closing
from dataclasses import replace
from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.baselines import Baselines
from pa_agent.ict_bot.playbook.playbook_market import MINUTE
from pa_agent.ict_bot.playbook.replay_model import ReplayBatch, ReplayModel
from pa_agent.ict_bot.playbook.research import Assessment
from tests.unit.test_ict_scenarios import diagnostic_inputs


def revised_source(
    tmp_path, *, paired_delay=None, expired_quote=False, exposure=False, invalid_opening=False
):
    """Revise fixture inputs before freezing their new study identity."""
    from pa_agent.ict_bot.playbook.replay_source import ReplaySource, read_replay_store
    from pa_agent.ict_bot.playbook.research import ReplayStudies
    from pa_agent.ict_bot.playbook.runner import canonical, digest, save_bars

    prior, _, source, _, _, _, _ = diagnostic_inputs(
        tmp_path, with_london=True, complete_path=True, afternoon_replan=True
    )
    manifest = json.loads((tmp_path / "manifest.json").read_bytes())
    scheduled = source.config["afternoon_replan"]
    bars = source.bars
    if paired_delay is not None:
        bars = [
            replace(bar, known=bar.known + paired_delay)
            if bar.market == "CME:ES" and bar.end == scheduled
            else bar
            for bar in bars
        ]
    if expired_quote:
        manifest["days"]["episode"]["quotes"][0]["expires"] = scheduled
    store = tmp_path / "revised.sqlite"
    save_bars(store, bars)
    study = ReplayStudies(tmp_path / "revised-registry").open(
        prior.profile
        | {"data_sha256": read_replay_store(store)[0], "replay_manifest_sha256": digest(manifest)}
    )
    revised = ReplaySource(study, store, manifest, "episode")
    teaching = source._teaching()
    opening = revised.register(teaching)[0]
    Baselines(study).register([opening], seed="a" * 32)
    (tmp_path / "revised-manifest.json").write_text(canonical(manifest), encoding="utf-8")
    packet = study.packet(opening)
    raw = {
        "snapshot": packet["brief"]["snapshot"],
        "mode": "no_trade",
        "thesis": "fixture",
        "refs": [],
        "expires": packet["brief"]["asof"] + 10 * MINUTE,
    }
    if exposure:
        blind = revised.config["blind"]
        scale = Decimal(blind["price_scales"]["CME:NQ"])
        offset = Decimal(blind["price_offsets"]["CME:NQ"])
        ref = packet["brief"]["markets"]["CME:NQ"]["frames"]["15"][-1]["id"]
        raw |= {
            "mode": "approved",
            "direction": "long",
            "grade": "A",
            "refs": [ref],
            "structure_ref": ref,
            "entry": Decimal(103) * scale + offset,
            "stop": Decimal(50) * scale + offset,
            "targets": [{"price": Decimal(1000) * scale + offset, "fraction": "1"}],
            "expires": scheduled + 40 * MINUTE - blind["clock_origin"],
        }
    if invalid_opening:
        raw["snapshot"] = "f" * 64
    study.record_attempt(opening, delivered=revised.cutoffs[0][0] + 1, raw=raw)
    if invalid_opening:
        with closing(study.connect(readonly=True)) as db:
            attempt = json.loads(
                db.execute(
                    "SELECT payload FROM records WHERE case_id=? AND stage='attempt'", (opening,)
                ).fetchone()[0]
            )
        assert attempt["status"] == "invalid_decision"
    else:
        study.review(
            opening,
            Assessment(
                evidence="supported",
                application="sound",
                revision="not_applicable",
                rationale="fixture",
            ),
        )
    return study, revised, teaching, scheduled


def test_historical_afternoon_history_exposes_original_failure_status(tmp_path):
    study, source, teaching, _ = revised_source(tmp_path, invalid_opening=True)
    ready = source.next_management(teaching)
    assert ready["state"] == "replan_ready"
    history = study.packet(ready["case_id"])["replan_history"][0]
    assert history["decision"]["snapshot"] == "f" * 64
    assert history["status"] == history["failure"] == "invalid_decision"


def test_historical_afternoon_waits_for_actual_paired_availability(tmp_path):
    study, source, teaching, scheduled = revised_source(tmp_path, paired_delay=MINUTE)
    ready = source.next_management(teaching)
    assert ready["state"] == "replan_ready"
    packet = study.packet(ready["case_id"])
    assert packet["brief"]["ny_time"] == "13:16"
    assert packet["brief"]["asof"] == scheduled + MINUTE - source.config["blind"]["clock_origin"]


@pytest.mark.parametrize("missing", ["paired", "cost"])
def test_historical_afternoon_records_unavailable_evidence_without_a_model_call(tmp_path, missing):
    study, source, teaching, scheduled = revised_source(
        tmp_path,
        paired_delay=6 * MINUTE if missing == "paired" else None,
        expired_quote=missing == "cost",
    )
    ready = source.next_management(teaching)
    assert ready["state"] == "replan_skipped"
    reason = (
        "replan_paired_context_unavailable"
        if missing == "paired"
        else "replan_cost_inputs_unavailable"
    )
    assert ready["reason"] == reason
    assert source.next_management(teaching)["state"] == "no_management_due"
    assert len(study.decisions("episode")) == 1
    replan = source.run()["afternoon_replan"]
    assert replan["reason"] == reason
    assert replan["delivered"] == scheduled + 5 * MINUTE
    Baselines(study).run(source)
    from pa_agent.ict_bot.playbook.replay_comparison import comparison

    report = comparison(
        study,
        tmp_path / "revised.sqlite",
        json.loads((tmp_path / "revised-manifest.json").read_bytes()),
    )
    assert report["state"] == "incomplete" and report["paired"] is None
    assert "afternoon_replan:" + reason in report["episodes"][0]["issues"]


def test_historical_afternoon_preserves_original_exposure_without_creating_a_model_task(tmp_path):
    study, source, teaching, _ = revised_source(tmp_path, exposure=True)
    ready = source.next_management(teaching)
    assert ready["state"] == "replan_skipped"
    assert ready["reason"] == "replan_original_execution_active"
    report = source.run()
    assert report["afternoon_replan"]["state"] == "skipped"
    assert not any(event["event"] == "afternoon_replan" for event in report["result"]["events"])
    assert len(study.decisions("episode")) == 1


def test_opening_batch_requires_an_independent_afternoon_batch_and_keeps_approval_false(tmp_path):
    study, root, source, opening, now, plan, raw = diagnostic_inputs(
        tmp_path, with_london=True, complete_path=True, afternoon_replan=True
    )
    study.record_attempt(opening, delivered=source.cutoffs[0][0] + 1, raw=raw)
    study.review(
        opening,
        Assessment(
            evidence="supported",
            application="sound",
            revision="not_applicable",
            rationale="fixture",
        ),
    )
    approval = plan.model_dump(exclude={"protocol", "roles", "date_options", "alpha"})
    batch = ReplayBatch.model_validate(approval)
    model = ReplayModel(study, root, batch, now=lambda: now)
    assert model.management_gate()["state"] == "replan_source_required"
    model = ReplayModel(study, root, batch, now=lambda: now, sources=lambda _episode: source)
    candidate = model.management_gate()
    assert candidate["state"] == "replan_batch_required"
    assert candidate["candidate_batch"]["approved_for_execution"] is False
    assert candidate["candidate_batch"]["case_ids"] != [opening]


def test_historical_afternoon_case_is_separate_and_replayed_after_original_opening(tmp_path):
    study, root, source, opening, now, plan, raw = diagnostic_inputs(
        tmp_path, with_london=True, complete_path=True, afternoon_replan=True
    )
    teaching = source._teaching()
    controls = Baselines(study)
    controls.register([opening], seed="a" * 32)
    assert source.next_management(teaching)["case_id"] == opening
    study.record_attempt(opening, delivered=source.cutoffs[0][0] + 1, raw=raw)
    assert source.next_management(teaching)["state"] == "process_review_required"
    assessment = Assessment(
        evidence="supported", application="sound", revision="not_applicable", rationale="fixture"
    )
    study.review(opening, assessment)
    ready = source.next_management(teaching)
    assert ready["state"] == "replan_ready"
    case = ready["case_id"]
    assert case != opening
    assert source.next_management(teaching) == ready
    packet = study.packet(case)
    assert packet["brief"]["ny_time"] == "13:15"
    assert packet["replan_context"] == {"armed": [], "paper_statuses": []}
    assert packet["replan_history"][0]["decision"] == raw
    assert packet["decision_window_ms"] == 120_000
    approval = plan.model_dump(exclude={"protocol", "roles", "date_options", "alpha"}) | {
        "batch_id": "replan-fixture",
        "case_ids": (case,),
    }
    reply = raw | {
        "snapshot": packet["brief"]["snapshot"],
        "expires": packet["brief"]["asof"] + 3 * MINUTE,
    }

    def send(request, _timeout, _key):
        content = request["input"]
        if isinstance(content, list):
            content = content[0]["content"]
        payload = json.loads(content)
        assert payload["replan_context"] == packet["replan_context"]
        assert payload["replan_history"] == packet["replan_history"]
        outbound = json.dumps(request, ensure_ascii=False)
        assert "2023-01-04" not in outbound
        assert source.config["blind"]["secret"] not in outbound
        return {
            "status": "completed",
            "usage": {"input_tokens": 20, "output_tokens": 10, "total_tokens": 30},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(reply)}],
                }
            ],
        }

    model = ReplayModel(
        study, root, ReplayBatch.model_validate(approval), now=lambda: now, send=send
    )
    assert model.preflight()["cases"] == 1
    assert model.run_next("fixture")["state"] == "timely_decision"
    study.review(case, assessment)
    report = source.run()
    assert report["afternoon_replan"]["state"] == "timely_decision"
    assert report["result"]["events"][-1]["event"] == "afternoon_replan"
    assert controls.run(source)["universe_count"] == 1
    from pa_agent.ict_bot.playbook.research import Case

    with closing(study.connect(readonly=True)) as db:
        original = study._packet(db, case)
    next_case = Case.model_validate(original["case"]).model_copy(
        update={"asof": original["case"]["asof"] + 1}
    )
    with pytest.raises(ValueError, match="outcome revelation"):
        study._register(
            next_case,
            original["brief"],
            teaching,
            original["contract"],
            private=original["private_replay"],
        )

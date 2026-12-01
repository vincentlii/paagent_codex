from datetime import UTC, datetime
from decimal import Decimal as D

import pytest

from pa_agent.ict_bot import calendar, service
from pa_agent.ict_bot.snapshot import Candle
from tests.unit.test_ict_decision import BASE


def test_calendar_uses_published_holidays_early_close_and_new_york_dst():
    assert calendar.session_for("2026-11-26") is None
    early = calendar.session_for("2026-11-27")
    assert early.close_ms - early.open_ms == 210 * 60_000
    before, after = calendar.session_for("2026-10-30"), calendar.session_for("2026-11-02")
    assert (
        datetime.fromtimestamp(before.open_ms / 1000, UTC).hour
        != datetime.fromtimestamp(after.open_ms / 1000, UTC).hour
    )
    with pytest.raises(ValueError):
        calendar.session_for("2029-01-02")


def test_durable_journal_replays_plan_and_protection_after_restart(tmp_path):
    from pa_agent.ict_bot.decision import validate_decision
    from tests.unit.test_ict_decision import entry_draft, inputs

    packet, knowledge, _ = inputs()
    validated = validate_decision(
        entry_draft(),
        job_id="job-a",
        packet=packet,
        knowledge=knowledge,
        delivered_at_ms=BASE + 2000,
    )
    ledger = service.Journal(tmp_path / "journal.json")
    ledger.apply("job-a", validated)
    ledger.advance(
        [
            Candle(
                "US100-USDT-SWAP",
                "1m",
                BASE + 60_000,
                BASE + 120_000,
                BASE + 120_000,
                D(100),
                D(102),
                D(99),
                D(101),
                True,
            )
        ]
    )
    restarted = service.Journal(tmp_path / "journal.json")
    assert restarted.state()["status"] == "open"
    restarted.apply("job-a", validated)
    restarted.advance(
        [
            Candle(
                "US100-USDT-SWAP",
                "1m",
                BASE + 120_000,
                BASE + 180_000,
                BASE + 180_000,
                D(94),
                D(97),
                D(93),
                D(96),
                True,
            )
        ]
    )
    assert restarted.state()["status"] == "closed"
    assert restarted.state()["gross_r"] == "-1.2"
    assert restarted.summary()["net_r"] is None
    assert len(restarted.data["plans"]) == 1


def test_uncertain_simulation_blocks_reentry_instead_of_assuming_flat(tmp_path):
    from pa_agent.ict_bot.decision import validate_decision
    from tests.unit.test_ict_decision import entry_draft, inputs

    packet, knowledge, _ = inputs()
    result = validate_decision(
        entry_draft(),
        job_id="job-a",
        packet=packet,
        knowledge=knowledge,
        delivered_at_ms=BASE + 2000,
    )
    journal = service.Journal(tmp_path / "journal.json")
    journal.apply("job-a", result)
    journal.advance(
        [
            Candle(
                "US100-USDT-SWAP",
                "1m",
                BASE + 180_000,
                BASE + 240_000,
                BASE + 240_000,
                D(100),
                D(102),
                D(99),
                D(101),
                True,
            )
        ]
    )
    assert journal.state()["status"] == "ambiguous"
    with pytest.raises(ValueError, match="active"):
        validate_decision(
            entry_draft(),
            job_id="job-a",
            packet=packet,
            knowledge=knowledge,
            delivered_at_ms=BASE + 2000,
            simulation=journal.state(),
        )


def test_host_freezes_one_task_persists_result_and_restarts_without_recalling(
    tmp_path, monkeypatch
):
    import json

    from pa_agent.ict_bot.runtime import Gateway, RunnerConfig
    from tests.unit.test_ict_decision import inputs
    from tests.unit.test_ict_study import study_input

    knowledge = inputs()[1]
    knowledge["catalog"].update(case_assignments=[], claim_links=[])
    monkeypatch.setattr(service, "load_knowledge", lambda *_, **__: knowledge)
    calls = []

    def model(job, config):
        calls.append(job["job_id"])
        gateway = Gateway(job, audit_path=tmp_path / "audit.json")
        gateway.manifest()
        for row in job["resources"]:
            gateway.resource(row["id"])
        draft = inputs()[2]
        draft.update(
            job_id=job["job_id"],
            packet_digest=job["packet_digest"],
            knowledge_manifest_sha256=job["knowledge_manifest_sha256"],
            catalog_sha256=job["catalog_sha256"],
        )
        return {"status": "completed", "draft": draft, "model_called": True, "usage": None}

    host = service.StudyHost(
        tmp_path / "state",
        runner_config=RunnerConfig(tmp_path / "home", tmp_path / "runs"),
        model_runner=model,
        clock_ms=lambda: BASE + 2000,
    )
    # Bind the fixture knowledge manifest to the same immutable Host source identity.
    from pa_agent.ict_bot.study import SOURCE_MANIFEST

    knowledge["knowledge"]["manifest_sha256"] = SOURCE_MANIFEST
    try:
        observation = host.step(study_input())
        host.future.result(timeout=5)
        host.reconcile()
        assert host.pending is None
        assert host.journal.data["last_decision"]["draft"]["action"] == "wait"
        job = host._store(observation).job(observation["wake"]["job_id"])
        assert job["receipt"]["result"]["validated"]
    finally:
        host.close()
    assert len(calls) == 1
    assert json.loads((tmp_path / "state/journal.json").read_text())["last_decision"]


def test_failed_journal_write_does_not_mark_a_receipt_as_applied(tmp_path, monkeypatch):
    from pa_agent.ict_bot.decision import validate_decision
    from tests.unit.test_ict_decision import entry_draft, inputs

    packet, knowledge, _ = inputs()
    result = validate_decision(
        entry_draft(),
        job_id="job-a",
        packet=packet,
        knowledge=knowledge,
        delivered_at_ms=BASE + 2000,
    )
    journal = service.Journal(tmp_path / "journal.json")

    def fail(*_):
        raise OSError("constructed disk failure")

    monkeypatch.setattr(service, "_atomic_write_json", fail)
    with pytest.raises(OSError):
        journal.apply("job-a", result)
    assert journal.data["applied_jobs"] == []
    assert journal.state() is None


def test_startup_finishes_unpublished_orphan_without_calling_a_model(tmp_path, monkeypatch):
    from pa_agent.ict_bot.study import SOURCE_MANIFEST, inspect_input
    from pa_agent.ict_bot.wake import WakePolicy, WakeStore
    from tests.unit.test_ict_decision import inputs
    from tests.unit.test_ict_study import study_input

    knowledge = inputs()[1]
    knowledge["catalog"].update(case_assignments=[], claim_links=[])
    knowledge["knowledge"]["manifest_sha256"] = SOURCE_MANIFEST
    root = tmp_path / "state"
    result = inspect_input(
        study_input(), state_path=root / "observations.sqlite", knowledge_bundle=knowledge
    )
    monkeypatch.setattr(service, "load_knowledge", lambda *_, **__: knowledge)
    host = service.StudyHost(root, clock_ms=lambda: BASE + 2000)
    try:
        store = WakeStore(root / "observations.sqlite", result["scope"], WakePolicy())
        saved = store.job(result["wake"]["job_id"])
        assert saved["outcome"] == "failed"
        assert saved["receipt"]["result"]["model_called"] is False
        assert host.pending is None
    finally:
        host.close()


def test_observe_only_restart_recovers_layered_receipt_before_journal_apply(tmp_path, monkeypatch):
    import copy
    import json

    from pa_agent.ict_bot.decision import validate_decision
    from pa_agent.ict_bot.delivery import LAYERED
    from pa_agent.ict_bot.snapshot import PricePacket
    from pa_agent.ict_bot.study import SOURCE_MANIFEST, inspect_input
    from pa_agent.ict_bot.wake import WakePolicy, WakeStore
    from tests.unit.test_ict_decision import inputs
    from tests.unit.test_ict_study import study_input

    knowledge = inputs()[1]
    knowledge["catalog"].update(case_assignments=[], claim_links=[])
    knowledge["knowledge"]["manifest_sha256"] = SOURCE_MANIFEST
    complete = copy.deepcopy(knowledge)
    complete["reference_knowledge"] = copy.deepcopy(knowledge["knowledge"])
    loaded = []

    def load(*args, include_reference=False):
        loaded.append(include_reference)
        return complete if include_reference else knowledge

    monkeypatch.setattr(service, "load_knowledge", load)
    root = tmp_path / "state"
    obs = inspect_input(
        study_input(),
        state_path=root / "observations.sqlite",
        knowledge_bundle=complete,
        knowledge_delivery=LAYERED,
    )
    packet = PricePacket(json.dumps(obs["packet"], sort_keys=True, separators=(",", ":")))
    draft = inputs()[2]
    draft.update(
        job_id=obs["wake"]["job_id"],
        packet_digest=packet.digest,
        knowledge_manifest_sha256=SOURCE_MANIFEST,
    )
    draft["references"]["knowledge_ids"] = ["concept-a"]
    validated = validate_decision(
        draft,
        job_id=draft["job_id"],
        packet=packet,
        knowledge=complete,
        delivered_at_ms=BASE + 2000,
        knowledge_delivery=LAYERED,
    )
    store = WakeStore(root / "observations.sqlite", obs["scope"], WakePolicy())
    store.finish(
        draft["job_id"],
        "completed",
        finished_at_ms=BASE + 2000,
        result={"validated": validated.to_dict(), "response": {"read_unit_ids": []}},
    )
    service._atomic_write_json(
        root / "pending.json",
        {
            "observation": obs,
            "job_root": str(root / "jobs/unneeded"),
            "run_path": str(root / "runs/unneeded"),
        },
    )
    host = service.StudyHost(root, clock_ms=lambda: BASE + 2000)
    try:
        host.reconcile()
        assert host.pending is None
        assert host.journal.data["last_decision"]["draft"]["action"] == "wait"
        assert True in loaded
        assert host.config is None and host.future is None
    finally:
        host.close()

"""Durable lifecycle notifications survive faults without blocking local protection."""

from dataclasses import replace
from decimal import Decimal

from pa_agent.ict_bot import service
from pa_agent.ict_bot.delivery import CURATED
from pa_agent.ict_bot.managed_wake import ManagedWakePolicy
from pa_agent.ict_bot.snapshot import Candle
from tests.unit.test_ict_decision import BASE, entry_draft, inputs
from tests.unit.test_ict_study import study_input


def test_journal_events_survive_notification_failure_and_policy_change(tmp_path, monkeypatch):
    from pa_agent.ict_bot.decision import validate_decision

    payload = study_input()
    payload["cutoff_ms"] += 300000
    payload["frozen_at_ms"] += 300000
    payload["bars"][0].update(open_ms=BASE, close_ms=BASE + 300000, known_at_ms=BASE + 300500)
    now = payload["frozen_at_ms"]
    host = service.StudyHost(tmp_path, knowledge_delivery=CURATED, clock_ms=lambda: now)
    packet, knowledge, _ = inputs()
    try:
        host.journal.apply(
            "entry",
            validate_decision(
                entry_draft(),
                job_id="job-a",
                packet=packet,
                knowledge=knowledge,
                delivered_at_ms=BASE + 2000,
            ),
        )
        host._queue_lifecycle()
        bars = [
            Candle(
                "US100-USDT-SWAP",
                "1m",
                BASE + 60000,
                BASE + 120000,
                BASE + 120000,
                Decimal(100),
                Decimal(102),
                Decimal(99),
                Decimal(101),
                True,
            ),
            Candle(
                "US100-USDT-SWAP",
                "1m",
                BASE + 120000,
                BASE + 180000,
                BASE + 180000,
                Decimal(94),
                Decimal(97),
                Decimal(93),
                Decimal(96),
                True,
            ),
        ]

        def failure():
            raise OSError("constructed notification write failure")

        with monkeypatch.context() as changes:
            changes.setattr(host, "_queue_lifecycle", failure)
            host.advance_path(bars)
        assert host.journal.state()["status"] == "closed"
        assert host.failure == "management_notification_unavailable"
    finally:
        host.close()
    resumed = service.StudyHost(
        tmp_path,
        knowledge_delivery=CURATED,
        clock_ms=lambda: now,
        wake_policy=replace(ManagedWakePolicy(), full_review_interval_ms=3300000),
    )
    try:
        observation = resumed.step(payload)
        events = observation["scheduling_context"]["lifecycle_events"]
        assert {r["kind"] for r in events} == {"entry", "exit"}
        assert all(r["observed_at_ms"] == now > r["market_at_ms"] for r in events)
        assert observation["scheduling_context"]["entry_allowed"] is False
        generation = resumed.journal.generation
        resumed._notified_generation = None
        resumed._queue_lifecycle()
        assert resumed.journal.generation == generation
        assert resumed.step(payload)["wake"]["status"] == "duplicate"
        from pa_agent.ict_bot.presentation import build_ict_payload
        from tests.unit.test_ict_dashboard import paths

        resumed._store(observation).finish(
            observation["wake"]["job_id"],
            "failed",
            finished_at_ms=now + 10,
            result={"response": {"model_called": True}},
        )
        view_paths = paths(tmp_path / "view")
        resumed.publish(view_paths)
        assert build_ict_payload(view_paths, now_ms=now)["scheduling"]["known_model_calls"] == 1
        import sqlite3

        from pa_agent.ict_bot.managed_wake import ManagedWakeStore

        def metric_failure(*_):
            raise sqlite3.OperationalError("constructed metrics failure")

        with monkeypatch.context() as changes:
            changes.setattr(ManagedWakeStore, "metrics", metric_failure)
            resumed.publish(view_paths)
        view = build_ict_payload(view_paths, now_ms=now)
        assert view["scheduling"] == {} and view["failure"] == "scheduling_metrics_unavailable"
        assert resumed.journal.state()["status"] == "closed"
    finally:
        resumed.close()

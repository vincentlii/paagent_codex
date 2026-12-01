"""Supervisor delivery and the one-morning Paper owner's drain boundary."""

import sqlite3
from concurrent.futures import Future
from contextlib import closing
from datetime import datetime

import pytest

from pa_agent.ict_bot.playbook import first_paper, public_stream, supervisor
from pa_agent.ict_bot.playbook.model import ModelResult
from pa_agent.ict_bot.playbook.playbook_market import NY
from pa_agent.ict_bot.playbook.supervisor import Supervisor


def test_once_drains_original_reply_before_closing_and_never_claims_another_task():
    class Host:
        def __init__(self):
            self.deliveries = []
            self.claims = 0

        def capture_from(self):
            return None

        def ingest(self, *args, **kwargs):
            pass

        def receive(self, task, **receipt):
            self.deliveries.append((task, receipt))

        def step(self, now):
            return {"paper": [], "clock": now}

        def claim(self, **kwargs):
            self.claims += 1
            raise AssertionError("one-shot drain must not claim another task")

        def status(self):
            return {"tasks": {"received": len(self.deliveries)}}

    host = Host()
    now = [100]
    future = Future()
    service = Supervisor(host, lambda start: [], None, lambda: now[0], decide=lambda packet: None)
    service.pending = ("original", future)
    service.pending_management = True

    def sleep(interval):
        assert interval == 1
        now[0] += 1000
        future.set_result(ModelResult(raw={"action": "hold"}))

    try:
        report = service.drain_pending(sleep=sleep)
        assert report["tasks"] == {"received": 1}
        assert service.pending is None and host.claims == 0
        assert host.deliveries == [
            ("original", {"delivered": 1100, "raw": {"action": "hold"}, "admission_failure": None})
        ]
    finally:
        service.close()


@pytest.mark.parametrize("unresolved", [False, True])
def test_first_paper_owner_after_midnight_only_keeps_unresolved_session(
    tmp_path, monkeypatch, unresolved
):
    day = "2026-11-30"
    now = int(datetime(2026, 12, 1, 0, 5, tzinfo=NY).timestamp() * 1000)
    ledger = tmp_path / f"session-{day}.sqlite"
    with closing(sqlite3.connect(ledger)) as db, db:
        db.execute("CREATE TABLE host_state (id INTEGER, clock INTEGER, report TEXT)")
        db.execute("CREATE TABLE tasks (state TEXT, envelope TEXT)")
        report = '{"paper":[{"status":"unknown_path"}]}' if unresolved else '{"paper":[]}'
        db.execute("INSERT INTO host_state VALUES (1, ?, ?)", (now, report))

    class Stream:
        def start(self):
            pass

        def close(self):
            pass

    def unexpected_collect(*args, **kwargs):
        raise AssertionError("the completed one-morning owner must not capture another day")

    selected = []
    original_session_settings = supervisor.session_settings

    def record_session(settings, chosen):
        selected.append(chosen)
        if chosen == day:
            raise KeyboardInterrupt  # The test only checks routing into the original session.
        return original_session_settings(settings, chosen)

    monkeypatch.setattr(public_stream, "MinuteWake", Stream)
    monkeypatch.setattr(supervisor, "clock", lambda: now)
    monkeypatch.setattr(supervisor, "session_settings", record_session)
    monkeypatch.setattr(supervisor, "collect_xyz", unexpected_collect)
    monkeypatch.setattr(supervisor, "recent_archive", lambda *args: ())
    supervisor.run_public(
        tmp_path, {first_paper.DAY: day, "engine": "legacy"}, None, once=False, model=object()
    )
    assert selected == ([day] if unresolved else [])

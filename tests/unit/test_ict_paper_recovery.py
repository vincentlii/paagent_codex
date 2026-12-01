"""Restore the original Paper checkpoint without model or live execution access."""

import json
import sqlite3
import sys
from contextlib import closing
from dataclasses import replace
from datetime import date

import pytest

from pa_agent.ict_bot.playbook import operator, supervisor
from pa_agent.ict_bot.playbook.host import Host
from pa_agent.ict_bot.playbook.model import (
    PAPER_ATTEMPT_UNKNOWN,
    PROTOCOL,
    ApprovedModel,
    Batch,
    runtime_identity,
)
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, ny_at
from pa_agent.ict_bot.playbook.playbook_paper import PAPER_RECOVERY_ONLY, Quote
from pa_agent.ict_bot.playbook.runner import digest
from pa_agent.ict_bot.research_batch import state_identity
from pa_agent.ict_bot.research_budget import HISTORY_SHA256
from pa_agent.ict_bot.wake import WakePolicy, WakeStore
from tests.unit.test_ict_playbook_p0 import fixture_release
from tests.unit.test_ict_scenarios import scenario_inputs


@pytest.mark.parametrize("state", ["unprocessed_trigger", "open_position", "interrupted_provider"])
def test_operator_recovers_original_paper_without_model_login(tmp_path, monkeypatch, state, capsys):
    committed = state == "open_position"
    day = date(2026, 11, 4)
    label = day.isoformat()
    start = ny_at(day, 9, 30)
    opening = start + 45 * MINUTE
    rows, config, _, envelope = scenario_inputs()
    rows = [
        replace(bar, start=bar.start + start, end=bar.end + start, known=bar.known + start)
        for bar in rows
    ]
    model = {
        "protocol": PROTOCOL,
        "model": "engineering",
        "max_output_tokens": 128,
        "timeout_seconds": 30,
    }
    settings = {
        "engine": "scenario_v1",
        "teaching": "engineering fixture",
        "cost_policy": {},
        "risk": {"risk_cash": "170", "max_loss_cash": "340"},
        "release": dict.fromkeys(("release_id", "fingerprint", "statistics_version"), "1" * 64),
        "model_batch": model,
        "calendar": {
            "source": "engineering",
            "verified_at": label,
            "days": {
                label: {
                    "opening": opening,
                    "flatten": start + 100 * MINUTE,
                    "sessions": [[start, start + 120 * MINUTE]],
                }
            },
        },
    }
    paper, budget = tmp_path / "paper", tmp_path / "original-budget"
    monkeypatch.setattr(operator, "original_budget_root", lambda: budget)
    monkeypatch.delenv("ICT_PLAYBOOK_OPENAI_API_KEY", raising=False)
    if state == "interrupted_provider":
        WakeStore(budget / "observations.sqlite", "engineering", WakePolicy())
        settings.pop("release")
        fixture_release(settings, budget, protocol=PROTOCOL)
    operator.write_new(
        tmp_path / "operator.json",
        {
            "protocol": "ict_playbook_operator_v1",
            "day": label,
            "state": "paper",
            "budget_root_sha256": state_identity(budget),
        },
    )
    operator.write_new(tmp_path / "bound-profile.json", settings)
    batch = Batch.model_validate(
        settings["model_batch"]
        | {
            "approved_for_execution": True,
            "batch_id": "already-expired",
            "state_sha256": state_identity(paper),
            "budget_root_sha256": state_identity(budget),
            "profile_sha256": digest(settings),
            "runtime_sha256": runtime_identity(),
            "history_sha256": HISTORY_SHA256,
            "starts_ms": opening,
            "ends_ms": opening + 30_000,
            "max_tasks": 2,
            "max_input_bytes": 250_000,
            "max_reported_tokens": 1000,
        }
    )
    operator.write_new(tmp_path / "batch.json", batch.model_dump())
    manifest, _ = supervisor.session_settings(settings, label)
    sessions = supervisor.approved_session_root(paper, settings["release"]["release_id"])
    sessions.mkdir(parents=True)
    host = Host(
        sessions / f"session-{label}.sqlite",
        manifest | {"risk_history": [], "risk_stop": None},
        opening=opening,
        teaching=settings["teaching"],
        max_tasks=batch.max_tasks,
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
    quote = Quote.model_validate(
        config["quotes"][0]
        | {
            "known": opening,
            "expires": start + 100 * MINUTE,
        }
    )
    host.ingest([row for row in rows if row.known <= opening], quote, now=opening)
    host.step(opening)
    task, packet = host.claim(now=opening + 1)
    if state == "interrupted_provider":
        check_interrupted(
            tmp_path, monkeypatch, capsys, host, budget, settings, batch, opening, task, packet
        )
        return
    anchor = packet["brief"]["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    scenario = envelope["script"]["scenarios"][0]
    scenario |= {
        "structure_ref": anchor,
        "arm_start": start + scenario["arm_start"],
        "arm_end": start + scenario["arm_end"],
        "management": [{"when": "time", "at": start + 72 * MINUTE, "action": "review"}],
    }
    for step in scenario["process"]:
        if step["refs"]:
            step["refs"] = [anchor]
    host.receive(
        task,
        delivered=opening + 2,
        raw=envelope["script"]
        | {
            "snapshot": packet["brief"]["snapshot"],
            "refs": [anchor],
            "expires": start + envelope["script"]["expires"],
        },
    )
    previous = start + (71 if committed else 64) * MINUTE
    host.ingest([row for row in rows if row.known <= previous], None, now=previous)
    original = host.step(previous)
    assert [trade["status"] for trade in original["paper"]] == (["open"] if committed else [])
    recovery_started = start + (72 if committed else 80) * MINUTE
    now = recovery_started
    final = start + 80 * MINUTE

    def collect(_start, *, accept):
        assert host.claim(now=now) is None
        for market in XYZ:
            if committed and now == final and market == XYZ[1]:
                raise OSError("paired market unavailable")
            accept([row for row in rows if row.market == market and previous < row.known <= now])
        return ()

    def advance_clock(_seconds):
        nonlocal now
        assert now < final
        now = final

    monkeypatch.setattr(supervisor, "clock", lambda: now)
    monkeypatch.setattr(supervisor, "collect_xyz", collect)
    monkeypatch.setattr(supervisor.time, "sleep", advance_clock)
    from pa_agent.ict_bot.playbook import status

    monkeypatch.setattr(status, "publish_forward", lambda *_args, **_kwargs: None)
    args = ["operator", "recover-paper", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", args if committed else [*args, "--once"])
    with supervisor.exclusive_host(paper), pytest.raises(RuntimeError, match="another Paper host"):
        operator.main()
    operator.main()
    reports = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    report = reports[-1]
    assert report["entry_authority"] == {
        "known": recovery_started,
        "reason": PAPER_RECOVERY_ONLY,
        "unprocessed_after": previous,
    }
    assert report["tasks"] == {"received": 1}
    assert "risk_record_error" not in report
    if committed:
        first, _ = reports
        assert first["paper"][0]["status"] == "open" and not first["capture_errors"]
        assert first["management_status"] == PAPER_RECOVERY_ONLY
        assert first["tasks"] == {"received": 1}
        assert report["capture_errors"] == ["market:OSError"]
        (trade,) = report["paper"]
        assert trade["status"] == "closed" and trade["gross_r"] == "2"
        (risk_path,) = (paper / "risk").glob("*.sqlite")
        with closing(sqlite3.connect(risk_path)) as db:
            (body,) = db.execute(
                "SELECT body FROM trades WHERE session=?", (host.path.name,)
            ).fetchone()
        assert json.loads(body)["net_cash"] == trade["modeled_net_cash"]
    else:
        assert len(reports) == 1 and not report["capture_errors"]
        assert not report["paper"] and not report["activations"]
        assert any(event.get("reason") == PAPER_RECOVERY_ONLY for event in report["events"])
    assert not budget.exists()
    assert list(sessions.glob("*.sqlite")) == [host.path]


def check_interrupted(
    root, monkeypatch, capsys, host, budget, settings, batch, opening, task, packet
):
    now = opening + 2
    owner = ApprovedModel(batch, root / "paper", budget, settings, "fixture", now=lambda: now)
    assert owner._claim(task, packet)[1] is None
    owner.save_round(task, 0, "request", {"engineering": "preserve original round"})
    monkeypatch.setattr(operator, "clock", lambda: now)
    monkeypatch.setattr(sys, "argv", ["operator", "settle-paper-attempt", str(root)])
    operator.main()
    assert json.loads(capsys.readouterr().out)["state"] == "provider_window_open"

    now = batch.ends_ms + 1
    with monkeypatch.context() as interrupted:

        def crash(*_args, **_kwargs):
            raise OSError("simulated failure between the original ledgers")

        interrupted.setattr(Host, "receive", crash)
        with pytest.raises(OSError, match="between the original ledgers"):
            operator.main()
    with closing(owner.connect()) as db:
        provider_before = db.execute(
            "SELECT result,finished FROM ict_playbook_attempt WHERE task=?", (task,)
        ).fetchone()
    assert json.loads(provider_before[0])["failure"] == PAPER_ATTEMPT_UNKNOWN
    assert json.loads(provider_before[0])["usage"] is None
    assert owner.entry_gate() == "batch_stopped"
    assert host.claimed_task() == task

    now += 1
    operator.main()
    assert json.loads(capsys.readouterr().out) == {
        "state": "paper_attempt_settled",
        "task": task,
        "failure": PAPER_ATTEMPT_UNKNOWN,
    }
    operator.main()
    assert json.loads(capsys.readouterr().out)["state"] == "no_pending_paper_claim"
    assert host.status()["tasks"] == {"received": 1}
    with closing(owner.connect()) as db:
        assert (
            db.execute(
                "SELECT result,finished FROM ict_playbook_attempt WHERE task=?", (task,)
            ).fetchone()
            == provider_before
        )
        assert db.execute("SELECT outcome FROM ict_wake_job WHERE id=?", (task,)).fetchone() == (
            "playbook_budget_debit",
        )
        assert db.execute(
            "SELECT COUNT(*) FROM ict_playbook_round WHERE task=?", (task,)
        ).fetchone() == (1,)
    with closing(sqlite3.connect(host.path)) as db:
        (receipt,) = db.execute("SELECT body FROM receipts WHERE task=?", (task,)).fetchone()
    assert json.loads(receipt)["failure"] == PAPER_ATTEMPT_UNKNOWN

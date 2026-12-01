"""The dashboard consumes bounded Host JSON, never research or account databases."""

import json
from decimal import Decimal

from pa_agent.config.paths import resolve_runtime_paths


def test_forward_projection_retains_unknowns_cost_basis_and_management_degradation(tmp_path):
    from pa_agent.ict_bot.playbook.status import publish_forward, read_status

    paths = resolve_runtime_paths(project_root=tmp_path, environ={"PA_AGENT_HOME": str(tmp_path)})
    report = {
        "mode": "approved_paper",
        "session_mode": "internal_holiday",
        "day": "2026-11-06",
        "identity": "a" * 64,
        "paper": [
            {
                "status": "closed",
                "gross_r": "2",
                "modeled_net_r": "1.8",
                "modeled_net_cash": "90",
                "resolved_conservative": True,
                "private": "never",
            },
            {"status": "open", "gross_r": None, "modeled_net_r": None},
        ],
        "events": [
            {"event": "rejected", "reason": "daily_loss_budget", "at": 99999},
            {"event": "management_rejected", "reason": "position changed", "at": 100000},
        ],
        "tasks": {"received": 2},
        "management_status": "host_budget_unavailable",
        "risk": {"version": "b" * 64, "stop": "weekly_loss_budget", "history_sha256": "private"},
        "economic_calendar": {"entry_block": "economic_calendar_unavailable", "expires": 90000},
        "capture_errors": ["market:ValueError"],
        "raw_key": "never",
        "teaching": "never",
    }
    calls = {
        "claimed": 2,
        "management": 1,
        "reported_total_tokens": 123,
        "unknown_usage": 1,
        "stop_reason": "usage_unavailable",
        "private": "never",
    }
    decision = {
        "mode": "armed",
        "thesis": "competing paths",
        "scenarios": [
            {"scenario_id": "long", "thesis": "structure", "direction": "long", "private": "never"}
        ],
        "credential": "never",
    }
    publish_forward(
        paths,
        report,
        now=100001,
        calls=calls,
        decision=decision,
        exposure={
            "direction": "long",
            "stop": "100",
            "remaining": "1",
            "basis": "modeled_paper",
            "account": "never",
        },
    )
    value = read_status(paths, "forward", now=100001)
    assert value["health"] == "current" and value["mode"] == "approved_paper"
    assert value["session_mode"] == "internal_holiday"
    assert value["pnl"]["basis"] == "modeled_paper_only"
    assert value["pnl"]["closed"] == 1 and value["pnl"]["open"] == 1
    assert value["pnl"]["known_net_r_subtotal"] == "1.8"
    assert value["calls"]["unknown_usage"] == 1
    assert value["management"]["status"] == "host_budget_unavailable"
    assert value["management"]["last"]["event"] == "management_rejected"
    assert value["risk"]["stop"] == "weekly_loss_budget"
    assert value["risk"]["last_rejection"] == "daily_loss_budget"
    assert "never" not in json.dumps(value)
    assert read_status(paths, "forward", now=200002)["health"] == "stale"


def test_new_and_legacy_dashboard_status_are_independent_and_reader_never_opens_sqlite(
    tmp_path, monkeypatch
):
    from pa_agent.ict_bot.playbook.status import publish_execution, publish_forward
    from pa_agent.ict_bot.presentation import build_ict_payload

    paths = resolve_runtime_paths(project_root=tmp_path, environ={"PA_AGENT_HOME": str(tmp_path)})
    publish_forward(paths, {"mode": "public_observation", "paper": [], "tasks": {}}, now=100000)
    publish_execution(
        paths,
        {"state": "protection_required", "draining": True, "warning": "public_data_unavailable"},
        now=100000,
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("dashboard must never open a database")

    monkeypatch.setattr("sqlite3.connect", forbidden)
    result = build_ict_payload(paths, now_ms=100000)
    assert result["health"] == "unavailable"  # No legacy status was invented.
    assert result["playbook"]["forward"]["pnl"]["known_net_r_subtotal"] is None
    assert result["playbook"]["execution"]["state"] == "protection_required"
    assert result["playbook"]["execution"]["draining"]
    assert "ict.json" not in [p.name for p in paths.runtime_dir.glob("*")]


def test_status_reader_rejects_future_malformed_or_excessive_files_and_filters_extra_fields(
    tmp_path,
):
    from pa_agent.ict_bot.playbook.status import publish_forward, read_status, status_path

    paths = resolve_runtime_paths(project_root=tmp_path, environ={"PA_AGENT_HOME": str(tmp_path)})
    assert read_status(paths, "forward", now=100000)["health"] == "unavailable"
    assert not paths.runtime_dir.exists()
    publish_forward(paths, {"mode": "public_observation", "paper": [], "tasks": {}}, now=140001)
    assert read_status(paths, "forward", now=100000)["health"] == "unavailable"
    path = status_path(paths, "forward")
    path.write_text("{}" * 150000, encoding="utf8")
    assert read_status(paths, "forward", now=100000)["health"] == "unavailable"


def test_host_status_and_provider_summary_use_original_counts_and_do_not_publish_raw_responses(
    tmp_path,
):
    from pa_agent.ict_bot.playbook.host import Host
    from pa_agent.ict_bot.playbook.playbook_paper import Quote
    from tests.unit.test_ict_management import inputs

    rows, manifest, seed = inputs()
    at = 15 * 60000
    host = Host(
        tmp_path / "host.sqlite",
        {k: v for k, v in manifest.items() if k not in ("quotes", "until")},
        opening=at,
        teaching="private knowledge",
        max_tasks=2,
    )
    host.ingest(
        [bar for bar in rows if bar.known <= at],
        Quote.model_validate(manifest["quotes"][0]),
        now=at,
    )
    host.step(at)
    task, _packet = host.claim(now=at + 1)
    host.receive(task, delivered=at + 2, raw=seed.trade.script.model_dump())
    host.step(at + 3)
    result = host.public_status()
    assert result["decision"]["mode"] == "approved"
    assert result["exposure"]["basis"] == "modeled_paper"
    assert Decimal(result["exposure"]["remaining"]) > 0
    assert "private knowledge" not in json.dumps(result)
    host._session.trade.status = "closed"
    assert host.public_status()["exposure"] is None


def test_model_summary_counts_first_attempts_and_unknown_usage_without_responses(tmp_path):
    import sqlite3
    from types import SimpleNamespace

    from pa_agent.ict_bot.playbook.model import ApprovedModel

    path = tmp_path / "provider.sqlite"
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE ict_playbook_attempt(task TEXT,batch TEXT,claimed INTEGER,finished INTEGER,result TEXT)"
        )
        db.execute("CREATE TABLE ict_wake_job(id TEXT,payload TEXT)")
        db.execute("CREATE TABLE ict_playbook_batch(id TEXT,stop_reason TEXT)")
        db.execute("INSERT INTO ict_playbook_batch VALUES ('fixture','usage_unavailable')")
        for i, result in enumerate(
            (
                {"usage": {"total_tokens": 15}, "secret": "never"},
                {
                    "usage": None,
                    "audit": {"usage_observed": {"total_tokens": 7}, "responses": ["never"]},
                },
            )
        ):
            db.execute(
                "INSERT INTO ict_playbook_attempt VALUES (?,?,?,?,?)",
                (str(i), "fixture", 1000 + i, 1100 + i, json.dumps(result)),
            )
            db.execute(
                "INSERT INTO ict_wake_job VALUES (?,?)",
                (
                    str(i),
                    json.dumps(
                        {
                            "scheduling_context": {
                                "budget_kind": "management" if i else "opportunity"
                            }
                        }
                    ),
                ),
            )
    model = object.__new__(ApprovedModel)
    model.batch = SimpleNamespace(batch_id="fixture", max_tasks=3)
    model.connect = lambda: sqlite3.connect(path)
    value = model.public_status()
    assert value["claimed"] == 2 and value["management"] == 1 and value["remaining"] == 1
    assert (
        value["reported_total_tokens"] == 22
        and value["unknown_usage"] == 1
        and value["incomplete"] == 1
    )
    assert value["last_elapsed_ms"] == 100 and value["stop_reason"] == "usage_unavailable"
    assert "never" not in json.dumps(value)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE ict_playbook_attempt SET result=?", (json.dumps({"usage": None}),))
    unavailable = model.public_status()
    assert unavailable["reported_total_tokens"] is None and unavailable["unknown_usage"] == 2


def test_failed_status_publication_does_not_stop_execution_drain():
    from pa_agent.ict_bot.playbook.execution_service import ExecutionService

    service = object.__new__(ExecutionService)
    service.stopping = True
    service.poll = lambda: {"state": "flat"}
    service.status_sink = lambda record: (_ for _ in ()).throw(
        OSError("fixture full status volume")
    )
    service.run(
        emit=lambda *args, **kwargs: None,
        sleep=lambda seconds: (_ for _ in ()).throw(AssertionError("already drained")),
    )

import hashlib
import json
from types import SimpleNamespace

import pytest


def test_default_check_is_offline_and_creates_no_database(tmp_path, monkeypatch, capsys):
    from pa_agent.execution.demo_worker import main

    monkeypatch.delenv("PA_AGENT_DEMO_CONFIG", raising=False)
    monkeypatch.setenv("PA_AGENT_EXECUTION_HOME", str(tmp_path))
    assert main(["--check"]) == 0
    assert "disabled" in capsys.readouterr().out
    assert not tuple(tmp_path.rglob("*.sqlite3"))


def test_running_default_never_loads_credentials_or_opens_network(tmp_path, monkeypatch):
    from pa_agent.execution.demo_worker import main

    monkeypatch.delenv("PA_AGENT_DEMO_CONFIG", raising=False)
    monkeypatch.setenv("PA_AGENT_EXECUTION_HOME", str(tmp_path))
    assert main([]) == 0
    assert not tuple(tmp_path.rglob("*.sqlite3"))


@pytest.mark.parametrize("fee_time", ["current", "stale", "missing"])
def test_demo_probe_json_preserves_clock_and_product_fee_evidence(tmp_path, monkeypatch, capsys, fee_time):
    from pa_agent.ai.trade_execution_context import FeeSchedule
    from pa_agent.execution import demo_dispatch, okx_demo
    from pa_agent.execution.demo_worker import main
    from tests.unit.test_demo_execution_flow import config
    from tests.unit.test_demo_worker import Exchange, NOW

    has_fee = fee_time == "current"
    fees = (FeeSchedule(inst_id="BTC-USDT-SWAP", maker="-0.0002", taker="-0.0005",
                        observed_at_ms=NOW + 5000 if has_fee else NOW - 300_000),) if fee_time != "missing" else ()
    snapshot = Exchange().snapshot().model_copy(update={
        "server_time_received_at_ms": NOW + 100,
        "fee_schedules": fees,
    })

    monkeypatch.setattr(demo_dispatch, "load_demo_config", config)
    monkeypatch.setattr(okx_demo, "OkxDemoClient",
                        lambda *args, **kwargs: SimpleNamespace(snapshot=lambda: snapshot, close=lambda: None))
    monkeypatch.setattr(okx_demo, "load_demo_credentials", lambda path: "credential-fixture")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("PA_AGENT_EXECUTION_HOME", str(tmp_path))
    monkeypatch.setattr("time.time", lambda: (NOW + 7000) / 1000)
    assert main(["--probe-json"]) == (0 if has_fee else 2)
    text = capsys.readouterr().out
    report = json.loads(text)
    assert report["status"] == ("read_only_observed" if has_fee else "fee_schedule_unavailable")
    assert report["clock"]["server_time_received_at_ms"] == NOW + 100
    assert report["order_lifecycle_verified"] is False
    assert report["contracts"][0]["inst_id"] == "BTC-USDT-SWAP"
    assert bool(report["contracts"][0]["fee_schedule"]) is has_fee
    assert "credential-fixture" not in text and "private-account" not in text
    assert not tuple(tmp_path.rglob("*.sqlite3"))


def test_bad_config_does_not_print_content_or_credentials(tmp_path, monkeypatch, capsys):
    from pa_agent.execution.demo_worker import main

    config = tmp_path / "config.json"
    config.write_text(json.dumps({"secret": "secret-value"}))
    monkeypatch.setenv("PA_AGENT_DEMO_CONFIG", str(config))
    assert main(["--check"]) == 2
    assert "secret-value" not in str(capsys.readouterr())


def test_disabled_config_with_existing_active_ledger_does_not_silently_stop_management(
    tmp_path, monkeypatch
):
    from pa_agent.execution.demo_worker import main
    from pa_agent.execution.demo_spool import atomic_json
    from tests.unit.test_demo_worker import setup

    worker, exchange, store, spool = setup(tmp_path / "execution")
    worker.tick()
    worker.close()
    config_path = tmp_path / "config.json"
    cfg = worker.config.model_copy(update={"enabled": False, "entry_enabled": False})
    atomic_json(config_path, cfg.model_dump(mode="json"))
    monkeypatch.setenv("PA_AGENT_DEMO_CONFIG", str(config_path))
    monkeypatch.setenv("PA_AGENT_EXECUTION_HOME", str(worker.paths.root))
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    assert main([]) == 2  # Management needs credentials; may not return 'disabled' success.


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        "schema",
        "scheduler",
        "bool_count",
        "float_count",
        "missing_count",
        "stale",
        "busy",
        "recovery",
        "missing_recovery",
        "missing",
        "incomplete_coverage",
        "invalid_projection",
        "false_coverage",
        "truthy_coverage",
        "missing_positions",
        "invalid_positions",
        "nonempty_positions",
        "bool_count_worker",
        "wrong_environment",
        "wrong_account",
        "missing_account_scope",
        "entry_enabled",
        "unknown_reconciliation",
        "future_projection",
        "string_exchange_time",
    ],
)
def test_cutover_reads_host_status_contract_without_spool_size_limit(
    tmp_path, monkeypatch, invalid
):
    from pa_agent.execution.demo_contracts import DemoPaths
    from pa_agent.execution.demo_dispatch import require_cutover
    from pa_agent.execution.demo_spool import MAX_BYTES, atomic_json
    from pa_agent.execution.demo_worker import main
    from pa_agent.operations.runtime_state import RuntimeStatusStore
    from tests.unit.test_demo_execution_flow import config

    cfg = config().model_copy(update={"entry_enabled": invalid == "entry_enabled"})
    paths = DemoPaths(tmp_path / "execution")
    config_path, host_path = tmp_path / "config.json", tmp_path / "host.json"
    atomic_json(config_path, cfg.model_dump(mode="json"))
    monkeypatch.setenv("PA_AGENT_DEMO_CONFIG", str(config_path))
    monkeypatch.setenv("PA_AGENT_EXECUTION_HOME", str(paths.root))
    monkeypatch.setenv("PA_AGENT_HOST_STATUS", str(host_path))
    monkeypatch.setattr("time.time", lambda: 1800003600.5)
    now = 1800003600500
    RuntimeStatusStore(host_path, now_ms=lambda: now).write(
        {
            "service_state": "paused",
            "scheduler": {"running": 0, "queued": 0, "unfinished": 0},
            "recovery_blocked_assets": [],
            "recent_runs": [{"outcome": "x" * MAX_BYTES}],
        }
    )
    assert host_path.stat().st_size > MAX_BYTES
    projection = {
        "schema_version": 1,
        "environment": "okx_demo_v1",
        "state": "ready",
        "generated_at_ms": now,
        "exchange_observed_at_ms": now,
        "reconciled_through_ms": now,
        "coverage": dict.fromkeys(("orders", "algos", "fills", "bills", "positions", "account", "contracts"), True),
        "fee_scope": hashlib.sha256(f"fee:{cfg.account_key}".encode()).hexdigest(),
        "total_active_trades": 0,
        "outside_orders": 0,
        "positions": [],
    }
    if invalid == "incomplete_coverage":
        projection["coverage"].pop("algos")
    elif invalid == "invalid_projection":
        projection = []
    elif invalid == "false_coverage":
        projection["coverage"]["bills"] = False
    elif invalid == "truthy_coverage":
        projection["coverage"]["fills"] = "true"
    elif invalid == "missing_positions":
        projection.pop("positions")
    elif invalid == "invalid_positions":
        projection["positions"] = {}
    elif invalid == "nonempty_positions":
        projection["positions"] = [{"pos": "1"}]
    elif invalid == "bool_count_worker":
        projection["outside_orders"] = False
    elif invalid == "wrong_environment":
        projection["environment"] = "paper"
    elif invalid == "wrong_account":
        projection["fee_scope"] = "0" * 64
    elif invalid == "missing_account_scope":
        projection.pop("fee_scope")
    elif invalid == "unknown_reconciliation":
        projection.pop("reconciled_through_ms")
    elif invalid == "future_projection":
        projection["generated_at_ms"] = now + 1
    elif invalid == "string_exchange_time":
        projection["exchange_observed_at_ms"] = str(now)
    atomic_json(paths.projection, projection)
    raw = json.loads(host_path.read_text())
    if invalid == "schema":
        raw["schema_version"] = 99
    elif invalid == "scheduler":
        raw["scheduler"] = []
    elif invalid == "bool_count":
        raw["scheduler"]["running"] = False
    elif invalid == "float_count":
        raw["scheduler"]["queued"] = 0.0
    elif invalid == "missing_count":
        del raw["scheduler"]["unfinished"]
    elif invalid == "stale":
        raw["updated_at_ms"] = now - 30001
    elif invalid == "busy":
        raw["scheduler"]["unfinished"] = 1
    elif invalid == "recovery":
        raw["recovery_blocked_assets"] = ["BTCUSDT"]
    elif invalid == "missing_recovery":
        raw.pop("recovery_blocked_assets")
    if invalid == "missing":
        host_path.unlink()
    else:
        host_path.write_text(json.dumps(raw))
    assert main(["--prepare-cutover"]) == (0 if invalid is None else 2)
    if invalid is None:
        require_cutover(paths, cfg)
    else:
        assert not (paths.intents / "cutover.json").exists()


def test_cutover_reuses_complete_projection_from_entry_disabled_worker(tmp_path, monkeypatch):
    from pa_agent.execution.demo_contracts import DemoPaths
    from pa_agent.execution.demo_dispatch import require_cutover
    from pa_agent.execution.demo_spool import DemoSpool, atomic_json
    from pa_agent.execution.demo_store import DemoStore
    from pa_agent.execution.demo_worker import DemoWorker, main
    from pa_agent.operations.runtime_state import RuntimeStatusStore
    from tests.unit.test_demo_execution_flow import config
    from tests.unit.test_demo_worker import NOW, Exchange

    cfg = config().model_copy(update={"entry_enabled": False})
    paths = DemoPaths(tmp_path / "execution")
    config_path, host_path = tmp_path / "config.json", tmp_path / "host.json"
    atomic_json(config_path, cfg.model_dump(mode="json"))
    RuntimeStatusStore(host_path, now_ms=lambda: NOW).write({
        "service_state": "paused",
        "scheduler": {"running": 0, "queued": 0, "unfinished": 0},
        "recovery_blocked_assets": [],
    })
    monkeypatch.setenv("PA_AGENT_DEMO_CONFIG", str(config_path))
    monkeypatch.setenv("PA_AGENT_EXECUTION_HOME", str(paths.root))
    monkeypatch.setenv("PA_AGENT_HOST_STATUS", str(host_path))
    monkeypatch.setattr("time.time", lambda: NOW / 1000)
    exchange = Exchange()
    worker = DemoWorker(cfg, paths, exchange, DemoStore(paths.state_db), DemoSpool(paths),
                        now_ms=lambda: NOW)
    try:
        projection = worker.tick()
        assert projection["state"] == "ready"
        assert exchange.calls == []
        assert worker.can_handoff()
        assert main(["--prepare-cutover"]) == 0
        require_cutover(paths, cfg)
    finally:
        worker.close()

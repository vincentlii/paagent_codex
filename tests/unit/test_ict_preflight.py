"""Preflight inspects without reserving tasks, creating state or starting models."""

import hashlib
import json

from tests.unit.test_ict_research_batch import batch
from tests.unit.test_ict_study import study_input


def structured_input():
    """Complete, explicitly constructed engineering input; no market evidence."""
    import copy

    from pa_agent.ict_bot.market_context import DATA_PROFILE, PROFILE_WINDOWS
    from pa_agent.ict_bot.snapshot import TIMEFRAMES
    from tests.unit.test_ict_market_context import context

    payload = study_input()
    cutoff = payload["cutoff_ms"]
    market = context()
    template = market["observations"][0]["data"][0]
    market["observations"] = []
    market["capture_started_at_ms"] = cutoff + 100
    bars = []
    for symbol, windows in PROFILE_WINDOWS.items():
        spec = copy.deepcopy(template)
        spec.update(instId=symbol, ctValCcy=symbol.split("-")[0], tickSz="1")
        for endpoint, data in (
            ("instruments", spec),
            ("ticker", {"instId": symbol, "ts": str(cutoff + 500)}),
            ("funding-rate", {"instId": symbol, "ts": str(cutoff + 500)}),
        ):
            market["observations"].append(
                {
                    "symbol": symbol,
                    "endpoint": endpoint,
                    "observed_at_ms": cutoff + 700,
                    "data": [data],
                }
            )
        for timeframe, count in windows.items():
            duration = TIMEFRAMES[timeframe]
            end = cutoff // duration * duration
            for age in range(count):
                close = end - age * duration
                bars.append(
                    {
                        "symbol": symbol,
                        "timeframe": timeframe,
                        "open_ms": close - duration,
                        "close_ms": close,
                        "known_at_ms": cutoff + 500,
                        "open": "100",
                        "high": "103",
                        "low": "99",
                        "close": "102",
                        "confirmed": True,
                    }
                )
    return payload | {
        "schema_version": "ict_study_input_v2",
        "data_profile": DATA_PROFILE,
        "required_windows": PROFILE_WINDOWS,
        "bars": bars,
        "market_context": market,
    }


def test_inspect_input_dry_run_has_no_state_side_effect(tmp_path):
    from pa_agent.ict_bot.study import inspect_input

    target = tmp_path / "not-created/state.sqlite"
    result = inspect_input(study_input(), state_path=target, reserve=False)
    assert result["wake"]["status"] == "not_reserved"
    assert not target.parent.exists()


def test_preflight_candidate_reports_approval_and_missing_input_without_writing_state(tmp_path):
    from pa_agent.ict_bot.preflight import inspect_readiness

    p = batch(tmp_path / "state", approved=False)
    report = inspect_readiness(
        p, state_root=tmp_path / "state", now_ms=study_input()["frozen_at_ms"]
    )
    assert report["configuration_valid"] is True
    assert report["model_start_permitted"] is False
    assert (
        "approval_required" in report["blockers"] and "fresh_input_required" in report["blockers"]
    )
    assert report["budget"]["inherited_task_slots"] == 7
    assert report["budget"]["global_slots_remaining"] == 13
    assert report["budget"]["new_opportunity_slots_remaining"] == 1
    assert not (tmp_path / "state").exists()


def test_preflight_preserves_existing_state_and_reports_reconciliation(tmp_path):
    from pa_agent.ict_bot.managed_wake import ManagedWakePolicy, ManagedWakeStore
    from pa_agent.ict_bot.preflight import inspect_readiness
    from tests.unit.test_ict_research_batch import history
    from tests.unit.test_ict_wake import SESSION, observation

    root = tmp_path / "state"
    p = batch(root)
    store = ManagedWakeStore(root / "observations.sqlite", "scope", ManagedWakePolicy())
    store.install_history(history())
    store.register_batch(p)
    store.observe(SESSION, observation())
    (root / "pending.json").write_text(json.dumps({"preserved": "unresolved task"}))
    before = {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file()
    }
    report = inspect_readiness(p, state_root=root, now_ms=observation().observed_at_ms)
    after = {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file()
    }
    assert before == after
    assert report["configuration_valid"] is True and not report["model_start_permitted"]
    assert "pending_reconciliation_required" in report["blockers"]
    assert report["budget"]["current_state_tasks"] == 1


def test_preflight_detects_running_owner_without_writing_or_reading_its_state(tmp_path):
    from pa_agent.execution.demo_worker import WorkerLock
    from pa_agent.ict_bot.preflight import inspect_readiness

    root = tmp_path / "state"
    p = batch(root)
    lock = WorkerLock(root / "host.lock")
    try:
        report = inspect_readiness(p, state_root=root, now_ms=study_input()["frozen_at_ms"])
        assert "host_running_or_lock_unavailable" in report["blockers"]
        assert report["budget"] is None and not report["model_start_permitted"]
        assert sorted(path.name for path in root.iterdir()) == ["host.lock"]
    finally:
        lock.close()


def test_complete_constructed_input_is_accepted_only_within_its_real_time_window(tmp_path):
    from pa_agent.ict_bot.preflight import inspect_readiness

    root = tmp_path / "state"
    p = batch(root)
    payload = structured_input()
    current = inspect_readiness(
        p, state_root=root, now_ms=payload["frozen_at_ms"] + 1000, input_payload=payload
    )
    assert current["configuration_valid"] and not current["model_start_permitted"], current
    assert current["blockers"] == ["legacy_model_route_retired"]
    stale = inspect_readiness(
        p, state_root=root, now_ms=payload["cutoff_ms"] + 300000, input_payload=payload
    )
    assert not stale["model_start_permitted"] and "input_not_current" in stale["blockers"]
    assert not root.exists()

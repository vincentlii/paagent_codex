"""Historical attempts consume slots without rewriting old execution records."""

import hashlib
import json

import pytest

from tests.unit.test_ict_managed_wake import managed
from tests.unit.test_ict_wake import SESSION, observation


def history(extra_alias=None):
    from pa_agent.ict_bot.research_budget import ResearchHistory

    slots = [
        {
            "slot_id": f"{i:064x}",
            "aliases": [f"{i:064x}"],
            "day": "2026-10-28",
            "budget_kind": "opportunity",
            "recorded_model_called": i != 1,
            "reconciliation": "archived_diagnostic_failed",
            "scope": "historical_research_not_forward",
            "evidence": [{"path": f"work/history/{i}.json", "sha256": "a" * 64}],
        }
        for i in range(1, 8)
    ]
    if extra_alias:
        slots[0]["aliases"].append(extra_alias)
    value = {
        "schema_version": "ict_research_budget_history_v1",
        "history_id": "fixture-history",
        "original_total_ceiling": 20,
        "slots": slots,
        "policy": "Preserve all distinct attempts.",
    }
    raw = json.dumps(value).encode()
    return ResearchHistory.from_bytes(raw, expected_sha256=hashlib.sha256(raw).hexdigest())


def test_install_is_idempotent_and_preserves_seven_slots_across_new_scopes(tmp_path):
    s = managed(tmp_path)
    s.install_history(history())
    s.install_history(history())
    counts = s.metrics(SESSION.day)
    assert counts["inherited_task_slots"] == 7
    assert counts["management_tasks_remaining"] == 13
    assert counts["entry_tasks_remaining"] == 5
    again = managed(tmp_path, scope="changed-code")
    assert again.metrics(SESSION.day)["inherited_task_slots"] == 7
    request = again.observe(SESSION, observation())
    assert again.job(request.job_id)["scheduling_context"]["global_batch_used_before"] == 7


def test_same_original_reservation_is_not_charged_twice_and_history_cannot_be_replaced(tmp_path):
    s = managed(tmp_path)
    first = s.observe(SESSION, observation())
    s.finish(first.job_id, "failed", finished_at_ms=observation().observed_at_ms + 1000)
    s.install_history(history(first.job_id))
    assert s.metrics(SESSION.day)["management_tasks_remaining"] == 13
    with pytest.raises(ValueError, match="history"):
        s.install_history(history())


def test_real_pinned_history_retains_distinct_same_market_attempts():
    from pathlib import Path

    from pa_agent.ict_bot.research_budget import ResearchHistory

    data = Path(__file__).resolve().parents[2] / "ict_bot/application/research_history.json"
    h = ResearchHistory.from_bytes(data.read_bytes())
    assert len(h.to_dict()["slots"]) == 7
    assert sum(r["recorded_model_called"] for r in h.to_dict()["slots"]) == 6


def test_installed_history_detects_loss_without_recreating_original_rows(tmp_path):
    store = managed(tmp_path)
    original = history()
    store.install_history(original)
    with store._transaction() as db:
        db.execute("DELETE FROM ict_research_carryover WHERE slot_id=?", (f"{1:064x}",))
    with pytest.raises(ValueError, match="history"):
        store.install_history(original)
    with store._transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM ict_research_carryover").fetchone()[0] == 6

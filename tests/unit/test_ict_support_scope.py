"""Current application support stays distinct from teaching and execution authority."""

from __future__ import annotations

import hashlib
import importlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def compiled():
    builder = importlib.import_module("ict_bot.application.build_support")
    return builder.build_support(ROOT)


def test_all_sources_have_explicit_use_without_becoming_trade_permissions(compiled):
    assert len(compiled["units"]) == 661
    assert len(compiled["cases"]) == 178
    assert len(compiled["claims"]) == 62
    assert len(compiled["conditions"]) == 13
    assert len(compiled["concepts"]) == 20
    gaps = {
        r["id"]
        for r in compiled["cases"]
        if r["knowledge_use"] == "evidence_boundary_only_not_complete_trade_experience"
    }
    assert gaps == {"AF09-C07", "AF09-C08", "AF09-C09", "AF09-C10", "AF10-C05"}
    cases = {r["id"]: r for r in compiled["cases"]}
    assert "human_process" in cases["AF07-C02"]["knowledge_use"]
    assert "hypothetical_capital" in cases["AF14-C03"]["knowledge_use"]
    assert compiled["runtime_binding"] == "pending_new_frozen_job_protocol"
    assert compiled["runtime_ready"] is False
    assert compiled["trade_authorization"] is False
    units = {r["id"]: r for r in compiled["units"]}
    assert units["AF09-K14"]["editorial_correction_ids"]
    assert units["AP15-K05"]["editorial_correction_ids"]
    assert all(r["unknown_claims"] and r["excluded_inferences"] for r in compiled["claims"])


def test_scenarios_and_management_retain_distinct_support_axes(compiled):
    scenarios = {r["id"]: r for r in compiled["scenarios"]}
    actions = {r["id"]: r for r in compiled["management"]}
    assert len(compiled["models"]) == 2
    assert len(scenarios) == 16
    assert len(actions) == 7
    assert scenarios["ICT-SC-OUTSIDE-SESSION"]["current_action_support"] == "unsupported"
    assert scenarios["ICT-SC-SUBMINUTE"]["current_action_support"] == "unsupported"
    assert scenarios["ICT-SC-OUTSIDE-SESSION"]["existing_protection_continues"] is True
    assert actions["ICT-MGMT-REENTRY"]["dispatch_kind"] == "new_plan_after_terminal"
    assert actions["ICT-MGMT-REENTRY"]["management_command"] is None
    assert actions["ICT-MGMT-ADD"]["current_action_support"] == "unsupported"
    commands = {r["management_command"] for r in actions.values()} - {None}
    assert commands == {"hold", "cancel", "exit", "reduce", "amend_stop"}
    assert all(r["unified_condition_ids"] for r in scenarios.values())
    for model in compiled["models"]:
        assert len(model["linked_scenario_ids"]) == 16
        assert len(model["linked_management_ids"]) == 7
        assert model["discovery_condition_ids"]
        assert model["source_links_are_discovery_not_every_trade_requirements"] is True


def test_scope_freezes_verified_bytes_and_never_grants_knowledge_reads(tmp_path, compiled):
    from pa_agent.ict_bot.support import SupportScope

    raw = json.dumps(compiled, ensure_ascii=False, sort_keys=True).encode()
    path = tmp_path / "support.json"
    path.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    scope = SupportScope.load(path, expected_sha256=digest)
    reading = scope.read("scenarios", "ICT-SC-WAIT")
    assert "historical" in reading["legacy_status_policy"]
    assert reading["knowledge_content_loaded"] is False
    assert reading["trade_authorization"] is False
    reading["record"]["source_definition"]["unit_ids"].clear()
    path.write_text("{}", encoding="utf8")
    assert scope.read("scenarios", "ICT-SC-WAIT")["record"]["source_definition"]["unit_ids"]
    with pytest.raises(ValueError, match="identity"):
        SupportScope.load(path, expected_sha256=digest)
    with pytest.raises(ValueError, match="outside support"):
        scope.read("scenarios", "ICT-SC-INVENTED")
    with pytest.raises(ValueError, match="outside support"):
        scope.read("../secrets", "ICT-SC-WAIT")


def test_published_scope_matches_reviewed_build_and_pinned_reader(compiled):
    from pa_agent.ict_bot.paging import canonical
    from pa_agent.ict_bot.support import SupportScope

    path = ROOT / "ict_bot/application/support_scope.json"
    assert path.read_bytes() == canonical(compiled)
    scope = SupportScope.load(path)
    assert scope.read("units", "AP15-K05")["source_navigation_requests"] == [
        {"unit_id": "AP15-K05"}
    ]
    assert scope.read("concepts", "ICT-C17")["knowledge_content_loaded"] is False


def test_builder_rejects_reviewed_input_drift(tmp_path):
    from ict_bot.application.build_support import ACCEPTANCE_MANIFEST, verified_members

    source = ROOT / "ict_bot/knowledge_base/work/application_acceptance_20261031"
    manifest = source / "manifest.json"
    (tmp_path / "manifest.json").write_bytes(manifest.read_bytes())
    for row in json.loads(manifest.read_text("utf8"))["members"]:
        (tmp_path / row["path"]).write_bytes((source / row["path"]).read_bytes())
    (tmp_path / "unit_application_inventory.json").write_text("{}", encoding="utf8")
    with pytest.raises(ValueError, match="member identity"):
        verified_members(tmp_path, ACCEPTANCE_MANIFEST)

"""Source identity and honest coverage of the offline ICT application catalogue."""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def tool():
    path = ROOT / "ict_bot/application/loader.py"
    spec = importlib.util.spec_from_file_location("ict_application_loader", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_source_bound_catalogue_covers_every_case_and_open_claim():
    module = tool()
    catalog = module.load_catalog()
    result = module.validate_catalog(catalog)
    assert result["source_cases"] == 178
    assert result["claim_links"] == 62
    assert result["candidate_model_families"] == 2
    assert result["runtime_ready"] is False
    assert (
        sum(
            c["prior_distillation_status"] == "distilled_teaching_example"
            for c in catalog["case_assignments"]
        )
        == 16
    )
    assert all(c["new_visual_review"] is False for c in catalog["case_assignments"])
    assert all(m["runtime_ready"] is False for m in catalog["models"])


@pytest.mark.parametrize(
    "change,match",
    [
        ("source", "source manifest"),
        ("unit", "unknown unit"),
        ("case", "case coverage"),
        ("claim", "claim status"),
        ("authority", "runtime"),
        ("visual", "visual"),
        ("claim_scope", "claim scope"),
        ("claim_relation", "claim model relation"),
        ("case_limits", "case limits"),
    ],
)
def test_catalogue_refuses_source_drift_and_inflated_completion(change, match):
    module = tool()
    catalog = copy.deepcopy(module.load_catalog())
    if change == "source":
        catalog["source_manifest_sha256"] = "0" * 64
    elif change == "unit":
        catalog["models"][0]["unit_ids"].append("AP99-K99")
    elif change == "case":
        catalog["case_assignments"].pop()
    elif change == "claim":
        catalog["claim_links"][0]["source_status"] = "resolved"
    elif change == "authority":
        catalog["models"][0]["runtime_ready"] = True
    elif change == "visual":
        catalog["case_assignments"][0]["new_visual_review"] = True
    elif change == "claim_scope":
        catalog["claim_links"][0]["unknown_claims"] = ["already fully known"]
    elif change == "claim_relation":
        catalog["claim_links"][0]["model_ids"] = []
    else:
        catalog["case_assignments"][0]["source_limits"] = []
    with pytest.raises(ValueError, match=match):
        module.validate_catalog(catalog)


def test_model_read_plan_includes_management_and_does_not_choose_market_model():
    module = tool()
    catalog = module.load_catalog()
    plan = module.reading_plan(catalog, ["ICT-MODEL-REVERSAL"])
    assert "AP14-K02" in plan["unit_ids"]
    assert "AP11-K14" in plan["unit_ids"]
    assert "ICT-C15" in plan["concept_ids"]
    assert "ICT-C18" in plan["concept_ids"]
    assert "ICT-C21" not in plan["concept_ids"]
    assert plan["model_selection_owner"] == "llm"
    assert plan["runtime_ready"] is False
    assert plan["claim_ids"]
    with pytest.raises(ValueError, match="unknown model"):
        module.reading_plan(catalog, ["ICT-MODEL-AUTO-DETECTED"])


def test_scenario_variants_are_distinct_from_model_families():
    catalog = tool().load_catalog()
    scenarios = {s["id"]: s for s in catalog["scenarios"]}
    assert {
        "ICT-SC-WAIT",
        "ICT-SC-AT-B",
        "ICT-SC-PAIR-MISSING",
        "ICT-SC-MANAGE",
        "ICT-SC-SUBMINUTE",
    } <= scenarios.keys()
    assert scenarios["ICT-SC-SUBMINUTE"]["five_minute_support"] == "unsupported"
    assert all(s["basis"] == "researcher_source_synthesis" for s in scenarios.values())
    assert all(a["runtime_ready"] is False for a in catalog["management_actions"])


@pytest.mark.parametrize(
    "change,match",
    [
        ("scenario_model", "unknown model"),
        ("management_model", "unknown model"),
        ("case_model", "case model relation"),
    ],
)
def test_cross_indexes_reject_dangling_or_silently_changed_relations(change, match):
    module = tool()
    catalog = copy.deepcopy(module.load_catalog())
    if change == "scenario_model":
        catalog["scenarios"][0]["model_ids"] = ["ICT-MODEL-NONEXISTENT"]
    elif change == "management_model":
        catalog["management_actions"][0]["model_ids"] = ["ICT-MODEL-NONEXISTENT"]
    else:
        catalog["case_assignments"][0]["model_ids"] = []
    with pytest.raises(ValueError, match=match):
        module.validate_catalog(catalog)

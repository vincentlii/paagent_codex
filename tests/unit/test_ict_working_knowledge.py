import copy
import json

import pytest

from ict_bot.knowledge_base.tools.build_working_knowledge import (
    compile_knowledge,
    validate_package,
    write_package,
)


def fixture():
    bank = {
        "manifest_sha256": "a" * 64,
        "effective_units": [
            {"id": "AF01-K01", "requires": [], "conditions": ["背景"], "body": "完整原义"}
        ],
        "full_concepts": [
            {
                "id": "ICT-C01",
                "knowledge_ids": ["AF01-K01"],
                "requires": [],
                "title": "周期",
                "module_id": "M01",
            }
        ],
        "full_cases": [{"id": "AF01-C01", "knowledge_ids": ["AF01-K01"]}],
        "full_experiences": [
            {
                "id": "EXP01",
                "unit_ids": ["AF01-K01"],
                "concept_ids": ["ICT-C01"],
                "case_ids": ["AF01-C01"],
            }
        ],
        "claim_boundaries": [
            {"id": "AF01-X01", "affected_unit_ids": ["AF01-K01"], "status": "unresolved"}
        ],
        "ambiguity_decisions": [
            {"id": "AF01-X01", "decision": "未知"},
            {"id": "AF01-X02", "decision": "时间边界"},
        ],
        "reading_update_provenance": [],
    }
    catalog = {
        "source_manifest_sha256": "a" * 64,
        "models": [{"id": "model", "dependency_unit_ids": ["AF01-K01"]}],
    }
    coverage = [
        {"id": "AF01-C01", "status": "distilled_teaching_example", "experience_ids": ["EXP01"]}
    ]
    return bank, catalog, coverage


def test_working_set_keeps_exact_bank_and_coverage_and_does_not_promote(tmp_path):
    bank, catalog, coverage = fixture()
    original = copy.deepcopy(bank)
    result = compile_knowledge(bank, catalog, coverage)
    assert result["source_bank"] == original == bank
    assert result["case_coverage"] == coverage
    assert result["audit_scope"][0]["scope"] == "explicit_claim_units_with_lesson_fallback"
    assert result["audit_scope"][1]["scope"] == "lesson_fallback"
    index = result["reasoning_index"][0]
    assert index["source_unit_ids"] == ["AF01-K01"]
    assert index["experience_ids"] == ["EXP01"] and index["case_ids"] == ["AF01-C01"]
    case = result["case_condition_index"][0]
    assert case["source_case_pointer"] == {"group": "full_cases", "id": "AF01-C01"}
    assert case["claim_ids"] == ["AF01-X01"]
    assert case["audit_ids"] == ["AF01-X01", "AF01-X02"]
    assert case["published_experience_ids"] == ["EXP01"]
    assert case["new_professional_review"] is False
    assert result["quality"]["runtime_ready"] is False
    assert result["quality"]["knowledge_complete"] is False
    assert {u for ids in result["source_topic_index"].values() for u in ids} == {"AF01-K01"}
    write_package(tmp_path / "package", result)
    assert validate_package(tmp_path / "package") == result["quality"]
    assert json.loads((tmp_path / "package/source_bank.json").read_text(encoding="utf-8")) == bank
    with pytest.raises(FileExistsError):
        write_package(tmp_path / "package", result)
    (tmp_path / "package/source_bank.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="hash"):
        validate_package(tmp_path / "package")


@pytest.mark.parametrize(
    "change", ["missing_dependency", "cycle", "research_branch", "duplicate", "missing_coverage"]
)
def test_invalid_or_incomplete_knowledge_identity_is_rejected(change):
    bank, catalog, coverage = fixture()
    if change == "missing_dependency":
        bank["effective_units"][0]["requires"] = ["missing"]
    if change == "cycle":
        bank["effective_units"][0]["requires"] = ["AF01-K01"]
    if change == "research_branch":
        bank["effective_units"][0]["research_branch"] = True
    if change == "duplicate":
        bank["effective_units"].append(copy.deepcopy(bank["effective_units"][0]))
    if change == "missing_coverage":
        coverage.clear()
    with pytest.raises(ValueError):
        compile_knowledge(bank, catalog, coverage)


def test_concept_prerequisites_keep_transitive_source_and_related_limits():
    bank, catalog, coverage = fixture()
    bank["effective_units"].extend(
        [
            {"id": "AF01-K02", "requires": ["AF01-K03"]},
            {"id": "AF01-K03", "requires": []},
        ]
    )
    bank["full_concepts"].append(
        {
            "id": "ICT-C02",
            "knowledge_ids": ["AF01-K02"],
            "requires": [],
            "title": "必要背景",
            "module_id": "M01",
        }
    )
    bank["full_concepts"][0]["requires"] = ["ICT-C02"]
    bank["claim_boundaries"][0]["affected_unit_ids"] = ["AF01-K03"]
    view = compile_knowledge(bank, catalog, coverage)["reasoning_index"][0]
    assert view["prerequisite_concept_ids"] == ["ICT-C02"]
    assert view["source_unit_ids"] == ["AF01-K01", "AF01-K02", "AF01-K03"]
    assert view["claim_ids"] == ["AF01-X01"]


def test_case_index_follows_unit_dependencies_and_keeps_unknown_causal_data():
    bank, catalog, coverage = fixture()
    bank["effective_units"].append({"id": "AF01-K02", "requires": []})
    bank["effective_units"][0]["requires"] = ["AF01-K02"]
    bank["claim_boundaries"][0]["affected_unit_ids"] = ["AF01-K02"]
    result = compile_knowledge(bank, catalog, coverage)
    row = result["case_condition_index"][0]
    assert row["source_unit_ids"] == ["AF01-K01", "AF01-K02"]
    assert row["claim_ids"] == ["AF01-X01"]
    assert row["decision_cutoff_ms"] is None
    assert row["raw_ohlc_available"] is None
    assert result["claim_impact_index"][0]["source_case_ids"] == ["AF01-C01"]
    assert result["claim_impact_index"][0]["scope_completeness"] == "not_professionally_certified"


def test_cyclic_concept_dependencies_are_rejected():
    bank, catalog, coverage = fixture()
    bank["full_concepts"][0]["requires"] = ["ICT-C01"]
    with pytest.raises(ValueError, match="concept dependency"):
        compile_knowledge(bank, catalog, coverage)


def test_coverage_cannot_omit_an_existing_published_experience():
    bank, catalog, coverage = fixture()
    coverage[0]["experience_ids"] = []
    with pytest.raises(ValueError, match=r"coverage.*experience"):
        compile_knowledge(bank, catalog, coverage)


def test_case_index_keeps_own_lesson_audit_when_no_teaching_unit_is_present():
    bank, catalog, coverage = fixture()
    bank["full_cases"].append({"id": "AF02-C01", "lesson_id": "AF02", "knowledge_ids": []})
    bank["ambiguity_decisions"].append({"id": "AF02-X01", "decision": "missing caption"})
    coverage.append({"id": "AF02-C01", "experience_ids": []})
    result = compile_knowledge(bank, catalog, coverage)
    case = result["case_condition_index"][1]
    assert case["audit_ids"] == ["AF02-X01"]
    assert case["source_unit_ids"] == case["claim_ids"] == []

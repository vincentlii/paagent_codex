import pytest

from pa_agent.ict_bot.reference import read_reference


@pytest.fixture(scope="module")
def bank():
    from pa_agent.ict_bot.study import load_knowledge

    return load_knowledge(include_reference=True)["reference_knowledge"]


def test_complete_reference_bank_keeps_all_core_units_cases_current_audits_and_corrections(bank):
    assert len(bank["effective_units"]) == 661
    assert len(bank["full_cases"]) == 178
    assert len(bank["ambiguity_decisions"]) == 200
    assert len(bank["claim_boundaries"]) == 62
    assert len(bank["reading_update_provenance"]) == 27
    assert bank["research_branch_unit_ids"] == []


def test_case_always_brings_corrected_current_knowledge_and_audit(bank):
    result = read_reference(bank, case_ids=["AP05-C07"])
    assert result["original_source_cases"][0]["id"] == "AP05-C07"
    corrected = next(row for row in result["effective_units"] if row["id"] == "AP05-K22")
    assert corrected["reading_update_ids"]
    assert result["current_ambiguity_decisions"]
    assert result["reading_update_provenance"]


def test_previously_omitted_time_variants_are_available_without_rewriting_the_original(bank):
    result = read_reference(bank, unit_ids=["AF03-K40", "AF03-K41", "AF03-K42"])
    assert {"AF03-K40", "AF03-K41", "AF03-K42"} <= {row["id"] for row in result["effective_units"]}
    assert any(row["id"] == "AF03-X05" for row in result["current_ambiguity_decisions"])


def test_research_branch_cannot_enter_through_an_explicit_unit_request(bank):
    with pytest.raises(ValueError, match="outside"):
        read_reference(bank, unit_ids=["TXT-K15"])


@pytest.mark.parametrize("lesson_field", [True, False])
def test_case_without_teaching_units_retains_own_lesson_audit_only(lesson_field):
    case = {"id": "AF09-C07", "knowledge_ids": []}
    if lesson_field:
        case["lesson_id"] = "AF09"
    bank = {
        "manifest_sha256": "a" * 64,
        "effective_units": [],
        "full_cases": [case],
        "ambiguity_decisions": [{"id": "AF09-X06"}, {"id": "AF01-X01"}],
        "claim_boundaries": [],
        "reading_update_provenance": [],
    }
    result = read_reference(bank, case_ids=[case["id"]])
    assert result["current_ambiguity_decisions"] == [{"id": "AF09-X06"}]
    assert result["effective_units"] == []
    assert result["claim_boundaries"] == []
    assert result["original_source_cases"] == [case]

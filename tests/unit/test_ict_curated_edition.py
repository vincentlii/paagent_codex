import hashlib
import json

import pytest

from pa_agent.ict_bot.paging import canonical


def test_edition_reader_preserves_full_extra_context_and_applies_only_bound_correction(tmp_path):
    from ict_bot.knowledge_base.tools.curated_edition import read_edition

    root, source = edition_fixture(tmp_path)
    packet = read_edition(root, source_root=source, case_id="AF01-C01")
    assert {u["id"] for u in packet["current_reading_units"]} == {"AF01-K01", "AF01-K02"}
    assert packet["current_reading_units"][0]["conditions"] == ["bounded correction"]
    assert packet["effective_units"][0]["conditions"] == ["old condition"]
    assert packet["claim_boundaries"][0]["status"] == "open_source_conflict"
    assert packet["runtime_ready"] is False and packet["trade_authorization"] is False
    assert packet["candidate"]["runtime_ready"] is False


def test_edition_condition_read_keeps_candidate_context_and_known_unknown_boundaries(tmp_path):
    from ict_bot.knowledge_base.tools.curated_edition import read_edition

    root, source = edition_fixture(tmp_path)
    packet = read_edition(root, source_root=source, condition_id="UK01")
    assert "specific condition" in packet["condition_text"]
    assert {u["id"] for u in packet["current_reading_units"]} == {"AF01-K01", "AF01-K02"}
    assert packet["case_candidates"][0]["source_case_id"] == "AF01-C01"
    assert packet["claim_boundaries"][0]["id"] == "AF01-X01"
    assert packet["original_source_cases"][0]["decision_cutoff_ms"] is None
    assert packet["condition_metadata"]["id"] == "UK01"
    assert packet["concept_content_loaded"] is False


def test_published_experience_brings_its_own_complete_source_dependencies(tmp_path):
    from ict_bot.knowledge_base.tools.curated_edition import read_edition

    root, source = edition_fixture(tmp_path)
    bank = json.loads((root / "source_bank.json").read_text())
    bank["effective_units"].extend(
        [
            {"id": "AF02-K01", "requires": ["AF02-K02"], "effective_content_sha256": "x" * 64},
            {"id": "AF02-K02", "requires": [], "effective_content_sha256": "y" * 64},
        ]
    )
    bank["full_experiences"] = [{"id": "EXP01", "case_ids": ["AF01-C01"], "unit_ids": ["AF02-K01"]}]
    write(root / "source_bank.json", bank)
    identity = json.loads((root / "source_identity.json").read_text())
    identity["source_bank_sha256"] = sha(root / "source_bank.json")
    write(root / "source_identity.json", identity)
    seal(root)
    packet = read_edition(root, source_root=source, case_id="AF01-C01")
    assert {u["id"] for u in packet["current_reading_units"]} >= {"AF02-K01", "AF02-K02"}


@pytest.mark.parametrize(
    "change",
    [
        "correction_parent",
        "empty_correction_evidence",
        "claim_status",
        "case_coverage",
        "condition_coverage",
        "report",
    ],
)
def test_edition_validation_rejects_semantic_binding_drift_even_with_rehashed_manifest(
    tmp_path, change
):
    from ict_bot.knowledge_base.tools.curated_edition import validate_edition

    root, source = edition_fixture(tmp_path)
    if change == "correction_parent":
        data = json.loads((root / "editorial_corrections.json").read_text())
        data["rows"][0]["prior_value_sha256"] = "0" * 64
        write(root / "editorial_corrections.json", data)
    elif change == "empty_correction_evidence":
        data = json.loads((root / "editorial_corrections.json").read_text())
        data["rows"][0]["evidence"] = []
        write(root / "editorial_corrections.json", data)
    elif change == "claim_status":
        data = json.loads((root / "source_bank.json").read_text())
        data["claim_boundaries"][0]["status"] = "resolved"
        write(root / "source_bank.json", data)
    elif change == "case_coverage":
        data = json.loads((root / "source_bank.json").read_text())
        data["full_cases"].append({"id": "AF01-C02", "knowledge_ids": []})
        write(root / "source_bank.json", data)
    elif change == "condition_coverage":
        data = json.loads((root / "unified_condition_index.json").read_text())
        data["rows"] = []
        write(root / "unified_condition_index.json", data)
    else:
        (root / "review.md").write_text("No current candidate hash", encoding="utf8")
    if change in {"claim_status", "case_coverage"}:
        identity = json.loads((root / "source_identity.json").read_text())
        identity["source_bank_sha256"] = sha(root / "source_bank.json")
        write(root / "source_identity.json", identity)
    seal(root)
    expected = {
        "correction_parent": "correction parent differs",
        "empty_correction_evidence": "correction evidence missing",
        "claim_status": "unresolved claim statuses differ",
        "case_coverage": "source case coverage differs",
        "condition_coverage": "condition heading coverage differs",
        "report": "report lacks current candidate hash",
    }
    with pytest.raises(ValueError, match=expected[change]):
        validate_edition(root, source_root=source)


def write(path, value):
    path.write_bytes(canonical(value))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seal(root):
    members = [
        {"path": p.relative_to(root).as_posix(), "sha256": sha(p), "bytes": p.stat().st_size}
        for p in sorted(root.rglob("*"))
        if p.is_file()
        and p.relative_to(root).as_posix() not in {"manifest.json", "manifest.sha256"}
    ]
    manifest = {
        "schema_version": "ict_curated_teaching_edition_v1",
        "release_id": "fixture",
        "source_manifest_sha256": json.loads((root / "source_bank.json").read_text())[
            "manifest_sha256"
        ],
        "runtime_ready": False,
        "trade_authorization": False,
        "members": members,
    }
    write(root / "manifest.json", manifest)
    (root / "manifest.sha256").write_text(sha(root / "manifest.json"), encoding="ascii")


def edition_fixture(tmp_path):
    from pa_agent.ict_bot.experience_review import build_review_package

    source = tmp_path / "source"
    source.mkdir()
    (source / "manifest.json").write_text("parent", encoding="utf8")
    (source / "cue.jsonl").write_text("source cues", encoding="utf8")
    root = tmp_path / "edition"
    root.mkdir()
    units = [
        {
            "id": "AF01-K01",
            "requires": [],
            "conditions": ["old condition"],
            "effective_content_sha256": "u" * 64,
        },
        {
            "id": "AF01-K02",
            "requires": [],
            "conditions": ["context"],
            "effective_content_sha256": "v" * 64,
        },
    ]
    case = {"id": "AF01-C01", "knowledge_ids": ["AF01-K01"], "decision_cutoff_ms": None}
    claim = {"id": "AF01-X01", "affected_unit_ids": ["AF01-K02"], "status": "open_source_conflict"}
    bank = {
        "manifest_sha256": sha(source / "manifest.json"),
        "effective_units": units,
        "full_cases": [case],
        "full_experiences": [],
        "ambiguity_decisions": [],
        "claim_boundaries": [claim],
        "reading_update_provenance": [],
    }
    write(root / "source_bank.json", bank)
    write(
        root / "source_identity.json",
        {
            "parent_manifest_sha256": sha(source / "manifest.json"),
            "source_bank_sha256": sha(root / "source_bank.json"),
            "claim_statuses": {claim["id"]: claim["status"]},
        },
    )
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    candidate = {
        "id": "CAND-AF01-C01",
        "schema_version": "ict_conditional_experience_candidate_v1",
        "source_manifest_sha256": bank["manifest_sha256"],
        "source_case_id": case["id"],
        "source_case_sha256": hashlib.sha256(canonical(case)).hexdigest(),
        "additional_context_unit_ids": ["AF01-K02"],
        "requires_unit_ids": [u["id"] for u in units],
        "source_unit_sha256": {u["id"]: u["effective_content_sha256"] for u in units},
        "runtime_ready": False,
        "trade_authorization": False,
        "candidate_changes_published_coverage": False,
        "source_review": {
            "actual_viewed_frames": [],
            "subtitle_index_library_path": "cue.jsonl",
            "subtitle_index_sha256": sha(source / "cue.jsonl"),
        },
    }
    write(incoming / "af01_c01_candidate.json", candidate)
    build_review_package(incoming, root / "case_candidates", bank=bank, source_root=source)
    (root / "review.md").write_text(sha(incoming / "af01_c01_candidate.json"), encoding="utf8")
    write(
        root / "review_evidence.json",
        {
            "rows": [
                {
                    "case_id": case["id"],
                    "candidate_sha256": sha(incoming / "af01_c01_candidate.json"),
                    "report_paths": ["review.md"],
                }
            ]
        },
    )
    text = "## UK01\uff1aspecific condition\n\nKeep the specific prerequisite.\n"
    (root / "UNIFIED_CONDITIONS.md").write_text(text, encoding="utf8")
    write(
        root / "unified_condition_index.json",
        {
            "document_sha256": sha(root / "UNIFIED_CONDITIONS.md"),
            "rows": [
                {
                    "id": "UK01",
                    "source_unit_roots": [],
                    "source_case_ids": [case["id"]],
                    "body_utf8_sha256": hashlib.sha256(text.encode()).hexdigest(),
                }
            ],
        },
    )
    write(
        root / "editorial_corrections.json",
        {
            "rows": [
                {
                    "id": "ED-01",
                    "unit_id": units[0]["id"],
                    "field": "conditions",
                    "current_effective_content_sha256": units[0]["effective_content_sha256"],
                    "prior_value_sha256": hashlib.sha256(
                        canonical(units[0]["conditions"])
                    ).hexdigest(),
                    "proposed_value": ["bounded correction"],
                    "status": "professionally_reviewed_pending_new_release_field_validation",
                    "source_rewritten": False,
                    "evidence": [
                        {"library_path": "cue.jsonl", "sha256": sha(source / "cue.jsonl")}
                    ],
                }
            ]
        },
    )
    seal(root)
    return root, source

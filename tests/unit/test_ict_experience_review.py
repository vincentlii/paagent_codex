import copy
import hashlib
import json

import pytest

from pa_agent.ict_bot.experience_review import build_review_package, read_review_case
from pa_agent.ict_bot.paging import canonical


def fixture(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "frame.jpg").write_bytes(b"original-frame")
    (source / "cues.jsonl").write_bytes(b"original-cues")
    unit = {"id": "AF12-K01", "requires": [], "effective_content_sha256": "u" * 64}
    case = {"id": "AF12-C01", "knowledge_ids": ["AF12-K01"]}
    bank = {
        "manifest_sha256": "a" * 64,
        "effective_units": [unit],
        "full_cases": [case],
        "ambiguity_decisions": [],
        "claim_boundaries": [],
        "reading_update_provenance": [],
    }
    candidate = {
        "schema_version": "ict_conditional_experience_candidate_v1",
        "id": "CAND-AF12-C01",
        "source_case_id": case["id"],
        "source_case_sha256": hashlib.sha256(canonical(case)).hexdigest(),
        "source_manifest_sha256": bank["manifest_sha256"],
        "requires_unit_ids": ["AF12-K01"],
        "source_unit_sha256": {"AF12-K01": "u" * 64},
        "runtime_ready": False,
        "trade_authorization": False,
        "candidate_changes_published_coverage": False,
        "source_review": {
            "actual_viewed_frames": [
                {
                    "id": "AF12-F0001",
                    "library_path": "frame.jpg",
                    "sha256": hashlib.sha256(b"original-frame").hexdigest(),
                }
            ],
            "subtitle_index_library_path": "cues.jsonl",
            "subtitle_index_sha256": hashlib.sha256(b"original-cues").hexdigest(),
        },
        "transferable_conditions": ["Background remains a prerequisite."],
    }
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    (incoming / "af12_c01_candidate.json").write_text(json.dumps(candidate))
    return source, bank, candidate, incoming


def test_review_package_keeps_full_candidate_and_current_source_closure_and_is_immutable(tmp_path):
    source, bank, candidate, incoming = fixture(tmp_path)
    package = tmp_path / "package"
    build_review_package(incoming, package, bank=bank, source_root=source)
    read = read_review_case(package, "AF12-C01", bank=bank, source_root=source)
    assert read["schema_version"] == "ict_review_case_read_v1"
    assert read["candidate"] == candidate and read["effective_units"][0]["id"] == "AF12-K01"
    assert read["runtime_ready"] is False
    with pytest.raises(ValueError):
        build_review_package(incoming, package, bank=bank, source_root=source)
    data = json.loads((package / "af12_c01_candidate.json").read_text())
    data["transferable_conditions"] = ["tampered"]
    (package / "af12_c01_candidate.json").write_text(json.dumps(data))
    with pytest.raises(ValueError):
        read_review_case(package, "AF12-C01", bank=bank, source_root=source)


def test_wrong_source_hash_or_fake_runtime_promotion_is_rejected(tmp_path):
    source, bank, candidate, incoming = fixture(tmp_path)
    for index, change in enumerate(
        (
            {"source_case_sha256": "bad"},
            {"runtime_ready": True},
            {"requires_unit_ids": []},
            {"source_unit_sha256": {"AF12-K01": "bad"}},
        )
    ):
        altered = copy.deepcopy(candidate)
        altered.update(change)
        (incoming / "af12_c01_candidate.json").write_text(json.dumps(altered))
        with pytest.raises(ValueError):
            build_review_package(incoming, tmp_path / f"bad{index}", bank=bank, source_root=source)


def test_extra_context_is_delivered_with_its_complete_prerequisites(tmp_path):
    source, bank, candidate, incoming = fixture(tmp_path)
    bank["effective_units"].extend(
        [
            {"id": "AF12-K02", "requires": ["AF12-K03"], "effective_content_sha256": "b" * 64},
            {"id": "AF12-K03", "requires": [], "effective_content_sha256": "c" * 64},
        ]
    )
    candidate["additional_context_unit_ids"] = ["AF12-K02"]
    path = incoming / "af12_c01_candidate.json"
    path.write_text(json.dumps(candidate))
    with pytest.raises(ValueError, match="dependencies"):
        build_review_package(incoming, tmp_path / "missing", bank=bank, source_root=source)
    candidate["requires_unit_ids"].extend(["AF12-K02", "AF12-K03"])
    candidate["source_unit_sha256"].update({"AF12-K02": "b" * 64, "AF12-K03": "c" * 64})
    path.write_text(json.dumps(candidate))
    package = tmp_path / "complete"
    build_review_package(incoming, package, bank=bank, source_root=source)
    result = read_review_case(package, "AF12-C01", bank=bank, source_root=source)
    assert [u["id"] for u in result["effective_units"]] == ["AF12-K01", "AF12-K02", "AF12-K03"]

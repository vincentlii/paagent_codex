"""Object audit delivery preserves complete restrictions and never narrows unknown scope."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def reviewed():
    from pa_agent.ict_bot.audit_scope import load_audit_scope
    from pa_agent.ict_bot.curated import CuratedKnowledge

    edition = ROOT / "ict_bot/knowledge_base/releases/0.6.1-curated-teaching-research"
    parent = ROOT / "ict_bot/knowledge_base/releases/0.5.0-experience-and-claim-boundaries"
    knowledge = CuratedKnowledge.load(edition, source_root=parent)
    state = knowledge.freeze()
    raw = (ROOT / "ict_bot/application/audit_scope.json").read_bytes()
    mapping = load_audit_scope(raw, state)
    return knowledge, mapping, state["validated"][1]


def test_map_covers_every_current_audit_and_keeps_all_direct_edges(reviewed):
    _, mapping, bank = reviewed
    assert len(mapping["rows"]) == len(bank["ambiguity_decisions"]) == 200
    assert sum(r["scope"] == "objects" for r in mapping["rows"]) == 29
    rows = {r["id"]: r for r in mapping["rows"]}
    for update in bank["reading_update_provenance"]:
        for identity in update["audit_ids"]:
            assert update["unit_id"] in rows[identity]["unit_ids"]
    for claim in bank["claim_boundaries"]:
        assert set(claim["affected_unit_ids"]) <= set(rows[claim["id"]]["unit_ids"])


def test_only_reviewed_local_objects_narrow_and_gaps_keep_full_lesson(reviewed):
    from pa_agent.ict_bot.audit_scope import select_audits

    knowledge, mapping, bank = reviewed
    raw = knowledge.read(unit_id="AF01-K01")
    scoped = select_audits(raw, mapping, bank["ambiguity_decisions"])
    ids = {a["id"] for a in scoped["current_ambiguity_decisions"]}
    assert "AF01-X03" not in ids and "AF01-X01" in ids and "AF01-X05" in ids
    raw = knowledge.read(unit_id="AF01-K02")
    assert "AF01-X03" in {
        a["id"]
        for a in select_audits(raw, mapping, bank["ambiguity_decisions"])[
            "current_ambiguity_decisions"
        ]
    }
    for case_id in ("AF09-C07", "AF09-C08", "AF09-C09", "AF09-C10", "AF10-C05"):
        raw = knowledge.read(case_id=case_id)
        scoped = select_audits(raw, mapping, bank["ambiguity_decisions"])
        lesson = case_id.split("-")[0]
        expected = {a["id"] for a in bank["ambiguity_decisions"] if a["id"].split("-")[0] == lesson}
        assert expected <= {a["id"] for a in scoped["current_ambiguity_decisions"]}
        assert scoped["current_reading_units"] == raw["current_reading_units"]


def test_current_correction_and_public_text_dependencies_survive(reviewed):
    from pa_agent.ict_bot.audit_scope import select_audits

    knowledge, mapping, bank = reviewed
    for identity, required in [("AP11-K13", {"AP11-X04"}), ("TXT-K13", {"TXT-A01", "TXT-A02"})]:
        raw = knowledge.read(unit_id=identity)
        scoped = select_audits(raw, mapping, bank["ambiguity_decisions"])
        assert required <= {a["id"] for a in scoped["current_ambiguity_decisions"]}
        assert scoped["reading_update_provenance"] == raw["reading_update_provenance"]


def test_unknown_mapping_keeps_original_audit_and_input_drift_rejects(reviewed):
    from pa_agent.ict_bot.audit_scope import load_audit_scope, select_audits

    knowledge, mapping, bank = reviewed
    raw = knowledge.read(unit_id="AF01-K01")
    changed = copy.deepcopy(mapping)
    changed["rows"] = [r for r in changed["rows"] if r["id"] != "AF01-X03"]
    assert "AF01-X03" in {
        a["id"]
        for a in select_audits(raw, changed, bank["ambiguity_decisions"])[
            "current_ambiguity_decisions"
        ]
    }
    modified = json.dumps(changed, ensure_ascii=False).encode()
    with pytest.raises(ValueError, match="identity"):
        load_audit_scope(modified, knowledge.freeze())

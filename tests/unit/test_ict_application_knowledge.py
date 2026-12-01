"""Application teaching is frozen, self-contained and grants only its own read IDs."""

import copy
import json
from pathlib import Path

import pytest

from tests.unit.test_ict_curated_session import teaching as teaching  # noqa: PLC0414

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def applied(teaching):
    from pa_agent.ict_bot.application_knowledge import RELEASE, ApplicationKnowledge

    return ApplicationKnowledge.load(
        ROOT / "ict_bot/knowledge_base/releases" / RELEASE, curated_state=teaching[0].freeze()
    )


def gateway(tmp_path, teaching, applied):
    from pa_agent.ict_bot.curated import EDITION_MANIFEST
    from pa_agent.ict_bot.curated_session import CuratedGateway, freeze_curated_job
    from tests.unit.test_ict_snapshot import packet

    job = freeze_curated_job(
        tmp_path / "job",
        job_id="applied-test",
        packet=packet(knowledge_digest=EDITION_MANIFEST),
        knowledge=teaching[0],
        scope=teaching[1],
        catalog_bytes=(ROOT / "ict_bot/application/catalog.json").read_bytes(),
        previous=None,
        simulation=None,
        application_knowledge=applied,
        decision_protocol="ict_decision_draft_v2",
        context_delivery="scoped_context_v1",
    )
    return CuratedGateway(job, audit_path=tmp_path / "audit.json")


def test_release_covers_all_claims_gaps_and_recursive_teaching(applied, teaching):
    state = applied.freeze()
    data = state["knowledge"]
    assert len({r["claim_id"] for r in data["claim_dispositions"]}) == 62
    assert len(data["gap_dispositions"]) == 5
    assert all(not r["source_evidence_closed"] for r in data["claim_dispositions"])
    units = {r["id"]: r for r in data["units"]}
    for identity in units:
        result = applied.read(identity)
        loaded = {r["id"] for r in result["application_units"]}
        assert identity in loaded
        assert all(set(units[key]["requires"]) <= loaded for key in loaded)
        assert "current_reading_units" not in result and "original_source_cases" not in result
        source_ids = {r["id"] for r in result["sources"]}
        assert all(
            r["source_id"] in source_ids
            for row in [*result["application_units"], *result["claim_dispositions"]]
            for r in row["source_refs"]
        )
    for gap in data["gap_dispositions"]:
        result = applied.read(gap["case_id"])
        assert result["gap_dispositions"] == [gap]
        assert "EN-ASR-0910-20261102" in {r["id"] for r in result["sources"]}
    assert teaching[0].manifest_sha256 == data["base_manifest_sha256"]


def test_frozen_application_rejects_content_changes_with_original_manifest(applied, teaching):
    from pa_agent.ict_bot.application_knowledge import ApplicationKnowledge

    changed = applied.freeze()
    changed["knowledge"]["units"][0]["definition"] = "unsupported synthetic change"
    with pytest.raises(ValueError, match="identity"):
        ApplicationKnowledge.from_frozen(changed, curated_state=teaching[0].freeze())


def test_discovery_and_partial_pages_do_not_grant_source_or_application_citations(
    tmp_path, teaching, applied
):
    from pa_agent.ict_bot.application_knowledge import SOURCE_SCOPE
    from pa_agent.ict_bot.curated_session import CuratedGateway

    g = gateway(tmp_path, teaching, applied)
    identity = applied.freeze()["knowledge"]["units"][-1]["id"]
    assert g.reference_index(identity, source_scope=SOURCE_SCOPE)["matches"][0]["id"] == identity
    assert not any(g.permissions().values())
    first = g.teaching_pages("application", identity, 0, 1)
    count = first["pages"][0]["page_count"]
    if count > 1:
        assert not any(g.permissions().values())
    for i in range(1, count):
        g.teaching_pages("application", identity, i, 1)
    rights = g.permissions()
    assert identity in rights["read_unit_ids"]
    assert all(r.startswith("AK") for r in rights["read_unit_ids"])
    assert not rights["read_case_ids"] and not rights["read_claim_ids"]
    reopened = CuratedGateway(g.job, audit_path=g.audit_path)
    assert reopened.permissions() == rights
    assert g.job["application_manifest_sha256"] == applied.manifest_sha256
    assert any(r["group"] == "application_framework" and r["mandatory"] for r in g.job["resources"])


def test_fully_read_application_can_support_a_fact_linked_decision_without_source_read(
    tmp_path, teaching, applied
):
    from pa_agent.ict_bot.curated_decision import validate_curated_decision
    from tests.unit.test_ict_curated_decision import prepared

    _, draft, delivered = prepared(tmp_path / "template", teaching)
    g = gateway(tmp_path / "application", teaching, applied)
    for r in g.manifest()["resources"]:
        if r["mandatory"]:
            for i in range(r["pages"]):
                g.resource_pages(r["id"], i, 1)
    identity = applied.freeze()["knowledge"]["units"][0]["id"]
    first = g.teaching_pages("application", identity, 0, 1)
    for i in range(1, first["pages"][0]["page_count"]):
        g.teaching_pages("application", identity, i, 1)
    draft.update(
        {
            key: g.job[key]
            for key in ("job_id", "packet_digest", "knowledge_manifest_sha256", "catalog_sha256")
        }
    )
    draft["references"]["knowledge_ids"] = [identity]
    draft["handoff"]["reasoning_points"][0]["references"]["knowledge_ids"] = [identity]
    result = validate_curated_decision(draft, gateway=g, delivered_at_ms=delivered).to_dict()
    assert result["draft"] == draft
    assert result["application_manifest_sha256"] == applied.manifest_sha256
    assert result["professional_judgment_verified"] is False
    assert all(r.startswith("AK") for r in g.permissions()["read_unit_ids"])
    bad = copy.deepcopy(draft)
    bad["references"]["knowledge_ids"].append("AF01-K01")
    with pytest.raises(ValueError, match="unread"):
        validate_curated_decision(bad, gateway=g, delivered_at_ms=delivered)


def test_host_loader_always_requires_the_pinned_application_release():
    from pa_agent.ict_bot.study import load_curated_knowledge

    bundle = load_curated_knowledge()
    assert bundle["application_knowledge"].manifest_sha256
    assert (
        json.loads(bundle["support"].freeze())["edition_manifest_sha256"]
        == bundle["curated"].manifest_sha256
    )

"""New curated task freezes current teaching and grants citations only after full reads."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.unit.test_ict_snapshot import packet

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def teaching():
    from pa_agent.ict_bot.curated import CuratedKnowledge
    from pa_agent.ict_bot.support import SupportScope

    source = ROOT / "ict_bot/knowledge_base/releases/0.5.0-experience-and-claim-boundaries"
    edition = ROOT / "ict_bot/knowledge_base/releases/0.6.1-curated-teaching-research"
    return CuratedKnowledge.load(edition, source_root=source), SupportScope.load(
        ROOT / "ict_bot/application/support_scope.json"
    )


def make_gateway(
    tmp_path,
    teaching,
    *,
    audit_scope_bytes=None,
    discovery_terms_bytes=None,
    context_delivery="raw_legacy_v1",
    decision_protocol="transport_only_v1",
    previous=None,
    job_id="curated-test",
    simulation=None,
    packet_kwargs=None,
    scheduling_context=None,
    price_delivery="raw_json_v1",
):
    from pa_agent.ict_bot.curated import EDITION_MANIFEST
    from pa_agent.ict_bot.curated_session import CuratedGateway, freeze_curated_job

    knowledge, scope = teaching
    job = freeze_curated_job(
        tmp_path / "job",
        job_id=job_id,
        packet=packet(knowledge_digest=EDITION_MANIFEST, **(packet_kwargs or {})),
        knowledge=knowledge,
        scope=scope,
        catalog_bytes=(ROOT / "ict_bot/application/catalog.json").read_bytes(),
        previous=previous,
        simulation=simulation,
        audit_scope_bytes=audit_scope_bytes,
        discovery_terms_bytes=discovery_terms_bytes,
        context_delivery=context_delivery,
        decision_protocol=decision_protocol,
        scheduling_context=scheduling_context,
        price_delivery=price_delivery,
    )
    return CuratedGateway(job, audit_path=tmp_path / "audit.json")


def test_new_frozen_task_preserves_mandatory_framework_without_image_inputs(tmp_path, teaching):
    from pa_agent.ict_bot.delivery import restore_claim_projection
    from pa_agent.ict_bot.paging import rebuild_value
    from pa_agent.ict_bot.runtime import open_job

    gateway = make_gateway(tmp_path, teaching)
    assert open_job(tmp_path / "job")["job_digest"] == gateway.job["job_digest"]
    manifest = gateway.manifest()
    assert manifest["images"] == []
    assert gateway.job["knowledge_delivery"] == "curated_knowledge_research_v1"
    assert any(r["group"] == "claim_scope_links" and r["mandatory"] for r in manifest["resources"])
    assert any(r["group"] == "legacy_catalog" and not r["mandatory"] for r in manifest["resources"])
    resources = {r["group"]: r["content"] for r in gateway.job["resources"]}
    restored_links = restore_claim_projection(
        resources["claim_scope_links"], resources["curated_framework"]["claim_boundaries"]
    )
    assert restored_links["claim_links"] == resources["legacy_catalog"]["claim_links"]
    with pytest.raises(ValueError, match="mandatory"):
        gateway.verify_complete()
    for resource in manifest["resources"]:
        if not resource["mandatory"]:
            continue
        pages = []
        for i in range(resource["pages"]):
            pages.extend(gateway.resource_pages(resource["id"], i, 1)["pages"])
        restored = rebuild_value(pages)
        original = next(r for r in gateway.job["resources"] if r["id"] == resource["id"])
        assert restored == original["content"]
    gateway.verify_complete()
    with pytest.raises(ValueError, match="unavailable"):
        gateway.image("any")


def test_partial_source_pages_never_grant_new_case_or_candidate_citations(tmp_path, teaching):
    gateway = make_gateway(tmp_path, teaching)
    first = gateway.teaching_pages("case", "AP12-C03", 0, 1)
    count = first["pages"][0]["page_count"]
    assert count > 1
    assert gateway.permissions()["read_case_ids"] == []
    for i in range(1, count):
        gateway.teaching_pages("case", "AP12-C03", i, 1)
    rights = gateway.permissions()
    assert "AP12-C03" in rights["read_case_ids"]
    assert "AP12-K02" in rights["read_unit_ids"]
    assert "AP12-X02" in rights["read_claim_ids"]
    assert any("AP12-C03" in i for i in rights["read_experience_ids"])
    before = gateway.permissions()
    with pytest.raises(ValueError):
        gateway.teaching_pages("unit", "ICT-C21", 0, 1)
    assert gateway.permissions() == before
    assert json.loads(gateway.audit_path.read_text("utf8"))["events"][-1]["kind"] == "curated_error"
    from pa_agent.ict_bot.curated_session import CuratedGateway

    reopened = CuratedGateway(gateway.job, audit_path=gateway.audit_path)
    assert reopened.permissions() == before
    assert reopened.total_bytes == gateway.total_bytes
    assert len(reopened.events) == len(gateway.events)


def test_support_reads_grant_no_teaching_and_exact_facts_keep_packet_identity(tmp_path, teaching):
    gateway = make_gateway(tmp_path, teaching)
    gateway.teaching_pages("support:scenarios", "ICT-SC-WAIT", 0, 1)
    assert all(not values for values in gateway.permissions().values())
    source_packet = gateway.job["resources"][0]["content"]
    result = gateway.fact_pages(
        "anchor", {"fact_id": source_packet["facts"][0]["fact_id"], "field": "high"}, 0, 1
    )
    assert result["pages"][0]["page_count"] == 1
    assert gateway.events[-1]["packet_digest"] == gateway.job["packet_digest"]
    first_id = source_packet["facts"][0]["fact_id"]
    assert gateway.fact_pages("window", {"fact_ids": [first_id], "level": "100"})["pages"]
    assert gateway.fact_pages(
        "relation", {"left_fact_ids": [first_id], "right_fact_ids": [first_id]}
    )["pages"]
    with pytest.raises(ValueError):
        gateway.teaching_pages("unit", "AP12-K02", True, 1)


def test_sdk_registers_only_bounded_read_tools_and_redacts_bad_requests(tmp_path, teaching):
    import asyncio

    from pa_agent.ict_bot.curated_session import create_server

    gateway = make_gateway(tmp_path, teaching)
    server, registered = create_server(gateway.job, gateway.audit_path)
    tools = asyncio.run(server.list_tools())
    assert {t.name for t in tools} == {
        "get_manifest",
        "get_resource_pages",
        "get_reference_index",
        "get_teaching_pages",
        "get_fact_pages",
    }
    assert all(
        t.annotations.model_dump(by_alias=True)["readOnlyHint"]
        and not t.annotations.model_dump(by_alias=True)["openWorldHint"]
        for t in tools
    )
    for method, args in [
        (registered.resource_pages, ("outside", 0, 1)),
        (registered.fact_pages, ("anchor", {"fact_id": "outside", "field": "high"}, 0, 1)),
    ]:
        before = len(registered.events)
        with pytest.raises(ValueError):
            method(*args)
        assert len(registered.events) == before + 1
        assert registered.events[-1]["kind"] == "curated_error"
    assert "outside" not in json.dumps(registered.events)


def test_frozen_job_and_gateway_do_not_share_mutable_input_aliases(tmp_path, teaching):
    from pa_agent.ict_bot.curated import EDITION_MANIFEST
    from pa_agent.ict_bot.curated_session import CuratedGateway, freeze_curated_job
    from pa_agent.ict_bot.paging import rebuild_value

    previous = {"opinion": "old"}
    job = freeze_curated_job(
        tmp_path / "job",
        job_id="immutable",
        packet=packet(knowledge_digest=EDITION_MANIFEST),
        knowledge=teaching[0],
        scope=teaching[1],
        catalog_bytes=(ROOT / "ict_bot/application/catalog.json").read_bytes(),
        previous=previous,
        simulation={},
    )
    previous["opinion"] = "changed"
    assert job["resources"][1]["content"]["opinion"] == "old"
    gateway = CuratedGateway(job, audit_path=tmp_path / "audit.json")
    job["resources"][1]["content"]["opinion"] = "changed"
    result = rebuild_value(gateway.resource_pages("r0001", 0, 1)["pages"])
    assert result["opinion"] == "old"
    with pytest.raises(ValueError, match="digest"):
        CuratedGateway(job, audit_path=tmp_path / "other.json")


def test_reviewed_audit_mapping_is_explicit_frozen_and_preserves_source_text(tmp_path, teaching):
    from pa_agent.ict_bot.paging import rebuild_value

    gateway = make_gateway(
        tmp_path,
        teaching,
        audit_scope_bytes=(ROOT / "ict_bot/application/audit_scope.json").read_bytes(),
    )
    assert gateway.manifest()["audit_delivery"] == "reviewed_object_scope_v1"
    first = gateway.teaching_pages("unit", "AF01-K01", 0, 1)["pages"]
    count = first[0]["page_count"]
    pages = first + [
        gateway.teaching_pages("unit", "AF01-K01", i, 1)["pages"][0] for i in range(1, count)
    ]
    scoped = rebuild_value(pages)
    assert "AF01-X03" not in {a["id"] for a in scoped["current_ambiguity_decisions"]}
    assert "AF01-X01" in {a["id"] for a in scoped["current_ambiguity_decisions"]}
    original = teaching[0].read(unit_id="AF01-K01")
    assert scoped["current_reading_units"] == original["current_reading_units"]
    assert scoped["audit_delivery"]["source_status_changed"] is False
    assert "AF01-K01" in gateway.permissions()["read_unit_ids"]


def test_bilingual_discovery_is_frozen_and_grants_no_teaching_permissions(tmp_path, teaching):
    gateway = make_gateway(
        tmp_path,
        teaching,
        discovery_terms_bytes=(ROOT / "ict_bot/application/discovery_terms.json").read_bytes(),
    )
    result = gateway.reference_index("Point Of Interest")
    assert result["knowledge_content_loaded"] is False
    assert "ICT-C06" in {m["id"] for m in result["matches"]}
    assert gateway.manifest()["discovery_delivery"] == "reviewed_bilingual_lexical_v1"
    assert all(not values for values in gateway.permissions().values())
    assert gateway.reference_index("nonexistent-jflkajflkajflk")["matches"] == []
    assert any(
        m["kind"] == "case" and m["id"] == "AF09-C08"
        for m in gateway.reference_index("原旁白和同步身份未恢复")["matches"]
    )
    assert any(
        m["kind"] == "case" and m["id"] in {"AP05-C01", "AP05-C02"}
        for m in gateway.reference_index("分成不同可知阶段")["matches"]
    )
    with pytest.raises(ValueError):
        gateway.reference_index("SMT", source_scope="other_school")


def test_scoped_inputs_preserve_prior_time_and_keep_facts_and_knowledge_distinct(
    tmp_path, teaching
):
    from tests.unit.test_ict_snapshot import NOW

    previous = {
        "packet_cutoff_ms": NOW - 300000,
        "delivered_at_ms": NOW - 200000,
        "draft": {"packet_digest": "a" * 64, "analysis": {"context_memo": "old opinion"}},
    }
    gateway = make_gateway(
        tmp_path, teaching, context_delivery="scoped_context_v1", previous=previous
    )
    groups = {r["group"]: r for r in gateway.job["resources"]}
    prior = groups["prior_opinion"]["content"]
    assert prior["source_cutoff_ms"] == NOW - 300000
    assert prior["content"] == previous
    assert prior["is_current_market_fact"] is False
    assert groups["price_packet"]["evidence_class"] == "current_facts"
    assert groups["curated_framework"]["evidence_class"] == "stable_knowledge"
    assert groups["local_simulation"]["evidence_class"] == "execution_state"
    assert (
        len({groups[k]["scope_id"] for k in ("price_packet", "prior_opinion", "curated_framework")})
        == 3
    )
    with pytest.raises(ValueError, match="future prior"):
        make_gateway(
            tmp_path / "future",
            teaching,
            context_delivery="scoped_context_v1",
            previous={"packet_cutoff_ms": NOW + 300000},
        )


def test_known_hash_reuses_only_complete_current_job_reads_and_can_force_full_pages(
    tmp_path, teaching
):
    gateway = make_gateway(tmp_path, teaching, context_delivery="scoped_context_v1")
    first = gateway.teaching_pages("case", "AP12-C03", 0, 1)
    page = first["pages"][0]
    known = page["value_sha256"]
    assert "pages" in gateway.teaching_pages("case", "AP12-C03", 0, 1, known_value_sha256=known)
    for i in range(1, page["page_count"]):
        gateway.teaching_pages("case", "AP12-C03", i, 1)
    before = gateway.permissions()
    reused = gateway.teaching_pages("case", "AP12-C03", 0, 1, known_value_sha256=known)
    assert reused["schema_version"] == "ict_reused_read_v1"
    assert reused["value_sha256"] == known and reused["knowledge_content_loaded_now"] is False
    assert gateway.permissions() == before
    assert gateway.teaching_pages("case", "AP12-C03", 0, 1)["pages"] == first["pages"]
    another = make_gateway(
        tmp_path / "other", teaching, context_delivery="scoped_context_v1", job_id="another"
    )
    assert "pages" in another.teaching_pages("case", "AP12-C03", 0, 1, known_value_sha256=known)


def test_sdk_argument_rejection_is_audited_redacted_and_bool_is_not_a_page_index(
    tmp_path, teaching
):
    import asyncio

    from mcp.server.mcpserver.exceptions import ToolError

    from pa_agent.ict_bot.curated_session import create_server

    gateway = make_gateway(tmp_path, teaching)
    server, gateway = create_server(gateway.job, gateway.audit_path)
    for page_index in ("private-fixture-input", True, float("nan")):
        with pytest.raises(ToolError) as caught:
            asyncio.run(
                server.call_tool(
                    "get_teaching_pages",
                    {
                        "kind": "unit",
                        "object_id": "AF01-K01",
                        "page_index": page_index,
                    },
                )
            )
        assert "private-fixture-input" not in str(caught.value)
        assert gateway.events[-1]["kind"] == "sdk_error"
        assert gateway.events[-1]["error_code"] == "sdk_invalid_arguments"
    with pytest.raises(ToolError):
        asyncio.run(server.call_tool("private-fixture-tool", {}))
    assert "private-fixture" not in json.dumps(gateway.events)
    assert all(not values for values in gateway.permissions().values())


def test_sdk_failure_after_read_cannot_grant_references(tmp_path, teaching, monkeypatch):
    import asyncio

    from mcp.server import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    from pa_agent.ict_bot.curated_session import create_server
    from pa_agent.ict_bot.paging import page_value

    gateway = make_gateway(tmp_path, teaching)
    server, gateway = create_server(gateway.job, gateway.audit_path)
    count = page_value(gateway._teaching("unit", "AF01-K01"), 0)["page_count"]
    assert count <= 8
    original = MCPServer.call_tool

    async def read_then_fail(self, name, arguments, context=None):
        await original(self, name, arguments, context)
        raise RuntimeError("private-fixture-conversion-error")

    monkeypatch.setattr(MCPServer, "call_tool", read_then_fail)
    with pytest.raises(ToolError) as caught:
        asyncio.run(
            server.call_tool(
                "get_teaching_pages",
                {
                    "kind": "unit",
                    "object_id": "AF01-K01",
                    "page_count": count,
                },
            )
        )
    assert "private-fixture" not in str(caught.value)
    assert all(not values for values in gateway.permissions().values())
    assert gateway.events[-1]["error_code"] == "sdk_unexpected_error"


def test_sdk_success_receipts_restore_same_job_reuse_and_failure_spends_budget(tmp_path, teaching):
    import asyncio

    from mcp.server.mcpserver.exceptions import ToolError

    from pa_agent.ict_bot.curated_session import CuratedGateway, create_server
    from pa_agent.ict_bot.paging import page_value

    initial = make_gateway(tmp_path, teaching, context_delivery="scoped_context_v1")
    server, gateway = create_server(initial.job, initial.audit_path)
    page = page_value(gateway._teaching("unit", "AF01-K01"), 0)
    arguments = {"kind": "unit", "object_id": "AF01-K01", "page_count": page["page_count"]}
    asyncio.run(server.call_tool("get_teaching_pages", arguments))
    assert "AF01-K01" in gateway.permissions()["read_unit_ids"]
    assert gateway.events[-1]["kind"] == "sdk_success"
    reopened = CuratedGateway(gateway.job, audit_path=gateway.audit_path)
    assert reopened.permissions() == gateway.permissions()
    assert (
        reopened.teaching_pages("unit", "AF01-K01", 0, 1, page["value_sha256"])["schema_version"]
        == "ict_reused_read_v1"
    )
    before = len(gateway.events)
    with pytest.raises(ToolError):
        asyncio.run(server.call_tool("get_manifest", {"private-fixture-extra": "never log"}))
    assert len(gateway.events) == before + 1
    assert gateway.events[-1]["error_code"] == "sdk_invalid_arguments"
    assert "never log" not in json.dumps(gateway.events)


def test_lossless_price_table_keeps_all_fields_read_permissions_and_explicit_reuse(
    tmp_path, teaching
):
    from pa_agent.ict_bot.compact import expand_value
    from pa_agent.ict_bot.paging import rebuild_value

    gateway = make_gateway(
        tmp_path,
        teaching,
        context_delivery="scoped_context_v1",
        price_delivery="lossless_price_table_v1",
    )
    manifest = gateway.manifest()
    row = next(r for r in manifest["resources"] if r["group"] == "price_packet")
    pages = []
    for i in range(row["pages"]):
        pages.extend(gateway.resource_pages(row["id"], i, 1)["pages"])
    restored = expand_value(rebuild_value(pages))
    assert restored == gateway.job["resources"][0]["content"]
    assert row["delivery_format"] == "lossless_price_table_v1"
    known = pages[0]["value_sha256"]
    assert gateway.resource_pages(row["id"], 0, 1, known)["schema_version"] == "ict_reused_read_v1"
    for resource in manifest["resources"]:
        if resource["mandatory"] and resource["id"] != row["id"]:
            for i in range(resource["pages"]):
                gateway.resource_pages(resource["id"], i, 1)
    gateway.verify_complete()

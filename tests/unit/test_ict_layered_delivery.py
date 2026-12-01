import json

import pytest

from pa_agent.ict_bot import runtime
from pa_agent.ict_bot.decision import validate_decision
from tests.unit.test_ict_decision import BASE, inputs

POLICY = "structured_knowledge_research_v1"


def test_source_query_failure_is_bounded_audited_and_never_grants_citations(tmp_path):
    job, _, _, _ = make_job(tmp_path)
    g = runtime.Gateway(job, audit_path=tmp_path / "audit.json")
    for units, cases, page, code in (
        (["ICT-C01"], [], 0, "unknown_source_id"),
        (["unit-a"] * 9, [], 0, "source_id_count"),
        (["unit-a"], [], 999, "page_index"),
    ):
        with pytest.raises(ValueError):
            g.knowledge_page(units, cases, page)
        event = json.loads((tmp_path / "audit.json").read_text())["events"][-1]
        assert event["kind"] == "knowledge_error" and event["error_code"] == code
        assert len(event["request_sha256"]) == 64
        assert event["knowledge_ids"] == []
    assert runtime.read_permissions(job, g.events)["read_unit_ids"] == []
    job["max_calls"] = len(g.events)
    with pytest.raises(ValueError, match="budget"):
        g.knowledge_page(["unknown"], [], 0)
    assert len(g.events) == job["max_calls"]
    assert g.events[0]["requested_unknown_id_hashes"] == [runtime.sha(runtime.encoded("ICT-C01"))]
    assert "ICT-C01" not in json.dumps(g.events)
    assert g.events[2]["requested_known_unit_ids"] == ["unit-a"]
    assert g.events[2]["requested_page_index"] == 999


def test_read_receipts_do_not_advance_in_memory_when_atomic_save_fails(tmp_path, monkeypatch):
    job, _, _, _ = make_job(tmp_path)
    g = runtime.Gateway(job, audit_path=tmp_path / "audit.json")

    def fail(*args):
        raise OSError("disk unavailable")

    monkeypatch.setattr(runtime, "_atomic_write_json", fail)
    with pytest.raises(OSError):
        g.knowledge_page(["unit-a"], [], 0)
    assert g.events == [] and g.total_bytes == 0


def test_page_batches_are_atomic_bounded_and_grant_only_complete_source_sets(tmp_path):
    from pa_agent.ict_bot.paging import rebuild_value

    job, _, _, _ = make_job(tmp_path)
    job["evidence_transport"] = "direct_mcp_batches_v1"
    job["reference_bank"]["effective_units"][0]["body"] = "条件与反证" * 3500
    g = runtime.Gateway(job, audit_path=tmp_path / "audit.json")
    resource = job["resources"][0]
    response = g.resource_pages(resource["id"], 0, 1)
    assert rebuild_value(response["pages"]) == resource["content"]
    assert len(runtime.encoded(response)) <= 60_000
    before = len(g.events)
    with pytest.raises(ValueError):
        g.resource_pages(resource["id"], 0, 9)
    with pytest.raises(ValueError):
        g.resource_pages(resource["id"], True, 1)
    assert len(g.events) == before
    first = g.knowledge_pages(["unit-a"], [], 0, 1)
    count = first["pages"][0]["page_count"]
    assert count > 1
    assert runtime.read_permissions(job, g.events)["read_unit_ids"] == []
    pages = first["pages"]
    for start in range(1, count, 8):
        batch = g.knowledge_pages(["unit-a"], [], start, min(8, count - start))
        assert len(runtime.encoded(batch)) <= 60_000
        pages.extend(batch["pages"])
    assert rebuild_value(pages)["effective_units"][0]["body"].endswith("条件与反证")
    assert runtime.read_permissions(job, g.events)["read_unit_ids"] == ["unit-a"]
    # An invalid later page must not record successful earlier pages from its batch.
    before = len(g.events)
    with pytest.raises(ValueError):
        g.knowledge_pages(["unit-a"], [], count - 1, 2)
    assert len(g.events) == before + 1
    assert g.events[-1]["kind"] == "knowledge_error"


def test_source_sdk_defaults_allow_unused_array_without_accepting_concept_ids(
    tmp_path, monkeypatch
):
    import asyncio

    from mcp.server import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

    job, _, _, _ = make_job(tmp_path)
    servers = []
    monkeypatch.setattr(MCPServer, "run", lambda self, **kwargs: servers.append(self))
    runtime.serve(job, tmp_path / "audit.json")
    server = servers[0]
    good = asyncio.run(server.call_tool("get_knowledge_page", {"unit_ids": ["unit-a"]}))
    assert not good.is_error
    with pytest.raises(ToolError, match="unknown_source_id") as failure:
        asyncio.run(server.call_tool("get_knowledge_page", {"unit_ids": ["ICT-C01"]}))
    assert not isinstance(failure.value, UnexpectedToolError)
    assert (
        json.loads((tmp_path / "audit.json").read_text())["events"][-1]["kind"] == "knowledge_error"
    )


def test_sdk_batches_return_complete_bounded_text_once(tmp_path, monkeypatch):
    import asyncio

    from mcp.server import MCPServer

    from pa_agent.ict_bot.paging import page_value, rebuild_value

    job, _, _, _ = make_job(tmp_path)
    job["evidence_transport"] = "direct_mcp_batches_v1"
    servers = []
    monkeypatch.setattr(MCPServer, "run", lambda self, **kwargs: servers.append(self))
    runtime.serve(job, tmp_path / "audit.json")
    resource = job["resources"][0]
    n = page_value(resource["content"], 0)["page_count"]
    response = asyncio.run(
        servers[0].call_tool("get_resource_pages", {"resource_id": resource["id"], "page_count": n})
    )
    assert not response.is_error and len(response.content) == 1
    assert len(response.content[0].text.encode("utf-8")) <= 60000
    assert rebuild_value(json.loads(response.content[0].text)["pages"]) == resource["content"]
    source = asyncio.run(servers[0].call_tool("get_knowledge_pages", {"unit_ids": ["unit-a"]}))
    assert not source.is_error
    assert (
        rebuild_value(json.loads(source.content[0].text)["pages"])["effective_units"][0]["id"]
        == "unit-a"
    )


def test_transport_is_bound_to_profile_scope_and_durable_context(tmp_path):
    from pa_agent.ict_bot.study import inspect_input
    from tests.unit.test_ict_study import study_input

    k = inputs()[1]
    k["catalog"].update(case_assignments=[], claim_links=[])
    a = inspect_input(
        study_input(),
        state_path=tmp_path / "a.sqlite",
        knowledge_bundle=k,
        knowledge_delivery=POLICY,
    )
    b = inspect_input(
        study_input(),
        state_path=tmp_path / "b.sqlite",
        knowledge_bundle=k,
        knowledge_delivery=POLICY,
        evidence_transport="direct_mcp_pages_v1",
    )
    assert a["scope"] != b["scope"]
    assert a["packet"]["profile_digest"] != b["packet"]["profile_digest"]
    assert b["evidence_transport"] == "direct_mcp_pages_v1"


def test_frozen_direct_mcp_transport_is_explicit_and_keeps_same_read_only_allowlist(tmp_path):
    job, _, _, _ = make_job(tmp_path)
    job["evidence_transport"] = "direct_mcp_pages_v1"
    command, _ = runtime.prepare_command(
        job,
        runtime.RunnerConfig(tmp_path / "home", tmp_path / "runs", knowledge_delivery=POLICY),
        tmp_path / "direct",
    )
    joined = " ".join(command)
    assert 'direct_only_tool_namespaces=["mcp__ict_evidence"]' in joined
    assert "get_image" not in next(
        v for v in command if v.startswith("mcp_servers.ict_evidence.enabled_tools=")
    )
    assert "Code Mode cell" not in runtime.initial_prompt(job)
    job["evidence_transport"] = "unknown"
    with pytest.raises(ValueError):
        runtime.prepare_command(
            job,
            runtime.RunnerConfig(tmp_path / "home", tmp_path / "runs", knowledge_delivery=POLICY),
            tmp_path / "bad",
        )


def test_batch_transport_is_explicit_in_frozen_job_profile_and_sdk_allowlist(tmp_path):
    from pa_agent.ict_bot.study import inspect_input
    from tests.unit.test_ict_study import study_input

    _, packet, knowledge, _ = make_job(tmp_path)
    job = runtime.freeze_job(
        tmp_path / "batch-frozen",
        job_id="batches",
        packet=packet,
        knowledge=knowledge,
        source_root=tmp_path / "absent",
        previous=None,
        simulation=None,
        knowledge_delivery=POLICY,
        evidence_transport="direct_mcp_batches_v1",
    )
    assert (
        runtime.open_job(tmp_path / "batch-frozen")["evidence_transport"] == "direct_mcp_batches_v1"
    )
    assert "get_resource_pages" in runtime.initial_prompt(job)
    command, _ = runtime.prepare_command(
        job,
        runtime.RunnerConfig(
            tmp_path / "home",
            tmp_path / "runs",
            knowledge_delivery=POLICY,
            evidence_transport="direct_mcp_batches_v1",
        ),
        tmp_path / "workspace",
    )
    allowed = next(v for v in command if v.startswith("mcp_servers.ict_evidence.enabled_tools="))
    assert (
        "get_knowledge_pages" in allowed
        and "get_resource_pages" in allowed
        and "get_image" not in allowed
    )
    assert "output_token_limit=65000" in " ".join(command)
    knowledge["catalog"].update(case_assignments=[], claim_links=[])
    scopes = {
        inspect_input(
            study_input(),
            state_path=tmp_path / f"{i}.sqlite",
            knowledge_bundle=knowledge,
            knowledge_delivery=POLICY,
            evidence_transport=transport,
        )["scope"]
        for i, transport in enumerate(
            ("code_mode_pages_v1", "direct_mcp_pages_v1", "direct_mcp_batches_v1")
        )
    }
    assert len(scopes) == 3


def test_direct_transport_is_frozen_and_rejected_outside_layered_policy(tmp_path):
    packet, knowledge, _ = inputs()
    knowledge["reference_knowledge"] = knowledge["knowledge"] | {
        "full_cases": [],
        "ambiguity_decisions": [],
        "reading_update_provenance": [],
    }
    job = runtime.freeze_job(
        tmp_path / "frozen-direct",
        job_id="direct",
        packet=packet,
        knowledge=knowledge,
        source_root=tmp_path / "absent",
        previous=None,
        simulation=None,
        knowledge_delivery=POLICY,
        evidence_transport="direct_mcp_pages_v1",
    )
    assert job["evidence_transport"] == "direct_mcp_pages_v1"
    assert (
        runtime.open_job(tmp_path / "frozen-direct")["evidence_transport"] == "direct_mcp_pages_v1"
    )
    with pytest.raises(ValueError):
        runtime.RunnerConfig(
            tmp_path / "home", tmp_path / "runs", evidence_transport="direct_mcp_pages_v1"
        )


def test_large_price_packet_uses_lossless_table_pages_and_original_receipt_identity(tmp_path):
    from pa_agent.ict_bot.compact import expand_value
    from pa_agent.ict_bot.paging import rebuild_value
    from tests.unit.test_ict_snapshot import candle, packet

    _, _, knowledge, _ = make_job(tmp_path)
    value = packet(
        [candle(age=i) for i in range(30)], required_windows={"US100-USDT-SWAP": {"5m": 30}}
    )
    job = runtime.freeze_job(
        tmp_path / "table-job",
        job_id="table-job",
        packet=value,
        knowledge=knowledge,
        source_root=tmp_path / "absent",
        previous=None,
        simulation=None,
        knowledge_delivery=POLICY,
    )
    g = runtime.Gateway(job, audit_path=tmp_path / "table-audit.json")
    resource = next(r for r in g.manifest()["resources"] if r["group"] == "price_packet")
    pages = [g.resource_page(resource["id"], i) for i in range(resource["pages"])]
    assert pages[0]["transport_encoding"] == "ict_record_table_v1"
    assert expand_value(rebuild_value(pages)) == value.to_dict()
    assert all(p["original_resource_sha256"] == resource["sha256"] for p in pages)


def test_layered_keeps_full_source_index_available_without_making_titles_mandatory(tmp_path):
    job, _, knowledge, _ = make_job(tmp_path)
    index = next(row for row in job["resources"] if row["group"] == "source_reference_index")
    assert index["mandatory"] is False
    assert [r["id"] for r in index["content"]] == [
        r["id"] for r in knowledge["reference_knowledge"]["effective_units"]
    ]
    foundation = next(row for row in job["resources"] if row["group"] == "foundation")
    assert (
        foundation["content"]["full_concepts"] == knowledge["reference_knowledge"]["full_concepts"]
    )


def test_different_source_closures_and_duplicate_pages_do_not_fill_missing_pages(tmp_path):
    import copy

    job, _, _, _ = make_job(tmp_path)
    unit = job["reference_bank"]["effective_units"][0]
    unit["body"] = "完整来源条件与反证" * 2000
    job["reference_bank"]["effective_units"].append(copy.deepcopy(unit) | {"id": "unit-b"})
    g = runtime.Gateway(job, audit_path=tmp_path / "audit.json")
    a = g.knowledge_page(["unit-a"], [], 0)
    b = g.knowledge_page(["unit-b"], [], 0)
    assert a["page_count"] == b["page_count"] and a["value_sha256"] != b["value_sha256"]
    for i in range(1, b["page_count"]):
        g.knowledge_page(["unit-b"], [], i)
    g.knowledge_page(["unit-a"], [], 0)
    permissions = runtime.read_permissions(
        job, json.loads((tmp_path / "audit.json").read_text())["events"]
    )
    assert permissions["read_unit_ids"] == ["unit-b"]


def test_runner_accepts_layered_complete_receipts_and_preserves_source_permissions(tmp_path):
    import subprocess
    from pathlib import Path

    job, _, _, draft = make_job(tmp_path)

    def process(command, **kwargs):
        root = Path(kwargs["cwd"])
        g = runtime.Gateway(job, audit_path=root / "audit.json")
        for row in g.manifest()["resources"]:
            for index in range(row["pages"]):
                g.resource_page(row["id"], index)
        first = g.knowledge_page(["unit-a"], [], 0)
        for index in range(1, first["page_count"]):
            g.knowledge_page(["unit-a"], [], index)
        (root / "output.json").write_text(json.dumps({"result": draft}))
        return subprocess.CompletedProcess(
            command,
            0,
            json.dumps(
                {"type": "turn.completed", "usage": {"input_tokens": 100, "output_tokens": 20}}
            ),
            "",
        )

    result = runtime.run_codex(
        job,
        runtime.RunnerConfig(tmp_path / "home", tmp_path / "runs", knowledge_delivery=POLICY),
        process_runner=process,
        now_ms=lambda: BASE + 2000,
    )
    assert result["status"] == "completed"
    assert result["read_unit_ids"] == ["unit-a"]
    assert result["usage"]["total_tokens"] == 120
    assert result["cost"] is None


def make_job(tmp_path):
    packet, knowledge, draft = inputs()
    knowledge["reference_knowledge"] = knowledge["knowledge"] | {
        "full_cases": [],
        "ambiguity_decisions": [],
        "reading_update_provenance": [],
    }
    for row in knowledge["reference_knowledge"]["claim_boundaries"]:
        row["affected_unit_ids"] = ["unit-a"]
    job = runtime.freeze_job(
        tmp_path / "job",
        job_id="job-a",
        packet=packet,
        knowledge=knowledge,
        source_root=tmp_path / "absent",
        previous=None,
        simulation=None,
        knowledge_delivery=POLICY,
    )
    return job, packet, knowledge, draft


def test_layered_is_no_image_and_requires_complete_page_set_for_every_mandatory_resource(tmp_path):
    job, _, _, _ = make_job(tmp_path)
    g = runtime.Gateway(job, audit_path=tmp_path / "audit.json")
    manifest = g.manifest()
    assert not job["images"] and all(row["pages"] >= 1 for row in manifest["resources"])
    for row in manifest["resources"]:
        g.resource_page(row["id"], 0)
    # Fixture resources fit in a page; an unread required record still fails.
    g.verify_complete()
    with pytest.raises(ValueError):
        g.image("anything")
    assert "get_resource_page" in runtime.initial_prompt(job)
    assert "get_image" not in runtime.initial_prompt(job)
    assert "get_resources" not in job["instructions"]
    assert "get_knowledge_page" in job["instructions"]


def test_optional_unit_references_not_authorized_just_because_in_old_baseline(tmp_path):
    _, packet, knowledge, draft = make_job(tmp_path)
    draft["references"]["knowledge_ids"] = ["unit-a"]
    with pytest.raises(ValueError, match="reference"):
        validate_decision(
            draft,
            job_id="job-a",
            packet=packet,
            knowledge=knowledge,
            delivered_at_ms=BASE + 2000,
            knowledge_delivery=POLICY,
        )


def test_source_page_partial_reads_do_not_grant_reference_permissions(tmp_path):
    job, _, _, _ = make_job(tmp_path)
    job["reference_bank"]["effective_units"][0]["body"] = "完整前提与反证" * 2000
    g = runtime.Gateway(job, audit_path=tmp_path / "audit.json")
    page = g.knowledge_page(["unit-a"], [], 0)
    assert page["page_count"] > 1
    audit = json.loads((tmp_path / "audit.json").read_text())
    assert runtime.read_permissions(job, audit["events"])["read_unit_ids"] == []
    for i in range(1, page["page_count"]):
        g.knowledge_page(["unit-a"], [], i)
    audit = json.loads((tmp_path / "audit.json").read_text())
    assert runtime.read_permissions(job, audit["events"])["read_unit_ids"] == ["unit-a"]


def test_missing_mandatory_page_and_legacy_full_reads_cannot_bypass_paging(tmp_path):
    job, _, _, _ = make_job(tmp_path)
    row = job["resources"][0]
    row["content"] = {"long": "条件与反证" * 4000}
    row["sha256"] = runtime.sha(runtime.encoded(row["content"]))
    g = runtime.Gateway(job, audit_path=tmp_path / "audit.json")
    m = g.manifest()
    for entry in m["resources"]:
        for i in range(entry["pages"]):
            if entry["id"] == row["id"] and i == entry["pages"] - 1:
                continue
            g.resource_page(entry["id"], i)
    with pytest.raises(ValueError, match="mandatory"):
        g.verify_complete()
    with pytest.raises(ValueError, match="page"):
        g.resource(row["id"])
    with pytest.raises(ValueError, match="page"):
        g.knowledge(["unit-a"], [])
    g.resource_page(row["id"], m["resources"][0]["pages"] - 1)
    g.verify_complete()


def test_official_sdk_preserves_exact_pages_and_permission_tool_allowlist(tmp_path, monkeypatch):
    import asyncio

    from mcp.server import MCPServer

    from pa_agent.ict_bot.paging import rebuild_value

    job, _, _, _ = make_job(tmp_path)
    servers = []
    monkeypatch.setattr(MCPServer, "run", lambda self, **kwargs: servers.append(self))
    runtime.serve(job, tmp_path / "audit.json")
    original = job["resources"][0]
    result = asyncio.run(
        servers[0].call_tool("get_resource_page", {"resource_id": original["id"], "page_index": 0})
    ).model_dump(by_alias=True)
    assert not result["isError"]
    page = result.get("structuredContent") or json.loads(
        next(r["text"] for r in result["content"] if r["type"] == "text")
    )
    assert rebuild_value([page]) == original["content"]
    command, _ = runtime.prepare_command(
        job,
        runtime.RunnerConfig(tmp_path / "home", tmp_path / "runs", knowledge_delivery=POLICY),
        tmp_path / "workspace",
    )
    allowed = next(v for v in command if v.startswith("mcp_servers.ict_evidence.enabled_tools="))
    assert (
        "get_resource_page" in allowed
        and "get_knowledge_page" in allowed
        and "get_image" not in allowed
        and "get_resources" not in allowed
    )

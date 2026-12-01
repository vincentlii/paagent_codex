import json

import pytest

from pa_agent.ict_bot import runtime
from tests.unit.test_ict_decision import inputs


def job(tmp_path):
    packet, knowledge, _ = inputs()
    knowledge["knowledge"]["frames"] = [
        {"id": "not-loaded", "sha256": "a" * 64, "library_path": "missing.jpg"}
    ]
    knowledge["knowledge"]["extra_evidence_files"] = ["missing.png"]
    return runtime.freeze_job(
        tmp_path / "job",
        job_id="no-chart",
        packet=packet,
        knowledge=knowledge,
        source_root=tmp_path / "absent",
        previous=None,
        simulation=None,
        knowledge_delivery="no_chart_research_v1",
    )


def test_no_chart_freezes_full_text_and_zero_pixels_without_reading_image_files(tmp_path):
    frozen = job(tmp_path)
    assert frozen["images"] == []
    assert "get_image" not in runtime.initial_prompt(frozen)
    assert "get_measurements" in runtime.initial_prompt(frozen)
    assert "no-chart task" in frozen["instructions"]
    assert any(row["group"] == "no_chart_contract" for row in frozen["resources"])
    gateway = runtime.Gateway(frozen, audit_path=tmp_path / "audit.json")
    gateway.manifest()
    for row in frozen["resources"]:
        gateway.resource(row["id"])
    gateway.verify_complete()
    with pytest.raises(ValueError, match="no-chart"):
        gateway.image("not-loaded")


def test_no_chart_command_exposes_measurements_and_no_image_permission(tmp_path):
    frozen = job(tmp_path)
    command, _ = runtime.prepare_command(
        frozen,
        runtime.RunnerConfig(
            tmp_path / "home", tmp_path / "runs", knowledge_delivery="no_chart_research_v1"
        ),
        tmp_path / "run",
    )
    enabled = next(
        row for row in command if row.startswith("mcp_servers.ict_evidence.enabled_tools=")
    )
    assert "get_measurements" in enabled and "get_image" not in enabled


def test_measurements_are_packet_bound_audited_and_do_not_replace_mandatory_read(tmp_path):
    frozen = job(tmp_path)
    gateway = runtime.Gateway(frozen, audit_path=tmp_path / "audit.json")
    packet = next(row["content"] for row in frozen["resources"] if row["group"] == "price_packet")
    facts = sorted(packet["facts"], key=lambda row: row["open_ms"])
    result = gateway.measurements([facts[-1]["fact_id"]], "101")
    assert result["packet_digest"] == frozen["packet_digest"]
    audit = json.loads((tmp_path / "audit.json").read_text())
    assert audit["events"][0]["kind"] == "measurement"
    with pytest.raises(ValueError, match="mandatory"):
        gateway.verify_complete()
    with pytest.raises(ValueError, match="outside"):
        gateway.measurements(["not-authorized"])


def test_sdk_no_chart_measurement_returns_structured_facts(tmp_path, monkeypatch):
    import asyncio

    from mcp.server import MCPServer

    frozen = job(tmp_path)
    packet = next(row["content"] for row in frozen["resources"] if row["group"] == "price_packet")
    servers = []
    monkeypatch.setattr(MCPServer, "run", lambda self, **kwargs: servers.append(self))
    runtime.serve(frozen, tmp_path / "audit.json")
    result = asyncio.run(
        servers[0].call_tool(
            "get_measurements", {"fact_ids": [packet["facts"][0]["fact_id"]], "level": None}
        )
    )
    value = result.model_dump(by_alias=True)
    assert value["isError"] is False
    reading = value.get("structuredContent") or json.loads(
        next(row["text"] for row in value["content"] if row["type"] == "text")
    )
    assert reading["packet_digest"] == frozen["packet_digest"]
    assert all(row.type != "image" for row in result.content)
    relation = asyncio.run(
        servers[0].call_tool(
            "get_window_relation",
            {
                "left_fact_ids": [packet["facts"][0]["fact_id"]],
                "right_fact_ids": [packet["facts"][0]["fact_id"]],
            },
        )
    ).model_dump(by_alias=True)
    assert relation["isError"] is False
    reading = relation.get("structuredContent") or json.loads(
        next(row["text"] for row in relation["content"] if row["type"] == "text")
    )
    assert reading["same_time_range"] is True
    assert reading["packet_digest"] == frozen["packet_digest"]

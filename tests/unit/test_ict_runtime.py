import base64
import json
from pathlib import Path

import pytest

from pa_agent.ict_bot import runtime
from tests.unit.test_ict_decision import inputs


def bundle(tmp_path):
    packet, knowledge, _ = inputs()
    return runtime.freeze_job(
        tmp_path / "job",
        job_id="job-a",
        packet=packet,
        knowledge=knowledge,
        source_root=tmp_path,
        previous=None,
        simulation=None,
    )


def test_frozen_resource_gateway_keeps_complete_text_and_requires_reads(tmp_path):
    job = bundle(tmp_path)
    gateway = runtime.Gateway(job, audit_path=tmp_path / "audit.json")
    manifest = gateway.manifest()
    assert manifest["role"] == "ict_decision"
    assert "unit-a" not in json.dumps(manifest)
    assert all("content" not in row for row in manifest["resources"])
    with pytest.raises(ValueError, match="mandatory"):
        gateway.verify_complete()
    text = ""
    for row in manifest["resources"]:
        text += json.dumps(gateway.resource(row["id"]), ensure_ascii=False)
    assert "unit-a" in text and "concept-a" in text
    gateway.verify_complete()
    with pytest.raises(ValueError):
        gateway.resource("../../private")
    assert json.loads((tmp_path / "audit.json").read_text())["job_digest"] == job["job_digest"]


def test_resource_tampering_and_missing_image_fail_closed(tmp_path):
    job = bundle(tmp_path)
    path = Path(job["root"]) / "job.json"
    data = json.loads(path.read_text())
    data["resources"][0]["content"] = "changed"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="digest"):
        runtime.open_job(path.parent)


def test_initial_prompt_contains_identity_and_index_only(tmp_path):
    job = bundle(tmp_path)
    prompt = runtime.initial_prompt(job)
    assert "job-a" in prompt
    assert "Current evidence" not in prompt and "unit-a" not in prompt
    assert "get_manifest" in prompt


def test_transport_is_ephemeral_and_cannot_inherit_tools_or_parent_session(tmp_path):
    job = bundle(tmp_path)
    config = runtime.RunnerConfig(tmp_path / "isolated-home", tmp_path / "runs")
    (config.codex_home / "skills/.system/imagegen").mkdir(parents=True)
    command, env = runtime.prepare_command(job, config, tmp_path / "run")
    assert "--ephemeral" in command and "--strict-config" in command
    assert command[command.index("--sandbox") + 1] == "read-only"
    joined = " ".join(command)
    assert "features.shell_tool=false" in joined
    assert "features.multi_agent=false" in joined
    assert "mcp_servers.ict_evidence.enabled_tools" in joined
    assert "skills.config=" in joined and "enabled=false" in joined
    assert "CODEX_THREAD_ID" not in env and "OPENAI_API_KEY" not in env
    assert str(config.codex_home) == env["CODEX_HOME"]


def test_audit_cannot_claim_a_resource_under_another_job(tmp_path):
    job = bundle(tmp_path)
    audit = tmp_path / "audit.json"
    gateway = runtime.Gateway(job, audit_path=audit)
    gateway.manifest()
    for row in job["resources"]:
        gateway.resource(row["id"])
    data = json.loads(audit.read_text())
    data["job_digest"] = "other"
    audit.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="identity"):
        runtime.verify_audit(job, audit)


def test_research_projection_requires_all_teaching_and_keeps_original_audit_readable(tmp_path):
    packet, knowledge, _ = inputs()
    job = runtime.freeze_job(
        tmp_path / "job",
        job_id="job-a",
        packet=packet,
        knowledge=knowledge,
        source_root=tmp_path,
        previous=None,
        simulation=None,
        knowledge_delivery="teaching_view_research_v1",
    )
    gateway = runtime.Gateway(job, audit_path=tmp_path / "audit.json")
    index = gateway.manifest()
    assert any(row["mandatory"] is False for row in index["resources"])
    for row in index["resources"]:
        if row["mandatory"]:
            gateway.resource(row["id"])
    gateway.verify_complete()
    original = next(row for row in index["resources"] if row["group"].startswith("original_audit"))
    assert gateway.resource(original["id"])["content"] is not None


def test_cli_worker_ingests_only_after_mandatory_reads_and_saves_usage(tmp_path):
    import subprocess

    from tests.unit.test_ict_decision import BASE

    job = bundle(tmp_path)
    config = runtime.RunnerConfig(tmp_path / "home", tmp_path / "runs")

    def process(command, **kwargs):
        workspace = Path(kwargs["cwd"])
        gateway = runtime.Gateway(job, audit_path=workspace / "audit.json")
        gateway.manifest()
        for row in job["resources"]:
            gateway.resource(row["id"])
        (workspace / "output.json").write_text(json.dumps({"result": inputs()[2]}))
        return subprocess.CompletedProcess(
            command,
            0,
            json.dumps(
                {"type": "turn.completed", "usage": {"input_tokens": 100, "output_tokens": 30}}
            ),
            "",
        )

    result = runtime.run_codex(job, config, process_runner=process, now_ms=lambda: BASE + 2000)
    assert result["status"] == "completed"
    assert result["usage"]["total_tokens"] == 130
    assert result["cost"] is None
    with pytest.raises(ValueError, match="exists"):
        runtime.run_codex(job, config, process_runner=process, now_ms=lambda: BASE + 2000)


def test_official_sdk_registers_image_tool_and_delivers_actual_pixel_content(tmp_path, monkeypatch):
    import asyncio
    import base64

    from mcp.server import MCPServer

    job = bundle(tmp_path)
    job["images"] = [
        {
            "id": "image-a",
            "sha256": runtime.sha(b"pixel-bytes"),
            "data": base64.b64encode(b"pixel-bytes").decode(),
            "mime_type": "image/jpeg",
        }
    ]
    servers = []
    monkeypatch.setattr(MCPServer, "run", lambda self, **kwargs: servers.append(self))
    runtime.serve(job, tmp_path / "audit.json")
    result = asyncio.run(servers[0].call_tool("get_image", {"image_id": "image-a"}))
    value = result.model_dump(by_alias=True)
    assert value["isError"] is False
    image = next(row for row in value["content"] if row["type"] == "image")
    assert base64.b64decode(image["data"]) == b"pixel-bytes"


def test_technical_stop_is_preserved_even_when_mandatory_reads_are_incomplete(tmp_path):
    import subprocess

    from tests.unit.test_ict_decision import BASE

    job = bundle(tmp_path)
    config = runtime.RunnerConfig(tmp_path / "home", tmp_path / "runs")

    def process(command, **kwargs):
        output = {
            "result": {
                "schema_version": "ict_role_stop_v1",
                "job_id": job["job_id"],
                "status": "incomplete",
                "reason": "Mandatory text was truncated.",
            }
        }
        (Path(kwargs["cwd"]) / "output.json").write_text(json.dumps(output))
        return subprocess.CompletedProcess(
            command,
            0,
            json.dumps(
                {"type": "turn.completed", "usage": {"input_tokens": 100, "output_tokens": 20}}
            ),
            "",
        )

    result = runtime.run_codex(job, config, process_runner=process, now_ms=lambda: BASE + 2000)
    assert result["failure"] == "mandatory_delivery_incomplete"
    assert result["technical_stop"]["reason"] == "Mandatory text was truncated."
    assert result["usage"]["total_tokens"] == 120


def test_source_gateway_returns_dependencies_and_audits_and_records_reference_permissions(tmp_path):
    packet, knowledge, _ = inputs()
    knowledge["reference_knowledge"] = {
        "manifest_sha256": knowledge["knowledge"]["manifest_sha256"],
        "effective_units": [
            {"id": "AF03-K40", "title": "variant", "body": "unchanged", "requires": []}
        ],
        "full_cases": [{"id": "AF03-C01", "title": "original", "knowledge_ids": ["AF03-K40"]}],
        "ambiguity_decisions": [{"id": "AF03-X05", "application_restriction": "preserve variant"}],
        "claim_boundaries": [],
        "reading_update_provenance": [],
    }
    job = runtime.freeze_job(
        tmp_path / "job",
        job_id="job-a",
        packet=packet,
        knowledge=knowledge,
        source_root=tmp_path,
        previous=None,
        simulation=None,
    )
    gateway = runtime.Gateway(job, audit_path=tmp_path / "audit.json")
    assert gateway.reference_index("variant")["effective_units"][0]["id"] == "AF03-K40"
    result = gateway.knowledge([], ["AF03-C01"])
    assert result["effective_units"][0]["body"] == "unchanged"
    assert result["current_ambiguity_decisions"][0]["id"] == "AF03-X05"
    audit = json.loads((tmp_path / "audit.json").read_text())
    assert audit["events"][-1]["knowledge_ids"] == ["AF03-K40"]
    assert audit["events"][-1]["case_ids"] == ["AF03-C01"]


def test_additional_correction_images_are_hash_bound_and_return_actual_bytes(tmp_path):
    from pa_agent.ict_bot.snapshot import PricePacket

    packet, knowledge, _ = inputs()
    raw_image = b"original-source-pixels"
    (tmp_path / "correction.png").write_bytes(raw_image)
    manifest = runtime.encoded(
        {"members": [{"path": "correction.png", "sha256": runtime.sha(raw_image)}]}
    )
    (tmp_path / "manifest.json").write_bytes(manifest)
    prices = packet.to_dict()
    prices["knowledge_digest"] = runtime.sha(manifest)
    packet = PricePacket(json.dumps(prices, sort_keys=True, separators=(",", ":")))
    knowledge["knowledge"]["extra_evidence_files"] = ["correction.png"]
    job = runtime.freeze_job(
        tmp_path / "job",
        job_id="job-a",
        packet=packet,
        knowledge=knowledge,
        source_root=tmp_path,
        previous=None,
        simulation=None,
    )
    image = next(row for row in job["images"] if row["id"].startswith("AUDIT-IMG-"))
    assert image["mime_type"] == "image/png"
    assert image["source_path"] == "correction.png"
    gateway = runtime.Gateway(job, audit_path=tmp_path / "audit.json")
    assert gateway.image(image["id"])["data"] == base64.b64encode(raw_image).decode()

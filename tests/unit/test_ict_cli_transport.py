"""New playbook CLI uses frozen read-only evidence, never the retired route."""

import json
import subprocess
from pathlib import Path

import pytest

from pa_agent.ict_bot.playbook.cli_transport import (
    CliTransport,
    Gateway,
    cli_dialogue,
    transport_for,
)
from pa_agent.ict_bot.playbook.compact import PROTOCOL
from pa_agent.ict_bot.playbook.model import Batch, request_for
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ
from pa_agent.ict_bot.playbook.runner import MODEL_CONTRACT, brief, digest
from tests.unit.test_ict_reasoning import batch_values


def setup(tmp_path):
    binary = tmp_path / "codex.exe"
    binary.write_bytes(b"offline-engineering-executable-not-run")
    home = tmp_path / "isolated-home"
    home.mkdir()
    (home / "auth.json").write_text("engineering placeholder; never read", encoding="utf-8")
    import hashlib

    transport = {
        "kind": "codex_cli_v1",
        "binary": str(binary),
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "codex_home": str(home),
        "output_limit": "reported_only",
        "login_method": "chatgpt",
    }
    batch = Batch.model_validate(
        batch_values()
        | {
            "protocol": PROTOCOL,
            "transport": transport,
            "reasoning_effort": "xhigh",
            "max_input_bytes": 100000,
        }
    )
    frozen = brief([], XYZ, MINUTE, [[0, 3 * MINUTE]], "engineering")
    packet = {
        "brief": frozen,
        "teaching": "完整工程知识,不允许摘要替代。" * 120,
        "wake": "opening",
        "deadline": MINUTE + 20000,
        "contract": MODEL_CONTRACT,
    }
    return batch, packet, request_for(batch, packet)


def fake_process(mode="success", calls=None):
    def run(command, **kwargs):
        job = Path(kwargs["cwd"])
        if calls is not None:
            calls.append((command, kwargs))
        binding = json.loads((job / "input.json").read_bytes())
        gateway = Gateway(binding, job / "audit.json")
        events = []
        if mode != "unread":
            value = gateway.context(binding["request_sha256"])
            assert value["input"] == binding["request"]["input"]
            assert value["instructions"] == binding["request"]["instructions"]
            if mode != "mcp_missing":
                delivered = value if mode != "mcp_truncated" else value | {"input": "truncated"}
                events.append(
                    {
                        "type": "item.completed",
                        "item": {
                            "id": "tool-0",
                            "type": "mcp_tool_call",
                            "server": "ict_playbook",
                            "tool": "get_context",
                            "arguments": {"request_sha256": binding["request_sha256"]},
                            "status": "failed" if mode == "mcp_failed" else "completed",
                            "error": None,
                            "result": {
                                "content": [{"type": "text", "text": json.dumps(delivered)}],
                                "structured_content": delivered,
                            },
                        },
                    }
                )
            if mode == "audit_missing_errors":
                gateway.audit.pop("errors")
                gateway.persist()
        if mode == "tool_error":
            with pytest.raises(ValueError):
                gateway.facts("read_facts", {"snapshot": "wrong", "market": XYZ[0], "ids": ["F1"]})
        raw = {
            "snapshot": binding["brief"]["snapshot"],
            "mode": "no_trade",
            "thesis": "offline fixture",
            "refs": [],
            "expires": binding["brief"]["asof"] + MINUTE,
        }
        payload = json.loads(binding["request"]["input"])
        if "management" in payload:
            raw = {key: payload["management"][key] for key in ("position", "revision")}
            raw["snapshot"] = binding["brief"]["snapshot"]
            raw |= {
                "action": "hold",
                "stop": None,
                "refs": [],
                "rationale": "offline management fixture",
            }
        if "permitted_dates" in payload:
            raw = {"guessed_date": None, "rationale": "offline probe fixture"}
        if binding["request"]["text"]["format"]["name"] == "ict_process_assessment":
            assert "first_decision" in payload and "postmortem" not in payload
            raw = {
                "evidence": "supported",
                "application": "sound",
                "revision": "not_applicable",
                "rationale": "offline process fixture",
            }
        (job / "output.json").write_text(json.dumps(raw), encoding="utf-8")
        usage = {"input_tokens": 300, "cached_input_tokens": 100, "output_tokens": 30}
        if mode == "over_output":
            usage["output_tokens"] = 129
        if mode == "unknown_usage":
            usage.pop("output_tokens")
        if mode == "zero_usage":
            usage = dict.fromkeys(usage, 0)
        events.append({"type": "turn.completed", "usage": usage})
        stdout = "\n".join(json.dumps(row) for row in events) + "\n"
        if mode == "timeout":
            raise subprocess.TimeoutExpired(command, 1, output=stdout, stderr="offline timeout")
        if mode == "exit_failure":
            return subprocess.CompletedProcess(command, 1, stdout, "offline error")
        return subprocess.CompletedProcess(command, 0, stdout, "")

    return run


def invoke(tmp_path, *, mode="success", calls=None):
    batch, packet, request = setup(tmp_path)
    result = cli_dialogue(
        batch,
        packet,
        request,
        workspace=tmp_path / "job",
        deadline=packet["deadline"],
        now=lambda: MINUTE + 1,
        process_runner=fake_process(mode, calls),
    )
    return batch, packet, request, result


def test_full_context_usage_and_isolation(tmp_path, monkeypatch):
    monkeypatch.setenv("ICT_PLAYBOOK_OPENAI_API_KEY", "secret-must-not-leak")
    monkeypatch.setenv("ICT_SIGNER_PRIVATE_KEY", "secret-must-not-leak")
    calls = []
    batch, packet, request, result = invoke(tmp_path, calls=calls)
    assert result.failure is None and result.raw["mode"] == "no_trade"
    assert result.usage == {"input_tokens": 300, "output_tokens": 30, "total_tokens": 330}
    assert result.audit["cache"]["cached_input_tokens"] == 100
    assert result.audit["request_sha256"] == digest(request)
    command, kwargs = calls[0]
    assert "--ephemeral" in command and "--ignore-user-config" in command
    assert "--ignore-rules" in command and command[command.index("--sandbox") + 1] == "read-only"
    assert "--model" in command and batch.model in command
    assert 'cli_auth_credentials_store="file"' in command
    assert "project_root_markers=[]" in command
    assert not any("API_KEY" in key or "SIGNER" in key for key in kwargs["env"])
    prompt = command[command.index("exec") + 1]
    assert packet["teaching"] not in prompt and "get_context" in prompt
    assert json.loads((tmp_path / "job" / "input.json").read_bytes())["request"] == request
    with pytest.raises(FileExistsError):
        cli_dialogue(
            batch,
            packet,
            request,
            workspace=tmp_path / "job",
            deadline=packet["deadline"],
            now=lambda: MINUTE,
        )


@pytest.mark.parametrize(
    "mode,reason",
    [
        ("unread", "cli_evidence_incomplete"),
        ("tool_error", "cli_evidence_incomplete"),
        ("unknown_usage", "usage_unavailable"),
        ("zero_usage", "usage_unavailable"),
        ("mcp_failed", "cli_evidence_incomplete"),
        ("mcp_missing", "cli_evidence_incomplete"),
        ("mcp_truncated", "cli_evidence_incomplete"),
        ("audit_missing_errors", "cli_evidence_incomplete"),
        ("timeout", "cli_timeout_outcome_unknown"),
        ("exit_failure", "cli_process_failed"),
    ],
)
def test_failure_preserved_without_retry_or_fallback(tmp_path, mode, reason):
    calls = []
    *_, result = invoke(tmp_path, mode=mode, calls=calls)
    assert result.raw is None and result.failure == reason and len(calls) == 1
    assert (tmp_path / "job" / "stdout.jsonl").is_file()


def test_output_limit_is_reported_not_decoder_cap(tmp_path):
    *_, result = invoke(tmp_path, mode="over_output")
    assert result.raw is not None and result.admission_failure == "reported_output_token_limit"
    assert result.audit["output_limit"] == "reported_only"


def test_binary_tamper_and_unversioned_home_refuse_before_process(tmp_path):
    batch, packet, request = setup(tmp_path)
    Path(batch.transport.binary).write_bytes(b"changed")
    calls = []
    result = cli_dialogue(
        batch,
        packet,
        request,
        workspace=tmp_path / "job",
        deadline=packet["deadline"],
        now=lambda: MINUTE,
        process_runner=fake_process(calls=calls),
    )
    assert result.failure == "cli_preflight_failed" and not calls
    (Path(batch.transport.codex_home) / "AGENTS.md").write_text("outside rules", encoding="utf-8")
    with pytest.raises(ValueError):
        batch.transport.ready()


def test_legacy_identity_omits_transport_and_cli_requires_explicit_bounds():
    values = batch_values()
    assert Batch.model_validate(values).model_dump() == values
    assert transport_for({}) is None
    with pytest.raises(ValueError):
        CliTransport.model_validate({"kind": "codex_cli_v1"})


def test_linked_cli_credentials_are_refused_before_start(tmp_path, monkeypatch):
    from types import SimpleNamespace

    batch, packet, request = setup(tmp_path)
    auth = Path(batch.transport.codex_home, "auth.json")
    original_stat = Path.stat

    def report_link(path, *args, **kwargs):
        info = original_stat(path, *args, **kwargs)
        # A duplicate link must fail before Codex could follow it. No fixture
        # requires permission to create NTFS hard links.
        return SimpleNamespace(st_mode=info.st_mode, st_nlink=2) if path == auth else info

    monkeypatch.setattr(Path, "stat", report_link)
    calls = []
    result = cli_dialogue(
        batch,
        packet,
        request,
        workspace=tmp_path / "job",
        deadline=packet["deadline"],
        now=lambda: MINUTE,
        process_runner=fake_process(calls=calls),
    )
    assert result.failure == "cli_preflight_failed" and not calls


def test_context_digest_and_gateway_failure_are_durable(tmp_path):
    _batch, packet, request = setup(tmp_path)
    binding = {"request": request, "request_sha256": digest(request), "brief": packet["brief"]}
    gateway = Gateway(binding, tmp_path / "audit.json")
    with pytest.raises(ValueError):
        gateway.context("0" * 64)
    audit = json.loads((tmp_path / "audit.json").read_bytes())
    assert audit["errors"] and audit["context_reads"] == 0
    with pytest.raises(ValueError):
        Gateway(binding | {"request_sha256": "0" * 64}, tmp_path / "other.json")


def test_actual_mcp_sdk_only_exposes_frozen_read_tools_and_audits_validation(tmp_path):
    import asyncio

    from pa_agent.ict_bot.playbook.cli_transport import create_server

    _batch, packet, request = setup(tmp_path)
    binding = {"request": request, "request_sha256": digest(request), "brief": packet["brief"]}
    server, gateway = create_server(binding, tmp_path / "sdk.json")

    async def check():
        tools = await server.list_tools()
        assert {tool.name for tool in tools} == {"get_context", "read_facts", "list_facts"}
        result = await server.call_tool("get_context", {"request_sha256": digest(request)})
        assert result is not None and gateway.audit["context_reads"] == 1
        with pytest.raises(Exception, match="playbook_evidence_call_rejected"):
            await server.call_tool("get_context", {"request_sha256": 42})
        with pytest.raises(Exception, match="playbook_evidence_call_rejected"):
            await server.call_tool("read_live_account", {})
        with pytest.raises(Exception, match="playbook_evidence_call_rejected"):
            await server.call_tool(
                "get_context", {"request_sha256": digest(request), "extra": "forbidden"}
            )
        assert len(gateway.audit["errors"]) == 3

    asyncio.run(check())


def test_transport_changes_strategy_identity_and_replay_mismatch_refuses(tmp_path):
    from types import SimpleNamespace

    from pa_agent.ict_bot.playbook.diagnostics import DiagnosticPlan, Diagnostics
    from pa_agent.ict_bot.playbook.model import runtime_identity
    from pa_agent.ict_bot.playbook.releases import fingerprint
    from pa_agent.ict_bot.playbook.replay_model import ReplayBatch, ReplayModel
    from pa_agent.ict_bot.research_batch import state_identity

    batch, _, _ = setup(tmp_path)
    profile = {"model_batch": {"model": "fixture"}}
    assert fingerprint(profile) != fingerprint(
        {"model_batch": profile["model_batch"] | {"transport": batch.transport.model_dump()}}
    )
    study = SimpleNamespace(
        replay_split="development", cohort="a" * 64, profile={"model": "fixture"}
    )
    values = {
        key: value
        for key, value in batch.model_dump().items()
        if key
        not in (
            "protocol",
            "state_sha256",
            "budget_root_sha256",
            "profile_sha256",
            "history_sha256",
            "max_tasks",
        )
    }
    values |= {
        "cohort": study.cohort,
        "root_sha256": state_identity(tmp_path),
        "runtime_sha256": runtime_identity(),
        "case_ids": ["b" * 64],
        "max_daily_calls": 3,
        "max_daily_tokens": 10000,
        "reasoning_effort": "provider_default",
    }
    with pytest.raises(ValueError, match="frozen historical cohort"):
        ReplayModel(study, tmp_path, ReplayBatch.model_validate(values))
    with pytest.raises(ValueError, match="frozen replay cohort"):
        Diagnostics(
            study,
            tmp_path,
            DiagnosticPlan.model_validate(
                values
                | {
                    "protocol": "ict_replay_diagnostics_v1",
                    "roles": ["consistency_2", "consistency_3"],
                }
            ),
        )


def test_cli_forward_uses_original_claim_budget_and_no_api_fallback(tmp_path, monkeypatch):
    import sqlite3

    from pa_agent.agent_runtime.codex_worker import CodexCliWorker
    from pa_agent.ict_bot.playbook.model import ApprovedModel, runtime_identity
    from pa_agent.ict_bot.research_batch import state_identity
    from pa_agent.ict_bot.wake import WakePolicy, WakeStore
    from tests.unit.test_ict_playbook_p0 import fixture_release

    template, packet, _request = setup(tmp_path)
    budget, state = tmp_path / "original-budget", tmp_path / "paper"
    WakeStore(budget / "observations.sqlite", "original", WakePolicy())
    profile = {
        "teaching": "fixture",
        "model_batch": {"reasoning_effort": "xhigh", "transport": template.transport.model_dump()},
    }
    fixture_release(profile, budget)
    batch = Batch.model_validate(
        template.model_dump()
        | {
            "approved_for_execution": True,
            "state_sha256": state_identity(state),
            "budget_root_sha256": state_identity(budget),
            "profile_sha256": digest(profile),
            "runtime_sha256": runtime_identity(),
        }
    )
    calls = []
    monkeypatch.setattr(
        CodexCliWorker, "_run_owned_process", staticmethod(fake_process(calls=calls))
    )
    model = ApprovedModel(
        batch,
        state,
        budget,
        profile,
        None,
        now=lambda: MINUTE,
        send=lambda *_: pytest.fail("CLI must not fall back to API"),
    )
    packet["version"] = profile["release"]
    result = model(packet)
    assert result.raw is not None and result.failure is None
    assert model(packet).failure == "model_attempt_already_claimed" and len(calls) == 1
    with sqlite3.connect(budget / "observations.sqlite") as db:
        assert db.execute("SELECT COUNT(*) FROM ict_playbook_attempt").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM ict_wake_job").fetchone()[0] == 1
        saved = json.loads(db.execute("SELECT result FROM ict_playbook_attempt").fetchone()[0])
        assert saved["audit"]["cache"]["cached_input_tokens"] == 100


def test_api_cache_missing_stays_unknown_and_never_adds_to_total():
    from pa_agent.ict_bot.playbook.model import measured_cache, parse_response

    batch = Batch.model_validate(batch_values())
    response = {
        "status": "completed",
        "usage": {
            "input_tokens": 30,
            "output_tokens": 10,
            "total_tokens": 40,
            "input_tokens_details": {"cached_tokens": 20},
        },
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "{}"}],
            }
        ],
    }
    result = parse_response(response, batch)
    assert result.usage["total_tokens"] == 40 and result.audit["cache"]["cached_input_tokens"] == 20
    response["usage"]["input_tokens_details"]["cached_tokens"] = 31
    assert measured_cache(response) is None
    response["usage"].pop("input_tokens_details")
    assert measured_cache(response) is None
    response["usage"] = None
    assert measured_cache(response) is None


@pytest.mark.parametrize(
    "status,usage,reason",
    [
        ("completed", None, "usage_unavailable"),
        (
            "incomplete",
            {"input_tokens": 30, "output_tokens": 10, "total_tokens": 40},
            "provider_incomplete",
        ),
    ],
)
def test_failed_api_response_keeps_original_provider_record(status, usage, reason):
    from pa_agent.ict_bot.playbook.model import parse_response

    batch = Batch.model_validate(batch_values())
    response = {
        "id": "original-provider-response",
        "status": status,
        "usage": usage,
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "content": [
                    {"type": "output_text", "text": '{"thesis":"original answer stays preserved"}'}
                ],
            }
        ],
    }
    result = parse_response(response, batch)
    assert result.failure == reason and result.raw is None
    assert result.audit["response"] == response


def test_cli_replay_and_three_diagnostic_roles_share_original_first_attempts(tmp_path, monkeypatch):
    from pa_agent.agent_runtime.codex_worker import CodexCliWorker
    from pa_agent.ict_bot.playbook.diagnostics import DiagnosticPlan, Diagnostics
    from pa_agent.ict_bot.playbook.model import runtime_identity
    from pa_agent.ict_bot.playbook.replay_model import ReplayBatch, ReplayModel, comparison_lineage
    from pa_agent.ict_bot.research_batch import state_identity
    from tests.unit.test_ict_replay_management import setup_replay

    template, _, _ = setup(tmp_path)
    engineering = tmp_path / "source-engineering"
    engineering.mkdir()
    study, source, _teaching, case_id, _start, root = setup_replay(
        engineering,
        profile_options={"transport": template.transport.model_dump(), "reasoning_effort": "xhigh"},
        primary_attempt=False,
    )
    now = 1793854800000
    common = {
        "batch_id": "cli-engineering",
        "approved_for_execution": True,
        "cohort": study.cohort,
        "root_sha256": state_identity(root),
        "runtime_sha256": runtime_identity(),
        "model": "fixture",
        "reasoning_effort": "xhigh",
        "transport": template.transport.model_dump(),
        "case_ids": [case_id],
        "starts_ms": now - 1,
        "ends_ms": now + 120000,
        "max_daily_calls": 5,
        "max_daily_tokens": 10000,
        "max_input_bytes": 500000,
        "max_output_tokens": 128,
        "max_reported_tokens": 1000,
        "timeout_seconds": 30,
    }
    plan = DiagnosticPlan.model_validate(
        common
        | {
            "protocol": "ict_replay_diagnostics_v1",
            "roles": ["consistency_2", "consistency_3", "recall"],
            "date_options": ["2023-01-04", "2023-01-11"],
        }
    )
    diagnostic = Diagnostics(study, root, plan, now=lambda: now)
    diagnostic.register()
    calls = []
    monkeypatch.setattr(
        CodexCliWorker, "_run_owned_process", staticmethod(fake_process(calls=calls))
    )
    for _ in range(3):
        assert diagnostic.run_next(None)["state"] == "valid"
    assert diagnostic.run_next(None)["state"] == "complete"
    model = ReplayModel(
        study,
        root,
        ReplayBatch.model_validate(common),
        now=lambda: now,
        sources=lambda _: source,
        send=lambda *_: pytest.fail("No API fallback"),
    )
    assert model.run_next(None)["state"] == "timely_decision"
    assert model.run_next(None)["state"] == "complete" and len(calls) == 4
    with study.connect(readonly=True) as db:
        assert db.execute("SELECT COUNT(*) FROM replay_model_calls").fetchone()[0] == 1
        assert (
            db.execute(
                "SELECT COUNT(*) FROM diagnostic_calls WHERE receipt IS NOT NULL"
            ).fetchone()[0]
            == 3
        )
        receipt = json.loads(db.execute("SELECT receipt FROM replay_model_calls").fetchone()[0])
        assert receipt["model_audit"]["cache"]["cached_input_tokens"] == 100
        assert comparison_lineage(study, db) == {
            "state": "verified",
            "unverified_attempts": 0,
            "request_limits": [
                {
                    key: common[key]
                    for key in (
                        "max_input_bytes",
                        "max_output_tokens",
                        "max_reported_tokens",
                        "timeout_seconds",
                    )
                }
            ],
        }


def test_cli_management_uses_original_blind_position_and_retains_first_hold(tmp_path, monkeypatch):
    from pa_agent.agent_runtime.codex_worker import CodexCliWorker
    from pa_agent.ict_bot.playbook.model import runtime_identity
    from pa_agent.ict_bot.playbook.replay_model import ReplayBatch, ReplayModel
    from pa_agent.ict_bot.research_batch import state_identity
    from tests.unit.test_ict_replay_management import review, setup_replay

    template, _, _ = setup(tmp_path)
    engineering = tmp_path / "management"
    engineering.mkdir()
    study, source, teaching, primary, _start, root = setup_replay(
        engineering,
        profile_options={"transport": template.transport.model_dump(), "reasoning_effort": "xhigh"},
    )
    review(study, primary)
    case_id = source.next_management(teaching)["case_id"]
    now = 1793854800000
    batch = ReplayBatch(
        batch_id="cli-management",
        approved_for_execution=True,
        cohort=study.cohort,
        root_sha256=state_identity(root),
        runtime_sha256=runtime_identity(),
        model="fixture",
        reasoning_effort="xhigh",
        transport=template.transport,
        case_ids=(case_id,),
        starts_ms=now - 1,
        ends_ms=now + 120000,
        max_daily_calls=3,
        max_daily_tokens=10000,
        max_input_bytes=500000,
        max_output_tokens=128,
        max_reported_tokens=1000,
        timeout_seconds=30,
    )
    calls = []
    monkeypatch.setattr(
        CodexCliWorker, "_run_owned_process", staticmethod(fake_process(calls=calls))
    )
    model = ReplayModel(study, root, batch, now=lambda: now)
    assert model.run_next(None)["state"] == "timely_decision"
    assert model.run_next(None)["state"] == "complete" and len(calls) == 1
    with study.connect(readonly=True) as db:
        receipt = json.loads(db.execute("SELECT receipt FROM replay_model_calls").fetchone()[0])
        assert receipt["model_audit"]["original_raw"]["action"] == "hold"
        assert (
            receipt["model_audit"]["original_raw"]["revision"]
            == study.packet(case_id)["management"]["revision"]
        )


def test_cli_patch_replays_full_context_and_rejects_changed_first_answer(tmp_path):
    import copy

    from pa_agent.ict_bot.playbook.patches import model_views

    batch, packet, _request, result = invoke(tmp_path)
    task = {"id": "engineering", "packet": packet, "receipt": {"raw": result.raw}}
    metadata = {"engineering": {"batch": batch.model_dump(), "result": result.__dict__}}
    before = model_views([task], metadata)
    assert len(before["engineering"]) == 2
    changed = copy.deepcopy(metadata)
    changed["engineering"]["result"]["audit"]["original_raw"]["thesis"] = "rewritten first answer"
    with pytest.raises(ValueError, match="original CLI answer"):
        model_views([task], changed)


def test_json_key_reordering_preserves_full_compact_rows_and_fact_listing(tmp_path):
    from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
    from pa_agent.ict_bot.playbook.runner import canonical
    from tests.unit.test_ict_playbook_p0 import inputs

    bars, manifest, decision = inputs()
    frozen = brief(bars, XYZ, decision["asof"], manifest["sessions"], "engineering")
    first, second = FrozenCatalogue(frozen), FrozenCatalogue(json.loads(canonical(frozen)))
    assert canonical(first.brief()) == canonical(second.brief())
    arguments = json.dumps(
        {
            "snapshot": frozen["snapshot"],
            "market": XYZ[0],
            "kind": "*",
            "frame": "15",
            "start": min(row["known"] for row in first.facts.values()),
            "end": frozen["asof"],
        }
    )
    assert first.call("list_facts", arguments) == second.call("list_facts", arguments)


def test_real_stdio_child_delivers_complete_original_context_without_model(tmp_path):
    import asyncio
    import sys

    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    _batch, packet, request = setup(tmp_path)
    binding = {"request": request, "request_sha256": digest(request), "brief": packet["brief"]}
    source = tmp_path / "input.json"
    source.write_text(json.dumps(binding), encoding="utf-8")
    audit_path = tmp_path / "child-audit.json"

    async def check():
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-B",
                "-m",
                "pa_agent.ict_bot.playbook.cli_transport",
                "--input",
                str(source),
                "--audit",
                str(audit_path),
            ],
            cwd=str(Path(__file__).resolve().parents[2]),
            env={"PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"},
        )
        async with (
            asyncio.timeout(25),
            stdio_client(params) as streams,
            ClientSession(*streams, read_timeout_seconds=10) as session,
        ):
            await session.initialize()
            tools = await session.list_tools()
            assert {tool.name for tool in tools.tools} == {
                "get_context",
                "read_facts",
                "list_facts",
            }
            result = await session.call_tool("get_context", {"request_sha256": digest(request)})
            returned = json.loads(result.content[0].text)
            assert (
                returned["input"] == request["input"]
                and returned["instructions"] == request["instructions"]
            )
            assert returned["text"] == request["text"]

    asyncio.run(check())
    audit = json.loads(audit_path.read_bytes())
    assert audit["context_reads"] == 1 and not audit["errors"]


def test_operator_cli_candidate_does_not_need_login_or_grant_approval(tmp_path, monkeypatch):
    from pa_agent.ict_bot.playbook import operator

    batch, _, _ = setup(tmp_path)
    Path(batch.transport.codex_home, "auth.json").unlink()
    monkeypatch.setattr(operator, "verify_assets", lambda _: {"manifest_sha256": "a" * 64})
    root = tmp_path / "operator"
    operator.initialize(
        root,
        tmp_path / "assets",
        equity="10000",
        day="2026-11-06",
        transport=batch.transport.model_dump(),
    )
    profile = json.loads((root / "profile.json").read_bytes())
    assert profile["model_batch"]["transport"] == batch.transport.model_dump()
    assert not (root / "batch.json").exists() and not (root / "release-approval.json").exists()
    assert "CLI" in (root / "操作说明.md").read_text(encoding="utf-8")

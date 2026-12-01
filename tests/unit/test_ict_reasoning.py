"""Explicit reasoning reaches every request and remains part of frozen identity."""

from types import SimpleNamespace

import pytest

from pa_agent.ict_bot.playbook.model import PROTOCOL, Batch, structured_request
from pa_agent.ict_bot.playbook.replay_model import ReplayBatch, ReplayModel
from pa_agent.ict_bot.playbook.runner import digest
from pa_agent.ict_bot.research_budget import HISTORY_SHA256


def batch_values():
    return {
        "protocol": PROTOCOL,
        "approved_for_execution": False,
        "batch_id": "engineering",
        "state_sha256": "a" * 64,
        "budget_root_sha256": "b" * 64,
        "profile_sha256": "c" * 64,
        "runtime_sha256": "d" * 64,
        "history_sha256": HISTORY_SHA256,
        "model": "fixture",
        "starts_ms": 1,
        "ends_ms": 60001,
        "max_tasks": 1,
        "max_input_bytes": 10000,
        "max_output_tokens": 128,
        "max_reported_tokens": 1000,
        "timeout_seconds": 30,
    }


@pytest.mark.parametrize("effort", ["none", "minimal", "low", "medium", "high", "xhigh", "max"])
def test_declared_effort_is_sent_in_responses_reasoning_object(effort):
    batch = Batch.model_validate(batch_values() | {"reasoning_effort": effort})
    request = structured_request(batch, {"teaching": "engineering"}, "engineering")
    assert request["reasoning"] == {"effort": effort}
    assert "reasoning_effort" not in request
    assert batch.model_dump()["reasoning_effort"] == effort


def test_legacy_default_preserves_original_serialized_identity_and_request():
    original = batch_values()
    batch = Batch.model_validate(original)
    assert batch.reasoning_effort == "provider_default"
    assert batch.model_dump() == original
    assert digest(batch.model_dump()) == digest(original)
    assert "reasoning" not in structured_request(batch, {"teaching": "fixture"}, "fixture")
    with pytest.raises(ValueError):
        Batch.model_validate(original | {"reasoning_effort": "ultra"})


def test_replay_and_independent_diagnostics_refuse_effort_different_from_frozen_cohort(tmp_path):
    from pa_agent.ict_bot.playbook.diagnostics import DiagnosticPlan, Diagnostics
    from pa_agent.ict_bot.playbook.model import runtime_identity
    from pa_agent.ict_bot.research_batch import state_identity

    values = {
        "batch_id": "fixture",
        "approved_for_execution": False,
        "cohort": "a" * 64,
        "root_sha256": state_identity(tmp_path),
        "runtime_sha256": runtime_identity(),
        "model": "fixture",
        "case_ids": ["b" * 64],
        "starts_ms": 1,
        "ends_ms": 60001,
        "max_daily_calls": 3,
        "max_daily_tokens": 1000,
        "max_input_bytes": 10000,
        "max_output_tokens": 128,
        "max_reported_tokens": 1000,
        "timeout_seconds": 30,
        "reasoning_effort": "xhigh",
    }
    study = SimpleNamespace(
        replay_split="development",
        cohort="a" * 64,
        profile={"model": "fixture", "reasoning_effort": "high"},
    )
    batch = ReplayBatch.model_validate(values)
    with pytest.raises(ValueError, match="frozen historical cohort"):
        ReplayModel(study, tmp_path, batch)
    plan = DiagnosticPlan.model_validate(
        values
        | {"protocol": "ict_replay_diagnostics_v1", "roles": ["consistency_2", "consistency_3"]}
    )
    with pytest.raises(ValueError, match="frozen replay cohort"):
        Diagnostics(study, tmp_path, plan)


def test_high_reasoning_output_allowance_is_explicit_and_old_v1_limit_stays_frozen():
    from pa_agent.ict_bot.playbook.compact import PROTOCOL as TOOLS_PROTOCOL

    values = batch_values() | {
        "reasoning_effort": "xhigh",
        "max_output_tokens": 32768,
        "max_reported_tokens": 100000,
    }
    assert Batch.model_validate(values | {"protocol": TOOLS_PROTOCOL}).max_output_tokens == 32768
    with pytest.raises(ValueError):
        Batch.model_validate(values)


def test_tool_rounds_keep_declared_effort_without_mutating_the_original_batch():
    import json

    from pa_agent.ict_bot.playbook.compact import PROTOCOL as TOOLS_PROTOCOL
    from pa_agent.ict_bot.playbook.model import request_for, tool_dialogue
    from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ
    from pa_agent.ict_bot.playbook.runner import MODEL_CONTRACT, brief

    batch = Batch.model_validate(
        batch_values()
        | {
            "protocol": TOOLS_PROTOCOL,
            "reasoning_effort": "xhigh",
            "ends_ms": 120000,
            "max_input_bytes": 100000,
        }
    )
    frozen = brief([], XYZ, MINUTE, [[0, 3 * MINUTE]], "engineering")
    packet = {
        "brief": frozen,
        "teaching": "engineering",
        "wake": "opening",
        "deadline": MINUTE + 20000,
        "contract": MODEL_CONTRACT,
    }
    calls = []

    def send(request, *_):
        assert request["reasoning"] == {"effort": "xhigh"}
        assert request["store"] is False
        calls.append(request)
        if len(calls) == 1:
            output = [
                {
                    "type": "function_call",
                    "call_id": "fixture",
                    "name": "list_facts",
                    "arguments": json.dumps(
                        {
                            "snapshot": frozen["snapshot"],
                            "market": XYZ[0],
                            "kind": "*",
                            "frame": "*",
                            "start": 0,
                            "end": MINUTE,
                        }
                    ),
                }
            ]
        else:
            output = [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps(
                                {
                                    "snapshot": frozen["snapshot"],
                                    "mode": "no_trade",
                                    "thesis": "fixture",
                                    "refs": [],
                                    "expires": 3 * MINUTE,
                                }
                            ),
                        }
                    ],
                }
            ]
        return {
            "status": "completed",
            "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            "output": output,
        }

    before = digest(batch.model_dump())
    result = tool_dialogue(
        batch,
        packet,
        request_for(batch, packet),
        deadline=packet["deadline"],
        api_key="fixture",
        now=lambda: MINUTE + 1,
        send=send,
    )
    assert result.raw["mode"] == "no_trade" and len(calls) == 2
    assert result.usage["total_tokens"] == 30 and digest(batch.model_dump()) == before


def test_effort_changes_release_identity_but_explicit_default_keeps_legacy_identity():
    from pa_agent.ict_bot.playbook.releases import fingerprint

    profile = {"teaching": "fixture", "model_batch": {"model": "fixture"}}
    assert fingerprint(profile) == fingerprint(
        profile | {"model_batch": {"model": "fixture", "reasoning_effort": "provider_default"}}
    )
    assert fingerprint(profile) != fingerprint(
        profile | {"model_batch": {"model": "fixture", "reasoning_effort": "xhigh"}}
    )


def test_execution_receipt_source_rejects_declared_effort_mismatch_before_reading_state(tmp_path):
    from pa_agent.ict_bot.playbook.execution_service import Approval, ForwardReceiptSource
    from pa_agent.ict_bot.playbook.model import runtime_identity
    from pa_agent.ict_bot.research_batch import state_identity

    paper, budget = tmp_path / "paper", tmp_path / "budget"
    settings = {"model_batch": {"model": "fixture", "reasoning_effort": "high"}}
    values = batch_values() | {
        "approved_for_execution": True,
        "reasoning_effort": "xhigh",
        "state_sha256": state_identity(paper),
        "budget_root_sha256": state_identity(budget),
        "profile_sha256": digest(settings),
        "runtime_sha256": runtime_identity(),
    }
    batch = Batch.model_validate(values)
    approval = Approval.model_validate(
        {
            "policy": {
                "account": "0x" + "a" * 40,
                "market": "xyz:XYZ100",
                "network": "testnet",
                "max_notional": "10000",
                "risk_cash": "100",
                "max_account_age_ms": 5000,
            },
            "signer": "0x" + "b" * 40,
            "asset": 110000,
            "owner_root_sha256": "c" * 64,
            "batch_sha256": digest(batch.model_dump()),
            "task": "d" * 64,
            "entry_until": 60001,
            "approved_for_exchange": False,
        }
    )
    with pytest.raises(ValueError, match="approved Paper batch"):
        ForwardReceiptSource(approval, paper, settings, batch, budget)

from types import SimpleNamespace

import pytest

from pa_agent.agent_runtime.codex_worker import CodexCliWorker
from pa_agent.ai.analysis_metrics import call_metrics, metric, summarize_call_metrics
from pa_agent.ai.deepseek_client import AIUsage, _reported_usage_fields


def test_missing_usage_is_unknown_but_reported_zero_is_actual():
    missing = call_metrics(AIUsage(), {})["values"]
    zero = call_metrics(AIUsage(reported_fields=("prompt_tokens",)), {})["values"]
    assert missing["prompt_tokens"]["value"] is None
    assert zero["prompt_tokens"]["status"] == "actual"
    assert zero["prompt_tokens"]["value"] == 0
    assert zero["cached_prompt_tokens"]["status"] == "unknown"


def test_estimates_and_unknown_coverage_are_not_summed_as_actual():
    metrics = call_metrics(AIUsage(), {"initial_context_tokens": 123, "evidence_call_count": 0})
    result = summarize_call_metrics([{"metrics": metrics}, {}])["values"]
    assert result["initial_context_tokens"]["estimated_sum"] == 123
    assert result["initial_context_tokens"]["actual_sum"] is None
    assert result["initial_context_tokens"]["unknown_count"] == 1
    assert not result["evidence_call_count"]["complete_actual"]


def test_cache_zero_requires_a_provider_field():
    assert "cached_prompt_tokens" not in _reported_usage_fields(SimpleNamespace(prompt_tokens=10))
    assert "cached_prompt_tokens" in _reported_usage_fields(SimpleNamespace(prompt_cache_hit_tokens=0))
    _, usage = CodexCliWorker._parse_events('{"type":"turn.completed","usage":{"input_tokens":8,"output_tokens":2}}')
    assert usage.total_tokens == 10
    assert "cached_prompt_tokens" not in usage.reported_fields


def test_batched_evidence_counts_resources_separately_from_mcp_roundtrips():
    runtime = {"evidence_call_count": 3, "evidence_events": [
        {"mcp_call_index": 1}, {"mcp_call_index": 1}, {"mcp_call_index": 2},
    ]}
    values = call_metrics(AIUsage(), runtime)["values"]
    assert values["evidence_call_count"]["value"] == 3
    assert values["evidence_mcp_call_count"]["value"] == 2
    runtime["evidence_events"].append({"operation": "legacy_read"})
    assert call_metrics(AIUsage(), runtime)["values"]["evidence_mcp_call_count"]["status"] == "unknown"


def test_legacy_evidence_missing_measurements_cannot_be_actual_zero():
    measured = call_metrics(AIUsage(), {"evidence_events": [{"status": "ok"}],
        "evidence_response_bytes": 0, "retrieval_context_tokens": 0, "evidence_latency_ms": 0})
    for name in ("evidence_response_bytes", "retrieval_context_tokens", "evidence_latency_ms"):
        assert measured["values"][name]["status"] == "unknown"


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1])
def test_invalid_measurements_rejected(value):
    with pytest.raises(ValueError):
        metric(value, "tokens", "test")


def test_retries_expose_incomplete_usage():
    measured = call_metrics(AIUsage(), {"transport_attempts": [{}, {}]})
    assert measured["usage_scope"] == "final_response_only"
    assert not measured["prior_attempt_usage_known"]


def test_bounded_context_metrics_keep_packet_and_post_tool_latency_visible():
    values = call_metrics(AIUsage(), {
        "decision_packet_bytes": 12345,
        "decision_packet_tokens": 3210,
        "optional_evidence_call_count": 1,
        "timings": {"last_evidence_to_final_ms": 987.0},
    })["values"]
    assert values["decision_packet_bytes"]["value"] == 12345
    assert values["decision_packet_tokens"]["status"] == "estimated"
    assert values["optional_evidence_call_count"]["value"] == 1
    assert values["last_evidence_to_final_ms"]["value"] == 987.0


def test_usage_coverage_requires_actual_token_fields_not_just_no_retries():
    assert not summarize_call_metrics([{"metrics": call_metrics(AIUsage(), {})}])["usage_coverage_complete"]
    measured = call_metrics(AIUsage(reported_fields=("prompt_tokens", "completion_tokens", "total_tokens", "cached_prompt_tokens")), {})
    assert summarize_call_metrics([{"metrics": measured}])["usage_coverage_complete"]


def test_codex_multiple_turns_use_session_cumulative_usage_without_inventing_missing_fields():
    _, usage = CodexCliWorker._parse_events(
        '{"type":"turn.completed","usage":{"input_tokens":8,"output_tokens":2,"cached_input_tokens":1}}\n'
        '{"type":"turn.completed","usage":{"input_tokens":12,"output_tokens":3}}'
    )
    assert usage.total_tokens == 15
    assert "cached_prompt_tokens" not in usage.reported_fields


def test_required_mcp_bootstrap_failure_is_availability_not_model_output():
    from pa_agent.agent_runtime.codex_worker import CodexWorkerUnavailable, _classify_failed_process
    failure = _classify_failed_process(1, "", "Failed to create session: required MCP servers failed to initialize: pa_evidence")
    assert isinstance(failure, CodexWorkerUnavailable)


@pytest.mark.parametrize("events", [None, [], [{"mcp_call_index": 1}],
    [{"mcp_call_index": 1, "mcp_payload_bytes": 3}, {"mcp_call_index": 2}],
    [{"mcp_call_index": 1, "mcp_payload_bytes": 3}, {"mcp_call_index": 1, "mcp_payload_bytes": 3}],
])
def test_incomplete_or_duplicate_transport_observations_remain_unknown(events):
    measured = call_metrics(AIUsage(), {"evidence_transport_policy": "stable_forward_evidence_v1",
        "evidence_events": events})["values"]
    assert measured["mcp_payload_bytes"]["status"] == "unknown"
    assert measured["mcp_payload_tokens"]["status"] == "unknown"


def test_failed_worker_observations_discard_free_text_and_invalid_counters():
    from pa_agent.agent_runtime.codex_worker import safe_worker_observation

    value = safe_worker_observation({"PRIVATE": "secret", "timings": {
        "process_ms": 2, "worker_wall_ms": float("nan"), "secret": "password",
    }, "evidence_events": [{"status": "denied", "request": {"token": "PRIVATE"},
        "reason": "PRIVATE", "mcp_call_index": 1, "response_bytes": 0,
        "mcp_payload_bytes": 2**100000, "mcp_payload_tokens": -1}]})
    assert value == {"timings": {"process_ms": 2}, "evidence_events": [{
        "status": "denied", "mcp_call_index": 1, "response_bytes": 0,
    }]}
    assert safe_worker_observation({"evidence_events": [{"status": []}]}) == {}

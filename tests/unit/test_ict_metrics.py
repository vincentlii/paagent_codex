"""Actual usage coverage, overlapping clocks and evidence counts remain distinct."""


def test_metrics_preserve_unknown_usage_and_never_sum_overlapping_latencies():
    from pa_agent.ict_bot.metrics import decision_metrics

    packet = {"frozen_at_ms": 1200, "market_context": {"capture_started_at_ms": 1000}}
    response = {
        "model_called": True,
        "latency_ms": 300,
        "usage": {
            "prompt_tokens": 0,
            "cached_prompt_tokens": 0,
            "completion_tokens": 20,
            "total_tokens": 20,
            "reported_fields": ["completion_tokens"],
        },
        "cost": None,
    }
    value = decision_metrics(packet, response, delivered_at_ms=1600)
    assert value["end_to_end_ms"] == 600 and value["model_latency_ms"] == 300
    assert value["usage"]["prompt_tokens"] is None
    assert value["usage"]["cached_prompt_tokens"] is None
    assert value["usage"]["completion_tokens"] == 20 and value["usage"]["total_tokens"] is None
    assert value["usage_coverage"] == "partial" and value["cost"] is None


def test_evidence_count_repeats_errors_and_successes_without_claiming_understanding():
    from pa_agent.ict_bot.metrics import evidence_metrics

    page = {
        "kind": "curated_teaching_page",
        "id": "sha",
        "object_id": "unit",
        "source_kind": "unit",
        "sha256": "a" * 64,
        "page_index": 0,
        "bytes": 500,
    }
    result = evidence_metrics(
        [
            page,
            page,
            {"kind": "sdk_success", "id": "1", "bytes": 0},
            {"kind": "sdk_error", "id": "2", "bytes": 0},
        ]
    )
    assert result["audited_bytes"] == 1000 and result["repeated_page_receipts"] == 1
    assert result["sdk_success_requests"] == 1 and result["sdk_error_requests"] == 1
    assert result["model_round_trips"] is None


def test_failed_process_retains_reported_usage_instead_of_losing_it(tmp_path):
    import json
    import subprocess

    from pa_agent.ict_bot.runtime import RunnerConfig, run_codex
    from tests.unit.test_ict_decision import BASE
    from tests.unit.test_ict_runtime import bundle

    job = bundle(tmp_path)

    def failed(command, **_):
        return subprocess.CompletedProcess(
            command,
            1,
            json.dumps(
                {"type": "turn.completed", "usage": {"input_tokens": 100, "output_tokens": 20}}
            )
            + "\n"
            + json.dumps({"type": "turn.failed", "message": "private failure"}),
            "never persist stderr",
        )

    result = run_codex(
        job,
        RunnerConfig(tmp_path / "home", tmp_path / "runs"),
        process_runner=failed,
        now_ms=lambda: BASE + 2000,
    )
    assert result["status"] == "failed" and result["usage"]["total_tokens"] == 120


def test_metric_aggregation_counts_known_subtotals_and_unknown_tasks_separately():
    from pa_agent.ict_bot.metrics import summarize_metrics

    known = {
        "usage": {
            "prompt_tokens": 100,
            "cached_prompt_tokens": 20,
            "completion_tokens": 10,
            "total_tokens": 110,
        },
        "end_to_end_ms": 1000,
        "model_latency_ms": 800,
    }
    result = summarize_metrics([known, None])
    assert result["usage"]["total_tokens"] == {
        "known_subtotal": 110,
        "known_tasks": 1,
        "unknown_tasks": 1,
    }
    assert result["end_to_end_ms"]["observed_tasks"] == 1
    assert result["end_to_end_ms"]["max"] == 1000
    assert result["cost"] is None and result["p95"] is None


def test_global_and_daily_metric_totals_flow_through_host_json_without_unknown_zeroes(tmp_path):
    from pa_agent.ict_bot.metrics import decision_metrics
    from pa_agent.ict_bot.presentation import build_ict_payload, publish_observation
    from tests.unit.test_ict_dashboard import paths
    from tests.unit.test_ict_managed_wake import managed
    from tests.unit.test_ict_wake import OPEN, SESSION, observation

    s = managed(tmp_path)
    item = observation()
    request = s.observe(SESSION, item)
    metrics = decision_metrics(
        {"frozen_at_ms": item.observed_at_ms},
        {
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 10,
                "total_tokens": 110,
                "reported_fields": ["prompt_tokens", "completion_tokens", "total_tokens"],
            }
        },
        delivered_at_ms=item.observed_at_ms + 1000,
    )
    s.finish(
        request.job_id,
        "failed",
        finished_at_ms=item.observed_at_ms + 1000,
        result={"metrics": metrics},
    )
    projection = {
        "packet": {"cutoff_ms": item.cutoff_ms, "data_ready": True, "unavailable": []},
        "wake": {"status": "idle", "job_id": None},
        "packet_digest": "a" * 64,
        "knowledge_manifest_sha256": "b" * 64,
        "catalog_sha256": "c" * 64,
        "scheduling": s.metrics(SESSION.day),
    }
    p = paths(tmp_path / "view")
    publish_observation(p, projection, now_ms=OPEN + 100000)
    view = build_ict_payload(p, now_ms=OPEN + 100000)["scheduling"]["analysis_metrics"]
    assert view["all_claimed_tasks"]["usage"]["total_tokens"]["known_subtotal"] == 110
    assert view["day_claimed_tasks"]["usage"]["cached_prompt_tokens"]["known_subtotal"] is None
    assert view["all_claimed_tasks"]["end_to_end_ms"]["unknown_tasks"] == 1


def test_raw_token_fields_are_not_coerced_and_failed_prefix_is_marked_incomplete(tmp_path):
    import json
    import subprocess

    from pa_agent.ict_bot.metrics import decision_metrics
    from pa_agent.ict_bot.runtime import RunnerConfig, run_codex
    from tests.unit.test_ict_decision import BASE
    from tests.unit.test_ict_runtime import bundle

    job = bundle(tmp_path)

    def failed(command, **_):
        return subprocess.CompletedProcess(
            command,
            1,
            json.dumps(
                {
                    "type": "turn.completed",
                    "usage": {
                        "input_tokens": True,
                        "cached_input_tokens": -1,
                        "output_tokens": 1.5,
                    },
                }
            ),
            "",
        )

    result = run_codex(
        job,
        RunnerConfig(tmp_path / "home", tmp_path / "runs"),
        process_runner=failed,
        now_ms=lambda: BASE + 2000,
    )
    metrics = decision_metrics({"frozen_at_ms": BASE + 1000}, result, delivered_at_ms=BASE + 2000)
    assert all(v is None for v in metrics["usage"].values())
    assert metrics["usage_tail_unknown"] is True


def test_spawn_failure_is_not_a_confirmed_model_call(tmp_path):
    from pa_agent.ict_bot.runtime import RunnerConfig, run_codex
    from tests.unit.test_ict_decision import BASE
    from tests.unit.test_ict_runtime import bundle

    job = bundle(tmp_path)

    def missing(*_, **__):
        raise FileNotFoundError("constructed missing executable")

    result = run_codex(
        job,
        RunnerConfig(tmp_path / "home", tmp_path / "runs"),
        process_runner=missing,
        now_ms=lambda: BASE + 2000,
    )
    assert result["model_called"] is False
    assert result["attempt_started"] is True


def test_malformed_cli_events_stop_at_ict_boundary_without_escaping_to_host(tmp_path):
    import json
    import subprocess

    from pa_agent.ict_bot.runtime import RunnerConfig, run_codex
    from tests.unit.test_ict_decision import BASE
    from tests.unit.test_ict_runtime import bundle

    job = bundle(tmp_path)

    def malformed(command, **_):
        return subprocess.CompletedProcess(
            command,
            1,
            json.dumps(
                {"type": "turn.completed", "usage": {"input_tokens": {}, "output_tokens": 20}}
            )
            + "\nnull\n[]",
            "",
        )

    result = run_codex(
        job,
        RunnerConfig(tmp_path / "home", tmp_path / "runs"),
        process_runner=malformed,
        now_ms=lambda: BASE + 2000,
    )
    assert result["status"] == "failed"
    assert result["usage"]["completion_tokens"] == 20
    assert "prompt_tokens" not in result["usage"]["reported_fields"]

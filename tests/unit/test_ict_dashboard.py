import base64
import http.client
import json
import threading

from pa_agent.config.paths import resolve_runtime_paths
from pa_agent.dashboard import DashboardConfig, create_server
from pa_agent.ict_bot.presentation import build_ict_payload, publish_observation


def paths(tmp_path):
    return resolve_runtime_paths(
        project_root=tmp_path, environ={"PA_AGENT_HOME": str(tmp_path / "state")}
    )


def test_missing_or_invalid_projection_does_not_create_data(tmp_path):
    p = paths(tmp_path)
    result = build_ict_payload(p, now_ms=100_000)
    assert result["health"] == "unavailable"
    assert result["exchange_execution_enabled"] is False
    assert not p.runtime_dir.exists()


def test_stopped_batch_with_open_plan_discloses_management_degradation(tmp_path):
    p = paths(tmp_path)
    observation = {
        "packet": {"cutoff_ms": 90000, "data_ready": True, "unavailable": []},
        "wake": {"status": "batch_stopped", "job_id": None},
        "packet_digest": "a" * 64,
        "knowledge_manifest_sha256": "b" * 64,
        "catalog_sha256": "c" * 64,
        "scheduling": {
            "protocol": "ict_managed_wake_v1",
            "inherited_task_slots": 7,
            "charged_task_slots": 8,
            "research_batch": {
                "batch_id": "limited-paper",
                "sha256": "d" * 64,
                "stop_reason": "reported_token_limit",
                "starts_ms": 80000,
                "ends_ms": 200000,
                "remaining_tasks": 2,
                "remaining_opportunity_tasks": 0,
                "private": "must not publish",
            },
        },
    }
    publish_observation(p, observation, now_ms=100000, simulation={"status": "open"})
    result = build_ict_payload(p, now_ms=100000)
    assert result["failure"] == "llm_management_stopped_protection_continues"
    assert result["scheduling"]["research_batch"]["stop_reason"] == "reported_token_limit"
    assert result["scheduling"]["inherited_task_slots"] == 7
    assert "must not publish" not in json.dumps(result)


def test_host_projection_omits_facts_credentials_and_unverified_net_results(tmp_path):
    p = paths(tmp_path)
    observation = {
        "packet": {
            "cutoff_ms": 90_000,
            "frozen_at_ms": 91_000,
            "data_ready": True,
            "unavailable": [],
            "facts": [{"secret": "do-not-show"}],
        },
        "wake": {"status": "idle", "job_id": None},
        "packet_digest": "a" * 64,
        "knowledge_manifest_sha256": "b" * 64,
        "catalog_sha256": "c" * 64,
        "api_key": "secret-key",
    }
    publish_observation(p, observation, now_ms=100_000)
    result = build_ict_payload(p, now_ms=100_000)
    assert result["health"] == "offline_observation"
    assert result["model_connected"] is False
    assert result["observation"]["wake_status"] == "idle"
    assert "secret-key" not in json.dumps(result) and "do-not-show" not in json.dumps(result)
    assert result["simulation"]["net_r"] is None
    assert build_ict_payload(p, now_ms=300_001)["health"] == "stale"


def test_scheduling_projection_separates_claims_calls_unknowns_and_redacts_extra_fields(tmp_path):
    p = paths(tmp_path)
    observation = {
        "packet": {"cutoff_ms": 90000, "data_ready": True, "unavailable": []},
        "wake": {"status": "idle", "job_id": None},
        "packet_digest": "a" * 64,
        "knowledge_manifest_sha256": "b" * 64,
        "catalog_sha256": "c" * 64,
        "scheduling": {
            "protocol": "ict_managed_wake_v1",
            "claimed_tasks": 3,
            "known_model_calls": 2,
            "model_call_status_unknown_tasks": 1,
            "entry_tasks_remaining": False,
            "trigger_counts": {"watch": 1, "private-input": 999},
            "private-input": "never publish",
        },
    }
    publish_observation(p, observation, now_ms=100000)
    result = build_ict_payload(p, now_ms=100000)["scheduling"]
    assert result["claimed_tasks"] == 3 and result["known_model_calls"] == 2
    assert result["model_call_status_unknown_tasks"] == 1
    assert result["entry_tasks_remaining"] is None and result["model_cost"] is None
    assert result["trigger_counts"] == {"watch": 1}
    assert "private-input" not in json.dumps(result)


def test_paper_disposition_is_displayed_separately_from_model_intent(tmp_path):
    p = paths(tmp_path)
    observation = {
        "packet": {"cutoff_ms": 90000, "data_ready": True, "unavailable": []},
        "wake": {"status": "idle", "job_id": None},
        "packet_digest": "a" * 64,
        "knowledge_manifest_sha256": "b" * 64,
        "catalog_sha256": "c" * 64,
    }
    decision = {
        "draft": {
            "action": "propose_entry",
            "analysis": {
                "background": "观察",
                "primary_path": "原路径",
                "alternative_path": "另一条路径",
                "wait_for": None,
                "invalidation": "失效说明",
            },
        },
        "delivered_at_ms": 92000,
        "execution_disposition": {
            "route": "local_paper_v1",
            "eligible": False,
            "reason": "price_off_frozen_tick_grid",
            "order_action_present": True,
            "private": "never show",
        },
    }
    publish_observation(p, observation, now_ms=100000, decision=decision)
    view = build_ict_payload(p, now_ms=100000)
    assert view["decision"]["action"] == "propose_entry"
    assert view["execution_disposition"]["eligible"] is False
    assert view["execution_disposition"]["reason"] == "price_off_frozen_tick_grid"
    assert "never show" not in json.dumps(view)


def test_read_only_ict_routes_share_login_and_do_not_touch_pa_control(tmp_path):
    p = paths(tmp_path)
    server = create_server(DashboardConfig(port=0, token="a-secure-test-token"), p)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    connection = http.client.HTTPConnection(*server.server_address, timeout=5)
    headers = {"Authorization": "Basic " + base64.b64encode(b"admin:a-secure-test-token").decode()}
    try:
        connection.request("GET", "/ict")
        response = connection.getresponse()
        assert 'autocomplete="current-password"' in response.read().decode()
        connection.request("GET", "/api/ict")
        response = connection.getresponse()
        assert response.status == 401
        response.read()
        connection.request("GET", "/ict", headers=headers)
        response = connection.getresponse()
        assert response.status == 200
        assert "ICT" in response.read().decode()
        connection.request("GET", "/api/ict", headers=headers)
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read())["exchange_execution_enabled"] is False
        connection.request("POST", "/api/ict", body="{}", headers=headers)
        response = connection.getresponse()
        assert response.status == 404
        response.read()
        assert not p.runtime_control_path.exists() and not p.runtime_status_path.exists()
    finally:
        connection.close()
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

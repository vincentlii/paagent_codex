from pa_agent.operations.forward_candidate import candidate_definition
from pa_agent.config.settings import Settings
from pa_agent.operations.analysis_profile import AnalysisProfile
from pa_agent.operations.demo_settings import DemoExecutionPolicy


def test_complete_candidate_selects_user_choices_without_activating_runtime():
    value = candidate_definition()
    settings = Settings.model_validate(value['settings'])
    control = value['runtime_control']
    profile = AnalysisProfile.model_validate(control['analysis_profile'])
    policy = DemoExecutionPolicy.model_validate(control['demo_execution_policy'])
    assert control['codex_fast_mode'] is False and control['desired_state'] == 'paused'
    assert profile.take_profit_mode == 'pa' and len(profile.symbols) == 3
    assert profile.stage2_session_mode == 'fresh'
    assert profile.evidence_transport_policy == 'stable_forward_evidence_v1'
    assert profile.role_reasoning_effort.model_dump() == {
        'stage1': 'high', 'vpa_evidence': 'high', 'stage2': 'xhigh',
    }
    assert settings.general.higher_timeframes == ['4h','1d']
    assert settings.general.volume_context_version == 'volume_context_v2'
    assert settings.analysis_pipeline.pipeline == 'pa_vpa_joint'
    assert policy.min_net_rr == 1 and policy.stop_exit_mode == 'market'
    assert policy.stop_entry_policy.max_bps == 5
    assert value['activation']['live_money_authorized'] is False


def test_candidate_can_preserve_existing_notional_and_ttl_without_writing_control(tmp_path):
    from pa_agent.operations.runtime_state import RuntimeControlState
    before = RuntimeControlState(demo_execution_policy=DemoExecutionPolicy(notional_usdt='321',
        limit_validity_hours=5, generation=9))
    result = candidate_definition(before)
    policy = DemoExecutionPolicy.model_validate(result['runtime_control']['demo_execution_policy'])
    assert policy.notional_usdt == 321 and policy.limit_validity_hours == 5 and policy.generation == 9
    assert result['execution_settings_source'] == 'provided_control'
    assert result['demo_config_template']['entry_enabled'] is False
    assert list(tmp_path.iterdir()) == []



def test_candidate_concurrency_preserves_single_asset_fifo_and_separates_cohorts():
    from pa_agent.operations.analysis_profile import profile_fingerprint

    profiles = []
    for concurrency, pending in ((1, 3), (2, 4), (3, 6)):
        value = candidate_definition(joint_stage2_effort="high", max_concurrency=concurrency)
        monitoring = Settings.model_validate(value["settings"]).monitoring
        profile = AnalysisProfile.model_validate(value["runtime_control"]["analysis_profile"])
        assert monitoring.max_concurrency == monitoring.max_data_concurrency == profile.max_concurrency == concurrency
        assert monitoring.max_pending_jobs == pending and monitoring.max_pending_per_asset == 1
        assert {item.timeframe for item in monitoring.assets} == {"1h"}
        assert profile.role_reasoning_effort.stage2 == "high"
        assert value["demo_config_template"]["entry_enabled"] is False
        profiles.append(profile_fingerprint(profile))
    assert len(set(profiles)) == 3


def test_candidate_cli_emits_all_three_workers(monkeypatch, capsys):
    import json
    import sys

    from pa_agent.operations.forward_candidate import main

    monkeypatch.setattr(sys, "argv", ["prepare_forward_candidate", "--max-concurrency", "3"])
    main()
    output = json.loads(capsys.readouterr().out)
    assert output["runtime_control"]["analysis_profile"]["max_concurrency"] == 3
    assert output["settings"]["monitoring"]["max_data_concurrency"] == 3

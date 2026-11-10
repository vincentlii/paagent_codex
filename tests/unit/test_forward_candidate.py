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

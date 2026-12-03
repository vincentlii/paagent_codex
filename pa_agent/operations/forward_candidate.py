"""Credential-free candidate definition; constructing it never activates trading."""
from typing import Literal

from pa_agent.config.settings import Settings
from pa_agent.operations.analysis_profile import AnalysisProfile
from pa_agent.operations.demo_settings import DemoExecutionPolicy
from pa_agent.operations.runtime_state import RuntimeControlState, control_state_to_dict
from pa_agent.ai.stop_entry_policy import StopLimitEntryPolicy


def candidate_definition(
    existing_control: RuntimeControlState | None = None,
    *,
    joint_stage2_effort: Literal["high", "xhigh"] = "xhigh",
    max_concurrency: Literal[1, 2, 3] = 1,
):
    settings = Settings.model_validate(dict(
        analysis_pipeline=dict(protocol_version="analysis_pipeline_v1", pipeline="pa_vpa_joint"),
        general=dict(analysis_bar_count=100, higher_timeframe_enabled=True,
            higher_timeframe_override="4h", higher_timeframes=["4h", "1d"],
            higher_timeframe_bar_count=60, volume_context_version="volume_context_v2"),
        prompt=dict(vpa_mode="shadow", vpa_enabled=True, experience_max_entries=0),
        monitoring=dict(enabled=True, max_concurrency=max_concurrency, max_data_concurrency=max_concurrency,
            max_pending_jobs=max(3, max_concurrency * 2), max_pending_per_asset=1, poll_interval_seconds=15,
            run_on_startup=False, analysis_timeout_seconds=900,
            assets=[dict(enabled=True, source="binance_usdm", exchange="BINANCE", symbol=symbol,
                         timeframe="1h") for symbol in ("XAUUSDT", "BTCUSDT", "ETHUSDT")]),
        paper_trading=dict(enabled=False)))
    profile = AnalysisProfile(symbols=("XAUUSDT", "BTCUSDT", "ETHUSDT"),
        max_concurrency=max_concurrency,
        codex_model="gpt-6-luna", codex_reasoning_effort=joint_stage2_effort, take_profit_mode="pa",
        stage2_session_mode="fresh",
        evidence_transport_policy="stable_forward_evidence_v1",
        role_reasoning_effort={"stage1": "high", "vpa_evidence": "high", "stage2": joint_stage2_effort})
    base = existing_control.demo_execution_policy if existing_control else DemoExecutionPolicy()
    execution = DemoExecutionPolicy.model_validate({**base.model_dump(mode='json'),
        'stop_exit_mode':'market', 'min_net_rr':'1',
        'stop_entry_policy':StopLimitEntryPolicy().model_dump(mode='json')})
    control = RuntimeControlState(desired_state="paused", desired_backend="codex_only", codex_fast_mode=False,
                                  analysis_profile=profile, demo_execution_policy=execution)
    from pa_agent.execution.demo_contracts import DemoConfig
    return dict(protocol="pa_vpa_forward_candidate_v1", settings=settings.model_dump(mode="json"),
        runtime_control=control_state_to_dict(control),
        demo_config_template=DemoConfig(execution_target='okx_demo',
            symbols=('XAU-USDT-SWAP','BTC-USDT-SWAP','ETH-USDT-SWAP')).model_dump(mode='json'),
        execution_settings_source='provided_control' if existing_control else 'unbound_defaults_template',
        activation=dict(requires_fresh_cutover=True, requires_drained_old_orders=True,
            requires_separate_mixed_exit_and_trigger_acceptance=True, live_money_authorized=False),
        first_review_after_days=28, evidence_status="engineering_candidate_no_forward_profitability_evidence")


def main():
    import argparse
    import json
    from pathlib import Path
    from pa_agent.operations.runtime_state import RuntimeControlStore
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--control-state', type=Path, help='Read an existing control file to preserve notional/TTL; never writes it.')
    parser.add_argument('--joint-stage2-effort', choices=('high', 'xhigh'), default='xhigh',
        help='Select the joint Stage 2 effort for the generated candidate. The v1 baseline is xhigh.')
    parser.add_argument('--max-concurrency', type=int, choices=(1, 2, 3), default=1,
        help='Select the analysis and market-data concurrency for the new candidate.')
    args = parser.parse_args()
    control = None
    if args.control_state:
        if not args.control_state.is_file():
            parser.error('control state does not exist')
        control = RuntimeControlStore(args.control_state).read()
        if control.error:
            parser.error('control state is invalid')
    result = candidate_definition(control, joint_stage2_effort=args.joint_stage2_effort,
                                  max_concurrency=args.max_concurrency)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()

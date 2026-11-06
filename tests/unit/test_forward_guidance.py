"""Frozen-policy wording must match deterministic fees and causal PA plans."""
from pathlib import Path

from tests.unit.test_trade_execution_context import context


def test_new_per_leg_fee_guidance_does_not_claim_legacy_two_sided_maximum():
    text=context(exit_order_type='stop_market_tp_limit',commission_gate='net_rr_v1',min_net_rr='1').guidance()
    assert '按腿' in text
    assert '两边较高收费' not in text
    assert 'maker' in text and 'taker' in text
    assert '两边较高收费' in context().guidance()


def test_pa_confirmation_wording_scopes_future_follow_through_and_uncertainty():
    root=Path(__file__).resolve().parents[2]/'prompt_engineering'
    count=(root/'文件19-H1H2-L1L2计数.txt').read_text(encoding='utf-8')
    checklist=(root/'逐棒分析检查单.txt').read_text(encoding='utf-8')
    assert '不能要求尚未触发的合法挂单已有未来跟随' in count
    assert '弱信号尚需确认时仍须等待' in count
    assert '不扩大微型通道早入场权限' in count
    assert '6. 看不懂，就等下一根 K 线。' not in checklist
    assert '背景或结构失效无法判断' in checklist
    assert '不把一般不确定性自动当作等待理由' in checklist

"""Frozen execution facts for Stage 2; no market interpretation or model authority."""
from __future__ import annotations

import json
from decimal import Decimal, localcontext
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer, model_validator
from pa_agent.ai.stop_entry_policy import StopLimitEntryPolicy

Instrument = Literal["BTC-USDT-SWAP", "ETH-USDT-SWAP", "XAU-USDT-SWAP"]
Timestamp = Annotated[int, Field(strict=True, gt=0)]
Rate = Annotated[Decimal, Field(ge=-1, le=1, allow_inf_nan=False)]


class FeeSchedule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    inst_id: Instrument
    maker: Rate
    taker: Rate
    observed_at_ms: Timestamp

    @field_validator("maker", "taker", mode="before")
    @classmethod
    def reject_boolean(cls, value):
        if isinstance(value, bool):
            raise ValueError("fee_rate_boolean")
        return value

    @field_validator("maker", "taker")
    @classmethod
    def canonical_rate(cls, value):
        return value.normalize()

    @property
    def commission_rate(self):
        # OKX negative means commission, positive means rebate. A plain limit
        # may cross the book; neither maker fills nor rebates are guaranteed.
        return max(Decimal(0), -self.maker, -self.taker)


class TradeExecutionContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    protocol_version: Literal["trade_execution_context_v1"] = "trade_execution_context_v1"
    inst_id: Instrument
    source_close_ms: Timestamp
    limit_validity_hours: Annotated[int, Field(strict=True, ge=1, le=24)]
    expires_at_ms: Timestamp
    frozen_at_ms: Timestamp
    fee_schedule: FeeSchedule | None = None
    exit_order_type: Literal["limit", "stop_market_tp_limit"] | None = None
    protection_binding: Literal["entry_attached"] | None = None
    commission_gate: Literal["net_rr_v1"] | None = None
    min_net_rr: Annotated[Decimal, Field(gt=0, le=100, allow_inf_nan=False)] | None = None
    stop_entry_policy: StopLimitEntryPolicy | None = None
    commission_entry_basis: Literal['worst_stop_limit_v1'] | None = None

    @field_validator("min_net_rr", mode="before")
    @classmethod
    def reject_boolean_rr(cls, value):
        if isinstance(value, bool):
            raise ValueError("min_net_rr_boolean")
        return value

    @property
    def stop_limit_exit(self):
        return self.exit_order_type == "limit"

    @property
    def tp_limit_exit(self):
        return self.exit_order_type in {"limit", "stop_market_tp_limit"}

    @property
    def protection_mode(self):
        return self.exit_order_type or "market"

    @model_serializer(mode="wrap")
    def preserve_legacy_shape(self, handler):
        value = handler(self)
        if self.exit_order_type is None:
            value.pop("exit_order_type", None)
        if self.protection_binding is None:
            value.pop("protection_binding", None)
        for key in ("commission_gate", "min_net_rr", "stop_entry_policy", "commission_entry_basis"):
            if getattr(self, key) is None:
                value.pop(key, None)
        return value

    @model_validator(mode="after")
    def consistent(self):
        if self.protection_binding and not self.tp_limit_exit:
            raise ValueError("attached_protection_requires_limit_exits")
        if (self.commission_gate is None) != (self.min_net_rr is None):
            raise ValueError("commission_gate_requires_min_net_rr")
        if self.commission_entry_basis and (self.commission_gate!='net_rr_v1' or self.stop_entry_policy is None):
            raise ValueError('worst_entry_basis_requires_frozen_stop_limit_policy')
        if self.expires_at_ms != self.source_close_ms + self.limit_validity_hours * 3_600_000:
            raise ValueError("trade_context_expiry_mismatch")
        if self.frozen_at_ms < self.source_close_ms:
            raise ValueError("trade_context_before_close")
        if self.fee_schedule is not None and (
            self.fee_schedule.inst_id != self.inst_id
            or not 0 <= self.frozen_at_ms - self.fee_schedule.observed_at_ms <= 300_000
        ):
            raise ValueError("trade_context_fee_identity_or_freshness")
        return self

    def identity(self):
        """Rates/TTL change treatment; refreshing the same rate is not a new sample."""
        value = self.model_dump(mode="json", exclude={"frozen_at_ms"})
        if value["fee_schedule"] is not None:
            value["fee_schedule"].pop("observed_at_ms")
        return value

    def treatment(self):
        value = self.identity()
        for key in ("source_close_ms", "expires_at_ms"):
            value.pop(key)
        return value

    def commission_check(self, decision):
        uncovered = ["slippage", "funding"] + (["limit_exit_nonfill"] if self.exit_order_type else [])
        if self.fee_schedule is None:
            return {"passed": False, "status": "unavailable", "scope": "commission_only",
                    "uncovered": uncovered}
        with localcontext() as ctx:
            ctx.prec = 64
            entry, stop, target, p = (Decimal(str(decision[k])) for k in (
                "entry_price", "stop_loss_price", "take_profit_price", "estimated_win_rate"))
            rate = self.fee_schedule.commission_rate
            risk, reward = abs(entry - stop), abs(target - entry)
            per_leg = self.commission_gate is not None or self.exit_order_type == "stop_market_tp_limit"
            entry_rate = rate
            win_exit_rate = rate
            loss_exit_rate = (max(Decimal(0), -self.fee_schedule.taker)
                              if per_leg and not self.stop_limit_exit else rate)
            win_fee = entry_rate * entry + win_exit_rate * target
            loss_fee = entry_rate * entry + loss_exit_rate * stop
            net_reward, net_risk = reward - win_fee, risk + loss_fee
            expectancy = (p * net_reward - (100 - p) * net_risk) / 100
            denominator = net_risk + net_reward
            breakeven = str(net_risk / denominator * 100) if denominator > 0 else None
            result = {"passed": net_reward > 0 and expectancy > 0, "status": "available",
                    "scope": "commission_only", "uncovered": uncovered,
                    "rate_assumption": "max_commission_no_rebate_both_legs",
                    "breakeven_win_rate": breakeven,
                    **{k: str(v) for k, v in dict(rate=rate, win_fee=win_fee, loss_fee=loss_fee,
                       gross_risk=risk, gross_reward=reward,
                       gross_expectancy=(p*reward-(100-p)*risk)/100,
                       win_fee_risk_multiple=win_fee/risk, loss_fee_risk_multiple=loss_fee/risk,
                       net_reward=net_reward, net_risk=net_risk, net_expectancy=expectancy,
                       ).items()}}
            if per_leg:
                result.update(rate_assumption="per_leg_no_rebate_plain_limits_conservative",
                              entry_rate=str(entry_rate), win_exit_rate=str(win_exit_rate),
                              loss_exit_rate=str(loss_exit_rate))
            if self.commission_gate == "net_rr_v1":
                from pa_agent.quality.contract import qualify_external_execution
                net_rr = net_reward / net_risk
                result.update(passed=qualify_external_execution(net_reward=net_reward,
                                  net_risk=net_risk, min_net_rr=self.min_net_rr),
                              gate=self.commission_gate, min_net_rr=str(self.min_net_rr),
                              net_rr=str(net_rr), diagnostic_expectancy=str(expectancy))
            return result

    def guidance(self):
        limit_guidance = (
            "。本轮止盈和止损均为last触发后原价限价退出；触价不代表成交，可能长期未成交。"
            "保护建立失败时应急退出也仅使用原结构SL限价，不自动改市价。"
            "主观概率仍指目标先于止损达到，不是限价成交保证；佣金方程未覆盖退出未成交风险。"
            if self.stop_limit_exit else "")
        if self.exit_order_type == "stop_market_tp_limit":
            limit_guidance = ("。本轮止损以last触发市价退出，止盈以last触发原价限价退出。"
                              "市价止损可能滑点或执行失败，Host跟踪实际成交与剩余仓位；"
                              "止盈触价不保证成交。保护失败时按冻结协议reduce-only市价应急。")
        if self.protection_binding:
            limit_guidance += ("开仓已预绑定交易所保护，主单全成或部分成交撤余后才由交易所生成；"
                               "不承诺原子保护、部分成交期间无窗口或退出成交。")
        gate_guidance = (f"本轮佣金后执行资格为净收益为正且净RR至少{self.min_net_rr}；"
                         "原始概率的佣金后期望仅作诊断，毛Trader Equation保持。"
                         if self.commission_gate else "")
        if self.commission_entry_basis:
            gate_guidance += ('突破候选按真实tick及冻结容忍的最坏允许入场价复算净RR，'
                              '原触发价、结构SL和目标各自保留。')
        entry_guidance = ("当前Demo支持普通限价及突破stop-limit；突破触发后仍可能不成交，"
                          "入场限价容忍由冻结政策确定，结构SL与目标保持，市价入场尚不执行。"
                          if self.stop_entry_policy else
                          "当前Demo只执行普通限价；不为适配执行器强造限价。")
        fee_guidance = (
            "Host保留毛方程，并按腿复算赢/亏佣金：普通限价不保证maker，"
            "以maker/taker中较高的非返佣费率保守计入；市价腿按taker且不计返佣。"
            if self.commission_gate == "net_rr_v1" else
            "Host保留毛方程，并按两边较高收费、不计返佣复算赢/亏两种佣金后的方程；")
        return ("冻结交易约束（仅本轮Stage 2，时间为UTC epoch毫秒）："
                + json.dumps(self.model_dump(mode="json"), ensure_ascii=False)
                + limit_guidance + gate_guidance
                + "。有效期从source_close_ms起算，只撤未成交余量，不是持仓时限；分析交付也消耗可挂单时间。"
                "在已有entry_reachability中判断本期限内的路径及反证，区分触达可能性与成交后TP先于SL的概率，"
                "不编造精确成交率，不强迫每次有候选。" + entry_guidance +
                fee_guidance +
                "费率不可用时保留分析但不执行新候选。滑点与资金费未知，佣金后通过不等于总成本后必有优势。"
                "佣金检查由Host执行，不必为费用另造wait理由；按证据给出原始候选与未校准概率，"
                "不得为了通过净方程扩大结构SL、目标或上调概率；不改变旧单、金额或本轮到期时间。")


def frame_trade_context(frame):
    value = (getattr(frame, "data_metadata", {}) or {}).get("trade_execution_context")
    if value is None:
        return None
    context = TradeExecutionContext.model_validate(value)
    from pa_agent.execution.demo_contracts import MAPPINGS
    if (getattr(frame, "timeframe", None) != "1h"
        or MAPPINGS.get(getattr(frame, "symbol", None)) != context.inst_id
        or not frame.bars
        or int(frame.bars[0].ts_open) + 3_600_000 != context.source_close_ms):
        raise ValueError("trade_context_frame_mismatch")
    return context

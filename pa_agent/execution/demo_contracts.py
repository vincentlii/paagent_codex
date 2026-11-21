"""Demo-only execution values; no model, credentials or database authority."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator
from pa_agent.operations.demo_settings import DemoExecutionPolicy
from pa_agent.ai.take_profit_policy import FixedRiskRewardPolicy
from pa_agent.ai.trade_execution_context import FeeSchedule, TradeExecutionContext

Positive = Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]
EventId = Annotated[str, Field(pattern=r"^[0-9]{1,64}$")]
MAPPINGS = {"BTCUSDT": "BTC-USDT-SWAP", "ETHUSDT": "ETH-USDT-SWAP", "XAUUSDT": "XAU-USDT-SWAP"}
RECONCILIATION_SECTIONS = frozenset({"orders", "algos", "fills", "bills", "positions", "account", "contracts"})


def is_reconciled(coverage: object) -> bool:
    return (isinstance(coverage, Mapping)
            and RECONCILIATION_SECTIONS.issubset(coverage)
            and all(value is True for value in coverage.values()))


def demo_account_scope(account_key: str) -> str:
    return hashlib.sha256(("fee:" + account_key).encode()).hexdigest()


def definite_rejection_code(value: object) -> str | None:
    if type(value) not in (str, int):
        return None
    code = str(value)
    if not re.fullmatch(r"[0-9]{1,8}", code) or int(code) == 0 or 50000 <= int(code) <= 50099:
        return None
    return code


def canonical(value: object) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class MixedExitAcceptance(StrictModel):
    inst_id: str
    disposition: Literal["limit", "trigger"]
    protection_binding: Literal["independent", "entry_attached"]

    @model_validator(mode="after")
    def check_instrument(self) -> Self:
        if self.inst_id not in MAPPINGS.values():
            raise ValueError("unsupported_instrument")
        return self


class DemoConfig(StrictModel):
    enabled: bool = False
    entry_enabled: bool = False
    execution_target: Literal["paper", "okx_demo"] = "paper"
    notional_usdt: Positive = Decimal("500")
    leverage: Positive = Decimal("3")
    symbols: tuple[str, ...] = ("BTC-USDT-SWAP",)
    cutover_id: str = ""
    cutover_started_at_ms: int = 0
    # Must be pinned by explicit private read-only preflight, never inferred on entry.
    account_key: str = ""
    accepted_symbols: tuple[str, ...] = ()
    independent_accepted_symbols: tuple[str, ...] = ()
    attached_accepted_symbols: tuple[str, ...] = ()
    mixed_exit_accepted_symbols: tuple[str, ...] = ()  # Historical config shape only.
    mixed_exit_acceptances: tuple[MixedExitAcceptance, ...] = ()
    trigger_accepted_symbols: tuple[str, ...] = ()

    @model_serializer(mode="wrap")
    def preserve_legacy_shape(self, handler):
        value = handler(self)
        if not self.attached_accepted_symbols:
            value.pop("attached_accepted_symbols", None)
        if not self.mixed_exit_accepted_symbols:
            value.pop("mixed_exit_accepted_symbols", None)
        if not self.mixed_exit_acceptances:
            value.pop("mixed_exit_acceptances", None)
        if not self.trigger_accepted_symbols:
            value.pop("trigger_accepted_symbols", None)
        return value

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.notional_usdt != 500 or self.leverage != 3:
            raise ValueError("fixed_500_leverage_3_protocol")
        if len(set(self.mixed_exit_acceptances)) != len(self.mixed_exit_acceptances):
            raise ValueError("duplicate_mixed_exit_acceptance")
        if any(
            s not in MAPPINGS.values()
            for s in (self.symbols + self.accepted_symbols + self.independent_accepted_symbols
                      + self.attached_accepted_symbols + self.mixed_exit_accepted_symbols
                      + self.trigger_accepted_symbols)
        ):
            raise ValueError("unsupported_instrument")
        if self.entry_enabled and (
            not self.enabled
            or self.execution_target != "okx_demo"
            or not self.cutover_id
            or not self.account_key
        ):
            raise ValueError("entry_requires_explicit_cutover_and_account")
        return self


@dataclass(frozen=True)
class DemoPaths:
    root: Path

    @property
    def intents(self) -> Path:
        return self.root / "intents"

    @property
    def receipts(self) -> Path:
        return self.root / "receipts"

    @property
    def state_db(self) -> Path:
        return self.root / "state" / "execution.sqlite3"

    @property
    def projection(self) -> Path:
        return self.root / "projection" / "demo.json"

    @property
    def control(self) -> Path:
        return self.intents / "control.json"


def resolve_demo_paths(paths: object, *, environ: Mapping[str, str]) -> DemoPaths:
    return DemoPaths(
        Path(environ.get("PA_AGENT_EXECUTION_HOME") or (paths.state_root / "execution"))
    )


class FrozenSourceClose(StrictModel):
    protocol: Literal["source_bar_close_v1"] = "source_bar_close_v1"
    price: Positive
    price_time_ms: int = Field(strict=True, gt=0)
    observed_at_ms: int | None = Field(default=None, strict=True, gt=0)


class DemoIntent(StrictModel):
    schema_version: Literal["okx_demo_intent_v1", "okx_demo_intent_v2", "okx_demo_intent_v3"] = "okx_demo_intent_v1"
    cutover_id: str = Field(min_length=1, max_length=160)
    task_id: str = Field(min_length=1, max_length=160)
    run_id: str = Field(min_length=1, max_length=160)
    pipeline: Literal["pa_vpa_joint", "pa_only", "pa_shadow"]
    source_identity: dict[str, str]
    source_spec: dict[str, str | float]
    market_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    record_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_bar_ms: int = Field(gt=0)
    timeframe: Literal["1h"] = "1h"
    generated_at_ms: int = Field(gt=0)
    fresh_until_ms: int = Field(gt=0)
    expires_at_ms: int = Field(gt=0)
    inst_id: str
    disposition: Literal["limit", "trigger", "no_trade", "rejected"]
    side: Literal["buy", "sell"] | None = None
    entry: Positive | None = None
    stop: Positive | None = None
    tp1: Positive | None = None
    source_reason: str = Field(default="", max_length=2400)
    demo_execution_policy: DemoExecutionPolicy | None = None
    take_profit_policy: FixedRiskRewardPolicy | None = None
    price_adjustment: dict | None = None
    trade_execution_context: TradeExecutionContext | None = None
    entry_limit_price: Positive | None = None
    source_close_reference: FrozenSourceClose | None = None
    content_digest: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_serializer(mode="wrap")
    def serialize_legacy_price_shape(self, handler):
        value = handler(self)
        if self.price_adjustment is None:
            value.pop("price_adjustment", None)
        if self.trade_execution_context is None:
            value.pop("trade_execution_context", None)
        if self.entry_limit_price is None:
            value.pop("entry_limit_price", None)
        if self.source_close_reference is None:
            value.pop("source_close_reference", None)
        return value

    @property
    def independent(self):
        return self.schema_version in {"okx_demo_intent_v2", "okx_demo_intent_v3"}

    @property
    def executable(self):
        return self.disposition in {"limit", "trigger"}

    def digest_payload(self):
        # v1 null price fields participate in the original digest; only this
        # optional extension is omitted for pre-settings intents.
        excluded = {"content_digest"}
        if self.demo_execution_policy is None:
            excluded.add("demo_execution_policy")
        if self.take_profit_policy is None:
            excluded.add("take_profit_policy")
        if self.price_adjustment is None:
            excluded.add("price_adjustment")
        if self.trade_execution_context is None:
            excluded.add("trade_execution_context")
        if self.entry_limit_price is None:
            excluded.add("entry_limit_price")
        if self.source_close_reference is None:
            excluded.add("source_close_reference")
        return self.model_dump(mode="json", exclude=excluded)

    @classmethod
    def seal(cls, values: dict) -> Self:
        # Validate and normalize Decimal representations before hashing.
        parsed = cls.model_validate(
            values | {"content_digest": "0" * 64}, context={"sealing": True}
        )
        payload = parsed.digest_payload()
        return cls.model_validate(payload | {"content_digest": digest(payload)})

    @model_validator(mode="after")
    def check(self, info) -> Self:
        if self.inst_id != MAPPINGS.get(self.source_identity.get("symbol")):
            raise ValueError("source_target_mapping_mismatch")
        if self.fresh_until_ms <= self.generated_at_ms or self.expires_at_ms < self.fresh_until_ms:
            raise ValueError("invalid_expiry")
        if self.source_close_reference and (
            self.source_close_reference.price_time_ms != self.source_bar_ms + 3_600_000
            or self.source_close_reference.observed_at_ms is not None
            and not self.source_close_reference.price_time_ms <= self.source_close_reference.observed_at_ms <= self.generated_at_ms
        ):
            raise ValueError("source_reference_time_mismatch")
        if self.executable and any(
            v is None for v in (self.side, self.entry, self.stop, self.tp1)
        ):
            raise ValueError("missing_limit_prices")
        if not self.executable and any(
            v is not None for v in (self.side, self.entry, self.stop, self.tp1)
        ):
            raise ValueError("non_limit_has_prices")
        context = self.trade_execution_context
        if self.disposition == "trigger":
            if (self.schema_version != "okx_demo_intent_v3" or self.entry_limit_price is None
                    or context is None or context.stop_entry_policy is None
                    or self.demo_execution_policy is None
                    or self.demo_execution_policy.stop_entry_policy != context.stop_entry_policy
                    or self.price_adjustment is None):
                raise ValueError("trigger_requires_frozen_execution_policy")
            tick = Decimal(str(self.price_adjustment["policy"]["tick_size"]))
            if self.entry_limit_price != context.stop_entry_policy.limit_price(self.entry, self.stop, self.side, tick):
                raise ValueError("trigger_limit_policy_mismatch")
        elif self.entry_limit_price is not None:
            raise ValueError("non_trigger_has_entry_limit")
        if context is not None:
            policy = self.demo_execution_policy
            if policy is not None and (
                context.min_net_rr != policy.min_net_rr
                or (policy.min_net_rr is not None) != (context.commission_gate == 'net_rr_v1')
                or context.stop_entry_policy != policy.stop_entry_policy
                or policy.stop_exit_mode is not None and context.protection_mode != (
                    'stop_market_tp_limit' if policy.stop_exit_mode == 'market' else 'limit')
            ):
                raise ValueError('frozen_execution_policy_mismatch')
            if context.exit_order_type in {"limit", "stop_market_tp_limit"} and not self.independent:
                raise ValueError("limit_exit_requires_independent_plan")
            if (context.inst_id != self.inst_id or context.source_close_ms != self.source_bar_ms + 3_600_000
                or self.demo_execution_policy is None
                or context.limit_validity_hours != self.demo_execution_policy.limit_validity_hours
                or self.expires_at_ms != context.expires_at_ms
                or context.frozen_at_ms > self.generated_at_ms):
                raise ValueError("trade_context_intent_binding_mismatch")
            if self.executable and context.fee_schedule is None:
                raise ValueError("commission_unavailable")
        if self.executable and self.take_profit_policy is not None:
            if self.tp1 != self.take_profit_policy.target(
                self.entry, self.stop, "做多" if self.side == "buy" else "做空"
            ):
                raise ValueError("fixed_rr_target_mismatch")
        if self.price_adjustment is not None:
            from pa_agent.ai.execution_price_policy import ExecutionPricePolicy, adjusted_decision
            policy = ExecutionPricePolicy.model_validate(self.price_adjustment["policy"])
            if policy.inst_id != self.inst_id or not self.executable:
                raise ValueError("execution_price_binding_mismatch")
            fixed = self.take_profit_policy.model_dump(mode="json") if self.take_profit_policy else None
            if fixed != self.price_adjustment.get("take_profit_policy"):
                raise ValueError("execution_price_target_policy_mismatch")
            original = {"order_type": "突破单" if self.disposition == "trigger" else "限价单", "order_direction": "做多" if self.side == "buy" else "做空",
                        **self.price_adjustment["original_prices"]}
            effective = adjusted_decision({"decision": original, "execution_disposition": {
                "price_adjustment": self.price_adjustment}})
            if any(value != Decimal(str(effective[key])) for key, value in (
                ("entry_price", self.entry), ("stop_loss_price", self.stop), ("take_profit_price", self.tp1))):
                raise ValueError("execution_price_projection_mismatch")
        if not (info.context or {}).get("sealing"):
            if digest(self.digest_payload()) != self.content_digest:
                raise ValueError("intent_digest_mismatch")
        return self


class DemoContract(StrictModel):
    inst_id: str
    ct_type: Literal["linear"] = "linear"
    settle_ccy: Literal["USDT"] = "USDT"
    tick: Positive
    lot: Positive
    minimum: Positive
    maximum_limit: Positive
    maximum_market: Positive
    ct_val: Positive
    ct_mult: Positive
    observed_at_ms: int


class DemoOrderRequest(StrictModel):
    environment: Literal["okx_demo_v1"] = "okx_demo_v1"
    account_key: str = Field(min_length=1)
    inst_id: str
    side: Literal["buy", "sell"]
    client_id: str = Field(pattern=r"^pad[a-f0-9]{29}$")
    px: Positive
    sz: Positive
    stop: Positive
    tp1: Positive
    notional: Positive
    margin: Positive
    exp_time_ms: int
    contract_digest: str
    attached_algo_client_id: str | None = Field(default=None, pattern=r"^pad[a-f0-9]{29}$")
    exit_order_type: Literal["market", "limit", "stop_market_tp_limit"] | None = None
    trigger_price: Positive | None = None

    @model_serializer(mode="wrap")
    def preserve_legacy_shape(self, handler):
        value = handler(self)
        if self.attached_algo_client_id is None:
            value.pop("attached_algo_client_id", None)
        if self.exit_order_type is None:
            value.pop("exit_order_type", None)
        if self.trigger_price is None:
            value.pop("trigger_price", None)
        return value


class DemoSyncRange(StrictModel):
    """A fixed, resumable API-visible interval, paginated by billId, not time."""

    model_config = ConfigDict(frozen=False)

    begin_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    after: EventId | None = None
    anchor_id: EventId | None = None
    head_id: EventId | None = None
    head_ts_ms: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def ordered_range(self):
        if self.begin_ms > self.end_ms:
            raise ValueError("invalid_event_sync_range")
        return self


class DemoEventSync(StrictModel):
    """Account/filter-bound coverage. Last event identity never stands for time coverage."""

    model_config = ConfigDict(frozen=False)

    schema_version: Literal["okx_event_sync_v1"] = "okx_event_sync_v1"
    account_key: str = Field(min_length=1)
    stream: Literal["fills", "bills"]
    query_filter: dict[str, str]
    origin_ms: int = Field(default=0, ge=0)
    through_ms: int = Field(default=0, ge=0)
    last_id: EventId | None = None
    last_ts_ms: int = Field(default=0, ge=0)
    pending: DemoSyncRange | None = None
    status: Literal[
        "ready", "backfill_pending", "anchor_not_found", "history_expired",
        "unavailable", "invalid_page", "event_conflict", "clock_reversed",
    ] = "backfill_pending"

    @model_validator(mode="after")
    def consistent_scope(self):
        expected = {"instType": "SWAP"} if self.stream == "fills" else {}
        if self.query_filter != expected or (self.through_ms and self.through_ms < self.origin_ms):
            raise ValueError("invalid_event_sync_scope")
        if self.pending and self.through_ms and (
            self.pending.end_ms < self.through_ms or self.pending.begin_ms > self.through_ms
            or self.pending.anchor_id is not None
        ):
            raise ValueError("invalid_event_sync_progress")
        return self


class DemoSnapshot(StrictModel):
    observed_at_ms: int
    server_time_ms: int
    account_key: str
    account_mode: str
    position_mode: str
    equity: Decimal | None = None
    available: Decimal | None = None
    contracts: tuple[DemoContract, ...] = ()
    fee_schedules: tuple[FeeSchedule, ...] = ()
    orders: tuple[dict[str, str], ...] = ()
    algos: tuple[dict[str, str], ...] = ()
    positions: tuple[dict[str, str], ...] = ()
    fills: tuple[dict[str, str], ...] = ()
    bills: tuple[dict[str, str], ...] = ()
    leverage: dict[str, str] = {}
    quotes: dict[str, dict[str, str]] = {}
    coverage: dict[str, bool] = {}
    event_sync: dict[str, DemoEventSync] = {}
    server_time_received_at_ms: Annotated[int, Field(strict=True, gt=0)] | None = None

    def has_current_account_clock(self, now_ms: int) -> bool:
        """Check server skew against receipt and account freshness against current time."""
        received_at = self.server_time_received_at_ms
        if received_at is None:
            # Historical projections and callers can lack a dedicated time receipt.
            received_at = now_ms
        return (self.server_time_ms > 0
                and self.observed_at_ms <= received_at <= now_ms
                and 0 <= now_ms - self.observed_at_ms <= 30_000
                and abs(self.server_time_ms - received_at) <= 5_000)


class DemoReceipt(StrictModel):
    intent_digest: str
    task_id: str
    cutover_id: str
    disposition: str
    reason: str = ""
    accepted_at_ms: int


def client_id(account: str, intent: DemoIntent, leg: str, generation: int) -> str:
    return (
        "pad"
        + digest(["okx_demo_v1", account, intent.cutover_id, intent.task_id, leg, generation])[:29]
    )

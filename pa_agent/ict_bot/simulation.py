"""Deterministic one-plan ICT counterfactual lifecycle, without broker authority.

The versioned fill policy is deliberately explicit: limit touch is hypothetical,
stops use a stop-market OHLC assumption, gaps use adverse open, and unknowable
intrabar order remains ambiguous. This is not the existing PA/Demo protocol.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import Decimal

from pa_agent.ict_bot.snapshot import SYMBOLS, Candle
from pa_agent.ict_bot.wake import _integer, _price

MINUTE = 60_000


def _number(value):
    return format(value.normalize(), "f")


def _payload(value):
    return {k: _number(v) if isinstance(v, Decimal) else v for k, v in asdict(value).items()}


def next_minute(available_ms):
    return (available_ms // MINUTE + 1) * MINUTE


@dataclass(frozen=True)
class Plan:
    id: str
    symbol: str
    side: str
    entry: Decimal
    stop: Decimal
    target: Decimal
    available_ms: int
    expires_ms: int

    def __post_init__(self):
        _integer(self.available_ms, "plan availability")
        _integer(self.expires_ms, "entry expiry")
        for value in (self.entry, self.stop, self.target):
            _price(value)
        if (
            not self.id
            or self.symbol not in SYMBOLS
            or self.side not in ("buy", "sell")
            or self.expires_ms <= next_minute(self.available_ms)
        ):
            raise ValueError("invalid plan identity or entry lifetime")
        valid = (
            self.stop < self.entry < self.target
            if self.side == "buy"
            else self.target < self.entry < self.stop
        )
        if not valid:
            raise ValueError("invalid structural order geometry")


@dataclass(frozen=True)
class Command:
    id: str
    plan_id: str
    expected_revision: int
    action: str
    available_ms: int
    fraction: Decimal | None = None
    new_stop: Decimal | None = None

    def __post_init__(self):
        _integer(self.available_ms, "command availability")
        _integer(self.expected_revision, "state revision")
        if (
            not self.id
            or not self.plan_id
            or self.action not in ("hold", "cancel", "exit", "reduce", "amend_stop")
        ):
            raise ValueError("unsupported management command")
        if self.action == "reduce":
            if (
                not isinstance(self.fraction, Decimal)
                or not self.fraction.is_finite()
                or not Decimal(0) < self.fraction <= Decimal(1)
            ):
                raise ValueError("reduce requires an explicit fraction of remaining quantity")
        elif self.fraction is not None:
            raise ValueError("unexpected quantity fraction")
        if self.action == "amend_stop":
            _price(self.new_stop)
        elif self.new_stop is not None:
            raise ValueError("unexpected stop price")


class Simulation:
    """Pure, replayable execution math; the caller/LLM owns professional decisions.

    Quantity starts at one normalized unit, not a real account size. No automatic
    risk progression, pyramiding, fixed trailing formula or forced session exit.
    Persist the input plan, commands and bars to reproduce this state exactly.
    """

    def __init__(self, plan: Plan):
        self.plan = plan
        self.status = "pending"
        self.revision = 0
        self.quantity = Decimal(0)
        self.stop = plan.stop
        self.entry_time_ms = None
        self.realized = Decimal(0)
        self.exit_reason = None
        self.last_open = None
        self._bars = {}
        self._commands = {}
        self._pending = []
        self.events = []
        self.command_results = []

    @property
    def risk(self):
        return abs(self.plan.entry - self.plan.stop)

    @property
    def sign(self):
        return Decimal(1) if self.plan.side == "buy" else Decimal(-1)

    def queue(self, command: Command):
        value = _payload(command)
        if command.id in self._commands:
            if self._commands[command.id] != value:
                raise ValueError("conflicting management command identity")
            return
        if command.plan_id != self.plan.id:
            raise ValueError("management plan identity differs")
        if command.available_ms < self.plan.available_ms:
            raise ValueError("command is in the past relative to its plan")
        if self.last_open is not None and command.available_ms < self.last_open + MINUTE:
            raise ValueError("command is in the past relative to processed prices")
        if len(self._pending) >= 16:
            raise ValueError("management queue capacity exceeded")
        self._commands[command.id] = value
        self._pending.append(command)
        self._pending.sort(key=lambda c: (next_minute(c.available_ms), c.id))

    def _event(self, kind, at, **values):
        self.events.append({"kind": kind, "at_ms": at, **values})

    def _ambiguous(self, reason, at):
        self.status = "ambiguous"
        self.exit_reason = reason
        self.revision += 1
        self._event("ambiguous", at, reason=reason)

    def _close(self, price, quantity, at, reason):
        self.realized += self.sign * (price - self.plan.entry) * quantity
        self.quantity -= quantity
        self.revision += 1
        self._event("exit", at, quantity=_number(quantity), price=_number(price), reason=reason)
        if self.quantity == 0:
            self.status, self.exit_reason = "closed", reason

    def _open_exit(self, bar):
        if self.status != "open":
            return
        stop_hit = bar.open <= self.stop if self.plan.side == "buy" else bar.open >= self.stop
        target_hit = (
            bar.open >= self.plan.target
            if self.plan.side == "buy"
            else bar.open <= self.plan.target
        )
        if stop_hit:
            self._close(bar.open, self.quantity, bar.open_ms, "adverse_open_stop_assumption")
        elif target_hit:
            self._close(self.plan.target, self.quantity, bar.open_ms, "target_limit_assumption")

    def _apply_commands(self, bar):
        remaining = []
        for command in self._pending:
            effective = next_minute(command.available_ms)
            if effective > bar.open_ms:
                remaining.append(command)
                continue
            if command.expected_revision != self.revision:
                result = "stale_state"
            elif self.status not in ("pending", "open"):
                result = "inactive_plan"
            elif command.action == "hold":
                result = "applied"
            elif command.action == "cancel":
                if self.status == "pending":
                    marketable = (
                        bar.open <= self.plan.entry
                        if self.plan.side == "buy"
                        else bar.open >= self.plan.entry
                    )
                    if marketable and bar.open_ms < self.plan.expires_ms:
                        self._ambiguous("cancel_entry_open_order_unknown", bar.open_ms)
                        result = "ambiguous_order"
                    else:
                        self.status = "cancelled"
                        self.revision += 1
                        self.exit_reason = "cancelled_before_entry"
                        result = "applied"
                else:
                    result = "not_pending"
            elif self.status != "open":
                result = "not_open"
            elif command.action in ("exit", "reduce"):
                fraction = command.fraction if command.action == "reduce" else Decimal(1)
                self._close(
                    bar.open, self.quantity * fraction, bar.open_ms, "active_exit_assumption"
                )
                result = "applied"
            else:
                tighter = (
                    self.stop <= command.new_stop < bar.open
                    if self.plan.side == "buy"
                    else self.stop >= command.new_stop > bar.open
                )
                if tighter:
                    self.stop = command.new_stop
                    self.revision += 1
                    result = "applied"
                else:
                    result = "rejected_risk_increase"
            self.command_results.append(
                {"id": command.id, "status": result, "effective_ms": bar.open_ms}
            )
        self._pending = remaining

    def advance(self, bar: Candle):
        if bar.symbol != self.plan.symbol or bar.timeframe != "1m" or not bar.confirmed:
            raise ValueError("simulation needs same-market confirmed 1m source bars")
        value = bar.to_dict()
        value.pop("known_at_ms")
        if bar.open_ms in self._bars:
            if value != self._bars[bar.open_ms]:
                raise ValueError("conflicting frozen simulation bar")
            return
        if self.last_open is not None and bar.open_ms < self.last_open:
            raise ValueError("backward simulation path")
        self._bars[bar.open_ms] = value
        activation = next_minute(self.plan.available_ms)
        if bar.open_ms < activation:
            return
        expected = activation if self.last_open is None else self.last_open + MINUTE
        self.last_open = bar.open_ms
        if self.status in ("pending", "open") and bar.open_ms != expected:
            self._ambiguous("missing_price_path", bar.open_ms)
            return
        # Old protection wins a known open gap before a newly available change.
        self._open_exit(bar)
        self._apply_commands(bar)
        entered_intrabar = False
        if self.status == "pending":
            if bar.open_ms >= self.plan.expires_ms:
                self.status, self.exit_reason = "expired", "entry_not_triggered"
                self.revision += 1
                self._event("expired", bar.open_ms)
                return
            marketable = (
                bar.open <= self.plan.entry
                if self.plan.side == "buy"
                else bar.open >= self.plan.entry
            )
            touched = (
                bar.low <= self.plan.entry
                if self.plan.side == "buy"
                else bar.high >= self.plan.entry
            )
            if touched:
                if not marketable and self.plan.expires_ms < bar.close_ms:
                    self._ambiguous("entry_order_unknown_around_expiry", bar.open_ms)
                    return
                entered_intrabar = not marketable
                self.status, self.quantity = "open", Decimal(1)
                self.entry_time_ms = bar.open_ms if marketable else bar.close_ms
                self.revision += 1
                self._event(
                    "entry",
                    self.entry_time_ms,
                    price=_number(self.plan.entry),
                    time_basis="open" if marketable else "within_bar_exact_time_unknown",
                )
                if marketable:
                    self._open_exit(bar)
        if self.status != "open":
            return
        stop_hit = bar.low <= self.stop if self.plan.side == "buy" else bar.high >= self.stop
        target_hit = (
            bar.high >= self.plan.target if self.plan.side == "buy" else bar.low <= self.plan.target
        )
        if entered_intrabar and (stop_hit or target_hit):
            self._ambiguous("same_bar_entry_exit_order_unknown", bar.close_ms)
        elif stop_hit:
            reason = "stop_priority_assumption" if target_hit else "stop_market_assumption"
            self._close(self.stop, self.quantity, bar.close_ms, reason)
        elif target_hit:
            self._close(self.plan.target, self.quantity, bar.close_ms, "target_limit_assumption")

    def to_dict(self):
        finished = self.status in ("closed", "expired", "cancelled")
        return {
            "schema_version": "ict_counterfactual_lifecycle_v1",
            "plan": _payload(self.plan),
            "status": self.status,
            "revision": self.revision,
            "quantity": _number(self.quantity),
            "effective_stop": _number(self.stop),
            "entry_time_ms": self.entry_time_ms,
            "entry_time_exact": self.entry_time_ms is not None
            and any(e["kind"] == "entry" and e["time_basis"] == "open" for e in self.events),
            "gross_r": _number(self.realized / self.risk) if finished else None,
            "realized_component_r": _number(self.realized / self.risk),
            "net_r": None,
            "cost_coverage": {
                "commission": "unknown",
                "spread": "unknown",
                "slippage": "unknown",
                "funding": "unknown",
            },
            "exit_reason": self.exit_reason,
            "closed_trade": self.status == "closed",
            "fill_basis": "ohlc_touch_counterfactual_not_actual_fill",
            "protection_policy": "ohlc_stop_market_assumption_v1",
            "command_results": [dict(x) for x in self.command_results],
            "events": [dict(x) for x in self.events],
            "exchange_execution_enabled": False,
        }

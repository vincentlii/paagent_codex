"""Paper admission and lifecycle for one explicitly approved ICT plan."""

from decimal import ROUND_DOWN, Decimal
from itertools import pairwise
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from .playbook_market import MINUTE, Bar
from .scenarios import ManagementRule, Scenario

D = Decimal
COST_CAP = D("0.1")
EXPECTED_COST_MODEL = "expected_p035_v1"
STRESS_COST_MODEL = "stress_taker_v1"
CostModel = Literal["expected_p035_v1", "stress_taker_v1"]
EXPECTED_WIN_WEIGHT = D("0.35")
PAPER_RECOVERY_ONLY = "paper_recovery_only"
MODEL_ENTRY_BLOCKERS = (
    "release_not_active",
    "batch_stopped",
    "batch_state_unavailable",
    PAPER_RECOVERY_ONLY,
)


def validate_cost_model(value):
    if value not in (None, EXPECTED_COST_MODEL, STRESS_COST_MODEL):
        raise ValueError("unknown admission cost model")
    return value


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Target(Contract):
    price: Decimal = Field(gt=0)
    fraction: Decimal = Field(gt=0, le=1)


class Script(Contract):
    snapshot: str = Field(min_length=1)
    mode: Literal["observe", "approved", "no_trade", "armed"]
    thesis: str = Field(min_length=1)
    refs: tuple[str, ...] = Field(max_length=32)
    expires: int = Field(gt=0)
    direction: Literal["long", "short"] | None = None
    entry: Decimal | None = Field(default=None, gt=0)
    stop: Decimal | None = Field(default=None, gt=0)
    targets: tuple[Target, ...] = Field(default=(), max_length=3)
    invalidation: Decimal | None = Field(default=None, gt=0)
    break_even_after_first: bool = False
    watch: Decimal | None = Field(default=None, gt=0)
    structure_ref: str | None = None
    scenarios: tuple[Scenario, ...] = Field(default=(), max_length=3)
    grade: Literal["A+", "A", "B"] = "A+"
    management: tuple[ManagementRule, ...] = Field(default=(), max_length=8)

    @model_validator(mode="after")
    def validate_intent(self):
        if (self.mode == "armed") != bool(self.scenarios):
            raise ValueError("only an armed response carries one to three conditional scenarios")
        if len({s.scenario_id for s in self.scenarios}) != len(self.scenarios):
            raise ValueError("conditional scenario IDs must be unique")
        if self.mode != "approved":
            if any(
                x is not None
                for x in (
                    self.direction,
                    self.entry,
                    self.stop,
                    self.invalidation,
                    self.structure_ref,
                )
            ):
                raise ValueError("unapproved script cannot carry an executable plan")
            if self.targets or self.break_even_after_first or self.management:
                raise ValueError("unapproved script cannot carry management orders")
            if (self.watch is not None) != (self.mode == "observe"):
                raise ValueError("only an observation script has a watch level")
            return self
        if (
            self.watch is not None
            or self.direction is None
            or self.entry is None
            or self.stop is None
            or not self.targets
            or self.structure_ref not in self.refs
        ):
            raise ValueError("approved plan requires entry, stop, targets and structure")
        sign = self.sign
        if sign * (self.entry - self.stop) <= 0:
            raise ValueError("stop is on the wrong side")
        if self.invalidation is not None and sign * (self.invalidation - self.entry) <= 0:
            raise ValueError("pending invalidation is on the wrong side")
        levels = [self.entry, *(t.price for t in self.targets)]
        if any(sign * (b - a) <= 0 for a, b in pairwise(levels)):
            raise ValueError("targets must be ordered in the trade direction")
        if sum(t.fraction for t in self.targets) != 1:
            raise ValueError("target fractions must sum to one")
        for rule in self.management:
            if any(value is not None and value.value is None for value in (rule.level, rule.stop)):
                raise ValueError("approved management prices must already be bound")
            if rule.when == "target_filled" and rule.target_number > len(self.targets):
                raise ValueError("management refers to an absent target")
            proposed = self.entry if rule.to_entry else rule.stop.value if rule.stop else None
            if proposed is not None and sign * (proposed - self.stop) < 0:
                raise ValueError("management cannot widen the original stop")
        return self

    @property
    def sign(self):
        return 1 if self.direction == "long" else -1


class Quote(Contract):
    market: str
    known: int = Field(ge=0)
    expires: int = Field(gt=0)
    basis: Literal["paper_observed_inputs", "historical_assumption"]
    bid: Decimal = Field(gt=0)
    ask: Decimal = Field(gt=0)
    maker: Decimal = Field(ge=0, lt=1)
    taker: Decimal = Field(ge=0, lt=1)
    slippage: Decimal = Field(ge=0)
    funding_per_unit: Decimal = Field(ge=0)
    expected_funding_per_unit: Decimal | None = Field(default=None, ge=0)
    depth_quantity: Decimal = Field(gt=0)
    tick: Decimal = Field(gt=0)
    lot: Decimal = Field(gt=0)
    multiplier: Decimal = Field(gt=0)
    min_notional: Decimal = Field(gt=0)
    public_evidence: dict | None = None

    @model_validator(mode="after")
    def check_funding_bounds(self):
        if (
            self.expected_funding_per_unit is not None
            and self.expected_funding_per_unit > self.funding_per_unit
        ):
            raise ValueError("expected funding exceeds the frozen stress funding allowance")
        return self

    @model_serializer(mode="wrap")
    def compatible_dump(self, handler):
        value = handler(self)
        if self.expected_funding_per_unit is None:
            value.pop("expected_funding_per_unit", None)
        return value


def admit(
    plan,
    quote,
    market,
    delivery,
    risk_cash,
    *,
    cost_model=None,
    evidence=None,
    taker_targets=False,
):
    validate_cost_model(cost_model)
    if cost_model is not None and evidence is not None:
        evidence["model"] = cost_model
    if quote is None or quote.market != market or not quote.known <= delivery < quote.expires:
        return "cost_inputs_unavailable", None
    if quote.bid >= quote.ask:
        return "invalid_book", None
    prices = (plan.entry, plan.stop, *(t.price for t in plan.targets))
    if any(p % quote.tick for p in prices):
        return "off_grid", None
    if (plan.sign == 1 and plan.entry >= quote.ask) or (
        plan.sign == -1 and plan.entry <= quote.bid
    ):
        return "post_only_would_cross", None
    distance = abs(plan.entry - plan.stop)
    spread = quote.ask - quote.bid
    adverse = max(quote.slippage, spread)
    if cost_model == EXPECTED_COST_MODEL:
        adverse = max(adverse, quote.tick)
    # Stress a taker exit across the declared price range, without a win-rate prior.
    fee = plan.entry * quote.maker + (max(prices) + adverse) * quote.taker
    stress_points = fee + adverse + quote.funding_per_unit
    cost_points = stress_points
    route_points = None
    if cost_model == EXPECTED_COST_MODEL:
        if quote.expected_funding_per_unit is None:
            return "cost_inputs_unavailable", None
        weight = EXPECTED_WIN_WEIGHT
        entry_fee = plan.entry * quote.maker
        target_notional = sum(target.price * target.fraction for target in plan.targets)
        target_fee = target_notional * quote.maker
        stop_fee = plan.stop * quote.taker
        stop_slippage = max(quote.tick, spread)
        half_spread = spread / 2
        cost_points = (
            entry_fee
            + weight * target_fee
            + (1 - weight) * (stop_fee + stop_slippage)
            + half_spread
            + quote.expected_funding_per_unit
        )
        if taker_targets:
            route_points = cost_points + weight * target_notional * (quote.taker - quote.maker)
        if evidence is not None:
            evidence.update(
                p=str(weight),
                entry_maker_points=str(entry_fee),
                weighted_target_maker_points=str(target_fee),
                stop_taker_points=str(stop_fee),
                stop_slippage_points=str(stop_slippage),
                half_spread_points=str(half_spread),
                funding_points=str(quote.expected_funding_per_unit),
            )
    if cost_model is not None and evidence is not None:
        evidence.update(
            stop_distance_points=str(distance),
            entry_cost_r=str(cost_points / distance),
            stress_cost_r=str(stress_points / distance),
        )
        if route_points is not None:
            evidence.update(target_liquidity="taker", route_cost_r=str(route_points / distance))
    if cost_points > COST_CAP * distance:
        return "cost_over_0.1R", None
    if route_points is not None and route_points > COST_CAP * distance:
        return "venue_target_cost_over_0.1R", None
    per_unit = (distance + stress_points) * quote.multiplier
    risk_cash *= {"A+": D(1), "A": D("0.75"), "B": D("0.5")}[plan.grade]
    qty = (risk_cash / per_unit / quote.lot).to_integral_value(rounding=ROUND_DOWN) * quote.lot
    if not qty or qty * plan.entry * quote.multiplier < quote.min_notional:
        return "below_minimum", None
    if any(
        qty * t.fraction % quote.lot
        or qty * t.fraction * t.price * quote.multiplier < quote.min_notional
        for t in plan.targets
    ):
        return "invalid_target_quantity", None
    if qty > quote.depth_quantity:
        return "depth_unavailable_for_quantity", None
    return None, (qty, cost_points / distance)


class Paper:
    def __init__(self, script, quote, quantity, market, contract, delivery, flatten):
        self.script, self.quote = script, quote
        self.quantity, self.remaining = quantity, quantity
        self.market, self.contract = market, contract
        self.active_from = (delivery // MINUTE + 1) * MINUTE
        self.flatten = flatten
        self.next_bar = self.active_from
        self.status = "pending"
        self.stop = script.stop
        self.target = 0
        self.gross = D(0)
        self.fees = D(0)
        self.events = []

    def advance(self, b: Bar):
        if self.status not in ("pending", "open") or b.start < self.active_from:
            return
        if (
            (b.market, b.contract) != (self.market, self.contract)
            or b.start != self.next_bar
            or b.end != b.start + MINUTE
        ):
            self.status = "unknown_path"
            self.events.append(("unknown_path", b.id))
            return
        self.next_bar = b.end
        s = self.script
        new_fill = False
        if self.status == "pending":
            if b.end > s.expires or b.start >= self.flatten:
                self.status = "expired"
                return
            invalidated = s.invalidation is not None and (
                b.h >= s.invalidation if s.sign == 1 else b.l <= s.invalidation
            )
            # A pending entry can fill when its post-only order is already resting.
            through = (
                b.l <= s.entry - self.quote.tick
                if s.sign == 1
                else (b.h >= s.entry + self.quote.tick)
            )
            if invalidated:
                self.status = "unknown_path" if through else "cancelled"
                self.events.append(("pending_invalidation", b.id))
                return
            if not through:
                return
            self.status = "open"
            new_fill = True
            self.events.append(("entry_assumption", b.id))
            self.fees += s.entry * self.quantity * self.quote.maker
        stop_hit = b.l <= self.stop if s.sign == 1 else b.h >= self.stop
        gap_through_stop = b.o <= self.stop if s.sign == 1 else b.o >= self.stop
        if stop_hit and (b.start < self.flatten or gap_through_stop):
            adverse_open = min(b.o, self.stop) if s.sign == 1 else max(b.o, self.stop)
            slip = max(self.quote.slippage, self.quote.ask - self.quote.bid)
            self._exit(
                adverse_open - s.sign * slip,
                self.remaining,
                self.quote.taker,
                "stop_conservative_assumption",
                b,
            )
        elif b.start >= self.flatten:
            slip = max(self.quote.slippage, self.quote.ask - self.quote.bid)
            self._exit(b.o - s.sign * slip, self.remaining, self.quote.taker, "time_exit", b)
        elif not new_fill:
            while self.target < len(s.targets):
                target = s.targets[self.target]
                through = (
                    b.h >= target.price + self.quote.tick
                    if s.sign == 1
                    else b.l <= target.price - self.quote.tick
                )
                if not through:
                    break
                self._exit(
                    target.price,
                    self.quantity * target.fraction,
                    self.quote.maker,
                    "target_assumption",
                    b,
                )
                self.target += 1
                if self.target == 1 and s.break_even_after_first:
                    # Applied only on a later bar. Same-bar price order is unknown.
                    if s.sign * (s.entry - self.stop) > 0:
                        self.stop = s.entry
                    break

    def _exit(self, price, quantity, fee, kind, bar):
        self.gross += self.script.sign * (price - self.script.entry) * quantity
        self.fees += price * quantity * fee
        self.remaining -= quantity
        self.events.append((kind, bar.id, str(price), str(quantity)))
        if not self.remaining:
            self.status = "closed"

    def report(self):
        risk = self.quantity * abs(self.script.entry - self.script.stop)
        closed = self.status == "closed"
        net = self.gross - self.fees - self.quantity * self.quote.funding_per_unit
        return {
            "status": self.status,
            "basis": "ohlc_assumption",
            "gross_r": str(self.gross / risk) if closed else None,
            "modeled_net_r": str(net / risk) if closed else None,
            "modeled_net_cash": str(net * self.quote.multiplier) if closed else None,
            "events": self.events,
        }

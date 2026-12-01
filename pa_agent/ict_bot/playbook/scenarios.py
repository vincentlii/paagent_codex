"""Typed future conditions. No market interpretation or implied trade thresholds."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .measurements import displacement
from .playbook_market import MINUTE, aggregate, geometry

MORNING_REVERSAL = "morning_reversal_v1"
MORNING_REVERSAL_V2 = "morning_reversal_v2"
MORNING_ENTRY_POLICIES = (MORNING_REVERSAL, MORNING_REVERSAL_V2)
MORNING_INSTRUCTIONS = """
This PB-REV-AM session only accepts armed, observe, or no_trade for a fresh
decision. A trigger confirmation may only approve the exact supplied order or
decline it. Use an explicit grade on each scenario. Use execution_context
entry_until as the hard cutoff for new entries. State the observation that would reset the thesis:
DOL consumed, pair relationship lost or conflicting on both sides, or failed
expansion where relevant. Express measurable invalidation in the scenario.
For pending SMT put both pair_beyond and pair_not_beyond in the required all
chain, on different markets, with the same side and during binding. Use each
market's own frozen reference, low for a long, high for a short. The time
anchor may be a separate local excursion. For met SMT use process refs in
this order: primary old reference, paired old reference, then the consecutive
closed 5m bars from both markets covering the same comparison interval. Explain
why the references correspond and where either interpretation would fail.
"""


def morning_instructions(policy):
    if policy == MORNING_REVERSAL_V2:
        return MORNING_INSTRUCTIONS + (
            "Every armed scenario must include a market-based invalidation predicate. "
            "Express what observed price behavior would disprove the entry premise. "
            "Expiry or a time-only invalidation is insufficient. If you cannot specify a "
            "market-based invalidation, return observe or no_trade.\n"
        )
    return MORNING_INSTRUCTIONS if policy == MORNING_REVERSAL else ""


class Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Price(Frozen):
    value: Decimal | None = Field(default=None, gt=0)
    ref: str | None = None
    variable: str | None = None
    field: Literal[
        "low", "high", "midpoint", "o", "h", "l", "c", "extreme", "near", "ce", "far"
    ] = "midpoint"
    offset_ticks: int = Field(default=0, ge=-100, le=100, strict=True)

    @model_validator(mode="after")
    def one_source(self):
        if sum(value is not None for value in (self.value, self.ref, self.variable)) != 1:
            raise ValueError("price needs exactly one literal, frozen reference or earlier binding")
        return self


class Predicate(Frozen):
    pred: Literal[
        "all",
        "any",
        "not",
        "time_in",
        "in_zone",
        "trade_beyond",
        "close_beyond",
        "touched",
        "excursion_reclaim",
        "close_beyond_swing",
        "gap_formed",
        "pair_beyond",
        "pair_not_beyond",
        "displacement",
    ]
    children: tuple["Predicate", ...] = Field(default=(), max_length=12)
    windows: tuple[str, ...] = Field(default=(), max_length=8)
    market: str | None = None
    tf: Literal[5, 15, 60] = 5
    side: Literal["up", "down"] = "up"
    level: Price | None = None
    zone_high: Price | None = None
    bind: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,31}$")
    during: str | None = None
    after: str | None = None
    swing_from: str | None = None
    max_bars: int = Field(default=6, ge=1, le=24, strict=True)
    within_bars: int = Field(default=12, ge=1, le=48, strict=True)
    metric: Literal["body_to_range", "range_to_previous_median", "consecutive_body_bars"] = (
        "body_to_range"
    )
    minimum: Decimal | None = None
    maximum: Decimal | None = None

    @model_validator(mode="after")
    def shape(self):
        common = {"pred"}
        permitted = {
            "all": {"children"},
            "any": {"children"},
            "not": {"children"},
            "time_in": {"windows"},
            "in_zone": {"market", "tf", "level", "zone_high"},
            "trade_beyond": {"market", "tf", "side", "level", "after", "within_bars"},
            "close_beyond": {"market", "tf", "side", "level", "after", "within_bars"},
            "touched": {"market", "tf", "level"},
            "excursion_reclaim": {"market", "tf", "side", "level", "max_bars", "bind"},
            "close_beyond_swing": {
                "market",
                "tf",
                "side",
                "level",
                "swing_from",
                "after",
                "within_bars",
                "bind",
            },
            "gap_formed": {"market", "tf", "side", "during", "after", "within_bars", "bind"},
            "pair_beyond": {"market", "side", "level", "during"},
            "pair_not_beyond": {"market", "side", "level", "during"},
            "displacement": {"market", "tf", "during", "metric", "minimum", "maximum"},
        }[self.pred]
        if any(
            getattr(self, key) != field.default
            for key, field in type(self).model_fields.items()
            if key not in permitted | common
        ):
            raise ValueError("predicate has inapplicable arguments")
        if self.pred in ("all", "any", "not"):
            if not self.children or (self.pred == "not" and len(self.children) != 1):
                raise ValueError("composite predicate has invalid arity")
        elif self.pred == "time_in":
            if not self.windows:
                raise ValueError("time predicate needs frozen window IDs")
        elif self.pred == "gap_formed":
            if not self.during and not self.after:
                raise ValueError("gap needs a bound event interval")
        elif self.pred == "displacement":
            if self.minimum is None and self.maximum is None:
                raise ValueError("displacement needs an explicit model-chosen threshold")
            if (
                self.minimum is not None
                and self.maximum is not None
                and self.minimum > self.maximum
            ):
                raise ValueError("reversed displacement bounds")
        elif self.pred == "close_beyond_swing":
            if (self.level is None) == (self.swing_from is None):
                raise ValueError("swing needs one explicit level or pre-extreme binding")
        elif self.level is None:
            raise ValueError("predicate needs a price reference")
        if self.pred == "in_zone" and self.zone_high is None:
            raise ValueError("zone requires both bounds")
        if self.pred.startswith("pair_") and (not self.market or not self.during):
            raise ValueError("pair predicate needs a market and bound interval")
        if self.bind and self.pred not in ("excursion_reclaim", "close_beyond_swing", "gap_formed"):
            raise ValueError("predicate cannot create a binding")
        return self


class ProcessStep(Frozen):
    step: Literal["htf_dol", "poi", "toi", "smt", "displacement_csd"]
    status: Literal["met", "pending", "failed"]
    refs: tuple[str, ...] = Field(default=(), max_length=16)
    rationale: str = Field(min_length=1, max_length=2000)


class ExitTarget(Frozen):
    at: Price
    fraction: Decimal = Field(gt=0, le=1)


class ConditionalOrder(Frozen):
    entry: Price
    stop: Price
    targets: tuple[ExitTarget, ...] = Field(min_length=1, max_length=3)
    valid_bars: int = Field(ge=1, le=24, strict=True)
    tf: Literal[5, 15] = 5
    break_even_after_first: bool = False

    @model_validator(mode="after")
    def fractions(self):
        if sum(target.fraction for target in self.targets) != 1:
            raise ValueError("conditional target fractions must sum to one")
        return self


class ManagementRule(Frozen):
    when: Literal["target_filled", "price_beyond", "time", "opposite_swing_close"]
    action: Literal["move_stop", "exit_all", "cancel", "review"]
    target_number: int = Field(default=1, ge=1, le=3, strict=True)
    level: Price | None = None
    side: Literal["up", "down"] = "up"
    at: int | None = Field(default=None, ge=0, strict=True)
    stop: Price | None = None
    to_entry: bool = False

    @model_validator(mode="after")
    def shape(self):
        if self.when == "opposite_swing_close" and self.action != "review":
            raise ValueError("opposite swing close only requests an optional model review")
        if (self.when == "price_beyond") != (self.level is not None):
            raise ValueError("only a price trigger supplies a level")
        if (self.when == "time") != (self.at is not None):
            raise ValueError("only a time trigger supplies a clock")
        if self.action == "move_stop":
            if (self.stop is None) == (not self.to_entry):
                raise ValueError("move_stop needs one stop expression or entry")
        elif self.stop is not None or self.to_entry:
            raise ValueError("only move_stop carries a replacement stop")
        return self


class Scenario(Frozen):
    scenario_id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
    setup_ref: Literal["PB-REV-AM"]
    direction: Literal["long", "short"]
    thesis: str = Field(min_length=1, max_length=6000)
    structure_ref: str
    process: tuple[ProcessStep, ...] = Field(min_length=1, max_length=5)
    arm_start: int = Field(ge=0, strict=True)
    arm_end: int = Field(gt=0, strict=True)
    trigger: Predicate
    invalidation: tuple[Predicate, ...] = Field(default=(), max_length=4)
    order: ConditionalOrder
    management: tuple[ManagementRule, ...] = Field(default=(), max_length=8)
    confirm_by_llm: bool = False
    grade: Literal["A+", "A", "B"]

    @model_validator(mode="after")
    def dependencies(self):
        if self.arm_start >= self.arm_end:
            raise ValueError("reversed scenario arm window")
        count, bound, binding_kinds = 0, set(), {}

        def price(value):
            if value.variable is not None and value.variable not in bound:
                raise ValueError("price references a future or unbound variable")
            if value.variable is not None:
                allowed = {
                    "excursion_reclaim": {"extreme"},
                    "close_beyond_swing": {"low", "high", "midpoint"},
                    "gap_formed": {"low", "high", "midpoint", "near", "ce", "far"},
                }[binding_kinds[value.variable]]
                if value.field not in allowed:
                    raise ValueError("price field is unavailable on its bound event")

        def walk(node, export=True):
            nonlocal count
            count += 1
            if count > 12:
                raise ValueError("scenario exceeds twelve predicate nodes")
            for value in (node.level, node.zone_high):
                if value is not None:
                    price(value)
            for variable in (node.during, node.after, node.swing_from):
                if variable is not None and variable not in bound:
                    raise ValueError("predicate references a future or unbound event")
            for child in node.children:
                walk(child, export and node.pred == "all")
            if node.bind:
                if not export or node.bind in bound:
                    raise ValueError("ambiguous binding in alternative or negation")
                bound.add(node.bind)
                binding_kinds[node.bind] = node.pred

        walk(self.trigger)

        def guaranteed(node):
            if node.pred == "not":
                return set()
            if node.pred == "all":
                return set().union(*(guaranteed(child) for child in node.children))
            if node.pred == "any":
                return set.intersection(*(guaranteed(child) for child in node.children))
            return {node.pred}

        kinds = guaranteed(self.trigger)
        for node in self.invalidation:
            # Invalidations must be evaluable before any trigger bindings exist.
            saved = bound
            bound = set()
            walk(node, False)
            bound = saved
        for value in (self.order.entry, self.order.stop, *(t.at for t in self.order.targets)):
            price(value)
        for rule in self.management:
            for value in (rule.level, rule.stop):
                if value is not None:
                    price(value)
        expected = {"htf_dol", "poi", "toi", "smt", "displacement_csd"}
        if {step.step for step in self.process} != expected or len(self.process) != 5:
            raise ValueError("scenario must explain each of the five process steps once")
        coverage = {
            "toi": {"time_in"},
            "smt": {"pair_beyond", "pair_not_beyond"},
            "displacement_csd": {"close_beyond_swing"},
            "poi": {"in_zone", "trade_beyond", "excursion_reclaim"},
            "htf_dol": set(),
        }
        for step in self.process:
            if step.status == "failed" or (step.status == "met" and not step.refs):
                raise ValueError("failed process cannot arm; met process needs evidence")
            if step.status == "pending" and not kinds & coverage[step.step]:
                raise ValueError("pending process is not covered by a trigger predicate")
        return self


def nodes(root):
    yield root
    for child in root.children:
        yield from nodes(child)


def prices(scenario):
    yield scenario.order.entry
    yield scenario.order.stop
    yield from (target.at for target in scenario.order.targets)
    for rule in scenario.management:
        yield from (value for value in (rule.level, rule.stop) if value is not None)
    for root in (scenario.trigger, *scenario.invalidation):
        for node in nodes(root):
            yield from (p for p in (node.level, node.zone_high) if p is not None)


def frozen_facts(frozen):
    result = {}

    def visit(value, market=None):
        if isinstance(value, dict):
            if "id" in value and "known" in value:
                result[value["id"]] = value | {"_market": market}
            for child in value.values():
                visit(child, market)
        elif isinstance(value, (list, tuple)):
            for child in value:
                visit(child, market)

    for market, data in frozen["markets"].items():
        visit(data, market)
    return result


def background_only(fact):
    return (
        "pricing_mode" in fact
        or fact.get("external_membership", "verified_entire_interval") != "verified_entire_interval"
    )


def validate_entry_mode(script, frozen, *, confirmation=False):
    if (
        frozen.get("entry_policy") in MORNING_ENTRY_POLICIES
        and script.mode == "approved"
        and not confirmation
    ):
        raise ValueError("morning entry requires a conditional scenario")


def validate_scenario(scenario, frozen, primary, delivered, expires):
    facts = frozen_facts(frozen)
    anchors = {row["id"] for row in frozen["markets"][primary]["frames"]["15"]}
    if (
        scenario.structure_ref not in anchors
        or not delivered <= scenario.arm_start < scenario.arm_end <= expires
    ):
        raise ValueError("scenario needs a causal arm interval and primary 15m anchor")
    for step in scenario.process:
        if not set(step.refs) <= facts.keys():
            raise ValueError("scenario process cites unavailable facts")
        if step.status == "met" and any(background_only(facts[ref]) for ref in step.refs):
            raise ValueError("non-external pricing facts are background only")
    for value in prices(scenario):
        if value.ref is not None and value.ref not in facts:
            raise ValueError("conditional price cites an unavailable frozen fact")
        if value.ref is not None:
            try:
                price_of(value, facts, {}, Decimal(1))
            except (TypeError, KeyError):
                raise ValueError(
                    "conditional field is unavailable on its frozen reference"
                ) from None
    executable_prices = (
        scenario.order.entry,
        scenario.order.stop,
        *(target.at for target in scenario.order.targets),
        *(
            value
            for rule in scenario.management
            for value in (rule.level, rule.stop)
            if value is not None
        ),
    )
    for rule in scenario.management:
        if rule.when == "target_filled" and rule.target_number > len(scenario.order.targets):
            raise ValueError("management refers to an absent scenario target")
    for value in executable_prices:
        if value.ref is not None and facts[value.ref]["_market"] != primary:
            raise ValueError("order price reference belongs to the paired market")
        if value.variable is not None:
            definition = next(
                node for node in nodes(scenario.trigger) if node.bind == value.variable
            )
            if definition.market is not None and definition.market != primary:
                raise ValueError("order price binding belongs to the paired market")
    for root in (scenario.trigger, *scenario.invalidation):
        for node in nodes(root):
            if node.market is not None and node.market not in frozen["markets"]:
                raise ValueError("predicate market is outside the paired source")
            if any(window not in frozen["windows"] for window in node.windows):
                raise ValueError("predicate window is outside the frozen time map")
            if node.pred.startswith("pair_") and node.level.offset_ticks:
                raise ValueError("paired level offsets require that market's own tick evidence")
            if node.level is not None and node.level.ref is not None:
                target_market = node.market or primary
                if facts[node.level.ref]["_market"] != target_market:
                    raise ValueError("predicate level belongs to another market")
    entry_policy = frozen.get("entry_policy")
    if entry_policy == MORNING_REVERSAL_V2 and not any(
        not node.children and node.pred != "time_in"
        for predicate in scenario.invalidation
        for node in nodes(predicate)
    ):
        raise ValueError("morning scenario requires an explicit market invalidation")
    if entry_policy in MORNING_ENTRY_POLICIES:
        validate_smt(scenario, frozen, primary, facts)


def required_leaves(node):
    if node.pred == "all":
        for child in node.children:
            yield from required_leaves(child)
    elif node.pred not in ("any", "not"):
        yield node


def observed_contracts_match(anchor, contracts):
    market = anchor["_market"]
    sources = {
        source.rsplit("/", 2)[0].removeprefix(market + "/")
        for source in anchor.get("bars", ())
        if source.startswith(market + "/") and source.count("/") == 3
    }
    if anchor.get("contract") is not None:
        sources.add(anchor["contract"])
    return len(contracts) == 1 and (not sources or contracts == sources)


def validate_smt(scenario, frozen, primary, facts):
    """Verify declared observations while leaving reference choice to the model."""
    (paired,) = set(frozen["markets"]) - {primary}
    side = "down" if scenario.direction == "long" else "up"
    field = "low" if side == "down" else "high"
    step = next(item for item in scenario.process if item.step == "smt")
    if step.status == "pending":
        groups = {}
        for node in required_leaves(scenario.trigger):
            if (
                node.pred in ("pair_beyond", "pair_not_beyond")
                and node.side == side
                and node.level.ref
                and node.level.field == field
            ):
                groups.setdefault(node.during, set()).add((node.market, node.pred))
        if any(
            {(primary, "pair_beyond"), (paired, "pair_not_beyond")} <= group
            or {(paired, "pair_beyond"), (primary, "pair_not_beyond")} <= group
            for group in groups.values()
        ):
            return
        raise ValueError("pending SMT requires opposite crossing results on both markets")

    if len(step.refs) < 4 or len(set(step.refs)) != len(step.refs):
        raise ValueError("met SMT requires two anchors and both markets' observation bars")
    anchors = [facts[ref] for ref in step.refs[:2]]
    ids = set(step.refs[2:])
    paths = [
        sorted(
            (row for row in frozen["markets"][market]["frames"]["5"] if row["id"] in ids),
            key=lambda row: row["start"],
        )
        for market in (primary, paired)
    ]
    if any(not path for path in paths) or sum(map(len, paths)) != len(ids):
        raise ValueError("met SMT must cite both markets' confirmed 5m bars")
    windows = [[(row["start"], row["end"]) for row in path] for path in paths]
    if windows[0] != windows[1] or any(
        left[1] != right[0] for left, right in zip(windows[0], windows[0][1:], strict=False)
    ):
        raise ValueError("met SMT requires the same contiguous comparison interval")
    crossed = []
    for market, anchor, path in zip((primary, paired), anchors, paths, strict=True):
        contracts = {row.get("contract") for row in path}
        if (
            anchor["_market"] != market
            or anchor["known"] > path[0]["start"]
            or not observed_contracts_match(anchor, contracts)
        ):
            raise ValueError("met SMT requires causal anchors on the observed markets")
        try:
            level = price_of(Price(ref=anchor["id"], field=field), facts, {}, Decimal(1))
        except (TypeError, KeyError, ArithmeticError):
            raise ValueError("met SMT reference has no confirmed comparison price") from None
        crossed.append(
            any(
                Decimal(row["l"]) < level if side == "down" else Decimal(row["h"]) > level
                for row in path
            )
        )
    if sum(crossed) != 1:
        raise ValueError("met SMT needs one market beyond and the other holding")


def price_of(expression, facts, bindings, tick):
    if expression.value is not None:
        value = expression.value
    else:
        source = (
            facts[expression.ref] if expression.ref is not None else bindings[expression.variable]
        )
        if background_only(source):
            raise ValueError("non-external pricing facts are background only")
        key = expression.field
        if key == "midpoint":
            low, high = source.get("low", source.get("l")), source.get("high", source.get("h"))
            value = (Decimal(low) + Decimal(high)) / 2
        else:
            key = {"low": "l", "high": "h"}.get(key, key) if "o" in source else key
            value = Decimal(source[key])
    return value + expression.offset_ticks * tick


class Conditions:
    """Evaluate only closed data. None means unknown, including incomplete absence."""

    def __init__(self, bars, frozen, primary, tick, *, delivered):
        self.bars, self.frozen, self.primary, self.tick = bars, frozen, primary, tick
        self.facts = frozen_facts(frozen)
        self.delivered = delivered
        self.cache = {}
        self.strict = frozen.get("entry_policy") in MORNING_ENTRY_POLICIES

    def rows(self, market, tf, asof):
        if self.cache and next(iter(self.cache))[2] != asof:
            self.cache.clear()
        key = market, tf, asof
        if key not in self.cache:
            source = [
                row
                for row in self.bars
                if row.market == market
                and row.known <= asof
                and row.end - row.start == MINUTE
                and any(a <= row.start and row.end <= b for a, b in self.frozen["venue_sessions"])
            ]
            self.cache[key] = (
                sorted(source, key=lambda row: row.start)
                if tf == 1
                else aggregate(source, tf, asof)
            )
        return self.cache[key]

    def evaluate(self, root, scenario, asof):
        bindings, evidence = {}, []
        result = self._eval(root, scenario, asof, bindings, evidence)
        return result, bindings, evidence

    def _eval(self, node, scenario, asof, bindings, evidence):
        if node.pred in ("all", "any", "not"):
            results = []
            for child in node.children:
                local, refs = (bindings, evidence) if node.pred == "all" else (dict(bindings), [])
                value = self._eval(child, scenario, asof, local, refs)
                results.append(value)
                if node.pred == "all" and value is not True:
                    return value
                if node.pred == "any" and value is True:
                    evidence.extend(refs)
                    return True
            if node.pred == "not":
                return None if results[0] is None else not results[0]
            if node.pred == "all":
                return True
            return None if None in results else False
        if node.pred == "time_in":
            return any(
                self.frozen["windows"][key][0] <= asof < self.frozen["windows"][key][1]
                for key in node.windows
            )
        market = node.market or self.primary
        rows = self.rows(market, node.tf, asof)
        start = max(scenario.arm_start, (self.delivered // MINUTE + 1) * MINUTE)
        if node.after:
            start = max(start, bindings[node.after]["end"])
        selected = [row for row in rows if row.start >= start]
        if node.after:
            selected = [
                row
                for row in selected
                if row.end <= bindings[node.after]["end"] + node.within_bars * node.tf * MINUTE
            ]
        during = bindings[node.during] if node.during else None
        if during:
            selected = [
                row for row in rows if during["start"] <= row.start and row.end <= during["end"]
            ]
        level = price_of(node.level, self.facts, bindings, self.tick) if node.level else None
        if node.pred.startswith("pair_"):
            interval = self.rows(market, 1, asof)
            interval = [
                row for row in interval if during["start"] <= row.start and row.end <= during["end"]
            ]
            complete = (
                len(interval) == (during["end"] - during["start"]) // MINUTE
                and all(row.start == during["start"] + i * MINUTE for i, row in enumerate(interval))
                and len({row.contract for row in interval}) == 1
            )
            if self.strict:
                if not complete:
                    return None
                if node.level.ref:
                    anchor = self.facts[node.level.ref]
                    if anchor["known"] > during["start"] or not observed_contracts_match(
                        anchor, {row.contract for row in interval}
                    ):
                        return None
            beyond = any(row.h > level if node.side == "up" else row.l < level for row in interval)
            if node.pred == "pair_not_beyond" and not complete:
                return None
            evidence.extend(row.id for row in interval)
            return (
                not beyond
                if node.pred == "pair_not_beyond"
                else (True if beyond else False if complete else None)
            )
        if not selected:
            return None
        no_match = False
        if self.strict:
            width = node.tf * MINUTE
            first = during["start"] if during else start
            end = during["end"] if during else asof
            if node.after and not during:
                end = min(end, bindings[node.after]["end"] + node.within_bars * width)
            expected = range(-(-first // width) * width, (end // width) * width, width)
            if (
                len(selected) != len(expected)
                or any(row.start != tick for row, tick in zip(selected, expected, strict=False))
                or len({row.contract for row in selected}) != 1
            ):
                no_match = None
        if node.pred == "excursion_reclaim":
            for i, first in enumerate(selected):
                previous = next((row for row in reversed(rows) if row.end == first.start), None)
                if self.strict and (previous is None or previous.contract != first.contract):
                    no_match = None
                    continue
                if previous is None or not (
                    previous.c <= level < first.h
                    if node.side == "up"
                    else previous.c >= level > first.l
                ):
                    continue
                path = selected[i : i + node.max_bars]
                for n, row in enumerate(path):
                    if (
                        row.start != first.start + n * node.tf * MINUTE
                        or row.contract != first.contract
                    ):
                        break
                    if row.c <= level if node.side == "up" else row.c >= level:
                        used = path[: n + 1]
                        extreme_bar = (
                            max(used, key=lambda b: b.h)
                            if node.side == "up"
                            else min(used, key=lambda b: b.l)
                        )
                        event = {
                            "start": first.start,
                            "end": row.end,
                            "known": max(b.known for b in used),
                            "extreme": str(extreme_bar.h if node.side == "up" else extreme_bar.l),
                            "extreme_start": extreme_bar.start,
                            "bars": [b.id for b in used],
                        }
                        return self._match(node, event, bindings, evidence)
            return no_match
        if node.pred == "close_beyond_swing":
            anchor = bindings[node.swing_from] if node.swing_from else None
            if anchor:
                kind = "local_high" if node.side == "up" else "local_low"
                pivots = [
                    p
                    for p in geometry(rows, asof)
                    if p["kind"] == kind
                    and p["formed"] <= anchor["extreme_start"]
                    and p["known"] <= anchor["end"]
                ]
                if not pivots:
                    return None
                pivot = max(pivots, key=lambda p: p["formed"])
                level = Decimal(pivot["high"])
                selected = [
                    row
                    for row in selected
                    if anchor["end"] <= row.start
                    and row.end <= anchor["end"] + node.within_bars * node.tf * MINUTE
                ]
            for row in selected:
                if row.c > level if node.side == "up" else row.c < level:
                    event = {
                        "start": anchor["start"] if anchor else row.start,
                        "end": row.end,
                        "known": row.known,
                        "bars": [row.id],
                        "low": str(row.l),
                        "high": str(row.h),
                    }
                    return self._match(node, event, bindings, evidence)
            return no_match
        if node.pred == "gap_formed":
            for left, middle, right in zip(selected, selected[1:], selected[2:], strict=False):
                if (
                    left.end != middle.start
                    or middle.end != right.start
                    or len({b.contract for b in (left, middle, right)}) != 1
                ):
                    continue
                low, high = (left.h, right.l) if node.side == "up" else (right.h, left.l)
                if low < high:
                    event = {
                        "start": left.start,
                        "end": right.end,
                        "known": max(b.known for b in (left, middle, right)),
                        "bars": [left.id, middle.id, right.id],
                        "low": str(low),
                        "high": str(high),
                        "ce": str((low + high) / 2),
                        "near": str(high if node.side == "up" else low),
                        "far": str(low if node.side == "up" else high),
                    }
                    return self._match(node, event, bindings, evidence)
            return no_match
        if node.pred == "displacement":
            available = displacement(rows, asof)
            values = [
                record for record in available if record["bars"][-1] in {row.id for row in selected}
            ]
            for record in values:
                value = record[node.metric]
                if (
                    value is not None
                    and (node.minimum is None or Decimal(value) >= node.minimum)
                    and (node.maximum is None or Decimal(value) <= node.maximum)
                ):
                    evidence.extend(record["bars"])
                    return True
            return None if any(record[node.metric] is None for record in values) else no_match
        for row in selected:
            value = (
                (row.l <= level <= row.h)
                if node.pred == "touched"
                else (level <= row.c <= price_of(node.zone_high, self.facts, bindings, self.tick))
                if node.pred == "in_zone"
                else (row.c > level if node.side == "up" else row.c < level)
                if node.pred == "close_beyond"
                else (row.h > level if node.side == "up" else row.l < level)
            )
            if value:
                evidence.append(row.id)
                return True
        return no_match

    @staticmethod
    def _match(node, event, bindings, evidence):
        evidence.extend(event["bars"])
        if node.bind:
            bindings[node.bind] = event
        return True

"""One deterministic admission path for declared future conditions and direct plans."""

from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from itertools import pairwise

from .cost import COST_ENTRY_BLOCKERS
from .playbook_market import MINUTE, XYZ
from .playbook_paper import (
    MODEL_ENTRY_BLOCKERS,
    PAPER_RECOVERY_ONLY,
    Paper,
    Quote,
    Script,
    admit,
    validate_cost_model,
)
from .replay_confirmation import POLICY as TRIGGER_CONFIRMATION
from .risk import RiskLimits, risk_gate
from .runner import digest, episode_brief, episode_identity, unblind_script, validate_frozen_script
from .scenarios import MORNING_ENTRY_POLICIES, Conditions, Price, Scenario, price_of


class ConservativePaper(Paper):
    """Versioned OHLC assumptions; adverse resolution is always separately visible."""

    def __init__(self, *args):
        super().__init__(*args)
        self.resolutions = []
        self.done_rules = []
        self.queued_exit = False
        self.closed_known = None
        self.opened_known = None
        self.reviewed_rules = []

    def _exit(self, price, quantity, fee, kind, bar):
        super()._exit(price, quantity, fee, kind, bar)
        if self.status == "closed":
            self.closed_known = bar.known

    def advance(self, bar):
        if self.status not in ("pending", "open") or bar.start < self.active_from:
            return
        if (bar.market, bar.contract) != (
            self.market,
            self.contract,
        ) or bar.end - bar.start != MINUTE:
            self.resolve_missing(bar)
            return
        if bar.start != self.next_bar:
            self.resolve_missing(bar)
            return
        if self.queued_exit and self.status == "open":
            slip = max(self.quote.slippage, self.quote.ask - self.quote.bid)
            self._exit(
                bar.o - self.script.sign * slip,
                self.remaining,
                self.quote.taker,
                "declared_exit",
                bar,
            )
            self.next_bar = bar.end
            return
        if self.status == "pending" and self.script.invalidation is not None:
            invalidated = (
                bar.h >= self.script.invalidation
                if self.script.sign == 1
                else bar.l <= self.script.invalidation
            )
            through = (
                bar.l <= self.script.entry - self.quote.tick
                if self.script.sign == 1
                else bar.h >= self.script.entry + self.quote.tick
            )
            if invalidated and through:
                self._assume_entry(bar)
                self._adverse_close(bar, "entry_invalidation_order_unknown")
                self.next_bar = bar.end
                return
        before = self.status
        target_before = self.target
        if before == "pending" and bar.l <= self.script.entry <= bar.h:
            through = (
                bar.l <= self.script.entry - self.quote.tick
                if self.script.sign == 1
                else bar.h >= self.script.entry + self.quote.tick
            )
            if not through:
                self.events.append(("entry_touch_no_fill", bar.id))
        elif before == "open" and self.target < len(self.script.targets):
            price = self.script.targets[self.target].price
            through = (
                bar.h >= price + self.quote.tick
                if self.script.sign == 1
                else bar.l <= price - self.quote.tick
            )
            if bar.l <= price <= bar.h and not through:
                self.events.append(("target_touch_no_fill", bar.id, self.target))
        super().advance(bar)
        if before == "pending" and self.status in ("open", "closed"):
            self.opened_known = bar.known
        if (
            self.status == "open"
            and self.script.break_even_after_first
            and target_before == 0
            and self.target == 1
            and (bar.l <= self.stop if self.script.sign == 1 else bar.h >= self.stop)
        ):
            slip = max(self.quote.slippage, self.quote.ask - self.quote.bid)
            self._exit(
                self.stop - self.script.sign * slip,
                self.remaining,
                self.quote.taker,
                "same_bar_break_even_conservative",
                bar,
            )
            self.resolutions.append({"reason": "target_then_new_stop_order_unknown", "bar": bar.id})
        if (
            before == "pending"
            and self.status == "open"
            and any(
                bar.h >= target.price + self.quote.tick
                if self.script.sign == 1
                else bar.l <= target.price - self.quote.tick
                for target in self.script.targets
            )
        ):
            self.resolutions.append(
                {"reason": "entry_target_same_bar_target_ignored", "bar": bar.id}
            )
        if (
            self.status == "closed"
            and self.events[-1][0] == "stop_conservative_assumption"
            and (
                before == "pending"
                or any(
                    bar.h >= t.price + self.quote.tick
                    if self.script.sign == 1
                    else bar.l <= t.price - self.quote.tick
                    for t in self.script.targets[self.target :]
                )
            )
        ):
            self.resolutions.append({"reason": "intrabar_stop_first", "bar": bar.id})
        self.manage(bar)

    def manage(self, bar):
        if self.status not in ("pending", "open"):
            return
        for index, rule in enumerate(self.script.management):
            if rule.action == "review":
                continue
            if index in self.done_rules:
                continue
            due = (
                self.target >= rule.target_number
                if rule.when == "target_filled"
                else bar.known >= rule.at
                if rule.when == "time"
                else bar.h > rule.level.value
                if rule.side == "up"
                else bar.l < rule.level.value
            )
            if not due:
                continue
            if rule.action == "move_stop" and self.status != "open":
                continue
            self.done_rules.append(index)
            if rule.action == "cancel":
                if self.status == "pending":
                    self.status = "cancelled"
                    self.events.append(("declared_cancel", bar.id, index))
            elif rule.action == "exit_all":
                if self.status == "pending":
                    self.status = "cancelled"
                else:
                    self.queued_exit = True
                self.events.append(("declared_exit_requested", bar.id, index))
            elif self.status == "open":
                stop = self.script.entry if rule.to_entry else rule.stop.value
                if stop % self.quote.tick or self.script.sign * (stop - self.stop) < 0:
                    self.events.append(("declared_stop_rejected", bar.id, index))
                elif self.script.sign * (bar.c - stop) <= 0:
                    self.queued_exit = True
                    self.events.append(("declared_stop_already_crossed", bar.id, index))
                else:
                    self.stop = stop
                    self.events.append(("declared_stop", bar.id, index, str(stop)))

    def _assume_entry(self, bar):
        self.status = "open"
        self.opened_known = bar.known
        self.events.append(("entry_conservative_assumption", bar.id))
        self.fees += self.script.entry * self.quantity * self.quote.maker

    def _adverse_close(self, bar, reason):
        slip = max(self.quote.slippage, self.quote.ask - self.quote.bid)
        price = min(bar.o, self.stop) if self.script.sign == 1 else max(bar.o, self.stop)
        self._exit(
            price - self.script.sign * slip,
            self.remaining,
            self.quote.taker,
            "resolved_conservative",
            bar,
        )
        self.resolutions.append(
            {
                "reason": reason,
                "bar": bar.id,
                "assumption": "full_fill_then_adverse_stop; source path unavailable",
            }
        )

    def resolve_missing(self, bar):
        if self.status == "pending":
            self._assume_entry(bar)
        self._adverse_close(bar, "missing_or_changed_contract_path")

    def withdraw(self, delivered, bar):
        if self.status != "pending":
            return
        if delivered >= self.next_bar:
            self._assume_entry(bar)
            self._adverse_close(bar, "cancellation_fill_order_unknown")
        else:
            self.status = "cancelled"
            self.events.append(("withdraw_pending", delivered))

    def report(self):
        return super().report() | {
            "closed_at": self.closed_known,
            "resolution_policy": "conservative_v2",
            "resolutions": self.resolutions,
            "resolved_conservative": bool(self.resolutions),
        }


def compile_scenario(scenario, origin, bindings, current, tick, at, flatten):
    """Substitute exactly the model's expressions; grid/geometry failures are rejections."""
    facts = Conditions((), origin, next(iter(origin["markets"])), tick, delivered=at).facts

    def value(expression):
        return price_of(expression, facts, bindings, tick)

    return Script(
        snapshot=current["snapshot"],
        mode="approved",
        thesis=scenario.thesis,
        refs=(scenario.structure_ref,),
        structure_ref=scenario.structure_ref,
        expires=min(
            at + scenario.order.valid_bars * scenario.order.tf * MINUTE, scenario.arm_end, flatten
        ),
        direction=scenario.direction,
        entry=value(scenario.order.entry),
        stop=value(scenario.order.stop),
        targets=tuple(
            {"price": value(target.at), "fraction": target.fraction}
            for target in scenario.order.targets
        ),
        break_even_after_first=scenario.order.break_even_after_first,
        grade=scenario.grade,
        management=tuple(
            rule.model_copy(
                update={
                    "level": Price(value=value(rule.level)) if rule.level else None,
                    "stop": Price(value=value(rule.stop)) if rule.stop else None,
                }
            )
            for rule in scenario.management
        ),
    )


@dataclass(frozen=True)
class PendingConfirmation:
    event: dict
    scenario: Scenario
    origin: dict
    conditions: Conditions
    bindings: dict
    evidence: list
    paper_index: int | None = None

    def snapshot(self):
        return {
            "event_id": self.event["id"],
            "scenario": self.scenario.model_dump(),
            "origin": self.origin,
            "tick": self.conditions.tick,
            "delivered": self.conditions.delivered,
            "bindings": self.bindings,
            "evidence": self.evidence,
            "paper_index": self.paper_index,
        }

    def invalidation(self, at):
        return next(
            (
                predicate
                for predicate in self.scenario.invalidation
                if self.conditions.evaluate(predicate, self.scenario, at)[0] is True
            ),
            None,
        )


class Session:
    @staticmethod
    def source_payloads(bars):
        return [asdict(row) for row in sorted(bars, key=lambda row: (row.known, row.id))]

    def primary_arrivals(self, bars):
        rows = sorted(
            (
                bar
                for bar in bars
                if bar.market == self.markets[0] and bar.end - bar.start == MINUTE
            ),
            key=lambda bar: (bar.known, bar.start),
        )
        if len({bar.start for bar in rows}) != len(rows):
            raise ValueError("ambiguous primary observation path")
        return rows

    def paired_arrivals(self, bars):
        return sorted(
            (
                bar
                for bar in bars
                if bar.market == self.markets[1] and bar.end - bar.start == MINUTE
            ),
            key=lambda bar: (bar.known, bar.id),
        )

    def __init__(self, bars, manifest):
        from .economic import validate_observations

        self.bars, self.manifest = bars, manifest
        self.markets = tuple(manifest["markets"])
        if self.markets not in (XYZ, ("CME:NQ", "CME:ES")):
            raise ValueError("scenario engine requires one supported paired source")
        self.identity = episode_identity(manifest)
        self.trigger_confirmation = manifest.get("confirmation_policy") == TRIGGER_CONFIRMATION
        self.forward_confirmation = self.trigger_confirmation and self.markets == XYZ
        self.morning_reversal = manifest.get("entry_policy") in MORNING_ENTRY_POLICIES
        self.paired_updates = self.forward_confirmation or self.morning_reversal
        self.sessions = manifest["sessions"]
        if (
            not self.sessions
            or any(a >= b for a, b in self.sessions)
            or any(a[1] > b[0] for a, b in zip(self.sessions, self.sessions[1:], strict=False))
        ):
            raise ValueError("invalid scenario external calendar")
        self.flatten = manifest["flatten"]
        self.entry_start = manifest.get("entry_start", 0)
        self.entry_until = manifest.get("entry_until", self.flatten)
        self.risk = Decimal(manifest["risk_cash"])
        self.loss = Decimal(manifest["max_loss_cash"])
        self.cost_model = validate_cost_model(manifest.get("cost_model"))
        if (
            not self.risk.is_finite()
            or not self.loss.is_finite()
            or not 0 < self.risk <= self.loss
            or type(self.flatten) is not int
            or self.flatten % MINUTE
            or not any(a <= self.flatten < b for a, b in self.sessions)
        ):
            raise ValueError("invalid scenario risk or time exit")
        self.primary = self.primary_arrivals(bars)
        self.paired = self.paired_arrivals(bars) if self.paired_updates else ()
        self.pair_cursor = 0
        self.latest_primary = None
        self.quotes = sorted(
            (Quote.model_validate(q) for q in manifest["quotes"]), key=lambda q: q.known
        )
        if len({(q.market, q.known) for q in self.quotes}) != len(self.quotes):
            raise ValueError("ambiguous scenario quote evidence")
        self.events, self.trades, self.activations = [], [], []
        self.trade, self.watch = None, None
        self.armed = []
        self.pending_rules = None
        self.pending_confirmation = None
        self.confirmed_entries = []
        self.cursor = 0
        self.quote_cursor = 0
        self.economic = manifest.get("economic_snapshots", [])
        validate_observations(self.economic, policy=manifest.get("economic_policy"))
        self.economic_cursor = 0
        self.entry_controls = manifest.get("entry_controls", [])
        self.control_cursor = 0
        self.validate_controls(self.entry_controls)

    @staticmethod
    def validate_controls(controls):
        if any(
            type(row["known"]) is not int
            or row["known"] < 0
            or row["reason"] not in (None, *MODEL_ENTRY_BLOCKERS, *COST_ENTRY_BLOCKERS)
            or (
                "unprocessed_after" in row
                and (
                    not row["reason"]
                    or type(row["unprocessed_after"]) is not int
                    or not -1 <= row["unprocessed_after"] < row["known"]
                )
            )
            for row in controls
        ) or any(a["known"] >= b["known"] for a, b in pairwise(controls)):
            raise ValueError("invalid entry authority timeline")

    def emit(self, event, **values):
        body = {"event": event, **values}
        self.events.append(
            body
            | {"id": digest({"identity": self.identity, "ordinal": len(self.events), "body": body})}
        )

    def quote(self, at):
        return next(
            (
                q
                for q in reversed(self.quotes)
                if q.market == self.markets[0] and q.known <= at < q.expires
            ),
            None,
        )

    def frozen(self, at):
        return episode_brief(
            self.bars,
            self.manifest
            | {
                "economic_snapshots": self.economic,
                "quotes": self.quotes,
                "entry_controls": self.entry_controls,
            },
            at,
            identity=self.identity,
        )

    def entry_block(self, at, through):
        # Host controls may fence unprocessed triggers within a single poll.
        # Keep the observation clock and honor the previous committed report.
        visible = next((row for row in reversed(self.entry_controls) if row["known"] <= at), None)
        if visible and visible["reason"]:
            return visible
        return next(
            (
                row
                for row in self.entry_controls
                if row.get("unprocessed_after", row["known"]) < at < row["known"] <= through
            ),
            None,
        )

    def reject_entry_block(self, block, at, **values):
        if block["known"] > at:
            values["trigger_at"] = at
        self.emit("rejected", at=max(at, block["known"]), reason=block["reason"], **values)

    def admit(
        self,
        script,
        current,
        at,
        *,
        origin=None,
        scenario=None,
        bindings=None,
        evidence=(),
        through=None,
        confirmation_event=None,
        conditions=None,
    ):
        block = self.entry_block(at, at if through is None else through)
        reason = block["reason"] if block else None
        if self.trade is not None and self.trade.status in ("pending", "open"):
            reason = "existing_exposure"
        realized = sum(
            Decimal(t.report()["modeled_net_cash"]) for t in self.trades if t.status == "closed"
        )
        reserved = {"A+": Decimal(1), "A": Decimal("0.75"), "B": Decimal("0.5")}[script.grade]
        if reason is None and realized - self.risk * reserved < -self.loss:
            reason = "session_loss_budget"
        if reason is None:
            history = [
                *self.manifest.get("risk_history", ()),
                *(
                    {
                        "traded": True,
                        "closed_at": trade.closed_known,
                        "net_cash": trade.report()["modeled_net_cash"],
                    }
                    for trade in self.trades
                    if trade.status == "closed"
                ),
            ]
            limits = RiskLimits(
                version=self.manifest.get("risk_version", self.identity),
                **self.manifest.get("risk_limits", {}),
            )
            reason = self.manifest.get("risk_stop") or risk_gate(
                history,
                limits,
                self.risk,
                at,
                reserve=reserved,
            )
        start = (at // MINUTE + 1) * MINUTE
        if reason is None and self.manifest.get("economic_required"):
            from .economic import calendar_at, entry_block

            reason = entry_block(calendar_at(self.economic, at), at, start)
        if reason is None and (
            script.expires > self.flatten
            or start >= min(script.expires, self.flatten)
            or not any(a <= at < start < self.flatten < b for a, b in self.sessions)
        ):
            reason = "outside_session"
        if (
            reason is None
            and not self.entry_start <= at < start < script.expires <= self.entry_until
        ):
            reason = "outside_entry_window"
        if reason is None and any(
            event["known"] <= at
            and min(abs(at - event["scheduled"]), abs(start - event["scheduled"])) <= 2 * MINUTE
            for event in self.manifest.get("economic_events", ())
        ):
            reason = "scheduled_release_entry_window"
        latest = self.latest_primary
        if reason is None and (
            latest is None or at - latest.end >= 2 * MINUTE or at - current["asof"] >= 5 * MINUTE
        ):
            reason = "stale_primary_path"
        quote = self.quote(at)
        expected = "paper_observed_inputs" if self.markets == XYZ else "historical_assumption"
        if quote is not None and quote.basis != expected:
            raise ValueError("scenario cost inputs belong to another route")
        cost = {}
        if reason is None:
            reason, accepted = admit(
                script,
                quote,
                self.markets[0],
                at,
                self.risk,
                cost_model=self.cost_model,
                evidence=cost,
            )
        priced = {"cost": cost} if cost else {}
        if reason:
            scenario_id = scenario.scenario_id if scenario else None
            if block and reason == block["reason"]:
                self.reject_entry_block(block, at, scenario=scenario_id)
            else:
                self.emit("rejected", at=at, reason=reason, scenario=scenario_id, **priced)
            return False
        validate_frozen_script(script, current, self.markets[0], at)
        self.trade = ConservativePaper(
            script, quote, accepted[0], self.markets[0], latest.contract, at, self.flatten
        )
        self.trades.append(self.trade)
        self.emit(
            "admitted",
            at=at,
            quantity=str(accepted[0]),
            estimated_cost_r=str(accepted[1]),
            scenario=scenario.scenario_id if scenario else None,
            **priced,
        )
        if origin is not None:
            if self.morning_reversal:
                if scenario.invalidation:
                    event = (
                        next(e for e in reversed(self.events) if e["id"] == confirmation_event)
                        if confirmation_event
                        else self.events[-1]
                    )
                    self.confirmed_entries.append(
                        PendingConfirmation(
                            event,
                            scenario,
                            origin,
                            conditions,
                            bindings,
                            evidence,
                            paper_index=len(self.trades) - 1,
                        )
                    )
            else:
                self.pending_rules = (
                    scenario,
                    origin,
                    Conditions(self.bars, origin, self.markets[0], quote.tick, delivered=at),
                )
            self.activations.append(
                {
                    "origin_snapshot": origin["snapshot"],
                    "scenario_id": scenario.scenario_id,
                    "at": at,
                    "script": script.model_dump(),
                    "frozen": current,
                    "bindings": bindings,
                    "evidence": list(evidence),
                    **({"confirmation_event": confirmation_event} if confirmation_event else {}),
                }
            )
        return True

    def advance(self, until, *, through=None):
        through = until if through is None else through
        replan_at = self.manifest.get("afternoon_replan")
        replan_due = replan_at is not None and not any(
            event["event"] == "afternoon_replan_due" for event in self.events
        )
        while True:
            clocks = []
            if replan_due:
                clocks.append(replan_at)
            if self.cursor < len(self.primary):
                clocks.append(self.primary[self.cursor].known)
            if self.pair_cursor < len(self.paired):
                clocks.append(self.paired[self.pair_cursor].known)
            if self.quote_cursor < len(self.quotes):
                clocks.append(self.quotes[self.quote_cursor].known)
            if self.economic_cursor < len(self.economic):
                clocks.append(self.economic[self.economic_cursor]["known"])
            if self.control_cursor < len(self.entry_controls):
                clocks.append(self.entry_controls[self.control_cursor]["known"])
            if not clocks or min(clocks) > until:
                return
            at = min(clocks)
            while self.pair_cursor < len(self.paired) and self.paired[self.pair_cursor].known <= at:
                self.pair_cursor += 1
            while self.cursor < len(self.primary) and self.primary[self.cursor].known <= at:
                bar = self.primary[self.cursor]
                self.cursor += 1
                if self.latest_primary is None or bar.end > self.latest_primary.end:
                    self.latest_primary = bar
                if self.trade:
                    self.trade.advance(bar)
                    if self.trade.status == "pending" and self.pending_rules:
                        scenario, origin, evaluator = self.pending_rules
                        if any(
                            evaluator.evaluate(test, scenario, at)[0] is True
                            for test in scenario.invalidation
                        ):
                            self.trade.status = "cancelled"
                            self.emit(
                                "conditional_entry_withdrawn",
                                at=at,
                                scenario=scenario.scenario_id,
                                origin_snapshot=origin["snapshot"],
                                reason="declared_invalidation",
                            )
                    if self.trade.status != "pending":
                        self.pending_rules = None
                if self.watch:
                    script, delivered = self.watch
                    if at >= script.expires:
                        self.watch = None
                    elif bar.start >= delivered and bar.l <= script.watch <= bar.h:
                        self.emit("review_required", bar=bar.id, known=at, bar_end=bar.end)
                        self.watch = None
            while (
                self.quote_cursor < len(self.quotes) and self.quotes[self.quote_cursor].known <= at
            ):
                self.quote_cursor += 1
            while (
                self.economic_cursor < len(self.economic)
                and self.economic[self.economic_cursor]["known"] <= at
            ):
                self.economic_cursor += 1
            while (
                self.control_cursor < len(self.entry_controls)
                and self.entry_controls[self.control_cursor]["known"] <= at
            ):
                self.control_cursor += 1
            if self.latest_primary is not None:
                self.review_position(at)
                self.invalidate_confirmation(at)
                self.invalidate_confirmed_entries(at)
                self.evaluate_armed(at, self.latest_primary, through=through)
            if replan_due and at == replan_at:
                active = self.trade is not None and self.trade.status in (
                    "pending",
                    "open",
                    "unknown_path",
                )
                confirming = (
                    self.pending_confirmation is not None
                    and at < self.pending_confirmation.event["deadline"]
                )
                self.emit(
                    "afternoon_replan_due",
                    at=at,
                    reason="replan_original_execution_active" if active or confirming else None,
                )
                replan_due = False

    def invalidate_confirmation(self, at):
        pending = self.pending_confirmation
        if pending is None or at >= pending.event["deadline"]:
            return
        if (predicate := pending.invalidation(at)) is not None:
            self.pending_confirmation = None
            self.emit(
                "confirmation_invalidated",
                at=at,
                confirmation=pending.event["id"],
                scenario=pending.scenario.scenario_id,
                predicate=predicate.model_dump(),
            )

    def invalidate_confirmed_entries(self, at):
        for guard in tuple(self.confirmed_entries):
            trade = self.trades[guard.paper_index]
            if at >= trade.script.expires:
                self.confirmed_entries.remove(guard)
                continue
            predicate = guard.invalidation(at)
            if predicate is None:
                continue
            self.confirmed_entries.remove(guard)
            paper_cancelled = trade.status == "pending"
            if paper_cancelled:
                trade.status = "cancelled"
            if guard.event["event"] == "admitted":
                self.emit(
                    "conditional_entry_withdrawn",
                    at=at,
                    scenario=guard.scenario.scenario_id,
                    activation_at=guard.event["at"],
                    origin_snapshot=guard.origin["snapshot"],
                    reason="declared_invalidation",
                    predicate=predicate.model_dump(),
                    paper_pending_cancelled=paper_cancelled,
                )
            else:
                self.emit(
                    "confirmed_entry_invalidated",
                    at=at,
                    confirmation_event=guard.event["id"],
                    origin_snapshot=guard.origin["snapshot"],
                    predicate=predicate.model_dump(),
                    paper_pending_cancelled=paper_cancelled,
                )

    def review_position(self, at):
        from .management import paper_context, review_due

        trade = self.trade
        if trade is None or trade.status != "open" or at >= self.flatten:
            return
        for index, rule in enumerate(trade.script.management):
            if rule.action != "review" or index in trade.reviewed_rules:
                continue
            event = review_due(
                rule,
                trade.script,
                self.primary[: self.cursor],
                at,
                trade.opened_known,
                trade.target,
            )
            if event is None:
                continue
            trade.reviewed_rules.append(index)
            self.emit(
                "management_required",
                known=at,
                rule=index,
                provenance=event,
                context=paper_context(trade),
                deadline=min(at + 90000, self.flatten),
            )

    def evaluate_armed(self, at, bar, *, through):
        for item in tuple(self.armed):
            scenario, origin, evaluator = item
            if at >= scenario.arm_end or at >= self.flatten:
                self.emit("scenario_expired", scenario=scenario.scenario_id, at=at)
                self.armed.remove(item)
                continue
            if at < scenario.arm_start:
                continue
            invalid = next(
                (
                    test
                    for test in scenario.invalidation
                    if evaluator.evaluate(test, scenario, at)[0] is True
                ),
                None,
            )
            if invalid is not None:
                self.emit(
                    "scenario_invalidated",
                    scenario=scenario.scenario_id,
                    at=at,
                    predicate=invalid.model_dump(),
                )
                self.armed.remove(item)
                continue
            matched, bindings, evidence = evaluator.evaluate(scenario.trigger, scenario, at)
            if matched is not True:
                continue
            block = self.entry_block(at, through)
            if block and (
                block["reason"] in (*COST_ENTRY_BLOCKERS, PAPER_RECOVERY_ONLY)
                or block["known"] > at
            ):
                self.armed.remove(item)
                self.reject_entry_block(block, at, scenario=scenario.scenario_id)
                continue
            quote = self.quote(at)
            if quote is None:
                self.emit(
                    "rejected",
                    scenario=scenario.scenario_id,
                    at=at,
                    reason="cost_inputs_unavailable",
                )
                continue
            self.armed.remove(item)
            current = self.frozen(at)
            try:
                script = compile_scenario(
                    scenario,
                    origin,
                    bindings,
                    current,
                    quote.tick,
                    at,
                    min(self.flatten, self.entry_until),
                )
                validate_frozen_script(script, current, self.markets[0], at)
            except (ValueError, KeyError, ArithmeticError):
                self.emit(
                    "rejected",
                    scenario=scenario.scenario_id,
                    at=at,
                    reason="bound_order_geometry_or_reference",
                )
                continue
            self.emit(
                "scenario_triggered",
                at=at,
                scenario=scenario.scenario_id,
                bindings=bindings,
                evidence=evidence,
            )
            if scenario.confirm_by_llm:
                self.emit(
                    "confirmation_required",
                    known=at,
                    bar=bar.id,
                    bar_end=bar.end,
                    scenario=scenario.scenario_id,
                    expected=script.model_dump(),
                    deadline=min(at + 90_000, script.expires),
                )
                if self.trigger_confirmation:
                    self.pending_confirmation = PendingConfirmation(
                        self.events[-1], scenario, origin, evaluator, bindings, evidence
                    )
                self.armed.clear()
                break
            if self.admit(
                script,
                current,
                at,
                origin=origin,
                scenario=scenario,
                bindings=bindings,
                evidence=evidence,
                through=through,
                conditions=evaluator,
            ):
                for other, _, _ in self.armed:
                    self.emit(
                        "scenario_disarmed",
                        scenario=other.scenario_id,
                        at=at,
                        reason="mutual_exclusion",
                    )
                self.armed.clear()
                break
            # A rejected trigger remains an explicit first attempt, never a silent retry.

    def receive(self, envelope, *, through=None, counterfactual=False):
        at = envelope["delivered"]
        through = at if through is None else through
        self.advance(at, through=through)
        if envelope.get("failure"):
            self.emit("technical_failure", at=at, reason=envelope["failure"])
            return
        if "management" in envelope:
            self.receive_management(envelope)
            return
        current = self.frozen(envelope["asof"])
        script = (
            unblind_script(envelope["script"], current, self.manifest["blind"], self.markets[0])
            if "blind" in self.manifest
            else Script.model_validate(envelope["script"])
        )
        validate_frozen_script(script, current, self.markets[0], at)
        if (
            self.morning_reversal
            and script.mode == "approved"
            and "confirmation_event" not in envelope
            and not counterfactual
        ):
            self.emit("rejected", at=at, reason="conditional_scenario_required")
            return
        if "confirmation_event" in envelope:
            if envelope.get("admission_failure"):
                self.emit("rejected", at=at, reason=envelope["admission_failure"])
            else:
                self.receive_confirmation(
                    envelope["confirmation_event"], script, current, at, through
                )
            return
        if "replan_context" in envelope:
            scheduled = self.manifest.get("afternoon_replan")
            if (
                type(scheduled) is not int
                or not scheduled <= envelope["asof"] < scheduled + 5 * MINUTE
                or script.mode == "approved"
            ):
                raise ValueError("invalid afternoon replan envelope")
            context = {
                "armed": [scenario.scenario_id for scenario, _, _ in self.armed],
                "paper_statuses": [trade.status for trade in self.trades],
            }
            blocked = envelope.get("admission_failure")
            if not blocked and (
                (
                    self.pending_confirmation is not None
                    and at < self.pending_confirmation.event["deadline"]
                )
                or any(
                    status in ("pending", "open", "unknown_path")
                    for status in context["paper_statuses"]
                )
                or context != envelope["replan_context"]
                or any(
                    event["event"] == "scenario_triggered" and event["at"] > envelope["asof"]
                    for event in reversed(self.events)
                )
            ):
                blocked = "afternoon_replan_state_changed"
            if not blocked and script.mode == "armed":
                block = self.entry_block(at, through)
                if block:
                    blocked = block["reason"]
                elif self.quote(at) is None or current["session_mode"] != "external":
                    blocked = "unavailable_cost_or_external_session"
                elif any(scenario.arm_end > self.flatten for scenario in script.scenarios):
                    blocked = "arm_window_after_flatten"
            if blocked:
                self.emit("rejected", at=at, snapshot=script.snapshot, reason=blocked, replan=True)
                return
            self.emit("afternoon_replan", at=at, snapshot=script.snapshot, mode=script.mode)
        self.pending_confirmation = None
        if "replan_context" not in envelope or script.mode != "no_trade":
            self.emit(script.mode, at=at, snapshot=script.snapshot)
        self.watch = (script, at) if script.mode == "observe" else None
        self.armed.clear()
        if envelope.get("admission_failure"):
            self.emit("rejected", at=at, reason=envelope["admission_failure"])
            return
        if script.mode == "no_trade" and self.trade and self.trade.status == "pending":
            latest = self.latest_primary
            if latest:
                self.trade.withdraw(at, latest)
        if script.mode == "approved":
            self.admit(script, current, at, through=through)
        if script.mode == "armed":
            block = self.entry_block(at, through)
            if block and (block["reason"] in COST_ENTRY_BLOCKERS or block["known"] > at):
                self.reject_entry_block(block, at)
                return
            quote = self.quote(at)
            if quote is None or current["session_mode"] != "external":
                self.emit("rejected", at=at, reason="unavailable_cost_or_external_session")
                return
            for scenario in script.scenarios:
                if scenario.arm_end > self.flatten:
                    self.emit(
                        "rejected",
                        at=at,
                        scenario=scenario.scenario_id,
                        reason="arm_window_after_flatten",
                    )
                    continue
                evaluator = Conditions(
                    self.bars, current, self.markets[0], quote.tick, delivered=at
                )
                self.armed.append((scenario, current, evaluator))
                self.emit("scenario_armed", at=at, scenario=scenario.scenario_id)

    def receive_confirmation(self, event_id, script, current, at, through):
        from .host import validate_confirmation

        self.invalidate_confirmation(at)
        pending = self.pending_confirmation
        if (
            pending is None
            or pending.event["id"] != event_id
            or not pending.event["known"] <= at < pending.event["deadline"]
            or pending.event["expected"]["snapshot"] != current["snapshot"]
        ):
            self.emit("rejected", at=at, reason="conditional_confirmation_unavailable")
            return
        validate_confirmation(script, pending.event["expected"])
        self.pending_confirmation = None
        self.emit("confirmation_answered", at=at, confirmation=event_id, mode=script.mode)
        if script.mode == "approved" and self.admit(
            script,
            current,
            at,
            origin=pending.origin,
            scenario=pending.scenario,
            bindings=pending.bindings,
            evidence=pending.evidence,
            through=through,
            confirmation_event=event_id if self.forward_confirmation else None,
            conditions=pending.conditions,
        ):
            if self.forward_confirmation and not self.morning_reversal:
                self.pending_rules = None
                if pending.scenario.invalidation:
                    self.confirmed_entries.append(
                        replace(pending, paper_index=len(self.trades) - 1)
                    )
            elif not self.morning_reversal:
                self.pending_rules = (pending.scenario, pending.origin, pending.conditions)

    def receive_management(self, envelope):
        from .management import ManagementDecision, paper_context, validate_decision

        at = envelope["delivered"]
        if envelope.get("admission_failure"):
            self.emit("management_rejected", at=at, reason=envelope["admission_failure"])
            return
        try:
            if self.trade is None or self.trade.status != "open":
                raise ValueError("managed position already closed")
            current = paper_context(self.trade)
            if digest(current) != digest(envelope["context"]):
                raise ValueError("managed position revision changed during call")
            latest = self.latest_primary
            if latest is None or at - latest.end >= 2 * MINUTE:
                raise ValueError("management primary path is stale")
            decision = ManagementDecision.model_validate(envelope["management"])
            validate_decision(
                decision,
                {
                    "brief": self.frozen(envelope["asof"]),
                    "management": current,
                    "deadline": envelope["deadline"],
                },
                at,
            )
        except ValueError as exc:
            self.emit("management_rejected", at=at, reason=str(exc))
            return
        if decision.action == "tighten_stop":
            if self.trade.script.sign * (latest.c - decision.stop) <= 0:
                self.trade.queued_exit = True
            else:
                self.trade.stop = decision.stop
        elif decision.action == "exit_all":
            self.trade.queued_exit = True
        self.emit(
            "management_applied",
            at=at,
            position=decision.position,
            revision=decision.revision,
            action=decision.action,
            stop=str(decision.stop) if decision.stop is not None else None,
        )

    def report(self, until):
        self.advance(until)
        if (
            self.trade
            and self.trade.status in ("pending", "open")
            and until >= self.trade.next_bar + 2 * MINUTE
        ):
            # A total feed outage cannot manufacture a fill price. Keep it explicit;
            # the next observed bar resolves the versioned OHLC assumption.
            self.emit("path_outage", at=until, next_bar=self.trade.next_bar)
        return {
            "version": "ict_scenario_engine_v1",
            "identity": self.identity,
            "events": self.events,
            "paper": [trade.report() for trade in self.trades],
            "activations": self.activations,
            "armed": [scenario.scenario_id for scenario, _, _ in self.armed],
            "entry_authority": next(
                (row for row in reversed(self.entry_controls) if row["known"] <= until), None
            ),
            "risk": {
                "version": self.manifest.get("risk_version", self.identity),
                "history_sha256": digest(self.manifest.get("risk_history", ())),
                "stop": self.manifest.get("risk_stop"),
                "basis": "modeled_paper_only",
            },
            **(
                {
                    "pending_confirmation": self.pending_confirmation.event["id"]
                    if self.pending_confirmation
                    and until < self.pending_confirmation.event["deadline"]
                    else None
                }
                if self.forward_confirmation
                else {}
            ),
        }

    def update(self, bars, quotes, economic=None, controls=None):
        from .economic import validate_observations

        if economic is not None:
            validate_observations(economic, policy=self.manifest.get("economic_policy"))
            if economic[: self.economic_cursor] != self.economic[: self.economic_cursor]:
                raise ValueError("processed economic calendar prefix changed")
            self.economic = economic
        if controls is not None:
            self.validate_controls(controls)
            if controls[: self.control_cursor] != self.entry_controls[: self.control_cursor]:
                raise ValueError("processed entry authority prefix changed")
            self.entry_controls = controls
        primary = self.primary_arrivals(bars)
        paired = self.paired_arrivals(bars) if self.paired_updates else ()
        priced = sorted((Quote.model_validate(q) for q in quotes), key=lambda q: q.known)
        if (
            primary[: self.cursor] != self.primary[: self.cursor]
            or paired[: self.pair_cursor] != self.paired[: self.pair_cursor]
            or priced[: self.quote_cursor] != self.quotes[: self.quote_cursor]
        ):
            raise ValueError("processed scenario input prefix changed")
        self.bars, self.primary, self.quotes = bars, primary, priced
        self.paired = paired
        for _, _, conditions in self.armed:
            conditions.bars = bars
            conditions.cache.clear()
        if self.pending_rules:
            self.pending_rules[2].bars = bars
            self.pending_rules[2].cache.clear()
        for state in (*self.confirmed_entries, self.pending_confirmation):
            if state:
                state.conditions.bars = bars
                state.conditions.cache.clear()

    def checkpoint(self, decisions):
        trades = []
        for trade in self.trades:
            trades.append(
                {
                    "script": trade.script.model_dump(),
                    "quote": trade.quote.model_dump(),
                    "market": trade.market,
                    "contract": trade.contract,
                    **{
                        key: getattr(trade, key)
                        for key in (
                            "quantity",
                            "remaining",
                            "active_from",
                            "flatten",
                            "next_bar",
                            "status",
                            "stop",
                            "target",
                            "gross",
                            "fees",
                            "events",
                            "resolutions",
                            "done_rules",
                            "queued_exit",
                            "closed_known",
                            "opened_known",
                            "reviewed_rules",
                        )
                    },
                }
            )
        return {
            "checkpoint_protocol": "ict_scenario_checkpoint_v2",
            "source_count": len(self.bars),
            "source_payload_prefix": digest(self.source_payloads(self.bars)),
            "identity": self.identity,
            "decision_count": len(decisions),
            "decision_prefix": digest(decisions),
            "primary_prefix": digest([b.id for b in self.primary[: self.cursor]]),
            "quote_prefix": digest([q.model_dump() for q in self.quotes[: self.quote_cursor]]),
            "cursor": self.cursor,
            "quote_cursor": self.quote_cursor,
            "economic_cursor": self.economic_cursor,
            "economic_prefix": digest(self.economic[: self.economic_cursor]),
            "control_cursor": self.control_cursor,
            "control_prefix": digest(self.entry_controls[: self.control_cursor]),
            "events": self.events,
            "activations": self.activations,
            "trades": trades,
            "watch": [self.watch[0].model_dump(), self.watch[1]] if self.watch else None,
            "pending_rules": (
                {
                    "scenario": self.pending_rules[0].model_dump(),
                    "origin": self.pending_rules[1],
                    "tick": self.pending_rules[2].tick,
                    "delivered": self.pending_rules[2].delivered,
                }
                if self.pending_rules
                else None
            ),
            "armed": [
                {
                    "scenario": scenario.model_dump(),
                    "origin": origin,
                    "tick": conditions.tick,
                    "delivered": conditions.delivered,
                }
                for scenario, origin, conditions in self.armed
            ],
            **(
                {
                    "confirmation_state": {
                        "pair_cursor": self.pair_cursor,
                        "pair_prefix": digest([bar.id for bar in self.paired[: self.pair_cursor]]),
                        "waiting": self.pending_confirmation.snapshot()
                        if self.pending_confirmation
                        else None,
                        "entries": [guard.snapshot() for guard in self.confirmed_entries],
                    }
                }
                if self.paired_updates
                else {}
            ),
        }

    @classmethod
    def restore(cls, bars, manifest, checkpoint, decisions):
        result = cls(bars, manifest)
        source_count = checkpoint.get("source_count")
        if (
            checkpoint.get("checkpoint_protocol") != "ict_scenario_checkpoint_v2"
            or type(source_count) is not int
            or not 0 <= source_count <= len(bars)
            or digest(cls.source_payloads(bars)[:source_count])
            != checkpoint.get("source_payload_prefix")
        ):
            raise ValueError("scenario checkpoint source payload prefix is unbound or changed")
        count = checkpoint["decision_count"]
        if (
            checkpoint["identity"] != result.identity
            or digest(decisions[:count]) != checkpoint["decision_prefix"]
            or digest([b.id for b in result.primary[: checkpoint["cursor"]]])
            != checkpoint["primary_prefix"]
            or digest([q.model_dump() for q in result.quotes[: checkpoint["quote_cursor"]]])
            != checkpoint["quote_prefix"]
            or digest(result.economic[: checkpoint.get("economic_cursor", 0)])
            != checkpoint.get("economic_prefix", digest([]))
            or digest(result.entry_controls[: checkpoint.get("control_cursor", 0)])
            != checkpoint.get("control_prefix", digest([]))
        ):
            raise ValueError("scenario checkpoint identity or processed prefix differs")
        result.cursor, result.quote_cursor = checkpoint["cursor"], checkpoint["quote_cursor"]
        result.latest_primary = max(
            result.primary[: result.cursor], key=lambda bar: bar.end, default=None
        )
        result.economic_cursor = checkpoint.get("economic_cursor", 0)
        result.control_cursor = checkpoint.get("control_cursor", 0)
        result.events, result.activations = checkpoint["events"], checkpoint["activations"]
        for state in checkpoint["trades"]:
            trade = ConservativePaper(
                Script.model_validate(state["script"]),
                Quote.model_validate(state["quote"]),
                Decimal(state["quantity"]),
                state["market"],
                state["contract"],
                state["active_from"] - MINUTE,
                state["flatten"],
            )
            for key in ("remaining", "stop", "gross", "fees"):
                setattr(trade, key, Decimal(state[key]))
            for key in (
                "next_bar",
                "status",
                "target",
                "events",
                "resolutions",
                "done_rules",
                "queued_exit",
                "closed_known",
                "opened_known",
                "reviewed_rules",
            ):
                if key in state:
                    setattr(trade, key, state[key])
            result.trades.append(trade)
        result.trade = result.trades[-1] if result.trades else None
        result.watch = (
            (Script.model_validate(checkpoint["watch"][0]), checkpoint["watch"][1])
            if checkpoint["watch"]
            else None
        )
        for item in checkpoint["armed"]:
            conditions = Conditions(
                bars,
                item["origin"],
                result.markets[0],
                Decimal(item["tick"]),
                delivered=item["delivered"],
            )
            result.armed.append(
                (Scenario.model_validate(item["scenario"]), item["origin"], conditions)
            )
        pending = checkpoint.get("pending_rules")
        if pending:
            result.pending_rules = (
                Scenario.model_validate(pending["scenario"]),
                pending["origin"],
                Conditions(
                    bars,
                    pending["origin"],
                    result.markets[0],
                    Decimal(pending["tick"]),
                    delivered=pending["delivered"],
                ),
            )
        if result.paired_updates:
            result.restore_confirmations(checkpoint["confirmation_state"])
        return result, count

    def restore_confirmations(self, state):
        cursor = state["pair_cursor"]
        if (
            type(cursor) is not int
            or not 0 <= cursor <= len(self.paired)
            or digest([bar.id for bar in self.paired[:cursor]]) != state["pair_prefix"]
        ):
            raise ValueError("confirmation checkpoint paired prefix differs")
        self.pair_cursor = cursor
        events = {
            event["id"]: event
            for event in self.events
            if event["event"] == "confirmation_required"
            or (self.morning_reversal and event["event"] == "admitted")
        }

        def restore(item):
            event = events[item["event_id"]]
            return PendingConfirmation(
                event,
                Scenario.model_validate(item["scenario"]),
                item["origin"],
                Conditions(
                    self.bars,
                    item["origin"],
                    self.markets[0],
                    Decimal(item["tick"]),
                    delivered=item["delivered"],
                ),
                item["bindings"],
                item["evidence"],
                item["paper_index"],
            )

        self.pending_confirmation = restore(state["waiting"]) if state["waiting"] else None
        self.confirmed_entries = [restore(item) for item in state["entries"]]


def run_scenarios(bars, manifest, decisions, *, counterfactual=False):
    session = Session(bars, manifest)
    until = manifest["until"]
    previous = -1
    previous_failure = False
    if type(until) is not int or until < 0:
        raise ValueError("invalid scenario report clock")
    for envelope in decisions:
        asof, at = envelope["asof"], envelope["delivered"]
        if (
            any(type(value) is not int for value in (asof, at))
            or not 0 <= asof <= at <= until
            or at < previous
            or (at == previous and not (previous_failure and envelope.get("failure")))
        ):
            raise ValueError("invalid scenario decision clock")
        previous = at
        previous_failure = bool(envelope.get("failure"))
        session.receive(envelope, through=until, counterfactual=counterfactual)
    return session.report(until)

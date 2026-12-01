"""Position-bound, one-shot management reviews. No entry, quantity or target authority."""

from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from .playbook_market import MINUTE, aggregate, geometry
from .playbook_paper import Contract, Script
from .runner import digest, validate_frozen_script
from .scenarios import background_only, frozen_facts

CONTRACT = """Review only the supplied open position using frozen facts and teaching.
Choose hold, tighten_stop, or exit_all. Never add exposure, change targets, widen
a stop, or reinterpret modeled fills as actual venue fills. Bind snapshot,
position and revision exactly. A tighter stop requires factual refs and an
explicit tick-aligned price. No PnL, risk-history or retrospective strategy changes.
The reply expires at the host deadline; deterministic protection continues.
"""


class ManagementDecision(Contract):
    snapshot: str
    position: str
    revision: str
    action: Literal["hold", "tighten_stop", "exit_all"]
    stop: Decimal | None = Field(default=None, gt=0)
    refs: tuple[str, ...] = Field(max_length=32)
    rationale: str = Field(min_length=1, max_length=4000)

    @model_validator(mode="after")
    def limited(self):
        if (self.action == "tighten_stop") != (self.stop is not None):
            raise ValueError("only tighten_stop supplies one replacement stop")
        if self.action == "tighten_stop" and not self.refs:
            raise ValueError("structural stop management requires frozen evidence")
        return self


def position_context(
    *, position, direction, entry, stop, remaining, tick, target, targets, opened, basis
):
    state = {
        "position": position,
        "direction": direction,
        "entry": str(entry),
        "stop": str(stop),
        "remaining": str(remaining),
        "tick": str(tick),
        "target_completed": target,
        "targets": targets,
        "opened": opened,
        "basis": basis,
    }
    return state | {"revision": digest(state)}


def paper_context(trade):
    return position_context(
        position=digest(
            {
                "market": trade.market,
                "contract": trade.contract,
                "script": trade.script.model_dump(),
                "active_from": trade.active_from,
            }
        ),
        direction=trade.script.direction,
        entry=trade.script.entry,
        stop=trade.stop,
        remaining=trade.remaining,
        tick=trade.quote.tick,
        target=trade.target,
        targets=[target.model_dump() for target in trade.script.targets],
        opened=trade.opened_known,
        basis="modeled_paper",
    )


def validate_decision(decision, packet, delivered):
    context = packet["management"]
    if (
        digest({key: value for key, value in context.items() if key != "revision"})
        != context["revision"]
        or context["basis"] not in ("modeled_paper", "venue_actual")
        or not Decimal(context["remaining"]).is_finite()
        or Decimal(context["remaining"]) <= 0
        or not Decimal(context["tick"]).is_finite()
        or Decimal(context["tick"]) <= 0
        or type(delivered) is not int
        or decision.position != context["position"]
        or decision.revision != context["revision"]
        or not packet["brief"]["asof"] <= delivered < packet["deadline"]
        or delivered - packet["brief"]["asof"] >= 90000
    ):
        raise ValueError("management position/revision or reply deadline differs")
    # Reuse the canonical frozen-reference boundary without creating a trade.
    validate_frozen_script(
        Script(
            snapshot=decision.snapshot,
            mode="no_trade",
            thesis=decision.rationale,
            refs=decision.refs,
            expires=packet["deadline"],
        ),
        packet["brief"],
        next(iter(packet["brief"]["markets"])),
        delivered,
    )
    if decision.stop is not None:
        facts = frozen_facts(packet["brief"])
        if any(background_only(facts[ref]) for ref in decision.refs):
            raise ValueError("non-external pricing facts are background only")
        sign = 1 if context["direction"] == "long" else -1
        if (
            decision.stop % Decimal(context["tick"])
            or sign * (decision.stop - Decimal(context["stop"])) < 0
        ):
            raise ValueError("management cannot widen the current stop or leave its tick grid")


def review_due(rule, script, bars, at, opened, targets_completed):
    """Return declared event provenance only after confirmed observations exist."""
    rows = sorted(
        (bar for bar in bars if bar.known <= at and bar.end - bar.start == MINUTE),
        key=lambda bar: bar.start,
    )
    if rule.when == "target_filled":
        return (
            {"kind": "target_filled", "target_number": rule.target_number}
            if targets_completed >= rule.target_number
            else None
        )
    if rule.when == "time":
        return {"kind": "time", "at": rule.at} if at >= rule.at else None
    if rule.when == "price_beyond":
        hit = next(
            (
                bar
                for bar in rows
                if bar.start >= opened
                and (bar.h > rule.level.value if rule.side == "up" else bar.l < rule.level.value)
            ),
            None,
        )
        return {"kind": "price_beyond", "bar": hit.id, "known": hit.known} if hit else None
    if rule.when == "opposite_swing_close":
        frame = aggregate(rows, 5, at)
        candidates = geometry(frame, at)
        kind = "local_low" if script.sign == 1 else "local_high"
        by_id = {bar.id: bar for bar in frame}
        for fact in candidates:
            cross = by_id.get(fact["first_close_beyond"])
            if fact["kind"] == kind and cross is not None and cross.start >= opened:
                return {
                    "kind": "opposite_swing_close",
                    "swing": fact["id"],
                    "bar": cross.id,
                    "known": cross.known,
                    "k": 2,
                    "tf": 5,
                }
    return None

"""Causal delivery of exact-order confirmations in both research routes."""

from decimal import Decimal

from .playbook_market import MINUTE
from .playbook_paper import Script
from .runner import digest

POLICY = "trigger_snapshot_v1"
INSTRUCTIONS = (
    "\nThis is an exact-order confirmation at the trigger snapshot. Approve the supplied "
    "order unchanged with current snapshot references, or choose no_trade with a reason. "
    "The 5m strip and bound values are frozen at the trigger. Use the Brief's fact references "
    "or its read-only tools for citations."
)


def paired_boundary(event, triggered, primary):
    primary_ends = [
        int(source.rsplit("/", 1)[-1])
        for source in triggered["evidence"]
        if source.startswith(primary + "/")
    ]
    interval = 5 * MINUTE
    return max(primary_ends, default=event["bar_end"]) // interval * interval


def project_confirmation(event, triggered, masked, policy, primary):
    base = policy["clock_origin"] if policy is not None else 0
    if (
        event["event"] != "confirmation_required"
        or triggered["event"] != "scenario_triggered"
        or triggered["scenario"] != event["scenario"]
        or triggered["at"] != event["known"]
        or event["known"] != base + masked["asof"]
        or not event["bar_end"] <= event["known"] < event["deadline"]
    ):
        raise ValueError("confirmation does not bind its causal trigger")

    def price(value, market=primary):
        if policy is None:
            return str(value)
        return str(
            Decimal(value) * Decimal(policy["price_scales"][market])
            + Decimal(policy["price_offsets"][market])
        )

    plan = Script.model_validate(event["expected"])
    if plan.mode != "approved" or event["deadline"] > plan.expires:
        raise ValueError("confirmation requires an exact bound order and original deadline")
    order = plan.model_dump(
        include={
            "direction",
            "entry",
            "stop",
            "targets",
            "expires",
            "invalidation",
            "break_even_after_first",
            "grade",
            "management",
        }
    )
    for field in ("entry", "stop", "invalidation"):
        if order[field] is not None:
            order[field] = price(order[field])
    order["expires"] -= base
    for target in order["targets"]:
        target["price"] = price(target["price"])
    for rule in order["management"]:
        if rule["at"] is not None:
            rule["at"] -= base
        for field in ("level", "stop"):
            if rule[field] is not None:
                rule[field]["value"] = price(rule[field]["value"])

    bindings = {}
    for name, row in triggered["bindings"].items():
        market = row["bars"][0].split("/", 1)[0]
        if (
            any(bar.split("/", 1)[0] != market for bar in row["bars"])
            or row["known"] > event["known"]
        ):
            raise ValueError("inconsistent confirmation binding provenance")
        bindings[name] = {"market": market}
        for field in ("start", "end", "known", "extreme_start"):
            if field in row:
                bindings[name][field] = row[field] - base
        for field in ("extreme", "low", "high", "near", "ce", "far"):
            if field in row:
                bindings[name][field] = price(row[field], market)
    return order, {
        "scenario": event["scenario"],
        "thesis": plan.thesis,
        "known": event["known"] - base,
        "bar_end": event["bar_end"] - base,
        "paired_5m_end": paired_boundary(event, triggered, primary) - base,
        "bindings": bindings,
        "recent_5m": {
            market: [
                {
                    key: row[key]
                    for key in ("start", "end", "known", "o", "h", "l", "c", "volume")
                    if key in row
                }
                for row in facts["frames"]["5"]
                if masked["asof"] - 120 * MINUTE < row["end"] <= masked["asof"]
            ]
            for market, facts in masked["markets"].items()
        },
    }


def verify_confirmation(packet):
    private = packet["private_replay"]
    event = private["original_confirmation"]
    order, trigger = project_confirmation(
        event, private["original_trigger"], packet["brief"], private["blind"], "CME:NQ"
    )
    case = packet["case"]
    if (
        digest(order) != digest(private["confirmation"])
        or digest(trigger) != digest(private["confirmation_trigger"])
        or private["confirmation_event"] != event["id"]
        or private["brief"]["asof"] != event["known"]
        or event["expected"]["snapshot"] != private["brief"]["snapshot"]
        or event["known"] > case["asof"]
        or not case["asof"] < case["deadline"] <= event["deadline"]
        or event["deadline"] > event["known"] + 90_000
    ):
        raise ValueError("blinded confirmation differs from the frozen trigger")

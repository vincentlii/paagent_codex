"""Invertible weekly management projection. Originals never enter a model packet."""

import hashlib
import hmac
from decimal import Decimal

from .management import CONTRACT, ManagementDecision
from .runner import blind_brief, digest

BLIND_MANAGEMENT_CONTRACT = CONTRACT + (
    "The clock and all position prices use the same weekly transformation as the facts. "
    "Use the transformed primary price_ticks. Do not infer original dates, prices or position IDs."
)


def blind_context(context, trigger, policy, market):
    base = policy["clock_origin"]
    scale = Decimal(policy.get("price_scales", {}).get(market, "1"))
    offset = Decimal(policy["price_offsets"][market])
    if context["basis"] != "modeled_paper":
        raise ValueError("historical management requires its own modeled Paper position")

    def opaque(value):
        return hmac.new(policy["secret"].encode(), value.encode(), hashlib.sha256).hexdigest()

    def price(value):
        return str(Decimal(value) * scale + offset)

    value = {key: item for key, item in context.items() if key != "revision"}
    value |= {
        "position": opaque("position:" + context["position"]),
        "entry": price(context["entry"]),
        "stop": price(context["stop"]),
        "tick": str(Decimal(context["tick"]) * scale),
        "opened": context["opened"] - base,
        "targets": [target | {"price": price(target["price"])} for target in context["targets"]],
    }
    masked_trigger = dict(trigger)
    for key in ("bar", "swing"):
        if key in masked_trigger:
            masked_trigger[key] = opaque(masked_trigger[key])
    for key in ("known", "at"):
        if key in masked_trigger:
            masked_trigger[key] -= base
    return value | {"revision": digest(value)}, masked_trigger


def unblind_management(raw, frozen, policy, context, market):
    decision = ManagementDecision.model_validate(raw)
    masked, ids = blind_brief(frozen, policy)
    expected, _ = blind_context(context, {}, policy, market)
    if (
        decision.snapshot != masked["snapshot"]
        or decision.position != expected["position"]
        or decision.revision != expected["revision"]
    ):
        raise ValueError("blinded management position/revision differs")
    value = decision.model_dump() | {
        "snapshot": frozen["snapshot"],
        "position": context["position"],
        "revision": context["revision"],
    }
    try:
        value["refs"] = [ids[ref] for ref in decision.refs]
    except KeyError as exc:
        raise ValueError("management cites unavailable blinded evidence") from exc
    if decision.stop is not None:
        scale = Decimal(policy.get("price_scales", {}).get(market, "1"))
        if decision.stop % (Decimal(context["tick"]) * scale):
            raise ValueError("management stop is outside its transformed price grid")
        value["stop"] = (decision.stop - Decimal(policy["price_offsets"][market])) / scale
    return ManagementDecision.model_validate(value)

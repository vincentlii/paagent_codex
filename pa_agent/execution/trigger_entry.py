"""Bind one trigger parent to one ordinary entry; exit-child budgets stay separate."""
from decimal import Decimal
import json

from pa_agent.execution.okx_demo import DemoUnavailable, DemoRequestRejected, DemoRequestUnknown


def observe_trigger_entry(worker, intent, leg, request):
    previous = json.loads(leg["response"])
    try:
        parent = worker.client.get_algo(intent.inst_id, leg["client_id"])
    except (DemoUnavailable, DemoRequestRejected, DemoRequestUnknown):
        if not previous.get("ordId"):
            return {}
        parent = {}  # The already bound ordinary order is independently observable.
    metadata = {
        key: previous[key]
        for key in ("algoId", "ordId", "actualOrdId", "_entry_parent_state", "_entry_triggered",
                    "_entry_verified_child_id", "_entry_child_client_id")
        if previous.get(key)
    }
    child_id = previous.get("ordId")
    if parent:
        try:
            valid = (parent.get("instId") == request.inst_id
                and parent.get("algoClOrdId") == request.client_id
                and parent.get("ordType") == "trigger" and parent.get("side") == request.side
                and parent.get("posSide") == "net" and parent.get("tdMode") == "isolated"
                and parent.get("reduceOnly") in (None, "", "false")
                and parent.get("triggerPxType") == "last"
                and Decimal(parent["triggerPx"]) == request.trigger_price
                and Decimal(parent["ordPx"]) == request.px
                and Decimal(parent["sz"]) == request.sz and bool(parent.get("algoId"))
                and (not previous.get("algoId") or previous["algoId"] == parent["algoId"]))
        except (KeyError, ValueError, ArithmeticError):
            valid = False
        if not valid:
            raise DemoUnavailable("trigger_parent_parameters_mismatch")
        ids = set(json.loads(parent.get("child_order_ids", "[]")))
        ids.update(parent[k] for k in ("actualOrdId", "ordId") if parent.get(k))
        if len(ids) > 1 or (child_id and ids and ids != {child_id}):
            raise DemoUnavailable("trigger_child_identity_mismatch")
        if ids:
            child_id = next(iter(ids))
            metadata.update(ordId=child_id, actualOrdId=child_id, _entry_verified_child_id=child_id)
        metadata.update(algoId=parent["algoId"], _entry_parent_state=parent.get("state", "unknown"))
        if parent.get("state") == "effective" or child_id:
            metadata["_entry_triggered"] = True
        # Durable binding precedes the child GET, including an unknown child response.
        worker.store.update_leg(leg["client_id"], "observation_unknown", metadata)
    if not child_id:
        if not parent:
            return {}
        state = parent.get("state")
        # Effective without an identified child is never evidence of zero fills.
        if state not in {"live", "canceled", "order_failed"} or metadata.get("_entry_triggered"):
            return {}
        if state == "order_failed" and "failCode" in parent:
            metadata["failCode"] = parent["failCode"]
        return metadata | {"instId": intent.inst_id, "clOrdId": request.client_id,
                           "state": "rejected" if state == "order_failed" else state, "accFillSz": "0"}
    child = worker.client.get_order(intent.inst_id, order_id=child_id)
    if not child:
        return {}
    # OKX can assign its own client ID to the ordinary order. A different client ID
    # requires an exact exchange order ID named by the validated parent, not a fill lookup.
    child_client_id = child.get("clOrdId")
    known_client_id = metadata.get("_entry_child_client_id")
    parent_bound = metadata.get("_entry_verified_child_id") == child_id
    try:
        quantity, filled = Decimal(child["sz"]), Decimal(child["accFillSz"])
        valid = (child.get("ordId") == child_id and child.get("instId") == intent.inst_id
            and child.get("side") == request.side and child.get("ordType") == "limit"
            and child.get("posSide") == "net" and child.get("tdMode") == "isolated"
            and child.get("reduceOnly") in (None, "", "false")
            and Decimal(child["px"]) == request.px
            and 0 <= filled <= quantity <= request.sz and quantity > 0
            and (parent_bound or child_client_id in (None, "", request.client_id))
            and (not known_client_id or child_client_id in (None, "", known_client_id)))
    except (KeyError, ValueError, ArithmeticError):
        valid = False
    if not valid:
        raise DemoUnavailable("trigger_child_parameters_mismatch")
    if child_client_id:
        metadata["_entry_child_client_id"] = child_client_id
    return child | metadata


def cancel_trigger_entry(worker, intent, leg, request):
    previous = json.loads(leg["response"])
    # Cancel both endpoints: a parent cancellation can race with triggering.
    try:
        worker.client.cancel_algo(intent.inst_id, previous.get("algoId"), client_id=request.client_id)
    except (DemoRequestRejected, DemoRequestUnknown, DemoUnavailable):
        pass
    if previous.get("ordId"):
        try:
            worker.client.cancel_order(intent.inst_id, order_id=previous["ordId"])
        except (DemoRequestRejected, DemoRequestUnknown, DemoUnavailable):
            pass

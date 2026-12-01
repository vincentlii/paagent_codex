"""Strictly scoped XYZ clearinghouse/order observation for P2 reconciliation."""

from dataclasses import dataclass
from decimal import Decimal

from .execution import MARKET, AccountView, ExecutionPolicy, OrderView, xyz_asset_id
from .playbook_market import MINUTE, candle_snapshot
from .runner import clock
from .venue import ORIGIN, post_exchange


@dataclass(frozen=True)
class AccountReading:
    account: AccountView
    parent: OrderView | None
    settled: tuple[OrderView, ...]


def position_facts(response):
    positions = {}
    for row in response["assetPositions"]:
        position = row["position"]
        coin, qty = position["coin"], Decimal(position["szi"])
        if row["type"] != "oneWay" or coin in positions or not qty.is_finite():
            raise ValueError("unsupported or ambiguous venue position")
        if coin != MARKET and qty:
            raise ValueError("execution account contains another XYZ position")
        positions[coin] = qty
    return positions.get(MARKET, Decimal(0)), Decimal(response["withdrawable"])


def order_status(raw):
    if raw.get("status") == "unknownOid":
        return None
    if raw.get("status") != "order":
        raise ValueError("unsupported order-status envelope")
    node = raw["order"]
    row, status = node["order"], node["status"]
    state = {
        "open": "open",
        "filled": "filled",
        "canceled": "cancelled",
        "rejected": "rejected",
        "waitingForTrigger": "unknown",
        "waitingForFill": "unknown",
        "triggered": "unknown",
    }.get(status)
    if state is None:
        if status.endswith("Canceled") or status == "scheduledCancel":
            state = "cancelled"
        elif status.endswith("Rejected"):
            state = "rejected"
        else:
            raise ValueError("unrecognized venue order status")
    return row, state


def order_view(row, state, client_id, *, active=False):
    if (
        row.get("cloid") not in (None, client_id)
        or row["coin"] != MARKET
        or row["side"] not in ("A", "B")
        or type(row["reduceOnly"]) is not bool
        or type(row["isTrigger"]) is not bool
    ):
        raise ValueError("venue order identity differs")
    size, remaining = Decimal(row["origSz"]), Decimal(row["sz"])
    if not size.is_finite() or not remaining.is_finite() or not 0 <= remaining <= size:
        raise ValueError("invalid venue order quantity")
    trigger = Decimal(row["triggerPx"]) if row["isTrigger"] else None
    return OrderView(
        client_id=client_id,
        state=state,
        quantity=size,
        filled=size if state == "filled" else size - remaining,
        reduce_only=row["reduceOnly"],
        is_buy=row["side"] == "B",
        trigger_price=trigger,
        trigger_active=active and row["isTrigger"] and row["orderType"] == "Stop Market",
    )


class AccountSource:
    """Read stable bracketing snapshots. Unsupported or foreign rows fail closed."""

    def __init__(self, policy: ExecutionPolicy, *, now=clock, post=post_exchange):
        self.policy, self.now, self.post = policy, now, post

    def _info(self, kind, **kwargs):
        payload = {"type": kind, "user": self.policy.account, **kwargs}
        return self.post(ORIGIN[self.policy.network] + "/info", payload, 3)

    def signer_matches(self, address):
        role = self._info("userRole", user=address)
        return (
            address != self.policy.account
            and role["role"] == "agent"
            and role["data"]["user"].lower() == self.policy.account
        )

    def market_data(self):
        url = ORIGIN[self.policy.network] + "/info"
        meta = self.post(url, {"type": "metaAndAssetCtxs", "dex": "xyz"}, 3)
        book = self.post(url, {"type": "l2Book", "coin": MARKET}, 3)
        return book, meta

    def fee_tier(self):
        return self._info("userFees")

    def management_prices(self, since):
        requested = self.now()
        payload = self.post(
            ORIGIN[self.policy.network] + "/info",
            {
                "type": "candleSnapshot",
                "req": {
                    "coin": MARKET,
                    "interval": "1m",
                    "startTime": max(since, requested - 5000 * MINUTE),
                    "endTime": requested,
                },
            },
            3,
        )
        return candle_snapshot(payload, MARKET, requested, self.now())

    def _history(self, kind, start, end):
        pending, result = [(start, end)], []
        requests = 0
        while pending:
            low, high = pending.pop()
            requests += 1
            if requests > 32:
                raise ValueError("account history coverage exceeds the bounded query budget")
            options = {"aggregateByTime": False} if kind == "userFillsByTime" else {}
            if kind == "fundingHistory":
                rows = self.post(
                    ORIGIN[self.policy.network] + "/info",
                    {"type": kind, "coin": MARKET, "startTime": low, "endTime": high},
                    3,
                )
            else:
                rows = self._info(kind, startTime=low, endTime=high, **options)
            if not isinstance(rows, list) or any(
                type(row.get("time")) is not int or not low <= row["time"] <= high for row in rows
            ):
                raise ValueError("account history is outside its requested interval")
            if len(rows) >= 500:
                if low == high:
                    raise ValueError("account history is truncated within a single timestamp")
                middle = (low + high) // 2
                pending.extend(((low, middle), (middle + 1, high)))
            else:
                result.extend(rows)
        return result

    def settlement(self, context):
        from .cashbook import closed_trade

        before = self.read().account
        if before.position or before.open_orders or before.known <= context["through"]:
            raise ValueError("closed-trade accounting requires a fresh flat account")
        orders = {
            key: order_status(self._info("orderStatus", oid=key)) for key in context["order_ids"]
        }
        if orders[context["parent"]] is None:
            raise ValueError("entry receipt unavailable for closed-trade accounting")
        for key, node in orders.items():
            if node is not None:
                order_view(*node, key)
                if node[0]["reduceOnly"] != (key != context["parent"]):
                    raise ValueError("accounting order differs from its owned leg")
        fills = self._history("userFillsByTime", context["started"], context["through"])
        funding = self._history("userFunding", context["started"], context["through"])
        hour = 60 * 60_000
        rates = (
            self._history("fundingHistory", context["started"], context["through"])
            if context["through"] // hour != context["started"] // hour
            else []
        )
        after = self.read().account
        if after.position or after.open_orders:
            raise ValueError("account changed during settlement observation")
        return closed_trade(context, orders, fills, funding, rates)

    def entry_asset(self):
        """Resolve asset identity and reject account modes using different margin semantics."""
        if self._info("userAbstraction") != "disabled":
            raise ValueError("P2 entry requires explicitly disabled account abstraction")
        url = ORIGIN[self.policy.network] + "/info"
        dexs = self.post(url, {"type": "perpDexs"}, 3)
        meta = self.post(url, {"type": "meta", "dex": "xyz"}, 3)
        instruments = meta["universe"]
        market = next((row for row in instruments if row["name"] == MARKET), None)
        if market is None or market.get("isDelisted") is True:
            raise ValueError("XYZ100 is unavailable on the selected network")
        return xyz_asset_id(
            ["" if row is None else row["name"] for row in dexs],
            [row["name"] for row in instruments],
        )

    def read(self, intent=None):
        started = self.now()
        pre = self._info("clearinghouseState", dex="xyz")
        front = self._info("frontendOpenOrders", dex="xyz")
        identities = (
            []
            if intent is None
            else [
                intent["parent"],
                intent["attached_stop"],
                *intent["independent_stops"],
                *intent.get("reductions", ()),
            ]
        )
        if len(identities) > 32 or len(set(identities)) != len(identities):
            raise ValueError("order reconciliation exceeds supported identity set")
        status = {key: order_status(self._info("orderStatus", oid=key)) for key in identities}
        front_after = self._info("frontendOpenOrders", dex="xyz")
        post = self._info("clearinghouseState", dex="xyz")
        finished = self.now()
        if (
            not isinstance(front, list)
            or front != front_after
            or any(type(row["time"]) is not int for row in (pre, post))
            or not pre["time"] <= post["time"] <= finished
            or not 0 <= finished - min(started, pre["time"]) <= self.policy.max_account_age_ms
        ):
            raise ValueError("venue account evidence changed or is stale")
        position, margin = position_facts(post)
        if position_facts(pre)[0] != position:
            raise ValueError("position changed while reading order evidence")
        margin = min(margin, position_facts(pre)[1])
        parent = None
        if intent is not None and (result := status[intent["parent"]]) is not None:
            parent = order_view(*result, intent["parent"])
        by_oid = {}
        for key, result in status.items():
            if result is None:
                continue
            oid = result[0]["oid"]
            if type(oid) is not int or oid in by_oid:
                raise ValueError("order IDs are ambiguous")
            by_oid[oid] = key
        opened = []
        for row in front:
            key = by_oid.get(row["oid"])
            if key is None or row.get("cloid") not in (None, key):
                raise ValueError("account has an order outside the owned intent")
            status_row, state = status[key]
            if state not in ("open", "unknown"):
                raise ValueError("open orders conflict with order status")
            active = state == "open" and (
                key in intent["independent_stops"]
                or (
                    key == intent["attached_stop"]
                    and parent is not None
                    and parent.state == "filled"
                )
            )
            if order_view(row, "open", key) != order_view(status_row, "open", key):
                raise ValueError("order evidence changed between account and status")
            opened.append(order_view(row, "open", key, active=active))
        settled = tuple(
            order_view(*result, key)
            for key, result in status.items()
            if intent is not None
            and key != intent["parent"]
            and result is not None
            and result[1] in ("filled", "cancelled", "rejected")
        )
        return AccountReading(
            AccountView(
                account=self.policy.account,
                market=MARKET,
                network=self.policy.network,
                known=min(started, pre["time"]),
                complete=True,
                position=position,
                available_margin=margin,
                open_orders=tuple(opened),
            ),
            parent,
            settled,
        )

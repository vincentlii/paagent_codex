"""Local execution contract and restart-safe exchange intent ledger.

Callers own credential access and transport. This module performs no I/O to a venue.
"""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from math import lcm
from pathlib import Path
from typing import Literal, Protocol

from pydantic import Field, model_serializer, model_validator

from .cost import ManagementQuote
from .playbook_market import MINUTE, Bar
from .playbook_paper import Contract, CostModel, Quote, Script, admit
from .runner import canonical, digest, validate_frozen_script

MARKET = "xyz:XYZ100"


class ActionExpiredBeforeSend(ValueError):
    """The transport guarantees the venue request was never started."""


class OrderTransport(Protocol):
    """An explicitly provisioned signer/transport for the ledger's account and network."""

    account: str
    network: str

    def submit(self, action: dict, *, expires_after: int) -> dict: ...


class ExecutionPolicy(Contract):
    account: str = Field(pattern=r"^0x[0-9a-f]{40}$")
    market: Literal["xyz:XYZ100"]
    network: Literal["mainnet", "testnet"]
    max_notional: Decimal = Field(gt=0)
    risk_cash: Decimal = Field(gt=0)
    max_account_age_ms: int = Field(gt=0, le=10_000, strict=True)
    cost_model: CostModel | None = None

    @model_serializer(mode="wrap")
    def compatible_dump(self, handler):
        value = handler(self)
        if self.cost_model is None:
            value.pop("cost_model", None)
        return value


class EntryAdmissionError(ValueError):
    def __init__(self, reason, cost):
        super().__init__(reason)
        self.reason, self.cost = reason, cost


class OrderView(Contract):
    client_id: str = Field(pattern=r"^0x[0-9a-f]{32}$")
    state: Literal["open", "filled", "cancelled", "rejected", "unknown"]
    quantity: Decimal = Field(gt=0)
    filled: Decimal = Field(ge=0)
    reduce_only: bool
    trigger_price: Decimal | None = Field(default=None, gt=0)
    is_buy: bool
    trigger_active: bool = False

    @model_validator(mode="after")
    def check_fill(self):
        if (
            self.filled > self.quantity
            or (self.state == "filled" and self.filled != self.quantity)
            or (self.state == "rejected" and self.filled)
        ):
            raise ValueError("inconsistent venue fill")
        if self.trigger_active and (
            self.state != "open" or self.trigger_price is None or not self.reduce_only
        ):
            raise ValueError("active protection must be a resting reduce-only trigger")
        return self


class AccountView(Contract):
    account: str
    market: Literal["xyz:XYZ100"]
    network: Literal["mainnet", "testnet"]
    known: int = Field(ge=0, strict=True)
    complete: bool
    position: Decimal
    available_margin: Decimal = Field(ge=0)
    open_orders: tuple[OrderView, ...]

    @model_validator(mode="after")
    def check_orders(self):
        if any(o.state != "open" for o in self.open_orders) or len(
            {o.client_id for o in self.open_orders}
        ) != len(self.open_orders):
            raise ValueError("invalid open-order view")
        return self


def cloid(plan_id, leg):
    return "0x" + digest({"plan": plan_id, "leg": leg})[:32]


def price_wire(value):
    normalized = format(value, "f")
    return normalized.rstrip("0").rstrip(".") if "." in normalized else normalized


def venue_fractional_places(lot):
    size_decimals = max(0, -lot.normalize().as_tuple().exponent)
    return max(0, 6 - size_decimals)


def venue_price_step(price, lot):
    # Integer prices are always valid. Fractional prices have both a five
    # significant figure limit and a venue maximum tied to size precision.
    decimals = max(0, min(venue_fractional_places(lot), 4 - price.adjusted()))
    return Decimal(1).scaleb(-decimals)


def on_venue_grid(price, quote):
    return price > 0 and price % venue_price_step(price, quote.lot) == 0


def round_adverse_price(bound, quote, sign):
    if bound <= 0:
        return Decimal(0)
    rounding = ROUND_CEILING if sign == 1 else ROUND_FLOOR
    best = Decimal(0)
    # Fractional grids can supply a better price just below a power of ten.
    for places in range(venue_fractional_places(quote.lot) + 1):
        venue_step = Decimal(1).scaleb(-places)
        unit = min(quote.tick.as_tuple().exponent, -places)
        step = Decimal(lcm(int(quote.tick.scaleb(-unit)), int(venue_step.scaleb(-unit)))).scaleb(
            unit
        )
        price = (bound / step).to_integral_value(rounding=rounding) * step
        if places:
            ceiling = Decimal(1).scaleb(5 - places)
            if price >= ceiling:
                if sign == 1:
                    continue
                slots = (ceiling / step).to_integral_value(rounding=ROUND_CEILING)
                price = (slots - 1) * step
        if price > 0 and (not best or sign * (price - best) < 0):
            best = price
    return best


def protected_order(plan_id, script: Script, qty, asset: int, stop_limit: Decimal):
    """Encode an ALO parent and native reduce-only SL; TP is reconciled separately."""
    if (
        script.mode != "approved"
        or type(asset) is not int
        or asset < 110_000
        or not stop_limit.is_finite()
        or stop_limit <= 0
        or not qty.is_finite()
        or qty <= 0
        or script.sign * (stop_limit - script.stop) > 0
    ):
        raise ValueError("invalid protected XYZ order")
    buy = script.direction == "long"
    size = price_wire(qty)
    return {
        "type": "order",
        "grouping": "normalTpsl",
        "orders": [
            {
                "a": asset,
                "b": buy,
                "p": price_wire(script.entry),
                "s": size,
                "r": False,
                "t": {"limit": {"tif": "Alo"}},
                "c": cloid(plan_id, "entry"),
            },
            {
                "a": asset,
                "b": not buy,
                "p": price_wire(stop_limit),
                "s": size,
                "r": True,
                "t": {
                    "trigger": {
                        "isMarket": True,
                        "triggerPx": price_wire(script.stop),
                        "tpsl": "sl",
                    }
                },
                "c": cloid(plan_id, "stop"),
            },
        ],
    }


def xyz_asset_id(dex_names, universe):
    """Resolve the HIP-3 asset ID from the actual network's ordered metadata."""
    if len(dex_names) != len(set(dex_names)) or len(universe) != len(set(universe)):
        raise ValueError("ambiguous venue metadata")
    dex_index, asset_index = dex_names.index("xyz"), universe.index(MARKET)
    if dex_index < 1 or asset_index >= 10_000:
        raise ValueError("invalid HIP-3 index")
    return 100_000 + 10_000 * dex_index + asset_index


def classify_order_receipt(response, count):
    """Keep acknowledgements separate from independently observed position/protection."""
    if not isinstance(response, dict) or response.get("status") != "ok":
        return ("unknown",) * count
    node = response.get("response")
    if not isinstance(node, dict) or node.get("type") != "order":
        return ("unknown",) * count
    data = node.get("data")
    statuses = data.get("statuses") if isinstance(data, dict) else None
    if not isinstance(statuses, list) or len(statuses) != count:
        return ("unknown",) * count
    result = []
    for item in statuses:
        if item == "waitingForTrigger" or item == "waitingForFill":
            result.append("waiting")
        elif isinstance(item, dict) and len(item) == 1:
            label = next(iter(item))
            result.append(label if label in ("resting", "filled", "error") else "unknown")
        else:
            result.append("unknown")
    return tuple(result)


STOP_INSTALLS = ("repair_stop", "tighten_stop")


def covers_position(order, script, position, stop):
    return (
        order.trigger_active
        and order.is_buy == (script.sign == -1)
        and order.trigger_price == stop
        and order.quantity - order.filled >= abs(position)
    )


def protection_floor(managed, script):
    prices = [script.stop]
    for _, operation, _, state, raw in managed:
        body = json.loads(raw)
        if operation == "tighten_stop" and state == "resolved" and body.get("activated"):
            prices.append(Decimal(body["action"]["orders"][0]["t"]["trigger"]["triggerPx"]))
    return max(prices, key=lambda price: script.sign * price)


def target_lots(filled, fraction, lot):
    return (filled * fraction / lot).to_integral_value(rounding=ROUND_FLOOR)


def target_fills(db, plan_id):
    fills = {}
    for op, raw in db.execute(
        "SELECT operation,body FROM execution_management WHERE intent=? "
        "AND operation LIKE 'reduce_target:%' AND state='resolved'",
        (plan_id,),
    ):
        fills[op] = fills.get(op, Decimal(0)) + Decimal(json.loads(raw)["confirmed_filled"])
    return fills


def fresh_quote(quote, now):
    return (
        quote is not None
        and quote.market == MARKET
        and (isinstance(quote, ManagementQuote) or quote.basis == "paper_observed_inputs")
        and quote.known <= now < quote.expires
        and quote.bid < quote.ask
    )


def stop_action(plan_id, plan, script, account, quote, now, stop, operation):
    if not fresh_quote(quote, now):
        return None
    mark = Decimal((quote.public_evidence or {}).get("mark_price", "NaN"))
    offset = Decimal(plan["action"]["orders"][1]["p"]) - script.stop
    limit = round_adverse_price(stop + offset, quote, script.sign)
    quantity = abs(account.position)
    if (
        not mark.is_finite()
        or script.sign * (mark - stop) <= 0
        or not on_venue_grid(stop, quote)
        or not on_venue_grid(limit, quote)
        or stop % quote.tick
        or limit % quote.tick
        or quantity % quote.lot
    ):
        return None
    target = cloid(plan_id, f"{operation}:{account.known}:{quantity}")
    return target, {
        "type": "order",
        "grouping": "na",
        "orders": [
            {
                "a": plan["action"]["orders"][0]["a"],
                "b": script.sign == -1,
                "p": price_wire(limit),
                "s": price_wire(quantity),
                "r": True,
                "c": target,
                "t": {"trigger": {"isMarket": True, "triggerPx": price_wire(stop), "tpsl": "sl"}},
            }
        ],
    }


def reduce_action(
    db, plan_id, plan, script, parent, account, quote, now, *, urgent=False, force_operation=None
):
    if not fresh_quote(quote, now):
        return None
    if urgent or force_operation or now >= plan.get("flatten", 2**63 - 1):
        operation = force_operation or ("reduce_unprotected" if urgent else "reduce_time")
        bound = quote.bid - quote.slippage if script.sign == 1 else quote.ask + quote.slippage
        price = round_adverse_price(bound, quote, script.sign)
        quantity = abs(account.position)
    else:
        fills = target_fills(db, plan_id)
        cumulative = Decimal(0)
        for index, target in enumerate(script.targets):
            previous = cumulative
            cumulative += target.fraction
            portion = target_lots(parent.filled, cumulative, quote.lot)
            before = target_lots(parent.filled, previous, quote.lot)
            operation = f"reduce_target:{index}"
            quantity = (portion - before) * quote.lot - fills.get(operation, Decimal(0))
            if quantity > 0:
                price = target.price
                break
        else:
            return None
    executable = quote.bid if script.sign == 1 else quote.ask
    if script.sign * (executable - price) < 0:
        return None
    last = db.execute(
        "SELECT MAX(json_extract(body,'$.quote_known')) FROM execution_management "
        "WHERE intent=? AND operation=? AND state='resolved'",
        (plan_id, operation),
    ).fetchone()[0]
    if last is not None and quote.known - last < 15_000:
        return None
    quantity = min(quantity, abs(account.position), quote.depth_quantity)
    quantity = (quantity / quote.lot).to_integral_value(rounding=ROUND_FLOOR) * quote.lot
    if (
        not on_venue_grid(price, quote)
        or price % quote.tick
        or quantity * price * quote.multiplier < quote.min_notional
    ):
        return None
    key = cloid(plan_id, f"{operation}:{account.known}:{quote.known}")
    return (
        operation,
        key,
        {
            "type": "order",
            "grouping": "na",
            "orders": [
                {
                    "a": plan["action"]["orders"][0]["a"],
                    "b": script.sign == -1,
                    "p": price_wire(price),
                    "s": price_wire(quantity),
                    "r": True,
                    "t": {"limit": {"tif": "Ioc"}},
                    "c": key,
                }
            ],
        },
    )


def declared_management(db, plan_id, script, parent, account, quote, now, stop):
    fills = target_fills(db, plan_id)
    mark = (
        Decimal((quote.public_evidence or {}).get("mark_price", "NaN"))
        if fresh_quote(quote, now)
        else Decimal("NaN")
    )
    withdraw = False
    exit_rule = None
    desired = None
    if not script.management:
        return withdraw, exit_rule, desired, mark
    submit = db.execute(
        "SELECT body FROM execution_events WHERE intent=? AND kind='submit_claim' ORDER BY seq LIMIT 1",
        (plan_id,),
    ).fetchone()
    submitted = json.loads(submit[0])["at"] if submit else now
    position_known = next(
        (
            json.loads(row[0])["account"]["known"]
            for row in db.execute(
                "SELECT body FROM execution_events WHERE intent=? AND kind='reconcile' ORDER BY seq",
                (plan_id,),
            )
            if Decimal(json.loads(row[0])["account"]["position"]) != 0
        ),
        None,
    )
    observed = [
        json.loads(row[0])
        for row in db.execute("SELECT body FROM execution_prices WHERE intent=?", (plan_id,))
    ]
    for index, rule in enumerate(script.management):
        if rule.action == "review":
            continue
        existing = db.execute(
            "SELECT completed FROM execution_rules WHERE intent=? AND rule=?", (plan_id, index)
        ).fetchone()
        if existing and existing[0] is not None:
            continue
        if rule.when == "time":
            due = now >= rule.at
        elif rule.when == "price_beyond":
            boundary = position_known if rule.action == "move_stop" else submitted
            start = ((boundary // MINUTE + 1) * MINUTE) if boundary is not None else now + MINUTE
            due = any(
                row["start"] >= start
                and row["known"] <= now
                and (
                    Decimal(row["h"]) > rule.level.value
                    if rule.side == "up"
                    else Decimal(row["l"]) < rule.level.value
                )
                for row in observed
            )
        else:
            number = rule.target_number - 1
            fractions = [t.fraction for t in script.targets]
            before = sum(fractions[:number], Decimal(0))
            after = before + fractions[number]
            amount = (
                (
                    (
                        target_lots(parent.filled, after, quote.lot)
                        - target_lots(parent.filled, before, quote.lot)
                    )
                    * quote.lot
                )
                if fresh_quote(quote, now)
                else None
            )
            due = (
                amount is not None
                and amount > 0
                and fills.get(f"reduce_target:{number}", Decimal(0)) >= amount
            )
        if rule.action == "move_stop" and not account.position:
            continue
        if not existing and not due:
            continue
        db.execute(
            "INSERT OR IGNORE INTO execution_rules VALUES (?,?,?,NULL)", (plan_id, index, now)
        )
        terminal = parent.state in ("filled", "cancelled", "rejected")
        proposed = script.entry if rule.to_entry else rule.stop.value if rule.stop else None
        completed = (
            terminal
            if rule.action == "cancel"
            else terminal and not account.position
            if rule.action == "exit_all"
            else script.sign * (stop - proposed) >= 0
        )
        if completed:
            db.execute(
                "UPDATE execution_rules SET completed=? WHERE intent=? AND rule=?",
                (account.known, plan_id, index),
            )
            continue
        if rule.action in ("cancel", "exit_all"):
            withdraw = True
            if rule.action == "exit_all":
                exit_rule = index
        elif desired is None or script.sign * proposed > script.sign * desired[1]:
            desired = (index, proposed)
    return withdraw, exit_rule, desired, mark


class Ledger:
    """Reserve before sending and reconcile by deterministic IDs after interruption."""

    def __init__(self, path: Path, policy: ExecutionPolicy):
        self.path, self.policy = path, policy
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS execution_reviews (intent TEXT NOT NULL,rule INTEGER NOT NULL,"
                "packet TEXT NOT NULL,state TEXT NOT NULL,claimed INTEGER NOT NULL,receipt TEXT,PRIMARY KEY(intent,rule))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS execution_prices (intent TEXT NOT NULL, start INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY(intent,start))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS execution_rules (intent TEXT NOT NULL, rule INTEGER NOT NULL, triggered INTEGER NOT NULL, completed INTEGER, PRIMARY KEY(intent,rule))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS execution_policy (id INTEGER PRIMARY KEY, body TEXT)"
            )
            body = canonical(policy.model_dump())
            db.execute("INSERT OR IGNORE INTO execution_policy VALUES (1, ?)", (body,))
            if db.execute("SELECT body FROM execution_policy WHERE id=1").fetchone()[0] != body:
                raise ValueError("execution policy differs from persisted ledger")
            db.execute(
                """CREATE TABLE IF NOT EXISTS intents (
                   id TEXT PRIMARY KEY, body TEXT NOT NULL, state TEXT NOT NULL
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS execution_events (
                   seq INTEGER PRIMARY KEY, intent TEXT NOT NULL, kind TEXT NOT NULL,
                   body TEXT NOT NULL
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS execution_management (
                   id TEXT PRIMARY KEY, intent TEXT NOT NULL, operation TEXT NOT NULL,
                   cloid TEXT NOT NULL, body TEXT NOT NULL, state TEXT NOT NULL
                )"""
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS entry_withdrawals (intent TEXT NOT NULL, source TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(intent,source))"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS execution_events_intent_kind_seq ON execution_events(intent,kind,seq)"
            )

    def management_capture_from(self, plan_id):
        with closing(sqlite3.connect(self.path)) as db:
            last = db.execute(
                "SELECT MAX(start) FROM execution_prices WHERE intent=?", (plan_id,)
            ).fetchone()[0]
            if last is not None:
                return last
            submit = db.execute(
                "SELECT body FROM execution_events WHERE intent=? AND kind='submit_claim' ORDER BY seq LIMIT 1",
                (plan_id,),
            ).fetchone()
            if submit is None:
                raise ValueError("management prices need a submitted owned intent")
            start = json.loads(submit[0])["at"] // MINUTE * MINUTE
            plan = json.loads(
                db.execute("SELECT body FROM intents WHERE id=?", (plan_id,)).fetchone()[0]
            )
            if any(
                rule["when"] == "opposite_swing_close"
                for rule in plan["script"].get("management", ())
            ):
                start = max(0, start - 60 * MINUTE)
            return start

    def observe_management_prices(self, plan_id, bars, *, now):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM intents WHERE id=?", (plan_id,)).fetchone() is None:
                raise ValueError("price observation has no owned intent")
            for row in bars:
                if (
                    not isinstance(row, Bar)
                    or row.market != self.policy.market
                    or row.end - row.start != MINUTE
                    or row.known > now
                ):
                    raise ValueError("invalid closed management candle")
                previous = db.execute(
                    "SELECT body FROM execution_prices WHERE intent=? AND start=?",
                    (plan_id, row.start),
                ).fetchone()
                if previous:
                    original = Bar(**json.loads(previous[0]))
                    compare = asdict(row) | ({"volume": None} if original.volume is None else {})
                    if asdict(original) | {"known": row.known} != compare:
                        raise ValueError("closed management candle changed")
                else:
                    db.execute(
                        "INSERT INTO execution_prices VALUES (?,?,?)",
                        (plan_id, row.start, canonical(asdict(row))),
                    )

    def request_entry_withdrawal(self, plan_id, *, known, source, reason):
        if (
            type(known) is not int
            or known < 0
            or not source
            or reason not in ("declared_invalidation", "model_no_trade")
        ):
            raise ValueError("invalid pending-entry withdrawal evidence")
        body = canonical({"known": known, "source": source, "reason": reason})
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM intents WHERE id=?", (plan_id,)).fetchone() is None:
                raise ValueError("withdrawal does not name an owned execution intent")
            previous = db.execute(
                "SELECT body FROM entry_withdrawals WHERE intent=? AND source=?", (plan_id, source)
            ).fetchone()
            if previous is not None and previous[0] != body:
                raise ValueError("withdrawal evidence cannot be rewritten")
            db.execute(
                "INSERT OR IGNORE INTO entry_withdrawals VALUES (?,?,?)", (plan_id, source, body)
            )

    def _check_account(self, account, now):
        p = self.policy
        if (
            (account.account, account.market, account.network) != (p.account, p.market, p.network)
            or not account.complete
            or not 0 <= now - account.known <= p.max_account_age_ms
        ):
            raise ValueError("account snapshot is mismatched, stale or incomplete")

    def current(self):
        """Read the single unresolved intent and the identities still requiring observation."""
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT id,body,state FROM intents WHERE state NOT IN ('terminal','abandoned')"
            ).fetchone()
            if row is None:
                return None
            plan_id, raw, state = row
            # A resolved install can still be resting. Only durable terminal
            # evidence after its submission claim retires it from live queries.
            repairs = db.execute(
                """WITH terminal_stop AS (
                   SELECT json_extract(s.value, '$.client_id') AS cloid,
                          max(json_extract(e.body, '$.account.known')) AS known
                   FROM execution_events e, json_each(e.body, '$.settled') s
                   WHERE e.intent=? AND e.kind='reconcile'
                   AND json_extract(s.value, '$.state') IN ('filled','cancelled','rejected')
                   GROUP BY cloid
                )
                SELECT m.cloid FROM execution_management m
                LEFT JOIN terminal_stop s ON s.cloid=m.cloid
                WHERE m.intent=? AND m.operation IN ('repair_stop','tighten_stop')
                AND m.state IN ('sent_unknown','resolved')
                AND NOT (m.state='resolved' AND EXISTS (
                   SELECT 1 FROM execution_events claim
                   WHERE claim.intent=m.intent AND claim.kind='management_claim'
                   AND json_extract(claim.body,'$.id')=m.id
                   AND json_extract(claim.body,'$.at')<s.known
                ))""",
                (plan_id, plan_id),
            ).fetchall()
            reductions = db.execute(
                "SELECT cloid FROM execution_management WHERE intent=? "
                "AND operation LIKE 'reduce_%' AND state='sent_unknown'",
                (plan_id,),
            ).fetchall()
        return {
            "id": plan_id,
            "plan": json.loads(raw),
            "state": state,
            "parent": cloid(plan_id, "entry"),
            "attached_stop": cloid(plan_id, "stop"),
            "independent_stops": tuple(key for (key,) in repairs),
            "reductions": tuple(key for (key,) in reductions),
        }

    def accounting_contexts(self):
        """Return terminal plans, including every possibly submitted management order."""
        return self.read_accounting_contexts(self.path)

    @staticmethod
    def read_accounting_contexts(path):
        result = []
        with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
            for plan_id, raw in db.execute("SELECT id,body FROM intents WHERE state='terminal'"):
                submit = db.execute(
                    "SELECT body FROM execution_events WHERE intent=? AND kind='submit_claim'",
                    (plan_id,),
                ).fetchone()
                last = db.execute(
                    "SELECT body FROM execution_events WHERE intent=? AND kind='reconcile' ORDER BY seq DESC LIMIT 1",
                    (plan_id,),
                ).fetchone()
                if submit is None or last is None:
                    raise ValueError("terminal plan has no durable execution evidence")
                view = json.loads(last[0])
                if (
                    view["state"] != "terminal"
                    or Decimal(view["account"]["position"])
                    or view["account"]["open_orders"]
                ):
                    raise ValueError("terminal plan is not confirmed flat")
                managed = db.execute(
                    "SELECT cloid FROM execution_management WHERE intent=? AND state IN ('sent_unknown','resolved') "
                    "AND (operation IN ('repair_stop','tighten_stop') OR operation LIKE 'reduce_%')",
                    (plan_id,),
                ).fetchall()
                result.append(
                    {
                        "id": plan_id,
                        "plan": json.loads(raw),
                        "parent": cloid(plan_id, "entry"),
                        "order_ids": [cloid(plan_id, "entry"), cloid(plan_id, "stop")]
                        + [row[0] for row in managed],
                        "started": json.loads(submit[0])["at"],
                        "through": view["account"]["known"],
                        "parent_filled": view["parent"]["filled"],
                    }
                )
        return sorted(result, key=lambda row: row["started"])

    def prepare(
        self,
        script: Script,
        quote: Quote,
        account: AccountView,
        *,
        frozen: dict,
        now: int,
        delivered: int,
        asset: int,
        stop_limit: Decimal,
        initial_margin: Decimal,
        flatten: int | None = None,
        source_task: str | None = None,
        risk_version: str | None = None,
        allow_reviews: bool = False,
    ):
        """Persist an unsigned, transport-independent intent after entry checks."""
        self._check_account(account, now)
        if account.position or account.open_orders:
            raise ValueError("account is not flat and clear")
        if not 0 <= delivered <= now < script.expires or script.mode != "approved":
            raise ValueError("expired or unapproved decision")
        if any(rule.action == "review" for rule in script.management) and allow_reviews is not True:
            raise ValueError(
                "native management review adapter is required before enabling review plans"
            )
        if any(
            rule.stop is not None and rule.stop.value % quote.tick for rule in script.management
        ):
            raise ValueError("declared stop is outside the venue tick grid")
        validate_frozen_script(script, frozen, MARKET, delivered)
        session_end = next(
            (
                b
                for a, b in frozen["venue_sessions"]
                if a <= frozen["asof"] <= now < script.expires <= b
            ),
            None,
        )
        if session_end is None:
            raise ValueError("decision outside venue session")
        if flatten is not None and (
            type(flatten) is not int or not script.expires <= flatten < session_end
        ):
            raise ValueError("time exit must follow the entry deadline and precede session close")
        if now - frozen["asof"] >= 300_000:
            raise ValueError("execution snapshot is stale")
        if quote.basis != "paper_observed_inputs":
            raise ValueError("execution needs observed cost inputs")
        if not initial_margin.is_finite() or not 0 < initial_margin <= 1:
            raise ValueError("invalid margin requirement")
        if not stop_limit.is_finite() or stop_limit <= 0 or stop_limit % quote.tick:
            raise ValueError("stop limit violates the price grid")
        prices = [
            script.entry,
            script.stop,
            stop_limit,
            *(target.price for target in script.targets),
        ]
        prices.extend(rule.stop.value for rule in script.management if rule.stop is not None)
        if any(not on_venue_grid(price, quote) for price in prices):
            raise ValueError("plan violates the Hyperliquid price grid")
        if abs(stop_limit - script.stop) > max(quote.slippage, quote.ask - quote.bid):
            raise ValueError("stop limit exceeds the priced adverse move")
        cost = {}
        reason, admitted = admit(
            script,
            quote,
            self.policy.market,
            now,
            self.policy.risk_cash,
            cost_model=self.policy.cost_model,
            evidence=cost,
            taker_targets=True,
        )
        if reason:
            if cost:
                raise EntryAdmissionError(reason, cost)
            raise ValueError(reason)
        qty, cost_r = admitted
        notional = qty * script.entry * quote.multiplier
        if (
            notional > self.policy.max_notional
            or notional * initial_margin > account.available_margin
        ):
            raise ValueError("notional or available margin limit")
        plan_id = digest(
            {
                "account": self.policy.account,
                "network": self.policy.network,
                "script": script.model_dump(),
                "delivered": delivered,
            }
        )
        action = protected_order(plan_id, script, qty, asset, stop_limit)
        body = {
            "script": script.model_dump(),
            "action": action,
            "qty": str(qty),
            "cost_r": str(cost_r),
            **({"cost": cost} if cost else {}),
            "account_known": account.known,
            "valid_until": min(
                script.expires, quote.expires, account.known + self.policy.max_account_age_ms + 1
            ),
        }
        if flatten is not None:
            body["flatten"] = flatten
        if source_task is not None:
            body["source_task"] = source_task
            body["cost_evidence_sha256"] = digest(quote.model_dump())
        if risk_version is not None:
            body["risk_version"] = risk_version
        if any(rule.action == "review" for rule in script.management):
            body["native_reviews"] = True
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT body FROM intents WHERE id=?", (plan_id,)).fetchone()
            if old:
                saved = json.loads(old[0])
                if (
                    saved.get("flatten") != flatten
                    or saved.get("source_task") != source_task
                    or saved.get("risk_version") != risk_version
                    or saved.get("cost", {}).get("model") != self.policy.cost_model
                    or bool(saved.get("native_reviews")) != bool(body.get("native_reviews"))
                ):
                    raise ValueError("cannot change the frozen time exit or receipt identity")
                return plan_id, saved
            if db.execute(
                "SELECT 1 FROM intents WHERE state NOT IN ('terminal', 'abandoned')"
            ).fetchone():
                raise ValueError("an execution intent is still active or unresolved")
            db.execute("INSERT INTO intents VALUES (?, ?, 'prepared')", (plan_id, canonical(body)))
        return plan_id, body

    def take_once(self, plan_id, *, now, account: AccountView):
        """Transfer ownership once. A crash after this step requires reconciliation."""
        self._check_account(account, now)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body, state FROM intents WHERE id=?", (plan_id,)).fetchone()
            if row is None or row[1] != "prepared":
                raise ValueError("intent has already been taken or is unavailable")
            body = json.loads(row[0])
            if (
                not body["account_known"] <= account.known <= now < body["valid_until"]
                or account.position
                or account.open_orders
            ):
                raise ValueError("pre-submission eligibility changed")
            db.execute("UPDATE intents SET state='submitted_unknown' WHERE id=?", (plan_id,))
            db.execute(
                "INSERT INTO execution_events (intent, kind, body) VALUES (?, ?, ?)",
                (plan_id, "submit_claim", canonical({"at": now, "known": account.known})),
            )
            return body["action"]

    def submit_once(self, plan_id, *, clock, account: AccountView, transport: OrderTransport):
        """Use an injected transport. An uncertain result still consumes the claim."""
        if (transport.account, transport.network) != (self.policy.account, self.policy.network):
            raise ValueError("transport belongs to a different account or network")
        action = self.take_once(plan_id, now=clock(), account=account)
        with closing(sqlite3.connect(self.path)) as db:
            raw = db.execute("SELECT body FROM intents WHERE id=?", (plan_id,)).fetchone()[0]
        expires_after = json.loads(raw)["valid_until"]
        status = ("unknown",) * len(action["orders"])
        try:
            if clock() >= expires_after:
                raise ActionExpiredBeforeSend
            response = transport.submit(action, expires_after=expires_after)
            status = classify_order_receipt(response, len(action["orders"]))
        except ActionExpiredBeforeSend:
            kind = "transport_expired_before_send"
            status = ("not_sent",) * len(action["orders"])
        except (OSError, ValueError):
            kind = "transport_unknown"
        else:
            kind = "transport_receipt"
        with closing(sqlite3.connect(self.path)) as db, db:
            if kind == "transport_expired_before_send":
                db.execute(
                    "UPDATE intents SET state='abandoned' WHERE id=? AND state='submitted_unknown'",
                    (plan_id,),
                )
            db.execute(
                "INSERT INTO execution_events (intent, kind, body) VALUES (?, ?, ?)",
                (plan_id, kind, canonical({"at": clock(), "statuses": status})),
            )
        return status

    def abandon_prepared(self, plan_id, *, now):
        """Release a local reservation that was never handed to a transport."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute(
                "UPDATE intents SET state='abandoned' WHERE id=? AND state='prepared'",
                (plan_id,),
            ).rowcount
            if not changed:
                raise ValueError("only an unclaimed intent can be abandoned")
            db.execute(
                "INSERT INTO execution_events (intent, kind, body) VALUES (?, ?, ?)",
                (plan_id, "abandoned", canonical({"at": now})),
            )

    def prepare_management(
        self, plan_id, account: AccountView, *, now, quote: Quote | ManagementQuote | None = None
    ):
        """Propose one bounded protection or cleanup action from the last reconciled view."""
        self._check_account(account, now)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body,state FROM intents WHERE id=?", (plan_id,)).fetchone()
            last = db.execute(
                "SELECT body FROM execution_events WHERE intent=? AND kind='reconcile' "
                "ORDER BY seq DESC LIMIT 1",
                (plan_id,),
            ).fetchone()
            if row is None or last is None or row[1] in ("account_conflict", "terminal"):
                return None
            view = json.loads(last[0])
            if canonical(view["account"]) != canonical(account.model_dump()):
                raise ValueError("management must use the last reconciled account view")
            if db.execute(
                "SELECT 1 FROM execution_management WHERE intent=? AND state='sent_unknown'",
                (plan_id,),
            ).fetchone():
                return None
            db.execute(
                "UPDATE execution_management SET state='superseded' "
                "WHERE intent=? AND state='prepared' AND json_extract(body,'$.account_known')<?",
                (plan_id, account.known),
            )
            prepared = db.execute(
                "SELECT id,body FROM execution_management WHERE intent=? AND state='prepared'",
                (plan_id,),
            ).fetchone()
            if prepared is not None:
                return prepared[0], json.loads(prepared[1])
            plan = json.loads(row[0])
            script = Script.model_validate(plan["script"])
            parent = OrderView.model_validate(view["parent"])
            asset = plan["action"]["orders"][0]["a"]
            original_stop = cloid(plan_id, "stop")
            operation, target, action = None, None, None
            expires = account.known + self.policy.max_account_age_ms + 1
            managed = db.execute(
                "SELECT id,operation,cloid,state,body FROM execution_management WHERE intent=?",
                (plan_id,),
            ).fetchall()
            stop = protection_floor(managed, script)
            rule_withdraw, rule_exit, desired_stop, rule_mark = declared_management(
                db, plan_id, script, parent, account, quote, now, stop
            )
            from .native_reviews import accepted_actions

            review_exit, review_stop = accepted_actions(db, plan_id, stop, script.sign)
            if review_exit is not None:
                rule_exit = review_exit
            if review_stop is not None and (
                desired_stop is None or script.sign * (review_stop[1] - desired_stop[1]) > 0
            ):
                desired_stop = review_stop
            withdrawn = (
                db.execute(
                    "SELECT 1 FROM entry_withdrawals WHERE intent=? AND json_extract(body,'$.known')<=?",
                    (plan_id, now),
                ).fetchone()
                is not None
            )
            if script.invalidation is not None and fresh_quote(quote, now):
                mark = Decimal((quote.public_evidence or {}).get("mark_price", "NaN"))
                withdrawn |= mark.is_finite() and script.sign * (mark - script.invalidation) >= 0
            withdrawn |= rule_withdraw
            independent = [
                o
                for o in account.open_orders
                if o.client_id != original_stop
                and covers_position(o, script, account.position, stop)
            ]
            emergency = (
                db.execute(
                    "SELECT 1 FROM execution_events WHERE intent=? AND kind='partial_stop_crossed'",
                    (plan_id,),
                ).fetchone()
                is not None
            )
            if (
                not emergency
                and account.position
                and parent.state == "open"
                and not independent
                and fresh_quote(quote, now)
            ):
                mark = Decimal((quote.public_evidence or {}).get("mark_price", "NaN"))
                if mark.is_finite() and script.sign * (mark - stop) <= 0:
                    db.execute(
                        "INSERT INTO execution_events (intent,kind,body) VALUES (?,?,?)",
                        (
                            plan_id,
                            "partial_stop_crossed",
                            canonical(
                                {
                                    "at": now,
                                    "account_known": account.known,
                                    "quote_known": quote.known,
                                    "mark": mark,
                                    "stop": stop,
                                }
                            ),
                        ),
                    )
                    emergency = True
            if emergency and account.position:
                if parent.state == "unknown":
                    return None
                reduction = reduce_action(
                    db, plan_id, plan, script, parent, account, quote, now, urgent=True
                )
                if reduction is None:
                    return None
                operation, target, action = reduction
                expires = min(expires, quote.expires)
            elif account.position and (
                row[1] == "protection_required" or (parent.state == "open" and not independent)
            ):
                operation = "repair_stop"
                install = stop_action(plan_id, plan, script, account, quote, now, stop, operation)
                if install is not None:
                    target, action = install
                elif parent.state in ("filled", "cancelled", "rejected") and fresh_quote(
                    quote, now
                ):
                    mark = Decimal((quote.public_evidence or {}).get("mark_price", "NaN"))
                    if not mark.is_finite() or script.sign * (mark - stop) > 0:
                        return None
                    reduction = reduce_action(
                        db,
                        plan_id,
                        plan,
                        script,
                        parent,
                        account,
                        quote,
                        now,
                        urgent=True,
                    )
                    if reduction is None:
                        return None
                    operation, target, action = reduction
                else:
                    return None
                expires = min(expires, quote.expires)
            elif parent.state == "open" and (
                independent
                or (not account.position and (now >= script.expires or withdrawn or emergency))
            ):
                operation, target = "cancel_entry", parent.client_id
            elif not account.position and parent.state in ("filled", "cancelled", "rejected"):
                if account.open_orders:
                    operation, target = "cancel_flat_stop", account.open_orders[0].client_id
            elif account.position and row[1] == "protected":
                if now < plan.get("flatten", 2**63 - 1):
                    if stop != script.stop and independent:
                        looser = next(
                            (
                                o
                                for o in account.open_orders
                                if o.trigger_price is not None
                                and script.sign * (stop - o.trigger_price) > 0
                            ),
                            None,
                        )
                        if looser is not None:
                            operation, target = "cancel_looser_stop", looser.client_id
                    elif (
                        script.break_even_after_first
                        and script.sign * (script.entry - stop) > 0
                        and fresh_quote(quote, now)
                        and desired_stop is None
                        and rule_exit is None
                    ):
                        first = target_lots(parent.filled, script.targets[0].fraction, quote.lot)
                        last_attempt = max(
                            (
                                json.loads(raw)["account_known"]
                                for _, op, _, _, raw in managed
                                if op == "tighten_stop"
                            ),
                            default=-15_000,
                        )
                        filled = target_fills(db, plan_id).get("reduce_target:0", Decimal(0))
                        if (
                            first > 0
                            and filled >= first * quote.lot
                            and account.known - last_attempt >= 15_000
                        ):
                            install = stop_action(
                                plan_id,
                                plan,
                                script,
                                account,
                                quote,
                                now,
                                script.entry,
                                "tighten_stop",
                            )
                            if install is not None:
                                operation = "tighten_stop"
                                target, action = install
                                expires = min(expires, quote.expires)
                if operation is None and (
                    rule_exit is not None
                    or (
                        desired_stop is not None
                        and rule_mark.is_finite()
                        and script.sign * (rule_mark - desired_stop[1]) <= 0
                    )
                ):
                    index = rule_exit if rule_exit is not None else desired_stop[0]
                    reduction = reduce_action(
                        db,
                        plan_id,
                        plan,
                        script,
                        parent,
                        account,
                        quote,
                        now,
                        force_operation=f"reduce_rule:{index}",
                    )
                    if reduction is not None:
                        operation, target, action = reduction
                        expires = min(expires, quote.expires)
                if (
                    operation is None
                    and desired_stop is not None
                    and fresh_quote(quote, now)
                    and rule_exit is None
                    and now < plan.get("flatten", 2**63 - 1)
                ):
                    install = stop_action(
                        plan_id, plan, script, account, quote, now, desired_stop[1], "tighten_stop"
                    )
                    if install is not None:
                        operation = "tighten_stop"
                        target, action = install
                        expires = min(expires, quote.expires)
                if operation is None:
                    reduction = reduce_action(
                        db, plan_id, plan, script, parent, account, quote, now
                    )
                    if reduction is not None:
                        operation, target, action = reduction
                        expires = min(expires, quote.expires)
            if operation is None:
                return None
            if action is None:
                action = {"type": "cancelByCloid", "cancels": [{"asset": asset, "cloid": target}]}
            body = {
                "operation": operation,
                "action": action,
                "account_known": account.known,
                "valid_until": expires,
            }
            if operation.startswith("reduce_"):
                body["quote_known"] = quote.known
                body["position_before"] = str(abs(account.position))
                if parent.state == "open":
                    body["parent_filled_before"] = str(parent.filled)
            identity = digest({"intent": plan_id, "body": body})
            db.execute(
                "INSERT OR IGNORE INTO execution_management VALUES (?, ?, ?, ?, ?, 'prepared')",
                (identity, plan_id, operation, target, canonical(body)),
            )
            row = db.execute(
                "SELECT state FROM execution_management WHERE id=?", (identity,)
            ).fetchone()
            return (identity, body) if row[0] == "prepared" else None

    def submit_management_once(
        self, identity, account: AccountView, *, clock, transport: OrderTransport
    ):
        """Send only the persisted action. Acknowledgements never resolve the action."""
        now = clock()
        self._check_account(account, now)
        if (transport.account, transport.network) != (self.policy.account, self.policy.network):
            raise ValueError("transport belongs to a different account or network")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT intent,body,state FROM execution_management WHERE id=?", (identity,)
            ).fetchone()
            if row is None or row[2] != "prepared":
                raise ValueError("management action unavailable or already claimed")
            intent, body = row[0], json.loads(row[1])
            last = db.execute(
                "SELECT body FROM execution_events WHERE intent=? AND kind='reconcile' "
                "ORDER BY seq DESC LIMIT 1",
                (intent,),
            ).fetchone()
            if (
                last is None
                or canonical(json.loads(last[0])["account"]) != canonical(account.model_dump())
                or body["account_known"] != account.known
                or now >= body["valid_until"]
            ):
                raise ValueError("management eligibility changed")
            db.execute(
                "UPDATE execution_management SET state='sent_unknown' WHERE id=?", (identity,)
            )
            db.execute(
                "INSERT INTO execution_events (intent,kind,body) VALUES (?,?,?)",
                (intent, "management_claim", canonical({"id": identity, "at": now})),
            )
        try:
            if clock() >= body["valid_until"]:
                raise ActionExpiredBeforeSend
            response = transport.submit(body["action"], expires_after=body["valid_until"])
        except ActionExpiredBeforeSend:
            receipt = "expired_before_send"
        except (OSError, ValueError):
            receipt = "unknown"
        else:
            receipt = "response_received" if isinstance(response, dict) else "unknown"
        with closing(sqlite3.connect(self.path)) as db, db:
            if receipt == "expired_before_send":
                db.execute(
                    "UPDATE execution_management SET state='superseded' WHERE id=? AND state='sent_unknown'",
                    (identity,),
                )
            db.execute(
                "INSERT INTO execution_events (intent,kind,body) VALUES (?,?,?)",
                (intent, "management_transport", canonical({"id": identity, "receipt": receipt})),
            )
        return receipt

    def reconcile(self, plan_id, account: AccountView, parent: OrderView, *, now, settled=()):
        self._check_account(account, now)
        if parent.client_id != cloid(plan_id, "entry") or parent.reduce_only:
            raise ValueError("unexpected parent order")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body, state FROM intents WHERE id=?", (plan_id,)).fetchone()
            if row is None or row[1] in ("prepared", "abandoned", "terminal"):
                raise ValueError("intent is not awaiting venue reconciliation")
            claim = db.execute(
                "SELECT body FROM execution_events WHERE intent=? AND kind='submit_claim'",
                (plan_id,),
            ).fetchone()
            if claim is None or account.known <= json.loads(claim[0])["at"]:
                raise ValueError("account snapshot does not follow submission")
            body = json.loads(row[0])
            script = Script.model_validate(body["script"])
            qty = Decimal(body["qty"])
            if parent.quantity != qty or parent.is_buy != (script.sign == 1):
                raise ValueError("parent parameters differ from submitted intent")
            last = db.execute(
                "SELECT body FROM execution_events WHERE intent=? AND kind='reconcile' "
                "ORDER BY seq DESC LIMIT 1",
                (plan_id,),
            ).fetchone()
            if last is not None:
                prior = json.loads(last[0])
                if account.known <= prior["account"]["known"] or parent.filled < Decimal(
                    prior["parent"]["filled"]
                ):
                    raise ValueError("out-of-order reconciliation")
            managed = db.execute(
                "SELECT id,operation,cloid,state,body FROM execution_management WHERE intent=?",
                (plan_id,),
            ).fetchall()
            stops = {cloid(plan_id, "stop"): body["action"]["orders"][1]}
            stops.update(
                (target, json.loads(raw)["action"]["orders"][0])
                for _, op, target, status, raw in managed
                if op in STOP_INSTALLS and status in ("sent_unknown", "resolved")
            )
            stop_ids = stops.keys()
            reduce_ids = {
                target: json.loads(raw)
                for _, op, target, status, raw in managed
                if op.startswith("reduce_") and status == "sent_unknown"
            }
            active = {o.client_id: o for o in account.open_orders}
            observed_parent = active.get(parent.client_id)
            if observed_parent is not None and observed_parent != parent:
                raise ValueError("inconsistent parent order and account view")
            terminal = {o.client_id: o for o in settled}
            if len(terminal) != len(settled) or active.keys() & terminal.keys():
                raise ValueError("conflicting terminal order evidence")
            if any(
                key not in stop_ids | reduce_ids.keys()
                or not order.reduce_only
                or order.state not in ("filled", "cancelled", "rejected")
                for key, order in terminal.items()
            ):
                raise ValueError("unexpected terminal order evidence")
            for key in active.keys() & stop_ids:
                order, wire = active[key], stops[key]
                if (
                    not order.reduce_only
                    or order.is_buy != wire["b"]
                    or order.quantity > Decimal(wire["s"])
                    or order.trigger_price != Decimal(wire["t"]["trigger"]["triggerPx"])
                ):
                    raise ValueError("protection evidence differs from submitted intent")
            for key, body in reduce_ids.items():
                order = terminal.get(key) or active.get(key)
                if order is not None:
                    wire = body["action"]["orders"][0]
                    if (
                        not order.reduce_only
                        or order.is_buy != wire["b"]
                        or order.quantity != Decimal(wire["s"])
                        or order.trigger_price is not None
                    ):
                        raise ValueError("reduction evidence differs from submitted intent")
            owned_ids = stop_ids | reduce_ids.keys() | {parent.client_id}
            waiting = False
            active_stop = protection_floor(managed, script)
            for identity, operation, target, status, raw in managed:
                if status != "sent_unknown":
                    continue
                claim_row = next(
                    json.loads(event[0])
                    for event in db.execute(
                        "SELECT body FROM execution_events WHERE intent=? AND kind='management_claim' "
                        "AND json_extract(body,'$.id')=?",
                        (plan_id, identity),
                    )
                )
                # The active-order checks above already match this owned stop to
                # its submitted wire. A repair can be confirmed even if a later
                # parent fill means a new repair is needed for the larger position.
                resting = active.get(target) if operation in STOP_INSTALLS else None
                confirmed = account.known > claim_row["at"] and (
                    (
                        resting is not None
                        and resting.trigger_active
                        and (
                            resting.quantity > resting.filled
                            if operation == "repair_stop"
                            else covers_position(
                                resting,
                                script,
                                account.position,
                                Decimal(stops[target]["t"]["trigger"]["triggerPx"]),
                            )
                        )
                    )
                    or (
                        operation == "cancel_entry"
                        and parent.state in ("filled", "cancelled", "rejected")
                        and target not in active
                    )
                    or target in terminal
                )
                if confirmed:
                    body = json.loads(raw)
                    if operation == "tighten_stop" and target in active:
                        body["activated"] = True
                        proposed = Decimal(body["action"]["orders"][0]["t"]["trigger"]["triggerPx"])
                        active_stop = max(
                            (active_stop, proposed), key=lambda price: script.sign * price
                        )
                    if operation.startswith("reduce_"):
                        filled = terminal[target].filled
                        position_limit = Decimal(body["position_before"]) - filled
                        if "parent_filled_before" in body:
                            position_limit += parent.filled - Decimal(body["parent_filled_before"])
                        if abs(account.position) > position_limit:
                            raise ValueError("account position has not reflected the reduction")
                        body["confirmed_filled"] = str(filled)
                    db.execute(
                        "UPDATE execution_management SET state='resolved', body=? WHERE id=?",
                        (canonical(body), identity),
                    )
                else:
                    waiting = True
            protected = any(
                covers_position(active[key], script, account.position, active_stop)
                for key in active.keys() & stop_ids
            )
            if (
                any(o.client_id not in owned_ids for o in account.open_orders)
                or (parent.state == "open" and observed_parent is None)
                or account.position * script.sign < 0
                or abs(account.position) > parent.filled
            ):
                state = "account_conflict"
            elif account.position:
                if not protected:
                    state = "protection_required"
                elif parent.state in ("open", "unknown"):
                    state = "protected_partial_entry"
                else:
                    state = "protected"
            elif (
                parent.state in ("filled", "cancelled", "rejected")
                and not account.open_orders
                and not waiting
            ):
                state = "terminal"
            else:
                state = "pending_or_unknown"
            record = {
                "state": state,
                "account": account.model_dump(),
                "parent": parent.model_dump(),
                "settled": [o.model_dump() for o in settled],
            }
            db.execute("UPDATE intents SET state=? WHERE id=?", (state, plan_id))
            db.execute(
                "INSERT INTO execution_events (intent, kind, body) VALUES (?, ?, ?)",
                (plan_id, "reconcile", canonical(record)),
            )
            return state

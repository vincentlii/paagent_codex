"""Venue-backed closed-trade accounting and persistent entry risk limits."""

import json
import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path

from .execution import MARKET
from .playbook_paper import Script
from .risk import RiskLimits, risk_gate
from .runner import canonical

__all__ = ("Cashbook", "RiskLimits", "closed_trade")


def closed_trade(context, orders, fills, funding, rates=(), *, currency="USDC"):
    """Recompute one flat-to-flat position using unique venue fills and cash fees."""
    script = Script.model_validate(context["plan"]["script"])
    parent = orders[context["parent"]]
    parent_row, parent_state = parent
    if parent_state not in ("filled", "cancelled", "rejected"):
        raise ValueError("entry order has no observed terminal state")
    owned = {node[0]["oid"]: key for key, node in orders.items() if node is not None}
    if len(owned) != sum(node is not None for node in orders.values()):
        raise ValueError("ambiguous accounting order identities")
    expected = Decimal(context["parent_filled"])
    entered, exited, gross, fees, position = (Decimal(0) for _ in range(5))
    seen = set()
    timestamps = []
    for fill in sorted(fills, key=lambda row: (row["time"], row["tid"])):
        if fill["coin"] != MARKET:
            raise ValueError("dedicated account contains a foreign fill")
        identity = (fill["time"], fill["tid"])
        if identity in seen or fill["oid"] not in owned or fill["feeToken"] != currency:
            raise ValueError("duplicate, foreign or unsupported-currency fill")
        if type(fill["tid"]) is not int or fill["side"] not in ("A", "B"):
            raise ValueError("invalid fill identity")
        seen.add(identity)
        quantity, price, fee, before = (
            Decimal(fill[key]) for key in ("sz", "px", "fee", "startPosition")
        )
        if (
            any(not value.is_finite() for value in (quantity, price, fee, before))
            or quantity <= 0
            or price <= 0
            or before != position
        ):
            raise ValueError("fill path is incomplete or inconsistent")
        opening = owned[fill["oid"]] == context["parent"]
        sign = 1 if fill["side"] == "B" else -1
        if sign != (script.sign if opening else -script.sign):
            raise ValueError("fill side differs from the owned order")
        position += sign * quantity
        if position * script.sign < 0:
            raise ValueError("execution reversed its owned position")
        if opening:
            entered += quantity
        else:
            exited += quantity
        gross -= sign * price * quantity
        fees += fee
        timestamps.append(fill["time"])
    if position or entered != expected or exited != expected:
        raise ValueError("venue fills do not explain the confirmed flat position")
    parent_filled = (
        Decimal(parent_row["origSz"])
        if parent_state == "filled"
        else Decimal(parent_row["origSz"]) - Decimal(parent_row["sz"])
    )
    if parent_filled != expected:
        raise ValueError("parent fill changed after terminal reconciliation")
    funding_cash = Decimal(0)
    seen_funding = set()
    funded_hours = set()
    for item in funding:
        delta = item["delta"]
        if delta["coin"] != MARKET:
            raise ValueError("dedicated account contains a foreign funding event")
        key = (item["hash"], item["time"])
        if (
            key in seen_funding
            or delta["type"] != "funding"
            or not timestamps
            or not min(timestamps) <= item["time"] <= max(timestamps)
        ):
            raise ValueError("funding cannot be attributed to this owned position")
        hour_key = item["time"] // (60 * 60_000)
        if hour_key in funded_hours or any(fill["time"] == item["time"] for fill in fills):
            raise ValueError("funding position is ambiguous within the execution interval")
        held = sum(
            Decimal(fill["sz"]) * (1 if fill["side"] == "B" else -1)
            for fill in fills
            if fill["time"] < item["time"]
        )
        if Decimal(delta["szi"]) != held:
            raise ValueError("funding position differs from the fill history")
        funded_hours.add(hour_key)
        seen_funding.add(key)
        amount = Decimal(delta["usdc"])
        if not amount.is_finite():
            raise ValueError("invalid funding cash amount")
        funding_cash += amount
    if timestamps:
        hour = 60 * 60_000
        boundaries = set(range((min(timestamps) // hour + 1) * hour, max(timestamps) + 1, hour))
        funded = {row["time"] // hour * hour for row in funding}
        explicit_zero = {
            row["time"] // hour * hour
            for row in rates
            if row["coin"] == MARKET and Decimal(row["fundingRate"]) == 0
        }
        if boundaries - funded - explicit_zero:
            raise ValueError("funding coverage is incomplete across a held hour")
    net = gross - fees + funding_cash
    return {
        "quantity": str(entered),
        "gross_cash": str(gross),
        "fee_cash": str(fees),
        "funding_cash": str(funding_cash),
        "net_cash": str(net),
        "closed_at": max(timestamps, default=context["through"]),
        "traded": bool(entered),
        "fee_currency": currency,
        "fills": fills,
        "funding": funding,
        "funding_rate_evidence": list(rates),
    }


class Cashbook:
    def __init__(self, path, limits: RiskLimits, risk_cash: Decimal):
        self.path, self.limits, self.risk_cash = path, limits, risk_cash
        if not risk_cash.is_finite() or risk_cash <= 0:
            raise ValueError("risk cash must be explicit and positive")
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS cashbook_policy (id INTEGER PRIMARY KEY, body TEXT)"
            )
            binding = canonical({"limits": limits.model_dump(), "risk_cash": risk_cash})
            db.execute("INSERT OR IGNORE INTO cashbook_policy VALUES (1,?)", (binding,))
            if db.execute("SELECT body FROM cashbook_policy WHERE id=1").fetchone() != (binding,):
                raise ValueError("cashbook risk limits differ from the frozen version")
            db.execute("""CREATE TABLE IF NOT EXISTS closed_positions (
                intent TEXT PRIMARY KEY, body TEXT NOT NULL
            )""")
            db.execute("CREATE TABLE IF NOT EXISTS risk_stop (id INTEGER PRIMARY KEY, reason TEXT)")

    @classmethod
    def recover(cls, path, *, statistics_version):
        """Use the active owner's existing risk policy without opening a new cashbook."""
        path = Path(path)
        if not path.is_file():
            raise ValueError("active execution cashbook is missing")
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            schemas = {
                row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")
            }
            if not {"cashbook_policy", "closed_positions", "risk_stop"} <= schemas:
                raise ValueError("active execution cashbook schema is incomplete")
            row = db.execute("SELECT body FROM cashbook_policy WHERE id=1").fetchone()
        if row is None:
            raise ValueError("active execution cashbook risk policy is missing")
        binding = json.loads(row[0])
        limits = RiskLimits.model_validate(binding["limits"])
        if statistics_version is not None and limits.version != statistics_version:
            raise ValueError("active execution cashbook has another statistics identity")
        return cls(path, limits, Decimal(binding["risk_cash"]))

    def record(self, intent, outcome):
        body = canonical(outcome)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT body FROM closed_positions WHERE intent=?", (intent,)
            ).fetchone()
            if row is not None and row[0] != body:
                raise ValueError("closed venue outcome cannot be rewritten")
            db.execute("INSERT OR IGNORE INTO closed_positions VALUES (?, ?)", (intent, body))

    def recorded(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {row[0] for row in db.execute("SELECT intent FROM closed_positions")}

    def admit(self, now):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            stopped = db.execute("SELECT reason FROM risk_stop WHERE id=1").fetchone()
            if stopped:
                return stopped[0]
            values = [json.loads(row[0]) for row in db.execute("SELECT body FROM closed_positions")]
            reason = risk_gate(values, self.limits, self.risk_cash, now)
            if reason and reason.startswith("version_"):
                db.execute("INSERT INTO risk_stop VALUES (1, ?)", (reason,))
            return reason

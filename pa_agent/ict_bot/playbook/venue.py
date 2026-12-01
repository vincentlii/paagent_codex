"""Hyperliquid signing and HTTP boundary for explicitly authorized P2 actions."""

import re
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx

from .execution import ActionExpiredBeforeSend, ExecutionPolicy
from .runner import clock

ORIGIN = {
    "mainnet": "https://api.hyperliquid.xyz",
    "testnet": "https://api.hyperliquid-testnet.xyz",
}
ADDRESS = r"0x[0-9a-f]{40}"
CLOID = r"0x[0-9a-f]{32}"
NUMBER = r"(?:0|[1-9][0-9]*)(?:\.[0-9]*[1-9])?"


def venue_action(action, asset):
    """Rebuild SDK field order after loading a canonicalized SQLite intent."""
    if type(asset) is not int or asset < 110_000:
        raise ValueError("invalid HIP-3 asset")
    if action["type"] == "cancelByCloid":
        cancels = action["cancels"]
        if set(action) != {"type", "cancels"} or len(cancels) != 1:
            raise ValueError("only one owned cancellation is supported")
        cancel = cancels[0]
        if (
            set(cancel) != {"asset", "cloid"}
            or cancel["asset"] != asset
            or not re.fullmatch(CLOID, cancel["cloid"])
        ):
            raise ValueError("cancellation asset or client ID mismatch")
        return {"type": "cancelByCloid", "cancels": [{"asset": asset, "cloid": cancel["cloid"]}]}
    if action["type"] != "order" or set(action) != {"type", "orders", "grouping"}:
        raise ValueError("unsupported venue action")
    orders = []
    for row in action["orders"]:
        if (
            set(row) != {"a", "b", "p", "s", "r", "t", "c"}
            or row["a"] != asset
            or type(row["b"]) is not bool
            or type(row["r"]) is not bool
            or any(not re.fullmatch(NUMBER, row[k]) or row[k] == "0" for k in ("p", "s"))
            or not re.fullmatch(CLOID, row["c"])
        ):
            raise ValueError("invalid order wire")
        if row["t"] == {"limit": {"tif": "Alo"}} and not row["r"]:
            kind = {"limit": {"tif": "Alo"}}
        elif row["t"] == {"limit": {"tif": "Ioc"}} and row["r"]:
            kind = {"limit": {"tif": "Ioc"}}
        elif set(row["t"]) == {"trigger"} and row["r"]:
            stop = row["t"]["trigger"]
            if (
                set(stop) != {"triggerPx", "isMarket", "tpsl"}
                or stop["isMarket"] is not True
                or stop["tpsl"] != "sl"
                or not re.fullmatch(NUMBER, stop["triggerPx"])
                or stop["triggerPx"] == "0"
            ):
                raise ValueError("invalid reduce-only stop")
            kind = {"trigger": {"isMarket": True, "triggerPx": stop["triggerPx"], "tpsl": "sl"}}
        else:
            raise ValueError("unsupported order wire")
        orders.append(
            {
                "a": asset,
                "b": row["b"],
                "p": row["p"],
                "s": row["s"],
                "r": row["r"],
                "t": kind,
                "c": row["c"],
            }
        )
    group = action["grouping"]
    if group == "normalTpsl" and (
        len(orders) == 2
        and not orders[0]["r"]
        and orders[1]["r"]
        and "trigger" in orders[1]["t"]
        and orders[0]["b"] != orders[1]["b"]
        and orders[0]["s"] == orders[1]["s"]
        and orders[0]["c"] != orders[1]["c"]
    ):
        return {"type": "order", "orders": orders, "grouping": group}
    if group == "na" and len(orders) == 1 and orders[0]["r"]:
        return {"type": "order", "orders": orders, "grouping": group}
    raise ValueError("unsupported grouped execution action")


def sign_sdk(wallet, action, vault, nonce, expiry, mainnet):
    from hyperliquid.utils.signing import sign_l1_action

    return sign_l1_action(wallet, action, vault, nonce, expiry, mainnet)


def post_exchange(url, payload, timeout):
    with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client:
        try:
            response = client.post(url, json=payload)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise OSError("venue submission outcome unavailable") from exc
        return response.json()


class SignedTransport:
    """An explicit signing adapter. The ledger still owns every submission claim."""

    def __init__(
        self,
        path: Path,
        policy: ExecutionPolicy,
        *,
        wallet,
        asset,
        approved: bool,
        vault=None,
        now=clock,
        sign=sign_sdk,
        post=post_exchange,
    ):
        if approved is not True:
            raise ValueError("exchange submission approval required")
        signer = wallet.address.lower()
        if not re.fullmatch(ADDRESS, signer) or (vault is not None and vault != policy.account):
            raise ValueError("invalid signer or vault binding")
        self.account, self.network = policy.account, policy.network
        self.path, self.wallet, self.asset, self.vault = path, wallet, asset, vault
        self.signer, self.now, self.sign, self.post = signer, now, sign, post
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS venue_nonce (
                network TEXT NOT NULL, signer TEXT NOT NULL, last INTEGER NOT NULL,
                PRIMARY KEY(network,signer)
            )""")

    def submit(self, action, *, expires_after):
        action = venue_action(action, self.asset)
        now = self.now()
        if type(expires_after) is not int or expires_after > now + 10_001:
            raise ValueError("signed action expiry outside short validity window")
        if now >= expires_after:
            raise ActionExpiredBeforeSend("signed action expired before nonce reservation")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT last FROM venue_nonce WHERE network=? AND signer=?",
                (self.network, self.signer),
            ).fetchone()
            nonce = max(now, old[0] + 1) if old else now
            if nonce >= expires_after:
                raise ActionExpiredBeforeSend("nonce cannot fit inside action expiry")
            db.execute(
                "INSERT OR REPLACE INTO venue_nonce VALUES (?,?,?)",
                (self.network, self.signer, nonce),
            )
        signature = self.sign(
            self.wallet, action, self.vault, nonce, expires_after, self.network == "mainnet"
        )
        remaining = (expires_after - self.now()) / 1000
        if remaining <= 0:
            raise ActionExpiredBeforeSend("signed action expired before send")
        return self.post(
            ORIGIN[self.network] + "/exchange",
            {
                "action": action,
                "nonce": nonce,
                "signature": signature,
                "vaultAddress": self.vault,
                "expiresAfter": expires_after,
            },
            remaining,
        )

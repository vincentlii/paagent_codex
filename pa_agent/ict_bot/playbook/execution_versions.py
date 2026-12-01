"""Account-locked execution generations; old protection and cashbooks survive releases."""

import json
import re
import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path

from .execution import Ledger
from .runner import canonical


def scoped_path(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("execution generation path exceeds its account directory")
    return path


def original_ledger_path(root, release):
    registry = root / "generations.sqlite"
    if not registry.is_file():
        return root / "execution.sqlite"
    with closing(sqlite3.connect(registry.as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute(
            "SELECT body FROM generations WHERE id=?", (release.release_id,)
        ).fetchone()
    if row is None:
        raise ValueError("original execution generation is not registered")
    record = json.loads(row[0])
    if record["statistics_version"] != release.statistics_version:
        raise ValueError("original execution statistics identity differs")
    return scoped_path(root, record["ledger"])


def flat_account(source, policy, now):
    account = source.read().account
    checked = now()
    if (
        (account.account, account.market, account.network)
        != (policy.account, policy.market, policy.network)
        or not account.complete
        or not 0 <= checked - account.known <= policy.max_account_age_ms
        or account.position
        or account.open_orders
    ):
        raise ValueError("release transition requires a fresh complete empty account")
    return account, checked


def retired_ready(ledger, cashbook, now):
    with closing(sqlite3.connect(ledger.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute(
            "SELECT 1 FROM intents WHERE state NOT IN ('terminal','abandoned')"
        ).fetchone():
            raise ValueError("previous execution generation still owns unresolved intent")
        if db.execute("SELECT 1 FROM execution_management WHERE state='sent_unknown'").fetchone():
            raise ValueError("previous execution generation has unknown management")
        if (
            db.execute("SELECT 1 FROM sqlite_schema WHERE name='execution_reviews'").fetchone()
            and db.execute(
                "SELECT 1 FROM execution_reviews WHERE state IN ('due','claimed')"
            ).fetchone()
        ):
            raise ValueError("previous execution generation has an undelivered model review")
    contexts = Ledger.read_accounting_contexts(ledger)
    if contexts:
        if not cashbook.is_file():
            raise ValueError("previous execution generation has no settled cashbook")
        with closing(sqlite3.connect(cashbook.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            recorded = {
                key: json.loads(raw)
                for key, raw in db.execute("SELECT intent,body FROM closed_positions")
            }
        for context in contexts:
            outcome = recorded.get(context["id"])
            if (
                outcome is None
                or not context["through"] <= now
                or type(outcome.get("closed_at")) is not int
                or not outcome["closed_at"] <= now
                or not Decimal(outcome["net_cash"]).is_finite()
            ):
                raise ValueError("previous execution generation cash accounting is incomplete")


def select_ledger(root, policy, source, *, version, statistics_version, now):
    """Caller must hold this account/network's process lock for the entire lifetime."""
    root = Path(root).resolve()
    registry = root / "generations.sqlite"
    legacy = root / "execution.sqlite"
    if version is None and not registry.exists():
        return Ledger(legacy, policy), legacy, None
    if version is not None and (
        not re.fullmatch(r"[0-9a-f]{64}", version)
        or not re.fullmatch(r"[0-9a-f]{64}", statistics_version or "")
    ):
        raise ValueError("execution generation requires frozen release and statistics identities")
    with closing(sqlite3.connect(registry)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS generations(id TEXT PRIMARY KEY,body TEXT NOT NULL)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS active(id INTEGER PRIMARY KEY,generation TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS transitions(seq INTEGER PRIMARY KEY,body TEXT NOT NULL)"
        )
        db.execute("BEGIN IMMEDIATE")
        active = db.execute("SELECT generation FROM active WHERE id=1").fetchone()
        if active is None and legacy.is_file():
            record = {
                "ledger": "execution.sqlite",
                "cashbook": "execution.sqlite",
                "statistics_version": None,
            }
            db.execute("INSERT INTO generations VALUES ('legacy',?)", (canonical(record),))
            db.execute("INSERT INTO active VALUES (1,'legacy')")
            active = ("legacy",)
        if version is None:
            if active is None:
                raise ValueError("there is no execution generation to recover")
            version = active[0]
        if active and active[0] == version:
            record = json.loads(
                db.execute("SELECT body FROM generations WHERE id=?", (version,)).fetchone()[0]
            )
            path, book = scoped_path(root, record["ledger"]), scoped_path(root, record["cashbook"])
            if not path.is_file() or (
                statistics_version is not None
                and record["statistics_version"] != statistics_version
            ):
                raise ValueError(
                    "active execution generation is missing or has another statistics identity"
                )
            return Ledger(path, policy), book, record["statistics_version"]
        if db.execute("SELECT 1 FROM generations WHERE id=?", (version,)).fetchone():
            raise ValueError("a retired execution generation cannot be reactivated")
        previous = None
        if active:
            previous = json.loads(
                db.execute("SELECT body FROM generations WHERE id=?", active).fetchone()[0]
            )
            retired_ready(
                scoped_path(root, previous["ledger"]),
                scoped_path(root, previous["cashbook"]),
                now(),
            )
        account, checked = flat_account(source, policy, now)
        record = {
            "ledger": f"versions/{version}/execution.sqlite",
            "cashbook": f"cashbooks/{statistics_version}.sqlite",
            "statistics_version": statistics_version,
        }
        path, book = scoped_path(root, record["ledger"]), scoped_path(root, record["cashbook"])
        path.parent.mkdir(parents=True, exist_ok=True)
        book.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as orphan:
                if orphan.execute("SELECT 1 FROM intents").fetchone():
                    raise ValueError("unregistered generation contains execution history")
        ledger = Ledger(path, policy)
        db.execute("INSERT INTO generations VALUES (?,?)", (version, canonical(record)))
        db.execute("INSERT OR REPLACE INTO active VALUES (1,?)", (version,))
        db.execute(
            "INSERT INTO transitions(body) VALUES (?)",
            (
                canonical(
                    {
                        "previous": active[0] if active else None,
                        "next": version,
                        "known": checked,
                        "account": account.model_dump(),
                    }
                ),
            ),
        )
        if previous:
            with closing(sqlite3.connect(scoped_path(root, previous["ledger"]))) as old, old:
                # These requests were never claimed for submission and cannot emit after retirement.
                unused = old.execute(
                    "SELECT id,intent FROM execution_management WHERE state='prepared'"
                ).fetchall()
                old.execute(
                    "UPDATE execution_management SET state='superseded' WHERE state='prepared'"
                )
                for intent in sorted({row[1] for row in unused}):
                    old.execute(
                        "INSERT INTO execution_events(intent,kind,body) VALUES (?,'release_retirement',?)",
                        (
                            intent,
                            canonical(
                                {
                                    "known": checked,
                                    "successor": version,
                                    "unsent_management": [
                                        row[0] for row in unused if row[1] == intent
                                    ],
                                }
                            ),
                        ),
                    )
        return ledger, book, statistics_version

"""One separately approved Paper morning; the original research ledger is never recreated."""

import os
import sqlite3
from contextlib import closing
from datetime import date

from .playbook_market import MINUTE, ny_at
from .scenarios import MORNING_REVERSAL_V2

DAY = "first_paper_day"
ROOT = "first-paper-20261129"


def budget_for(original, settings):
    return original / ROOT if DAY in settings else original


def validate_scope(settings, batch, opening, entry_until):
    day = settings[DAY]
    if (
        date.fromisoformat(day).isoformat() != day
        or opening != ny_at(date.fromisoformat(day), 8, 45)
        or settings.get("entry_policy") != MORNING_REVERSAL_V2
        or settings.get("confirmation_policy") != "trigger_snapshot_v1"
        or {"afternoon_replan_policy", "retrospective_policy"} & settings.keys()
        or batch.model != "gpt-6-luna"
        or batch.reasoning_effort != "xhigh"
        or batch.transport is None
        or batch.max_tasks != 2
        or batch.batch_id != "ict-first-paper-" + day
        or not opening <= batch.starts_ms < min(opening + 5 * MINUTE, batch.ends_ms)
        or batch.ends_ms > min(entry_until, settings["cost_policy"]["valid_until"])
    ):
        raise ValueError("first Paper grant must match one Luna xhigh morning and two task slots")


def register(original, budget, batch_identity):
    """Publish the single grant while the original owner lock is held."""
    if budget != original / ROOT:
        raise ValueError("first Paper must use its fixed budget directory")
    marker = original / (ROOT + ".grant")
    path = budget / "observations.sqlite"
    if marker.exists():
        check_marker(original, batch_identity)
        if not path.is_file():
            raise ValueError("first Paper ledger is missing; the allowance cannot be reset")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            require(db, batch_identity)
        return

    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS first_paper_grant (id INTEGER PRIMARY KEY, sha TEXT NOT NULL)"
        )
        db.execute("INSERT OR IGNORE INTO first_paper_grant VALUES (1, ?)", (batch_identity,))
        require(db, batch_identity)
        db.execute("""CREATE TABLE IF NOT EXISTS first_paper_slots (
            slot TEXT PRIMARY KEY CHECK (slot IN ('opening','confirmation')),
            task TEXT NOT NULL UNIQUE
        )""")
    with marker.open("x", encoding="ascii") as output:
        output.write(batch_identity + "\n")
        output.flush()
        os.fsync(output.fileno())


def check_marker(original, batch_identity):
    marker = original / (ROOT + ".grant")
    if not marker.is_file():
        raise ValueError("first Paper grant has not been registered")
    if marker.read_text(encoding="ascii").strip() != batch_identity:
        raise ValueError("first Paper grant already belongs to another approved batch")


def require(db, batch_identity):
    row = db.execute("SELECT sha FROM first_paper_grant WHERE id=1").fetchone()
    if row != (batch_identity,):
        raise ValueError("first Paper grant already belongs to another approved batch")


def slot_for(packet):
    if "management" in packet or "replan_context" in packet:
        return None
    wake = packet.get("wake")
    if wake == "opening" and "confirmation" not in packet:
        return "opening"
    event = packet.get("confirmation_event")
    if (
        isinstance(event, str)
        and event
        and wake == "confirm:" + event
        and "confirmation" in packet
        and packet.get("confirmation_policy") == "trigger_snapshot_v1"
    ):
        return "confirmation"
    return None


def reserve(db, slot, task):
    if db.execute("SELECT 1 FROM first_paper_slots WHERE slot=?", (slot,)).fetchone():
        return "first_paper_slot_spent"
    if (
        slot == "confirmation"
        and not db.execute("SELECT 1 FROM first_paper_slots WHERE slot='opening'").fetchone()
    ):
        return "first_paper_opening_required"
    db.execute("INSERT INTO first_paper_slots VALUES (?, ?)", (slot, task))
    return None

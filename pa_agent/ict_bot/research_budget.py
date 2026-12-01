"""Pinned historical budget evidence; separate from old jobs and execution receipts."""

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath

HISTORY_SHA256 = "a34175d302ef380d7704e5e5cfe5ad45c54304aa52ee34e4726d9be23f1a541b"


def _digest(value):
    return (
        isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)
    )


@dataclass(frozen=True)
class ResearchHistory:
    sha256: str
    _json: str

    @classmethod
    def from_bytes(cls, raw, *, expected_sha256=HISTORY_SHA256):
        sha = hashlib.sha256(raw).hexdigest()
        if sha != expected_sha256:
            raise ValueError("research history identity differs")
        value = json.loads(raw)
        if (
            value.get("schema_version") != "ict_research_budget_history_v1"
            or value.get("original_total_ceiling") != 20
            or not isinstance(value.get("history_id"), str)
        ):
            raise ValueError("unsupported research history")
        slots = value.get("slots")
        if not isinstance(slots, list) or not 1 <= len(slots) <= 20:
            raise ValueError("invalid research history slots")
        seen = set()
        for row in slots:
            aliases = row["aliases"]
            if (
                not _digest(row["slot_id"])
                or row["slot_id"] not in aliases
                or not aliases
                or len(set(aliases)) != len(aliases)
                or any(not _digest(x) or x in seen for x in aliases)
            ):
                raise ValueError("duplicate or invalid research history identity")
            seen.update(aliases)
            if (
                date.fromisoformat(row["day"]).isoformat() != row["day"]
                or row["budget_kind"] != "opportunity"
                or row["scope"] != "historical_research_not_forward"
                or type(row["recorded_model_called"]) is not bool
                or not row.get("reconciliation")
            ):
                raise ValueError("invalid research history classification")
            if not row["evidence"]:
                raise ValueError("research history lacks evidence")
            for proof in row["evidence"]:
                path = PurePosixPath(proof["path"])
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or "\\" in proof["path"]
                    or not _digest(proof["sha256"])
                ):
                    raise ValueError("invalid research history evidence locator")
        return cls(sha, json.dumps(value, sort_keys=True, separators=(",", ":")))

    def to_dict(self):
        return json.loads(self._json)


class HistoryIntegrityError(ValueError):
    """The saved history cannot be reconciled with its pinned original evidence."""


def _history_rows(history):
    return {
        row["slot_id"]: json.dumps(row, sort_keys=True, separators=(",", ":"))
        for row in history.to_dict()["slots"]
    }


def verify_installed_history(db, history):
    tables = db.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name IN "
        "('ict_research_history_state','ict_research_carryover')"
    ).fetchall()
    if not tables:
        return False
    if len(tables) != 2:
        raise HistoryIntegrityError("original research history tables are incomplete")
    state = db.execute("SELECT sha256 FROM ict_research_history_state WHERE id=1").fetchone()
    saved = dict(db.execute("SELECT slot_id,payload FROM ict_research_carryover"))
    if state is None and not saved:
        return False
    if state is None or state[0] != history.sha256 or saved != _history_rows(history):
        raise HistoryIntegrityError("original research history differs from pinned evidence")
    return True


def install_history(db, history):
    if verify_installed_history(db, history):
        return
    db.execute("INSERT INTO ict_research_history_state VALUES(1,?)", (history.sha256,))
    db.executemany("INSERT INTO ict_research_carryover VALUES(?,?)", _history_rows(history).items())


def missing_history_slots(db, *, history=None):
    present = {r[0] for r in db.execute("SELECT id FROM ict_wake_job")}
    rows = (
        history.to_dict()["slots"]
        if history is not None
        else (
            json.loads(raw) for (raw,) in db.execute("SELECT payload FROM ict_research_carryover")
        )
    )
    return [row for row in rows if not present.intersection(row["aliases"])]

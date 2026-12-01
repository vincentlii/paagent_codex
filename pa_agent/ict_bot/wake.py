"""Durable factual wakeups, never an ICT signal detector or trade executor."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

FIVE_MINUTES = 300_000


def _json(value):
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def _hash(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _integer(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


def _price(value):
    if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
        raise ValueError("prices must be finite positive Decimal values")


@dataclass(frozen=True)
class Session:
    """An explicitly supplied calendar session, not a weekday holiday guess."""

    day: str
    open_ms: int
    close_ms: int

    def __post_init__(self):
        for value in (self.open_ms, self.close_ms):
            _integer(value, "session timestamp")
        tz = ZoneInfo("America/New_York")
        start = datetime.fromtimestamp(self.open_ms / 1000, tz)
        end = datetime.fromtimestamp(self.close_ms / 1000, tz)
        if (
            start.date().isoformat() != self.day
            or end.date() != start.date()
            or (start.hour, start.minute, start.second, start.microsecond) != (9, 30, 0, 0)
            or end.hour > 16
            or (end.hour == 16 and end.minute != 0)
            or end.second
            or end.microsecond
            or self.close_ms <= self.open_ms
            or (self.close_ms - self.open_ms) % FIVE_MINUTES
        ):
            raise ValueError("invalid explicit New York regular/early-close session")


@dataclass(frozen=True)
class Observation:
    """One provider-confirmed 5m price interval, with actual availability time."""

    symbol: str
    cutoff_ms: int
    observed_at_ms: int
    low: Decimal
    high: Decimal
    close: Decimal

    def __post_init__(self):
        _integer(self.cutoff_ms, "cutoff")
        _integer(self.observed_at_ms, "observation time")
        if not self.symbol or self.cutoff_ms % FIVE_MINUTES or self.observed_at_ms < self.cutoff_ms:
            raise ValueError("observation must describe an available closed 5m interval")
        for value in (self.low, self.high, self.close):
            _price(value)
        if not self.low <= self.close <= self.high:
            raise ValueError("invalid OHLC envelope")

    def prices(self):
        return [str(self.low), str(self.high), str(self.close)]


@dataclass(frozen=True)
class Watch:
    id: str
    kind: str
    symbol: str
    available_ms: int
    expires_ms: int
    lower: Decimal | None = None
    upper: Decimal | None = None
    level: Decimal | None = None
    due_ms: int | None = None

    def __post_init__(self):
        _integer(self.available_ms, "watch availability")
        _integer(self.expires_ms, "watch expiry")
        if not self.id or not self.symbol or self.expires_ms <= self.available_ms:
            raise ValueError("watch identity and a finite future expiry are required")
        if self.kind == "zone_touch":
            _price(self.lower)
            _price(self.upper)
            if self.lower > self.upper or self.level is not None or self.due_ms is not None:
                raise ValueError("invalid zone watch")
        elif self.kind in ("close_cross_above", "close_cross_below"):
            _price(self.level)
            if self.lower is not None or self.upper is not None or self.due_ms is not None:
                raise ValueError("invalid crossing watch")
        elif self.kind == "time_due":
            _integer(self.due_ms, "watch due time")
            if not self.available_ms <= self.due_ms < self.expires_ms or any(
                v is not None for v in (self.lower, self.upper, self.level)
            ):
                raise ValueError("invalid time watch")
        else:
            raise ValueError("unsupported factual watch kind")

    def payload(self):
        return {k: str(v) if isinstance(v, Decimal) else v for k, v in asdict(self).items()}

    @classmethod
    def parse(cls, value):
        return cls(
            **{
                k: Decimal(v) if k in ("lower", "upper", "level") and v is not None else v
                for k, v in value.items()
            }
        )


@dataclass(frozen=True)
class WakePolicy:
    full_review_interval_ms: int = 1_800_000
    max_daily_jobs: int = 20
    max_total_jobs: int = 20

    def __post_init__(self):
        if (
            type(self.full_review_interval_ms) is not int
            or self.full_review_interval_ms < FIVE_MINUTES * 2
            or type(self.max_daily_jobs) is not int
            or self.max_daily_jobs < 1
            or type(self.max_total_jobs) is not int
            or self.max_total_jobs < 1
        ):
            raise ValueError("review interval and daily job cap must be bounded positive values")


@dataclass(frozen=True)
class WakeResult:
    status: str
    job_id: str | None = None
    reasons: tuple[str, ...] = ()


class WakeStore:
    """One immutable policy/symbol scope; transactional claim survives process restart.

    A ready result is a durable reservation, not evidence that an LLM ran. An
    interrupted reservation remains in flight until the caller restores its
    result or explicitly finishes it as failed/cancelled. Never auto-lease it
    to a new model call. Watches wake only; callers cannot send exchange orders.
    """

    def __init__(self, path: Path, scope: str, policy: WakePolicy):
        if not scope:
            raise ValueError("scope must bind bot, market, knowledge and runtime identity")
        self.path, self.scope, self.policy = Path(path), scope, policy
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS ict_wake_scope
                  (scope TEXT PRIMARY KEY, policy TEXT NOT NULL, symbol TEXT,
                   last_cutoff INTEGER, previous_close TEXT, last_review INTEGER,
                   active_job TEXT, watches TEXT NOT NULL, pending TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS ict_wake_observation
                  (scope TEXT, cutoff INTEGER, prices TEXT NOT NULL,
                   PRIMARY KEY(scope, cutoff));
                CREATE TABLE IF NOT EXISTS ict_wake_job
                  (id TEXT PRIMARY KEY, scope TEXT NOT NULL, day TEXT NOT NULL,
                   payload TEXT NOT NULL, outcome TEXT, receipt TEXT);
                CREATE TABLE IF NOT EXISTS ict_wake_fired
                  (scope TEXT, watch_digest TEXT, PRIMARY KEY(scope, watch_digest));
            """)
        with self._transaction() as db:
            encoded = _json(asdict(policy))
            row = db.execute("SELECT policy FROM ict_wake_scope WHERE scope=?", (scope,)).fetchone()
            if row and row["policy"] != encoded:
                raise ValueError("policy identity changed: create a new study scope")
            db.execute(
                "INSERT OR IGNORE INTO ict_wake_scope(scope,policy,watches,pending) "
                "VALUES(?,?,'[]','[]')",
                (scope, encoded),
            )

    @contextmanager
    def _transaction(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def observe(
        self, session: Session | None, item: Observation, *, frozen_context: dict | None = None
    ) -> WakeResult:
        if frozen_context is not None and (
            not isinstance(frozen_context, dict)
            or len(_json(frozen_context).encode()) > 8 * 1024 * 1024
        ):
            raise ValueError("frozen context must be a bounded JSON object")
        if session is None or not session.open_ms < item.cutoff_ms <= session.close_ms:
            return WakeResult("outside_session")
        if item.observed_at_ms >= item.cutoff_ms + FIVE_MINUTES:
            return WakeResult("stale")
        with self._transaction() as db:
            state = db.execute(
                "SELECT * FROM ict_wake_scope WHERE scope=?", (self.scope,)
            ).fetchone()
            if state["symbol"] and state["symbol"] != item.symbol:
                raise ValueError("symbol changed within a frozen scope")
            old = db.execute(
                "SELECT prices FROM ict_wake_observation WHERE scope=? AND cutoff=?",
                (self.scope, item.cutoff_ms),
            ).fetchone()
            prices = _json(item.prices())
            if old:
                if old["prices"] != prices:
                    raise ValueError("observed price conflict; frozen history is immutable")
                prior = db.execute(
                    "SELECT id FROM ict_wake_job WHERE scope=? "
                    "AND json_extract(payload,'$.cutoff_ms')=?",
                    (self.scope, item.cutoff_ms),
                ).fetchone()
                return WakeResult("duplicate", prior["id"] if prior else None)
            if state["last_cutoff"] is not None and item.cutoff_ms < state["last_cutoff"]:
                raise ValueError("backward observation")
            reasons = set(json.loads(state["pending"]))
            reasons.update(self._event_reasons(db, state, item))
            db.execute(
                "INSERT INTO ict_wake_observation VALUES(?,?,?)",
                (self.scope, item.cutoff_ms, prices),
            )
            db.execute(
                "UPDATE ict_wake_scope SET symbol=?,last_cutoff=?,previous_close=?,pending=? "
                "WHERE scope=?",
                (item.symbol, item.cutoff_ms, str(item.close), _json(sorted(reasons)), self.scope),
            )
            # A busy observer records events but never mutates the already frozen job.
            if self._has_active(db, state):
                return WakeResult("busy", reasons=tuple(sorted(reasons)))
            if not reasons:
                return WakeResult("idle")
            allocation = self._allocation(db, session, item, frozen_context, reasons)
            if isinstance(allocation, str):
                return WakeResult(allocation, reasons=tuple(sorted(reasons)))
            payload = {
                "scope": self.scope,
                "symbol": item.symbol,
                "day": session.day,
                "cutoff_ms": item.cutoff_ms,
                "observed_at_ms": item.observed_at_ms,
                "expires_ms": item.cutoff_ms + FIVE_MINUTES,
                "reasons": sorted(reasons),
                "prices": item.prices(),
                "policy": asdict(self.policy),
                **allocation,
            }
            if frozen_context is not None:
                payload["frozen_context"] = frozen_context | (
                    {"scheduling_context": allocation["scheduling_context"]}
                    if "scheduling_context" in allocation
                    else {}
                )
            job_id = _hash(payload)
            db.execute(
                "INSERT INTO ict_wake_job(id,scope,day,payload) VALUES(?,?,?,?)",
                (job_id, self.scope, session.day, _json(payload)),
            )
            db.execute(
                "UPDATE ict_wake_scope SET active_job=?,last_review=?,pending='[]' WHERE scope=?",
                (job_id, item.cutoff_ms, self.scope),
            )
            self._after_claim(db, job_id, payload)
            return WakeResult("ready", job_id, tuple(sorted(reasons)))

    def _event_reasons(self, db, state, item):
        reasons = set()
        if state["last_review"] is None:
            reasons.add("initial_review")
        elif item.cutoff_ms - state["last_review"] >= self.policy.full_review_interval_ms:
            reasons.add("panoramic_review")
        for raw in json.loads(state["watches"]):
            key = _hash(raw)
            if db.execute(
                "SELECT 1 FROM ict_wake_fired WHERE scope=? AND watch_digest=?", (self.scope, key)
            ).fetchone():
                continue
            event = self._event(Watch.parse(raw), item, state)
            if event:
                reasons.add(f"watch:{raw['id']}:{event}")
                db.execute("INSERT OR IGNORE INTO ict_wake_fired VALUES(?,?)", (self.scope, key))
        return reasons

    def _has_active(self, db, state):
        return bool(state["active_job"])

    def _allocation(self, db, session, item, context, reasons):
        used = db.execute(
            "SELECT COUNT(*) FROM ict_wake_job WHERE scope=? AND day=?", (self.scope, session.day)
        ).fetchone()[0]
        total = db.execute(
            "SELECT COUNT(*) FROM ict_wake_job WHERE scope=?", (self.scope,)
        ).fetchone()[0]
        return (
            "budget_exhausted"
            if used >= self.policy.max_daily_jobs or total >= self.policy.max_total_jobs
            else {}
        )

    def _after_claim(self, db, job_id, payload):
        pass

    def _after_finish(self, db, job, terminal):
        pass

    @staticmethod
    def _event(watch, item, state):
        if item.cutoff_ms < watch.available_ms:
            return None
        if item.cutoff_ms >= watch.expires_ms:
            return "expired"
        if watch.kind == "time_due":
            return "time_due" if item.cutoff_ms >= watch.due_ms else None
        if watch.kind == "zone_touch":
            # If the watch became available within this bar, its full high/low
            # cannot prove that a touch happened after availability. Close can.
            if watch.available_ms > item.cutoff_ms - FIVE_MINUTES:
                hit = watch.lower <= item.close <= watch.upper
            else:
                hit = item.high >= watch.lower and item.low <= watch.upper
            return "zone_touch" if hit else None
        previous = state["previous_close"]
        if (
            previous is None
            or state["last_cutoff"] < watch.available_ms
            or item.cutoff_ms - state["last_cutoff"] != FIVE_MINUTES
        ):
            return None
        before = Decimal(previous)
        hit = (
            before <= watch.level < item.close
            if watch.kind == "close_cross_above"
            else before >= watch.level > item.close
        )
        return watch.kind if hit else None

    def finish(
        self,
        job_id: str,
        outcome: str,
        *,
        finished_at_ms: int,
        watches: tuple[Watch, ...] = (),
        result: dict | None = None,
    ):
        _integer(finished_at_ms, "delivery time")
        if result is not None and (
            not isinstance(result, dict) or len(_json(result).encode()) > 8 * 1024 * 1024
        ):
            raise ValueError("result must be a bounded JSON object")
        if outcome not in ("completed", "failed", "cancelled", "expired"):
            raise ValueError("unknown terminal outcome")
        if outcome != "completed" and watches:
            raise ValueError("failed tasks cannot install model watches")
        if len(watches) > 16 or len({w.id for w in watches}) != len(watches):
            raise ValueError("watch list must be bounded and have unique IDs")
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM ict_wake_job WHERE id=? AND scope=?", (job_id, self.scope)
            ).fetchone()
            if not row:
                raise ValueError("unknown job")
            job = json.loads(row["payload"])
            if finished_at_ms < job["observed_at_ms"]:
                raise ValueError("delivery time precedes frozen observation")
            if outcome == "completed" and finished_at_ms >= job["expires_ms"]:
                raise ValueError("expired result cannot install a completed decision")
            for watch in watches:
                if watch.symbol != job["symbol"]:
                    raise ValueError("watch symbol differs from the job")
                if watch.available_ms < finished_at_ms:
                    raise ValueError("watch predates actual decision delivery")
            terminal = {
                "outcome": outcome,
                "finished_at_ms": finished_at_ms,
                "watches": [w.payload() for w in watches],
            }
            if result is not None:
                terminal["result"] = result
            receipt = _json(terminal)
            if row["receipt"] is not None:
                if row["receipt"] != receipt:
                    raise ValueError("conflicting terminal receipt")
                return
            db.execute(
                "UPDATE ict_wake_job SET outcome=?,receipt=? WHERE id=?", (outcome, receipt, job_id)
            )
            if outcome == "completed":
                db.execute(
                    "UPDATE ict_wake_scope SET watches=? WHERE scope=?",
                    (_json([w.payload() for w in watches]), self.scope),
                )
            self._after_finish(db, job, terminal)
            db.execute(
                "UPDATE ict_wake_scope SET active_job=NULL WHERE scope=? AND active_job=?",
                (self.scope, job_id),
            )

    def job(self, job_id: str):
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM ict_wake_job WHERE id=? AND scope=?", (job_id, self.scope)
            ).fetchone()
            if row is None:
                raise ValueError("unknown job")
            return {
                **json.loads(row["payload"]),
                "outcome": row["outcome"],
                "receipt": json.loads(row["receipt"]) if row["receipt"] else None,
            }

    @staticmethod
    def unfinished(path):
        """Host startup reconciliation; never leases or reruns any attempt."""
        if not Path(path).exists():
            return []
        with sqlite3.connect(path) as db:
            rows = db.execute(
                "SELECT id,payload FROM ict_wake_job WHERE outcome IS NULL"
            ).fetchall()
        return [{"id": identity, **json.loads(payload)} for identity, payload in rows]

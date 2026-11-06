"""Host-declared runtime eligibility, never evidence that a market bar was observed.

Only a Host that has confirmed a 24/7 fixed 1h market may register here. Windows
cover UTC source closes in (started_at_ms, closed_at_ms], or through the reader's
clock when still open. Pause/disable/graceful stop must explicitly close them;
an unclosed window survives a crash/restart and therefore includes downtime.
"""

import sqlite3
from contextlib import closing
from pathlib import Path


def _timestamp(value: int) -> int:
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError("at_ms must be a nonnegative integer epoch millisecond")
    return value


def _identity(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or value.strip().lower() == "unknown":
        raise ValueError(f"{name} must be explicitly known")
    return value


class ForwardSlotStore:
    """Add only forward_slot_windows and its indexes to the monitoring DB.

    All mutations are short SQLite write transactions. Invalid identity/time or
    time regression raises ValueError; storage errors propagate to the Host.
    No jobs, frozen tasks, market inputs or historical results are rewritten.
    """

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS forward_slot_windows (
                    window_id INTEGER PRIMARY KEY,
                    asset_key TEXT NOT NULL,
                    cohort_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    venue TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    timeframe TEXT NOT NULL CHECK (timeframe = '1h'),
                    started_at_ms INTEGER NOT NULL CHECK (started_at_ms >= 0),
                    last_seen_at_ms INTEGER NOT NULL CHECK (last_seen_at_ms >= started_at_ms),
                    closed_at_ms INTEGER CHECK (closed_at_ms >= last_seen_at_ms),
                    close_reason TEXT
                )
            """)
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS forward_slots_one_active "
                "ON forward_slot_windows(asset_key) WHERE closed_at_ms IS NULL"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS forward_slots_asset_history "
                "ON forward_slot_windows(asset_key, window_id)"
            )

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._path, timeout=2)
        db.row_factory = sqlite3.Row
        return db

    def set_active(
        self,
        *,
        asset_key: str,
        cohort_id: str,
        source: str,
        venue: str,
        symbol: str,
        timeframe: str,
        at_ms: int,
    ) -> int:
        """Open/maintain eligibility; return its window_id without moving its start.

        A different cohort closes the active window with reason cohort_changed
        and opens a new one atomically. Reusing a cohort with a different market
        identity is an error, including after a pause. Registration never backfills.
        """
        at_ms = _timestamp(at_ms)
        identity = tuple(
            _identity(value, name)
            for name, value in (
                ("asset_key", asset_key),
                ("cohort_id", cohort_id),
                ("source", source),
                ("venue", venue),
                ("symbol", symbol),
                ("timeframe", timeframe),
            )
        )
        if timeframe != "1h":
            raise ValueError("only explicitly confirmed fixed 1h markets are supported")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            latest = db.execute(
                "SELECT * FROM forward_slot_windows WHERE asset_key=? "
                "ORDER BY window_id DESC LIMIT 1",
                (asset_key,),
            ).fetchone()
            if latest and at_ms < (
                latest["closed_at_ms"]
                if latest["closed_at_ms"] is not None
                else latest["last_seen_at_ms"]
            ):
                raise ValueError("eligibility time cannot regress")
            prior = db.execute(
                "SELECT source,venue,symbol,timeframe FROM forward_slot_windows "
                "WHERE asset_key=? AND cohort_id=? LIMIT 1",
                (asset_key, cohort_id),
            ).fetchone()
            if prior and tuple(prior) != identity[2:]:
                raise ValueError("market identity cannot change within an asset/cohort")
            if latest and latest["closed_at_ms"] is None:
                if latest["cohort_id"] == cohort_id:
                    db.execute(
                        "UPDATE forward_slot_windows SET last_seen_at_ms=? WHERE window_id=?",
                        (at_ms, latest["window_id"]),
                    )
                    return latest["window_id"]
                db.execute(
                    "UPDATE forward_slot_windows SET closed_at_ms=?,close_reason='cohort_changed' "
                    "WHERE window_id=?",
                    (at_ms, latest["window_id"]),
                )
            cursor = db.execute(
                "INSERT INTO forward_slot_windows "
                "(asset_key,cohort_id,source,venue,symbol,timeframe,started_at_ms,last_seen_at_ms) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (*identity, at_ms, at_ms),
            )
            return cursor.lastrowid

    def close_active(self, *, asset_key: str | None = None, at_ms: int, reason: str) -> int:
        """Close one asset or all active windows atomically; return count closed."""
        at_ms = _timestamp(at_ms)
        _identity(reason, "reason")
        if asset_key is not None:
            _identity(asset_key, "asset_key")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                "SELECT window_id,last_seen_at_ms FROM forward_slot_windows "
                "WHERE closed_at_ms IS NULL"
                + (" AND asset_key=?" if asset_key is not None else ""),
                (asset_key,) if asset_key is not None else (),
            ).fetchall()
            if any(at_ms < row["last_seen_at_ms"] for row in rows):
                raise ValueError("eligibility time cannot regress")
            db.executemany(
                "UPDATE forward_slot_windows SET closed_at_ms=?,close_reason=? WHERE window_id=?",
                [(at_ms, reason, row["window_id"]) for row in rows],
            )
            return len(rows)

    def close_unconfigured(self, allowed_asset_keys, *, at_ms):
        """Removed/disabled scopes cannot remain open after a Host restart."""
        allowed=set(allowed_asset_keys)
        with closing(self._connect()) as db:
            keys=[r[0] for r in db.execute('SELECT asset_key FROM forward_slot_windows WHERE closed_at_ms IS NULL')]
        return sum(self.close_active(asset_key=key,at_ms=at_ms,reason='disabled')
                   for key in keys if key not in allowed)

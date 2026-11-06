"""Append-only, observation-time versioned volume history under PA_AGENT_HOME.

The caller supplies the path and resolved identity. This store does not fetch
data, change a frozen snapshot, or arbitrate revisions of traded prices.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from pa_agent.data.bar_close_wait import timeframe_to_seconds
from pa_agent.data.base import KlineBar
from pa_agent.data.contracts import ResolvedInstrumentIdentity
from pa_agent.data.datetime_ts import ts_open_to_ms
from pa_agent.data.market_context import VOLUME_CONTEXT_VERSION


class VolumeHistoryStore:
    """Keep all revisions; historical reads only see observations known as-of."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS volume_history_v1 (
                    identity TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    ts_open INTEGER NOT NULL,
                    observed_at_ms INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    payload_digest TEXT NOT NULL,
                    PRIMARY KEY (identity, timeframe, ts_open, observed_at_ms)
                )
            """)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    @staticmethod
    def _identity(identity: ResolvedInstrumentIdentity) -> str:
        if not identity.venue or not identity.instrument_type:
            raise ValueError("Volume history requires a resolved venue and instrument type")
        return json.dumps(
            {"version": VOLUME_CONTEXT_VERSION, **identity.to_dict()},
            sort_keys=True, separators=(",", ":"), allow_nan=False,
        )

    def append(
        self, identity: ResolvedInstrumentIdentity, timeframe: str, bars: list[KlineBar],
        *, observed_at_ms: int,
    ) -> None:
        """Atomically append confirmed, already-closed bars; never overwrite."""
        key = self._identity(identity)
        duration = timeframe_to_seconds(timeframe)
        if duration is None or duration <= 0:
            raise ValueError("Volume history requires a fixed-duration timeframe")
        observed = int(observed_at_ms)
        with closing(self._connect()) as db, db:
            for bar in bars:
                timestamp = int(ts_open_to_ms(bar.ts_open))
                if not bar.closed or timestamp + duration * 1000 > observed:
                    continue
                payload = asdict(bar)
                payload.pop("seq")
                payload["ts_open"] = timestamp
                encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
                digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
                existing = db.execute(
                    "SELECT payload_digest FROM volume_history_v1 "
                    "WHERE identity=? AND timeframe=? AND ts_open=? AND observed_at_ms=?",
                    (key, timeframe, timestamp, observed),
                ).fetchone()
                if existing is not None:
                    if existing[0] != digest:
                        raise ValueError("Conflicting volume payload at the same observation time")
                    continue
                latest = db.execute(
                    "SELECT payload_digest FROM volume_history_v1 "
                    "WHERE identity=? AND timeframe=? AND ts_open=? AND observed_at_ms<? "
                    "ORDER BY observed_at_ms DESC LIMIT 1",
                    (key, timeframe, timestamp, observed),
                ).fetchone()
                if latest is not None and latest[0] == digest:
                    continue
                db.execute(
                    "INSERT INTO volume_history_v1 VALUES (?,?,?,?,?,?)",
                    (key, timeframe, timestamp, observed, encoded, digest),
                )

    def load(
        self, identity: ResolvedInstrumentIdentity, timeframe: str,
        *, before_ts_open: int | float, as_of_ms: int, history_bars: int | None = None,
    ) -> list[KlineBar]:
        """Return the prior eight weeks, newest first, as known at the cutoff."""
        key = self._identity(identity)
        before = int(ts_open_to_ms(before_ts_open))
        start = before - 56 * 86_400_000
        duration = timeframe_to_seconds(timeframe)
        if duration is None or duration <= 0:
            raise ValueError("Volume history requires a fixed-duration timeframe")
        if history_bars is not None:
            if type(history_bars) is not int or not 1 <= history_bars <= 1_000_000:
                raise ValueError("Invalid volume history bar count")
            start = before - history_bars * duration * 1000
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT h.ts_open,h.payload,h.payload_digest FROM volume_history_v1 h "
                "WHERE h.identity=? AND h.timeframe=? AND h.ts_open>=? AND h.ts_open<? "
                "AND h.ts_open+?<=? AND h.observed_at_ms=("
                "SELECT MAX(v.observed_at_ms) FROM volume_history_v1 v "
                "WHERE v.identity=h.identity AND v.timeframe=h.timeframe AND v.ts_open=h.ts_open "
                "AND v.observed_at_ms<=?) ORDER BY h.ts_open DESC",
                (key, timeframe, start, before, duration * 1000, before, int(as_of_ms)),
            ).fetchall()
        result = []
        for _timestamp, payload, digest in rows:
            if hashlib.sha256(payload.encode("utf-8")).hexdigest() != digest:
                raise ValueError("Volume history payload digest mismatch")
            result.append(KlineBar(seq=len(result) + 1, **json.loads(payload)))
        return result

    def revisions(
        self, identity: ResolvedInstrumentIdentity, timeframe: str, ts_open: int | float,
    ) -> list[dict]:
        """Expose original payloads and observed-at times for revision audits."""
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT observed_at_ms,payload,payload_digest FROM volume_history_v1 "
                "WHERE identity=? AND timeframe=? AND ts_open=? ORDER BY observed_at_ms",
                (self._identity(identity), timeframe, int(ts_open_to_ms(ts_open))),
            ).fetchall()
        return [{"observed_at_ms": observed, "payload": json.loads(payload),
                 "payload_digest": digest} for observed, payload, digest in rows]

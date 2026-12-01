"""Persistent modeled Paper outcomes, isolated from the venue cashbook."""

import json
import sqlite3
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path

from .risk import RiskLimits, risk_gate
from .runner import canonical, digest


def replay_closed_history(report, cutoff):
    """Known closed cash flows from one reproduced execution report."""
    history = []
    for trade in report["paper"]:
        if trade["status"] in ("open", "pending", "unknown_path"):
            raise ValueError("preceding Paper exposure is unresolved")
        if trade["status"] == "closed":
            if (
                trade.get("closed_at") is None
                or not trade["closed_at"] <= cutoff
                or trade.get("modeled_net_cash") is None
            ):
                raise ValueError("preceding modeled outcome is unknown at this cutoff")
            history.append(
                {
                    "traded": True,
                    "closed_at": trade["closed_at"],
                    "net_cash": trade["modeled_net_cash"],
                }
            )
    return history


def prior_replay_history(study, episode, *, arm=None):
    """Execution-only prior episodes, kept outside model and process-review packets."""
    with closing(study.connect(readonly=True)) as db:
        row = db.execute("SELECT MIN(asof) FROM cases WHERE episode=?", (episode,)).fetchone()
        if row is None or row[0] is None:
            raise ValueError("risk history requires a registered episode")
        cutoff = row[0]
        earlier = db.execute(
            "SELECT episode FROM cases GROUP BY episode HAVING MIN(asof)<? ORDER BY MIN(asof)",
            (cutoff,),
        ).fetchall()
        history = []
        for (previous,) in earlier:
            table = "baseline_reports" if arm else "replay_reports"
            column = "body" if arm else "payload"
            stored = db.execute(
                f"SELECT {column} FROM {table} WHERE episode=?", (previous,)
            ).fetchone()
            if stored is None:
                raise ValueError(
                    "finish preceding registered episodes before advancing risk history"
                )
            payload = json.loads(stored[0])
            report = payload["results"][arm] if arm else payload["result"]
            history.extend(replay_closed_history(report, cutoff))
        return sorted(history, key=lambda value: value["closed_at"])


class PaperRiskBook:
    def __init__(self, root, version, risk_cash, limits=None):
        self.risk_cash = Decimal(risk_cash)
        self.limits = RiskLimits(version=version, **(limits or {}))
        risk_gate([], self.limits, self.risk_cash, 0)
        self.path = Path(root) / f"paper-risk-{self.limits.version}.sqlite"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        binding = canonical(
            {
                "basis": "modeled_paper_only",
                "risk_cash": self.risk_cash,
                "limits": self.limits.model_dump(),
            }
        )
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS policy(id INTEGER PRIMARY KEY,body TEXT NOT NULL)"
            )
            db.execute("INSERT OR IGNORE INTO policy VALUES (1,?)", (binding,))
            if db.execute("SELECT body FROM policy WHERE id=1").fetchone() != (binding,):
                raise ValueError("Paper risk version is bound to another risk policy")
            db.execute(
                "CREATE TABLE IF NOT EXISTS trades(id TEXT PRIMARY KEY,session TEXT NOT NULL,body TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS version_stop(id INTEGER PRIMARY KEY,reason TEXT NOT NULL)"
            )

    def record(self, session, report, *, now):
        if not session.startswith("session-") or not session.endswith(".sqlite"):
            raise ValueError("Paper risk source must name its owned session")
        date.fromisoformat(session.removeprefix("session-").removesuffix(".sqlite"))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for index, trade in enumerate(report["paper"]):
                if trade["status"] != "closed":
                    continue
                if trade.get("closed_at") is None or trade.get("modeled_net_cash") is None:
                    raise ValueError("Paper risk cannot invent closed time or modeled cash")
                value = {
                    "traded": True,
                    "closed_at": trade["closed_at"],
                    "net_cash": trade["modeled_net_cash"],
                    "basis": "modeled_paper_only",
                    "resolved_conservative": trade.get("resolved_conservative", False),
                }
                identity = digest(
                    {"session": session, "identity": report["identity"], "trade": index}
                )
                body = canonical(value)
                previous = db.execute("SELECT body FROM trades WHERE id=?", (identity,)).fetchone()
                if previous and previous[0] != body:
                    raise ValueError("closed Paper risk outcome changed")
                risk_gate([value], self.limits, self.risk_cash, now)
                db.execute("INSERT OR IGNORE INTO trades VALUES (?,?,?)", (identity, session, body))
            reason = risk_gate(
                [json.loads(row[0]) for row in db.execute("SELECT body FROM trades")],
                self.limits,
                self.risk_cash,
                now,
            )
            if reason and reason.startswith("version_"):
                db.execute("INSERT OR IGNORE INTO version_stop VALUES (1,?)", (reason,))

    def sync(self, state, *, now):
        state = Path(state)
        paths = {
            *state.glob("session-*.sqlite"),
            *state.glob("approved-sessions/session-*.sqlite"),
            *state.glob("approved-sessions/*/session-*.sqlite"),
        }
        for path in sorted(paths):
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                profile = db.execute("SELECT body FROM host_profile WHERE id=1").fetchone()
                report = db.execute("SELECT report FROM host_state WHERE id=1").fetchone()
            if (
                profile
                and report
                and json.loads(profile[0]).get("risk_version") == self.limits.version
            ):
                self.record(path.name, json.loads(report[0]), now=now)
        # Earlier releases stored the same statistics book inside their session directory.
        # Carry its authoritative stop latch even when recent closed sessions alone would
        # not reproduce the original stopping episode.
        old_books = {
            *state.glob(f"risk/paper-risk-{self.limits.version}.sqlite"),
            *state.glob(f"approved-sessions/risk/paper-risk-{self.limits.version}.sqlite"),
            *state.glob(f"approved-sessions/*/risk/paper-risk-{self.limits.version}.sqlite"),
        }
        for path in old_books:
            if path.resolve() == self.path.resolve():
                continue
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                policy = db.execute("SELECT body FROM policy WHERE id=1").fetchone()
                stop = db.execute("SELECT reason FROM version_stop WHERE id=1").fetchone()
            with closing(sqlite3.connect(self.path)) as db, db:
                if policy != db.execute("SELECT body FROM policy WHERE id=1").fetchone():
                    raise ValueError("prior statistics book uses different risk limits")
                if stop:
                    db.execute("INSERT OR IGNORE INTO version_stop VALUES (1,?)", stop)

    def history(self, day):
        with closing(sqlite3.connect(self.path)) as db:
            values = [
                json.loads(row[0])
                for row in db.execute(
                    "SELECT body FROM trades WHERE session<?", (f"session-{day}.sqlite",)
                )
            ]
            stop = db.execute("SELECT reason FROM version_stop WHERE id=1").fetchone()
        return {
            "risk_history": sorted(values, key=lambda row: row["closed_at"]),
            "risk_stop": stop[0] if stop else None,
        }

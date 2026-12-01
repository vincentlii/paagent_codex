"""Persistent, account-free XYZ Paper host. All provider I/O is injected."""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict

from .cost import COST_ENTRY_BLOCKERS
from .first_paper import DAY as FIRST_PAPER_DAY
from .playbook_market import MINUTE, NATIVE, XYZ, Bar, ny_at
from .playbook_paper import MODEL_ENTRY_BLOCKERS, PAPER_RECOVERY_ONLY, Script
from .replay_confirmation import INSTRUCTIONS, project_confirmation
from .replay_confirmation import POLICY as CONFIRMATION_POLICY
from .runner import (
    MODEL_CONTRACT,
    canonical,
    digest,
    episode_brief,
    episode_identity,
    run_episode,
    validate_frozen_script,
)
from .scenarios import MORNING_ENTRY_POLICIES, morning_instructions, validate_entry_mode

ACTIVE = ("pending", "open", "unknown_path")
AFTERNOON_REPLAN = "afternoon_replan"
AFTERNOON_REPLAN_POLICY = "ny_1315_v1"
REPLAN_INSTRUCTIONS = (
    "\nReassess the untriggered plan using the current snapshot and replan_context. "
    "The context lists still-armed scenario IDs and prior modeled order states. "
    "replan_history contains original first answers, including rejected answers, as historical opinions. "
    "Read each status and failure; a rejected answer is never an executable authorization. "
    "Use only current snapshot references. Return armed, observe, or no_trade. "
    "Existing submitted orders and positions follow their original protection and management."
)


def replan_material(result, tasks, cutoff):
    """Project original receipts and verified execution state without profit information."""
    history = []
    for task in tasks:
        packet, envelope, receipt = task["packet"], task["envelope"], task["receipt"]
        if (
            envelope is None
            or envelope["delivered"] > cutoff
            or "management" in packet
            or packet.get("wake") == AFTERNOON_REPLAN
        ):
            continue
        if receipt is None:
            raise ValueError("afternoon history requires the original first receipt")
        if receipt["raw"] is None:
            status = "technical_failure"
        elif receipt["delivered"] >= packet["deadline"]:
            status = "late"
        elif receipt.get("admission_failure"):
            status = "admission_stopped"
        elif envelope.get("failure"):
            status = "invalid_decision"
        else:
            status = "timely_decision"
        history.append(
            {
                "asof": envelope["asof"],
                "delivered": envelope["delivered"],
                "decision": receipt["raw"],
                "status": status,
                "failure": envelope.get("failure")
                or receipt.get("failure")
                or receipt.get("admission_failure")
                or (status if status != "timely_decision" else None),
            }
        )
    return {
        "contract": MODEL_CONTRACT + REPLAN_INSTRUCTIONS,
        "replan_context": {
            "armed": result["armed"],
            "paper_statuses": [row["status"] for row in result["paper"]],
        },
        "replan_history": sorted(history, key=lambda row: (row["delivered"], row["asof"])),
    }


def afternoon_replan_slot(day, opening, entry_until, sessions):
    afternoon = ny_at(day, 13, 15)
    if (
        opening < afternoon
        and afternoon + MINUTE < entry_until
        and any(start < afternoon < end for start, end in sessions)
    ):
        return afternoon
    return None


class Host:
    """One session on a persistent ledger with durable one-time model claims."""

    def __init__(self, path, manifest, *, opening, teaching, max_tasks=0):
        if tuple(manifest["markets"]) != XYZ or "blind" in manifest:
            raise ValueError("forward host requires the XYZ Paper profile")
        if manifest.get("confirmation_policy") not in (None, CONFIRMATION_POLICY) or (
            "confirmation_policy" in manifest and manifest.get("engine") != "scenario_v1"
        ):
            raise ValueError("unsupported forward confirmation policy")
        if (
            type(opening) is not int
            or type(max_tasks) is not int
            or not 0 <= max_tasks <= 20
            or not teaching.strip()
            or not any(a <= opening < manifest["flatten"] < b for a, b in manifest["sessions"])
        ):
            raise ValueError("invalid session, teaching or task limit")
        if AFTERNOON_REPLAN in manifest:
            afternoon = manifest[AFTERNOON_REPLAN]
            if (
                type(afternoon) is not int
                or manifest.get("engine") != "scenario_v1"
                or not opening < afternoon < manifest.get("entry_until", manifest["flatten"])
            ):
                raise ValueError("invalid forward afternoon replan window")
        if {"until", "quotes", "economic_snapshots", "entry_controls"} & manifest.keys():
            raise ValueError("host owns the report clock and observed cost evidence")
        self.path, self.manifest = path, json.loads(canonical(manifest))
        self.opening, self.teaching, self.max_tasks = opening, teaching, max_tasks
        self.identity = episode_identity(manifest)
        self._session, self._processed_decisions = None, 0
        binding = canonical(
            {
                "identity": self.identity,
                "opening": opening,
                "teaching_sha256": digest(teaching),
                "max_tasks": max_tasks,
                **(
                    {
                        "risk_version": manifest["risk_version"],
                        "risk_history_sha256": digest(manifest.get("risk_history", ())),
                    }
                    if "risk_version" in manifest
                    else {}
                ),
            }
        )
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS host_profile (id INTEGER PRIMARY KEY, body TEXT)"
            )
            db.execute("INSERT OR IGNORE INTO host_profile VALUES (1, ?)", (binding,))
            if db.execute("SELECT body FROM host_profile WHERE id=1").fetchone()[0] != binding:
                raise ValueError("session database is bound to a different configuration")
            db.execute(
                "CREATE TABLE IF NOT EXISTS host_manifest (id INTEGER PRIMARY KEY,body TEXT NOT NULL)"
            )
            frozen_manifest = canonical(self.manifest)
            db.execute("INSERT OR IGNORE INTO host_manifest VALUES (1,?)", (frozen_manifest,))
            persisted = json.loads(
                db.execute("SELECT body FROM host_manifest WHERE id=1").fetchone()[0]
            )
            if digest({k: v for k, v in persisted.items() if k != "risk_stop"}) != digest(
                {k: v for k, v in self.manifest.items() if k != "risk_stop"}
            ):
                raise ValueError("session manifest cannot be rewritten")
            db.execute("CREATE TABLE IF NOT EXISTS observations (id TEXT PRIMARY KEY, body TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS quotes (known INTEGER PRIMARY KEY, body TEXT)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS economic_observations (known INTEGER PRIMARY KEY, body TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS entry_controls(known INTEGER PRIMARY KEY,reason TEXT)"
            )
            db.execute("""CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY, wake TEXT UNIQUE NOT NULL, packet TEXT NOT NULL,
                state TEXT NOT NULL, claimed INTEGER, envelope TEXT
            )""")
            db.execute(
                "CREATE TABLE IF NOT EXISTS host_state (id INTEGER PRIMARY KEY, clock INTEGER, report TEXT)"
            )

    def _inputs(self, db):
        bars = [Bar(**json.loads(row[0])) for row in db.execute("SELECT body FROM observations")]
        quotes = [json.loads(row[0]) for row in db.execute("SELECT body FROM quotes")]
        decisions = [
            json.loads(row[0])
            for row in db.execute("SELECT envelope FROM tasks WHERE envelope IS NOT NULL")
        ]
        return bars, quotes, sorted(decisions, key=lambda item: item["delivered"])

    @staticmethod
    def economic_inputs(db):
        return [
            {"known": known, "value": json.loads(body)}
            for known, body in db.execute(
                "SELECT known,body FROM economic_observations ORDER BY known"
            )
        ]

    @staticmethod
    def entry_inputs(db):
        fences = {}
        if db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='entry_commit_fences'"
        ).fetchone():
            fences = dict(db.execute("SELECT known,unprocessed_after FROM entry_commit_fences"))
        return [
            {"known": known, "reason": reason}
            | ({"unprocessed_after": fences[known]} if known in fences else {})
            for known, reason in db.execute(
                "SELECT known,reason FROM entry_controls ORDER BY known"
            )
        ]

    def observe_entry_gate(self, reason, *, now, before_advance=False):
        if reason not in (None, *MODEL_ENTRY_BLOCKERS, *COST_ENTRY_BLOCKERS):
            raise ValueError("unknown entry authority control")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT known,reason FROM entry_controls ORDER BY known DESC LIMIT 1"
            ).fetchone()
            if old and old[1] == reason:
                return
            last = db.execute("SELECT clock FROM host_state WHERE id=1").fetchone()
            if (
                type(now) is not int
                or now < 0
                or (last and now <= last[0])
                or (old and now <= old[0])
            ):
                raise ValueError("entry authority observation cannot backdate host clock")
            db.execute("INSERT INTO entry_controls VALUES (?,?)", (now, reason))
            if reason and before_advance:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS entry_commit_fences(known INTEGER PRIMARY KEY,unprocessed_after INTEGER NOT NULL)"
                )
                db.execute(
                    "INSERT INTO entry_commit_fences VALUES (?,?)", (now, last[0] if last else -1)
                )

    def observe_calendar(self, snapshot, *, now):
        from .economic import validate_observations

        validate_observations(
            [{"known": now, "value": snapshot}], policy=self.manifest.get("economic_policy")
        )
        body = canonical(snapshot)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT known,body FROM economic_observations ORDER BY known DESC LIMIT 1"
            ).fetchone()
            if old and old[1] == body:
                return
            last = db.execute("SELECT clock FROM host_state WHERE id=1").fetchone()
            if (old and now <= old[0]) or (last and now <= last[0]):
                raise ValueError("new economic observation cannot backdate a frozen host clock")
            db.execute("INSERT INTO economic_observations VALUES (?,?)", (now, body))

    def ingest(self, bars, quote, *, now):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            last = db.execute("SELECT clock FROM host_state WHERE id=1").fetchone()
            if type(now) is not int or (last and now < last[0]):
                raise ValueError("host observation clock moved backward")
            for bar in bars:
                if (
                    bar.market not in XYZ
                    or bar.end - bar.start not in NATIVE.values()
                    or bar.known > now
                ):
                    raise ValueError("invalid forward candle")
                old = db.execute("SELECT body FROM observations WHERE id=?", (bar.id,)).fetchone()
                body = asdict(bar)
                if old:
                    observed = Bar(**json.loads(old[0]))
                    comparison = body | {"volume": None} if observed.volume is None else body
                    if (asdict(observed) | {"known": bar.known}) != comparison:
                        raise ValueError("conflicting closed candle")
                    continue
                if last and bar.known <= last[0]:
                    # New arrivals may not be made visible to previously frozen tasks.
                    body["known"] = now
                    if now <= last[0]:
                        raise ValueError("new observation requires a later clock")
                db.execute("INSERT INTO observations VALUES (?, ?)", (bar.id, canonical(body)))
            if quote is not None:
                if (
                    quote.market != XYZ[0]
                    or quote.basis != "paper_observed_inputs"
                    or (not quote.known <= now < quote.expires)
                ):
                    raise ValueError("invalid forward quote")
                encoded = canonical(quote.model_dump())
                old = db.execute("SELECT body FROM quotes WHERE known=?", (quote.known,)).fetchone()
                if old is None:
                    if last and quote.known <= last[0]:
                        raise ValueError("new quote cannot backdate admission")
                    db.execute("INSERT INTO quotes VALUES (?, ?)", (quote.known, encoded))
                elif old[0] != encoded:
                    raise ValueError("conflicting quote observation")

    def step(self, now):
        """Advance protection and freeze at most one fresh event-driven model task."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            last = db.execute("SELECT clock, report FROM host_state WHERE id=1").fetchone()
            if type(now) is not int or (last and now < last[0]):
                raise ValueError("host clock moved backward")
            bars, quotes, decisions = self._inputs(db)
            if decisions and decisions[-1]["delivered"] > now:
                raise ValueError("host clock precedes recorded decision")
            if last and json.loads(last[1]).get("recovery_required"):
                return json.loads(last[1])
            result = (
                self._advance_scenarios(db, bars, quotes, decisions, now)
                if self.manifest.get("engine") == "scenario_v1"
                else run_episode(bars, self.manifest | {"quotes": quotes, "until": now}, decisions)
            )
            from .economic import calendar_at, entry_block

            economic = calendar_at(self.economic_inputs(db), now)
            calendar_block = (
                entry_block(economic, now, (now // MINUTE + 1) * MINUTE)
                if self.manifest.get("economic_required")
                else None
            )
            if self.manifest.get("economic_required"):
                result["economic_calendar"] = {
                    "entry_block": calendar_block,
                    "sources": economic["sources"] if economic else [],
                    "expires": economic["expires"] if economic else None,
                }
            if any(item["status"] == "unknown_path" for item in result["paper"]):
                result["recovery_required"] = True
            controls = self.entry_inputs(db)
            entry_reason = controls[-1]["reason"] if controls else None
            if entry_reason != PAPER_RECOVERY_ONLY:
                self._queue_management(db, bars, result, now)
            elif any(event["event"] == "management_required" for event in result["events"]):
                result["management_status"] = PAPER_RECOVERY_ONLY
            db.execute(
                "INSERT OR REPLACE INTO host_state VALUES (1, ?, ?)", (now, canonical(result))
            )
            for task, body in db.execute(
                "SELECT id, packet FROM tasks WHERE state='queued'"
            ).fetchall():
                if now >= json.loads(body)["deadline"]:
                    db.execute("UPDATE tasks SET state='expired' WHERE id=?", (task,))
            if (
                result.get("recovery_required")
                or calendar_block
                or entry_reason
                or not self.opening <= now < self.manifest["flatten"] - MINUTE
                or (
                    self.manifest.get("entry_policy") in MORNING_ENTRY_POLICIES
                    and now >= self.manifest["entry_until"]
                )
                or any(item["status"] in ACTIVE for item in result["paper"])
                or db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] >= self.max_tasks
                or db.execute("SELECT 1 FROM tasks WHERE state IN ('queued', 'claimed')").fetchone()
            ):
                return result
            five = 5 * MINUTE
            wakes = [("opening", self.opening // five * five)] + [
                ("review:" + event["bar"], (event["bar_end"] + five - 1) // five * five)
                for event in result["events"]
                if event["event"] == "review_required" and FIRST_PAPER_DAY not in self.manifest
            ]
            if (
                (replan_at := self.manifest.get(AFTERNOON_REPLAN)) is not None
                and not result.get("pending_confirmation")
                and any(
                    event["event"] == "afternoon_replan_due" and event["reason"] is None
                    for event in result["events"]
                )
            ):
                # Existing event-driven work is preferred over this optional call.
                wakes.insert(1, (AFTERNOON_REPLAN, replan_at))
            confirmations = {
                "confirm:" + event["id"]: event
                for event in result["events"]
                if event["event"] == "confirmation_required"
                and now < event["deadline"]
                and (
                    self.manifest.get("confirmation_policy") != CONFIRMATION_POLICY
                    or result.get("pending_confirmation") == event["id"]
                )
            }
            wakes.extend(
                (
                    key,
                    event["known"]
                    if self.manifest.get("confirmation_policy") == CONFIRMATION_POLICY
                    else event["bar_end"],
                )
                for key, event in confirmations.items()
            )
            candidate = next(
                (
                    (key, boundary)
                    for key, boundary in reversed(wakes)
                    if boundary <= now < boundary + five
                    and not db.execute("SELECT 1 FROM tasks WHERE wake=?", (key,)).fetchone()
                ),
                None,
            )
            if candidate is None:
                return result
            wake, boundary = candidate
            confirmation = confirmations.get(wake)
            trigger_policy = (
                confirmation is not None
                and self.manifest.get("confirmation_policy") == CONFIRMATION_POLICY
            )
            cutoff = confirmation["known"] if trigger_policy else now
            # A paired task requires both markets' most recent minute to be fresh.
            for market in XYZ:
                end = max(
                    (
                        b.end
                        for b in bars
                        if b.market == market and b.known <= cutoff and b.end - b.start == MINUTE
                    ),
                    default=0,
                )
                if not end or cutoff - end >= 2 * MINUTE:
                    return result
            frozen = episode_brief(
                bars,
                self.manifest
                | {
                    "economic_snapshots": self.economic_inputs(db),
                    "quotes": quotes,
                    "entry_controls": self.entry_inputs(db),
                },
                cutoff,
                identity=self.identity,
            )
            trigger = None
            if trigger_policy:
                index = result["events"].index(confirmation)
                _expected, trigger = project_confirmation(
                    confirmation, result["events"][index - 1], frozen, None, XYZ[0]
                )
                boundary = trigger["paired_5m_end"]
            if any(
                not frozen["markets"][m]["frames"]["15"]
                or not any(row["end"] == boundary for row in frozen["markets"][m]["frames"]["5"])
                for m in XYZ
            ):
                return result
            deadline = min(now + 120_000, self.manifest["flatten"] - MINUTE)
            if wake == AFTERNOON_REPLAN:
                deadline = min(deadline, self.manifest.get("entry_until", deadline))
                if deadline <= now:
                    return result
            packet = {
                "brief": frozen,
                "contract": MODEL_CONTRACT + morning_instructions(frozen.get("entry_policy")),
                "teaching": self.teaching,
                "wake": wake,
                "deadline": deadline,
                "execution_context": {
                    "flatten": self.manifest["flatten"],
                    "entry_until": self.manifest.get("entry_until", self.manifest["flatten"]),
                    "tick": next(
                        (q["tick"] for q in reversed(quotes) if q["known"] <= now < q["expires"]),
                        None,
                    ),
                },
            }
            if "release" in self.manifest:
                packet["version"] = self.manifest["release"]
            if wake == AFTERNOON_REPLAN:
                prior = (
                    [
                        {
                            "packet": json.loads(old_packet),
                            "envelope": json.loads(envelope),
                            "receipt": json.loads(receipt) if receipt else None,
                        }
                        for old_packet, envelope, receipt in db.execute(
                            "SELECT packet,envelope,receipts.body FROM tasks LEFT JOIN receipts ON receipts.task=tasks.id WHERE envelope IS NOT NULL"
                        )
                    ]
                    if decisions
                    else []
                )
                packet.update(replan_material(result, prior, cutoff))
            if wake in confirmations:
                packet["confirmation"] = confirmation["expected"]
                packet["deadline"] = min(packet["deadline"], confirmation["deadline"])
                if trigger_policy:
                    packet |= {
                        "confirmation_event": confirmation["id"],
                        "confirmation_policy": CONFIRMATION_POLICY,
                        "confirmation_trigger": trigger,
                    }
                    packet["contract"] += INSTRUCTIONS
                else:
                    packet["contract"] += (
                        "\nThis is an exact-plan confirmation. Approve the supplied confirmation order unchanged, with the current snapshot and refs, or choose no_trade."
                    )
            task = digest(packet)
            db.execute(
                "INSERT INTO tasks VALUES (?, ?, ?, 'queued', NULL, NULL)",
                (task, wake, canonical(packet)),
            )
            return result

    def claim(self, *, now):
        from .economic import calendar_at, entry_block

        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id, packet FROM tasks WHERE state='queued'").fetchone()
            if row is None:
                return None
            task, body = row
            packet = json.loads(body)
            if now < packet["brief"]["asof"]:
                raise ValueError("claim precedes freeze")
            if now >= packet["deadline"]:
                db.execute("UPDATE tasks SET state='expired' WHERE id=?", (task,))
                return None
            if packet.get("confirmation_policy") == CONFIRMATION_POLICY:
                state = db.execute("SELECT clock,report FROM host_state WHERE id=1").fetchone()
                if (
                    state is None
                    or now - state[0] >= 2 * MINUTE
                    or json.loads(state[1]).get("pending_confirmation")
                    != packet["confirmation_event"]
                ):
                    return None
            if any(
                row["reason"]
                and ("management" not in packet or row["reason"] not in COST_ENTRY_BLOCKERS)
                for row in self.entry_inputs(db)[-1:]
            ):
                return None
            if (
                "management" not in packet
                and self.manifest.get("economic_required")
                and entry_block(
                    calendar_at(self.economic_inputs(db), now), now, (now // MINUTE + 1) * MINUTE
                )
            ):
                return None
            db.execute("UPDATE tasks SET state='claimed', claimed=? WHERE id=?", (now, task))
            return task, packet

    def _queue_management(self, db, bars, result, now):
        from .management import CONTRACT, paper_context

        required = [event for event in result["events"] if event["event"] == "management_required"]
        if not required:
            return
        if FIRST_PAPER_DAY in self.manifest:
            result["management_status"] = "first_paper_management_outside_grant"
            return
        result["management_status"] = "no_fresh_review"
        if (
            self._session is None
            or self._session.trade is None
            or self._session.trade.status != "open"
        ):
            return
        if db.execute("SELECT 1 FROM tasks WHERE state IN ('queued','claimed')").fetchone():
            result["management_status"] = "task_pending"
            return
        if db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] >= self.max_tasks:
            result["management_status"] = "host_budget_unavailable"
            return
        context = paper_context(self._session.trade)
        for event in required:
            wake = "manage:" + event["id"]
            if (
                now >= event["deadline"]
                or digest(event["context"]) != digest(context)
                or db.execute("SELECT 1 FROM tasks WHERE wake=?", (wake,)).fetchone()
            ):
                continue
            if any(
                not any(
                    bar.market == market
                    and bar.end - bar.start == MINUTE
                    and bar.known <= now
                    and 0 <= now - bar.end < 2 * MINUTE
                    for bar in bars
                )
                for market in XYZ
            ):
                result["management_status"] = "market_context_unavailable"
                return
            packet = {
                "brief": self._session.frozen(now),
                "teaching": self.teaching,
                "contract": CONTRACT,
                "wake": wake,
                "deadline": event["deadline"],
                "management": context,
                "management_event": event["id"],
                "management_trigger": event["provenance"],
            }
            if "release" in self.manifest:
                packet["version"] = self.manifest["release"]
            db.execute(
                "INSERT INTO tasks VALUES (?,?,?,'queued',NULL,NULL)",
                (digest(packet), wake, canonical(packet)),
            )
            result["management_status"] = "queued"
            return

    def receive(self, task, *, delivered, raw=None, failure=None, admission_failure=None):
        if (raw is None) == (failure is None) or type(delivered) is not int:
            raise ValueError("one explicit result and a delivery clock are required")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT packet, claimed, state FROM tasks WHERE id=?", (task,)
            ).fetchone()
            if row is None or row[2] != "claimed" or delivered < row[1]:
                raise ValueError("task is not awaiting delivery")
            last = db.execute("SELECT clock FROM host_state WHERE id=1").fetchone()
            if last and delivered <= last[0]:
                raise ValueError("delivery precedes or equals already processed report")
            packet = json.loads(row[0])
            envelope = decision_envelope(
                packet,
                engine=self.manifest.get("engine"),
                raw=raw,
                failure=failure,
                admission_failure=admission_failure,
                delivered=delivered,
            )
            db.execute(
                "UPDATE tasks SET state='received', envelope=? WHERE id=?",
                (canonical(envelope), task),
            )
            db.execute("CREATE TABLE IF NOT EXISTS receipts (task TEXT PRIMARY KEY, body TEXT)")
            db.execute(
                "INSERT INTO receipts VALUES (?, ?)",
                (
                    task,
                    canonical(
                        {
                            "raw": raw,
                            "failure": failure,
                            "delivered": delivered,
                            "admission_failure": admission_failure,
                        }
                    ),
                ),
            )

    def status(self):
        with closing(sqlite3.connect(self.path)) as db:
            report = db.execute("SELECT report FROM host_state WHERE id=1").fetchone()
            tasks = dict(db.execute("SELECT state, COUNT(*) FROM tasks GROUP BY state"))
        return {"paper": json.loads(report[0]) if report else None, "tasks": tasks}

    def claimed_task(self):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT id FROM tasks WHERE state='claimed'").fetchone()
        return row[0] if row else None

    def public_status(self):
        """Host-owned interpretation only; never expose frozen teaching or provider I/O."""
        from .management import paper_context

        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT envelope FROM tasks WHERE envelope IS NOT NULL AND json_type(envelope,'$.script') IS NOT NULL ORDER BY json_extract(envelope,'$.delivered') DESC LIMIT 1"
            ).fetchone()
        decision = json.loads(row[0])["script"] if row else None
        exposure = (
            paper_context(self._session.trade)
            if self._session is not None
            and self._session.trade is not None
            and self._session.trade.status in ("pending", "open", "unknown_path")
            else None
        )
        return json.loads(canonical({"decision": decision, "exposure": exposure}))

    def capture_from(self):
        """Overlap the most recent bar to detect revisions during incremental capture."""
        with closing(sqlite3.connect(self.path)) as db:
            ends = {market: None for market in XYZ}
            for (row,) in db.execute("SELECT body FROM observations"):
                bar = json.loads(row)
                if bar["end"] - bar["start"] != MINUTE:
                    continue
                ends[bar["market"]] = max(ends[bar["market"]] or 0, bar["end"])
        return min(ends.values()) - MINUTE if all(ends.values()) else None

    def _advance_scenarios(self, db, bars, quotes, decisions, now):
        from .scenario_engine import Session

        db.execute(
            "CREATE TABLE IF NOT EXISTS scenario_checkpoint (id INTEGER PRIMARY KEY, body TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS scenario_events (ordinal INTEGER UNIQUE NOT NULL, id TEXT PRIMARY KEY, body TEXT NOT NULL)"
        )
        economic = self.economic_inputs(db)
        manifest = self.manifest | {
            "quotes": quotes,
            "until": now,
            "economic_snapshots": economic,
            "entry_controls": self.entry_inputs(db),
        }
        try:
            if self._session is None:
                row = db.execute("SELECT body FROM scenario_checkpoint WHERE id=1").fetchone()
                if row:
                    wrapper = json.loads(row[0])
                    if wrapper["sha256"] != digest(wrapper["state"]):
                        raise ValueError("scenario checkpoint digest differs")
                    self._session, self._processed_decisions = Session.restore(
                        bars, manifest, wrapper["state"], decisions
                    )
                else:
                    self._session = Session(bars, manifest)
                    self._processed_decisions = 0
            session = self._session
            session.update(bars, quotes, economic, self.entry_inputs(db))
            for envelope in decisions[self._processed_decisions :]:
                session.receive(envelope, through=now)
                self._processed_decisions += 1
            result = session.report(now)
            for ordinal, event in enumerate(result["events"]):
                body = canonical(event)
                prior = db.execute(
                    "SELECT id,body FROM scenario_events WHERE ordinal=?", (ordinal,)
                ).fetchone()
                if prior is None:
                    db.execute(
                        "INSERT INTO scenario_events VALUES (?,?,?)", (ordinal, event["id"], body)
                    )
                elif prior != (event["id"], body):
                    raise ValueError("scenario journal prefix differs")
            state = session.checkpoint(decisions)
            db.execute(
                "INSERT OR REPLACE INTO scenario_checkpoint VALUES (1,?)",
                (canonical({"sha256": digest(state), "state": state}),),
            )
            return result
        except BaseException:
            self._session = None
            raise


def decision_envelope(packet, *, engine, raw, failure, admission_failure, delivered):
    """The same receipt validator serves durable delivery and recorded-answer patch checks."""
    envelope = {"asof": packet["brief"]["asof"], "delivered": delivered}
    if failure is not None:
        envelope["failure"] = str(failure)
    elif delivered >= packet["deadline"]:
        envelope["failure"] = "deadline_exceeded"
    elif "management" in packet:
        from .management import ManagementDecision, validate_decision

        try:
            decision = ManagementDecision.model_validate(raw)
            validate_decision(decision, packet, delivered)
        except ValueError:
            envelope["failure"] = "invalid_management_decision"
        else:
            envelope |= {
                "management": decision.model_dump(),
                "context": packet["management"],
                "deadline": packet["deadline"],
            }
            if admission_failure:
                envelope["admission_failure"] = str(admission_failure)
    else:
        try:
            script = Script.model_validate(raw)
            if (script.mode == "armed" or script.management) and engine != "scenario_v1":
                raise ValueError("conditional scripts require the scenario engine")
            if packet.get("wake") == AFTERNOON_REPLAN and script.mode == "approved":
                raise ValueError("afternoon replan requires an untriggered scenario or a wait")
            validate_entry_mode(script, packet["brief"], confirmation="confirmation" in packet)
            validate_frozen_script(script, packet["brief"], XYZ[0], delivered)
            if "confirmation" in packet:
                validate_confirmation(script, packet["confirmation"])
        except ValueError:
            envelope["failure"] = "invalid_decision"
        else:
            envelope["script"] = script.model_dump()
            if packet.get("wake") == AFTERNOON_REPLAN:
                envelope["replan_context"] = packet["replan_context"]
            if packet.get("confirmation_policy") == CONFIRMATION_POLICY:
                envelope["confirmation_event"] = packet["confirmation_event"]
            if admission_failure:
                envelope["admission_failure"] = str(admission_failure)
    return envelope


def validate_confirmation(script, expected):
    if script.mode == "no_trade":
        return
    original = Script.model_validate(expected)
    fields = (
        "direction",
        "entry",
        "stop",
        "targets",
        "expires",
        "invalidation",
        "break_even_after_first",
        "grade",
        "management",
    )
    if script.mode != "approved" or any(
        getattr(script, key) != getattr(original, key) for key in fields
    ):
        raise ValueError("confirmation changed the frozen conditional order")

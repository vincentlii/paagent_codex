"""Local research registration, sealed case delivery and process/outcome separation."""

import hashlib
import json
import sqlite3
from contextlib import closing, nullcontext
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .playbook_market import NY
from .playbook_paper import Contract, Script
from .replay_confirmation import POLICY as CONFIRMATION_POLICY
from .runner import canonical, digest, unblind_script, validate_frozen_script
from .scenarios import validate_entry_mode

HISTORICAL_SPLITS = {
    "development": (date(2023, 1, 1), date(2025, 1, 1)),
    "validation": (date(2025, 1, 1), date(2026, 1, 1)),
    "holdout": (date(2026, 1, 1), date(2026, 10, 1)),
}
PRIMARY_REPLAY_CASE = """json_type(cases.payload,'$.private_replay.management') IS NULL
                        AND json_type(cases.payload,'$.private_replay.confirmation') IS NULL
                        AND json_type(cases.payload,'$.private_replay.replan_context') IS NULL"""
SKIPPED_FOLLOWUPS = ("management_skipped", "confirmation_skipped", "replan_skipped")


def replay_followup(packet):
    private = packet.get("private_replay", {})
    if "replan_context" in private:
        return "replan"
    return next((role for role in ("management", "confirmation") if role in private), None)


class ReplayStudies:
    """Allocate immutable historical study paths beneath the one operator-owned root."""

    def __init__(self, root: Path, *, create=True):
        self.root = root.resolve()
        self.registry = self.root / "splits.sqlite"
        if not create:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.registry)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS releases ("
                "split TEXT NOT NULL, candidate TEXT NOT NULL, cohort TEXT NOT NULL, "
                "PRIMARY KEY(split,candidate))"
            )

    def _reserve(self, profile, split, *, authorize=False, existing_only=False):
        candidate = profile.get("profile_sha256")
        if (
            split not in HISTORICAL_SPLITS
            or profile.get("historical_split") != split
            or not isinstance(candidate, str)
            or len(candidate) != 64
            or any(c not in "0123456789abcdef" for c in candidate)
        ):
            raise ValueError("historical profile must bind a split and candidate digest")
        cohort = digest(profile)
        # Each candidate gets one validation cohort; the final exam is reserved once.
        key = "final" if split == "holdout" else candidate
        mode = "ro" if existing_only else "rw"
        with closing(sqlite3.connect(self.registry.as_uri() + f"?mode={mode}", uri=True)) as db, db:
            if not existing_only:
                db.execute("BEGIN IMMEDIATE")
            prior = db.execute(
                "SELECT cohort FROM releases WHERE split=? AND candidate=?", (split, key)
            ).fetchone()
            if prior is None:
                if existing_only:
                    raise ValueError("historical cohort is not registered")
                if split == "holdout" and not authorize:
                    raise ValueError("holdout release has not been authorized")
                db.execute("INSERT INTO releases VALUES (?, ?, ?)", (split, key, cohort))
            elif prior[0] != cohort:
                raise ValueError("historical split already reserved for a frozen cohort")
        return self.root / f"{split}-{cohort}.sqlite"

    def authorize_holdout(self, profile):
        Study.check_profile(profile)
        self._reserve(profile, "holdout", authorize=True)

    def open(self, profile, *, existing_only=False):
        Study.check_profile(profile)
        split = profile.get("historical_split")
        path = self._reserve(profile, split, existing_only=existing_only)
        return Study(path, profile, replay_split=split, initialize=not existing_only)


class Assessment(Contract):
    """An independent reviewer judges the original decision before seeing outcomes."""

    evidence: Literal["supported", "misread", "insufficient"]
    application: Literal["sound", "material_omission", "insufficient"]
    revision: Literal["appropriate", "inappropriate", "not_applicable", "insufficient"]
    rationale: str = Field(min_length=1, max_length=4000)


class Case(Contract):
    episode: str = Field(min_length=1, max_length=200)
    arm: Literal["development", "validation", "holdout", "forward"]
    market_basis: Literal["cme_history", "xyz_forward"]
    asof: int = Field(ge=0, strict=True)
    deadline: int = Field(gt=0, strict=True)
    snapshot: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def check_scope(self):
        if self.deadline <= self.asof:
            raise ValueError("case must have a future deadline")
        if (self.arm == "forward") != (self.market_basis == "xyz_forward"):
            raise ValueError("historical and forward sources require separate arms")
        return self


@dataclass(frozen=True)
class Teaching:
    text: str
    sha256: str

    @classmethod
    def read(cls, path: Path, expected: str):
        raw = path.read_bytes()
        actual = hashlib.sha256(raw).hexdigest()
        if actual != expected:
            raise ValueError("teaching version mismatch")
        text = raw.decode("utf-8")
        if not text.strip():
            raise ValueError("empty teaching")
        return cls(text, actual)


class Study:
    """Append-only first-attempt records for one explicitly assigned cohort."""

    @staticmethod
    def check_profile(profile):
        from .cli_transport import transport_for
        from .reasoning import effort_for

        required = ("model", "teaching_sha256", "data_sha256", "protocol", "profile_sha256")
        if any(not isinstance(profile.get(key), str) or not profile[key] for key in required):
            raise ValueError("incomplete research profile")
        effort_for(profile)
        transport_for(profile)

    def __init__(self, path: Path, profile: dict, *, replay_split=None, initialize=True):
        self.check_profile(profile)
        if profile.get("historical_split") != replay_split:
            raise ValueError("historical studies require the replay registry")
        self.path, self.replay_split = path, replay_split
        self.cohort = digest(profile)
        self.profile = json.loads(canonical(profile))
        if not initialize:
            with closing(self.connect(readonly=True)) as db:
                if db.execute("SELECT body FROM profile WHERE id=1").fetchone() != (
                    canonical(profile),
                ):
                    raise ValueError("research database belongs to a different profile")
            return
        with closing(self.connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS profile (id INTEGER PRIMARY KEY, body TEXT)")
            db.execute("INSERT OR IGNORE INTO profile VALUES (1, ?)", (canonical(profile),))
            if db.execute("SELECT body FROM profile WHERE id=1").fetchone()[0] != canonical(
                profile
            ):
                raise ValueError("research database belongs to a different profile")
            db.execute(
                """CREATE TABLE IF NOT EXISTS cases (
                    id TEXT PRIMARY KEY, episode TEXT NOT NULL, arm TEXT NOT NULL,
                    asof INTEGER NOT NULL, payload TEXT NOT NULL,
                    UNIQUE(episode, asof)
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS records (
                    case_id TEXT REFERENCES cases(id), stage TEXT NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(case_id, stage)
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS replay_reports (
                    episode TEXT PRIMARY KEY, payload TEXT NOT NULL
                )"""
            )
            if replay_split is not None:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS baseline_panel (id INTEGER PRIMARY KEY, body TEXT NOT NULL)"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS baseline_templates (case_id TEXT PRIMARY KEY REFERENCES cases(id), body TEXT NOT NULL)"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS baseline_reports (episode TEXT PRIMARY KEY, body TEXT NOT NULL)"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS diagnostic_plan (id INTEGER PRIMARY KEY, sha TEXT NOT NULL, body TEXT NOT NULL)"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS diagnostic_calls (case_id TEXT NOT NULL REFERENCES cases(id), role TEXT NOT NULL, batch TEXT NOT NULL, started INTEGER, request_sha TEXT, reserved_tokens INTEGER NOT NULL, finished INTEGER, receipt TEXT, PRIMARY KEY(case_id,role))"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS diagnostic_rounds (case_id TEXT NOT NULL, role TEXT NOT NULL, ordinal INTEGER NOT NULL, stage TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(case_id,role,ordinal,stage))"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS diagnostic_findings (id TEXT PRIMARY KEY, body TEXT NOT NULL)"
                )
                db.execute("""CREATE TABLE IF NOT EXISTS replay_model_batches (
                    id TEXT PRIMARY KEY, sha TEXT NOT NULL, stopped TEXT
                )""")
                db.execute("""CREATE TABLE IF NOT EXISTS replay_model_calls (
                    case_id TEXT PRIMARY KEY REFERENCES cases(id),
                    batch TEXT NOT NULL REFERENCES replay_model_batches(id),
                    started INTEGER NOT NULL, request_sha TEXT NOT NULL,
                    reserved_tokens INTEGER NOT NULL,
                    finished INTEGER, receipt TEXT
                )""")
                db.execute("""CREATE TABLE IF NOT EXISTS replay_model_rounds (
                    case_id TEXT NOT NULL REFERENCES cases(id), ordinal INTEGER NOT NULL,
                    stage TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(case_id,ordinal,stage)
                )""")

    def connect(self, *, readonly=False):
        db = (
            sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
            if readonly
            else sqlite3.connect(self.path)
        )
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def register(self, case: Case, brief: dict, teaching: Teaching, contract: str):
        if self.replay_split is not None:
            raise ValueError("historical cases must be generated from the verified replay source")
        return self._register(case, brief, teaching, contract)

    def _register(
        self,
        case: Case,
        brief: dict,
        teaching: Teaching,
        contract: str,
        *,
        private=None,
        terminal_failure=None,
    ):
        if self.replay_split is None:
            if case.arm != "forward":
                raise ValueError("historical cases require a reserved replay split")
        else:
            day = datetime.fromtimestamp(case.asof / 1000, NY).date()
            start, end = HISTORICAL_SPLITS[self.replay_split]
            if (
                case.arm != self.replay_split
                or not start <= day < end
                or set(brief.get("markets", ())) != {"CME:NQ", "CME:ES"}
                or type(brief.get("asof")) is not int
                or not 0 <= brief["asof"] < 7 * 24 * 60 * 60 * 1000
                or brief.get("weekday") != day.weekday()
            ):
                raise ValueError("case is outside the reserved historical split or unblinded")
        body = {key: value for key, value in brief.items() if key != "snapshot"}
        if (
            case.snapshot != brief.get("snapshot")
            or case.snapshot != digest(body)
            or (case.arm == "forward" and brief.get("asof") != case.asof)
            or teaching.sha256 != self.profile["teaching_sha256"]
            or hashlib.sha256(teaching.text.encode()).hexdigest() != teaching.sha256
            or not contract.strip()
        ):
            raise ValueError("unbound brief or teaching")
        case_id = self.case_identity(case)
        packet = {
            "case": case.model_dump(),
            "cohort": self.cohort,
            "brief": brief,
            "teaching": teaching.text,
            "contract": contract,
        }
        if private is not None:
            packet["private_replay"] = private
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if (
                self.replay_split is not None
                and db.execute(
                    "SELECT 1 FROM cases WHERE asof=? AND id<>?", (case.asof, case_id)
                ).fetchone()
            ):
                raise ValueError("historical decision clock is already registered")
            prior = db.execute(
                "SELECT DISTINCT arm FROM cases WHERE episode=?", (case.episode,)
            ).fetchall()
            if prior and prior != [(case.arm,)]:
                raise ValueError("episode crosses research splits")
            existing = db.execute("SELECT payload FROM cases WHERE id=?", (case_id,)).fetchone()
            serialized = canonical(packet)
            if existing is not None and existing[0] != serialized:
                raise ValueError("frozen task differs")
            if existing is None:
                if (
                    replay_followup(packet) == "replan"
                    and db.execute(
                        "SELECT 1 FROM replay_reports WHERE episode=?", (case.episode,)
                    ).fetchone()
                ):
                    raise ValueError("cannot add an afternoon replan after outcome revelation")
                if (
                    replay_followup(packet) == "replan"
                    and db.execute(
                        """SELECT 1 FROM cases WHERE episode=?
                       AND json_type(payload,'$.private_replay.replan_context') IS NOT NULL""",
                        (case.episode,),
                    ).fetchone()
                ):
                    raise ValueError("episode already owns an afternoon replan")
                if replay_followup(packet) == "confirmation":
                    if db.execute(
                        "SELECT 1 FROM replay_reports WHERE episode=?", (case.episode,)
                    ).fetchone():
                        raise ValueError(
                            "cannot add confirmation after revealing an immutable outcome"
                        )
                    if db.execute(
                        """SELECT 1 FROM cases WHERE episode=?
                           AND json_extract(payload,'$.private_replay.confirmation_event')=?""",
                        (case.episode, private["confirmation_event"]),
                    ).fetchone():
                        raise ValueError("the trigger already owns its unique confirmation case")
                db.execute(
                    "INSERT INTO cases VALUES (?, ?, ?, ?, ?)",
                    (case_id, case.episode, case.arm, case.asof, serialized),
                )
            if terminal_failure is not None:
                delivered, failure = terminal_failure
                self._record_attempt(
                    db, case_id, packet, delivered=delivered, raw=None, failure=failure
                )
        return case_id

    def case_identity(self, case: Case):
        return digest({"cohort": self.cohort, "case": case.model_dump()})

    def packet(self, case_id):
        with closing(self.connect()) as db:
            packet = self._packet(db, case_id)
        return self.model_packet(packet)

    @staticmethod
    def model_packet(packet):
        case = packet["case"]
        result = {
            "brief": packet["brief"],
            "teaching": packet["teaching"],
            "contract": packet["contract"],
            "decision_window_ms": case["deadline"] - case["asof"],
        }
        if "execution_context" in packet.get("private_replay", {}):
            result["execution_context"] = packet["private_replay"]["execution_context"]
        for key in (
            "management",
            "management_trigger",
            "confirmation",
            "confirmation_trigger",
            "replan_context",
            "replan_history",
        ):
            if key in packet.get("private_replay", {}):
                result[key] = packet["private_replay"][key]
        if "confirmation" in result:
            result["confirmation_deadline"] = (
                case["deadline"] - packet["private_replay"]["blind"]["clock_origin"]
            )
        return result

    @staticmethod
    def _packet(db, case_id):
        row = db.execute("SELECT payload FROM cases WHERE id=?", (case_id,)).fetchone()
        if row is None:
            raise ValueError("unregistered case")
        return json.loads(row[0])

    def replay_order_block(self, db, packet):
        private = packet.get("private_replay", {})
        if private.get("confirmation_policy") != CONFIRMATION_POLICY and not private.get(
            "afternoon_replan_policy"
        ):
            return None
        case = packet["case"]
        prior = db.execute(
            """SELECT c.episode FROM cases AS c
               WHERE c.episode<>? AND c.asof<?
               AND NOT EXISTS (SELECT 1 FROM replay_reports r WHERE r.episode=c.episode)
               GROUP BY c.episode ORDER BY MIN(c.asof) LIMIT 1""",
            (case["episode"], case["asof"]),
        ).fetchone()
        if prior:
            return {"state": "prior_replay_episode_required", "episode": prior[0]}
        earlier = db.execute(
            """SELECT c.id,c.payload FROM cases AS c WHERE c.episode=? AND c.asof<?
               AND NOT EXISTS (SELECT 1 FROM records r WHERE r.case_id=c.id AND r.stage='attempt')
               ORDER BY c.asof LIMIT 1""",
            (case["episode"], case["asof"]),
        ).fetchone()
        if earlier:
            role = replay_followup(json.loads(earlier[1])) or "analysis"
            return {"state": f"prior_{role}_attempt_required", "case_id": earlier[0]}
        return None

    def record_attempt(self, case_id, *, delivered, raw=None, failure=None, source=None):
        with closing(self.connect(readonly=True)) as db:
            packet = self._packet(db, case_id)
            case = packet["case"]
            new_case = not db.execute(
                "SELECT 1 FROM records WHERE case_id=? AND stage='attempt'", (case_id,)
            ).fetchone()
            require_source = (
                new_case
                and packet.get("private_replay", {}).get("confirmation_policy")
                == CONFIRMATION_POLICY
                and not replay_followup(packet)
                and db.execute(
                    f"""SELECT 1 FROM cases WHERE episode=? AND asof<? AND {PRIMARY_REPLAY_CASE}""",
                    (case["episode"], case["asof"]),
                ).fetchone()
            )
        if require_source and source is None:
            raise ValueError(
                "the replay frontier requires the frozen source before a later primary attempt"
            )
        if new_case and source is not None:
            if source.study.cohort != self.cohort or source.episode != case["episode"]:
                raise ValueError("attempt source differs from its frozen replay cohort")
            state = source.next_management(source._teaching())
            while state["state"] in SKIPPED_FOLLOWUPS:
                state = source.next_management(source._teaching())
            if state.get("case_id") != case_id:
                raise ValueError(
                    "attempt is outside the current replay frontier: " + state["state"]
                )
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if (
                self.replay_split is not None
                and db.execute(
                    "SELECT 1 FROM replay_model_calls WHERE case_id=?", (case_id,)
                ).fetchone()
            ):
                raise ValueError("the managed model call owns the original attempt")
            packet = self._packet(db, case_id)
            if new_case and (block := self.replay_order_block(db, packet)):
                raise ValueError(
                    "attempt is outside the current replay frontier: " + block["state"]
                )
            self._record_attempt(db, case_id, packet, delivered=delivered, raw=raw, failure=failure)

    def _record_attempt(
        self, db, case_id, packet, *, delivered, raw, failure, admission_failure=None
    ):
        if type(delivered) is not int or (raw is None) == (failure is None):
            raise ValueError("one attempt outcome and an explicit delivery clock are required")
        case, frozen = packet["case"], packet["brief"]
        if delivered < case["asof"]:
            raise ValueError("delivery precedes snapshot")
        status = "technical_failure"
        if raw is not None:
            if delivered >= case["deadline"]:
                status = "late"
            elif admission_failure:
                status = "admission_stopped"
            else:
                try:
                    primary = "xyz:XYZ100" if case["arm"] == "forward" else "CME:NQ"
                    private = packet.get("private_replay", {})
                    decision_clock = frozen["asof"] + delivered - case["asof"]
                    if "confirmation" in private:
                        decision_clock = delivered - private["blind"]["clock_origin"]
                    if "management" in private:
                        from .management import ManagementDecision, validate_decision
                        from .replay_management import unblind_management

                        decision = ManagementDecision.model_validate(raw)
                        validate_decision(
                            decision,
                            {
                                "brief": frozen,
                                "management": private["management"],
                                "deadline": frozen["asof"] + case["deadline"] - case["asof"],
                            },
                            decision_clock,
                        )
                        projected = unblind_management(
                            raw,
                            private["brief"],
                            private["blind"],
                            private["original_management"],
                            primary,
                        )
                        validate_decision(
                            projected,
                            {
                                "brief": private["brief"],
                                "management": private["original_management"],
                                "deadline": case["deadline"],
                            },
                            delivered,
                        )
                    else:
                        decision = Script.model_validate(raw)
                        if "replan_context" in private and decision.mode == "approved":
                            raise ValueError("afternoon replan cannot directly approve an order")
                        validate_entry_mode(
                            decision, frozen, confirmation="confirmation" in private
                        )
                        validate_frozen_script(decision, frozen, primary, decision_clock)
                        if private:
                            projected = unblind_script(
                                raw, private["brief"], private["blind"], primary
                            )
                            validate_frozen_script(projected, private["brief"], primary, delivered)
                        if "confirmation" in private:
                            from .host import validate_confirmation
                            from .replay_confirmation import verify_confirmation

                            verify_confirmation(packet)
                            validate_confirmation(
                                projected, private["original_confirmation"]["expected"]
                            )
                except ValueError:
                    status = "invalid_decision"
                else:
                    status = "timely_decision"
        attempt = {
            "delivered": delivered,
            "raw": raw,
            "failure": failure,
            "status": status,
            "eligible_for_review": status == "timely_decision",
        }
        if admission_failure:
            attempt["admission_failure"] = admission_failure
        self._record(db, case_id, "attempt", attempt)
        return status

    def decisions(self, episode, *, db=None):
        """Export first attempts through the normal Paper/replay input seam."""
        with closing(self.connect(readonly=True)) if db is None else nullcontext(db) as connection:
            rows = connection.execute(
                "SELECT cases.asof, cases.payload, records.payload FROM cases JOIN records "
                "ON cases.id=records.case_id WHERE episode=? AND stage='attempt' "
                "ORDER BY cases.asof",
                (episode,),
            ).fetchall()
        result = []
        for asof, packet, payload in rows:
            attempt = json.loads(payload)
            frozen_packet = json.loads(packet)
            private = frozen_packet.get("private_replay", {})
            if private.get("confirmation_not_dispatched") or private.get("replan_not_dispatched"):
                # An audit receipt without a dispatched call is not an engine input.
                # It can share its wall clock with the next scheduled case.
                continue
            envelope = {"asof": asof, "delivered": attempt["delivered"]}
            if attempt["eligible_for_review"]:
                if "management" in private:
                    from .replay_management import unblind_management

                    decision = unblind_management(
                        attempt["raw"],
                        private["brief"],
                        private["blind"],
                        private["original_management"],
                        "CME:NQ",
                    )
                    envelope |= {
                        "management": decision.model_dump(),
                        "context": private["original_management"],
                        "deadline": frozen_packet["case"]["deadline"],
                    }
                else:
                    if "confirmation" in private:
                        envelope["asof"] = private["brief"]["asof"]
                        envelope["confirmation_event"] = private["confirmation_event"]
                    envelope["script"] = attempt["raw"]
                    if "replan_context" in private:
                        envelope["replan_context"] = private["replan_context"]
            else:
                envelope["failure"] = attempt["status"]
                if self.replay_split is not None:
                    # Keep the true receipt in the ledger. A failed slot cannot
                    # advance the simulated day past its reserved interval.
                    deadline = frozen_packet["case"]["deadline"]
                    envelope["delivered"] = min(attempt["delivered"], deadline - 1)
            result.append(envelope)
        return sorted(result, key=lambda envelope: envelope["delivered"])

    @staticmethod
    def _record(db, case_id, stage, payload):
        encoded = canonical(payload)
        row = db.execute(
            "SELECT payload FROM records WHERE case_id=? AND stage=?", (case_id, stage)
        ).fetchone()
        if row is None:
            db.execute("INSERT INTO records VALUES (?, ?, ?)", (case_id, stage, encoded))
        elif row[0] != encoded:
            raise ValueError("immutable research record already exists")

    def review(self, case_id, assessment: Assessment):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if (
                self.replay_split is not None
                and db.execute(
                    "SELECT 1 FROM sqlite_schema WHERE name='process_review_calls'"
                ).fetchone()
                and db.execute(
                    "SELECT 1 FROM process_review_calls WHERE case_id=? AND finished IS NULL",
                    (case_id,),
                ).fetchone()
            ):
                raise ValueError("the managed model call owns this process review")
            row = db.execute(
                "SELECT payload FROM records WHERE case_id=? AND stage='attempt'", (case_id,)
            ).fetchone()
            if row is None or not json.loads(row[0])["eligible_for_review"]:
                raise ValueError("no timely first decision to review")
            if (
                self.replay_split is not None
                and db.execute(
                    """SELECT 1 FROM cases c JOIN replay_reports r ON r.episode=c.episode
                   WHERE c.id=? AND NOT EXISTS (
                       SELECT 1 FROM records WHERE case_id=c.id AND stage='process'
                   )""",
                    (case_id,),
                ).fetchone()
            ):
                raise ValueError("process assessment must precede outcome revelation")
            self._record(db, case_id, "process", assessment.model_dump())

    def review_packet(self, case_id):
        with closing(self.connect(readonly=True)) as db:
            packet = self._packet(db, case_id)
            row = db.execute(
                "SELECT payload FROM records WHERE case_id=? AND stage='attempt'", (case_id,)
            ).fetchone()
        if row is None or not (attempt := json.loads(row[0]))["eligible_for_review"]:
            raise ValueError("no timely first decision to review")
        return self.model_packet(packet) | {
            "first_decision": attempt["raw"],
            "delivery_elapsed_ms": attempt["delivered"] - packet["case"]["asof"],
        }

    def record_outcome(self, case_id, outcome):
        if self.replay_split is not None:
            raise ValueError("historical results must come from the verified replay engine")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT payload FROM records WHERE case_id=? AND stage='process'", (case_id,)
            ).fetchone()
            if row is None:
                raise ValueError("freeze the process assessment before revealing results")
            self._record(db, case_id, "outcome", outcome)

    def _assert_replay_ready(self, db, episode, case_ids=None):
        if self.replay_split is not None:
            from .diagnostic_gate import diagnostic_status
            from .research_calls import unresolved

            if unresolved(db):
                raise ValueError(
                    "unresolved model or process review calls prevent outcome revelation"
                )
            if (
                db.execute("SELECT 1 FROM sqlite_schema WHERE name='diagnostic_calls'").fetchone()
                and db.execute("SELECT 1 FROM diagnostic_calls WHERE receipt IS NULL").fetchone()
            ):
                raise ValueError(
                    "finish or explicitly stop the preregistered diagnostics before revealing outcomes"
                )
            diagnostics = diagnostic_status(db, self.cohort)
            if diagnostics["registered"] and not diagnostics["finalized"]:
                raise ValueError("diagnostic final report required before revealing outcomes")
        rows = db.execute(
            """SELECT cases.id, attempt.payload, process.payload, cases.payload FROM cases
               LEFT JOIN records AS attempt ON cases.id=attempt.case_id AND attempt.stage='attempt'
               LEFT JOIN records AS process ON cases.id=process.case_id AND process.stage='process'
               WHERE episode=? ORDER BY asof""",
            (episode,),
        ).fetchall()
        primary_ids = [row[0] for row in rows if replay_followup(json.loads(row[3])) is None]
        if (
            not primary_ids
            or (case_ids is not None and primary_ids != list(case_ids))
            or any(
                attempt is None or (json.loads(attempt)["eligible_for_review"] and process is None)
                for _, attempt, process, _packet in rows
            )
        ):
            raise ValueError("freeze all first attempts and eligible process reviews before replay")

    def replay_ready(self, episode, case_ids):
        with closing(self.connect(readonly=True)) as db:
            db.execute("BEGIN")
            self._assert_replay_ready(db, episode, case_ids)
            return self.decisions(episode, db=db)

    def publish_replay(self, episode, outcome):
        encoded = canonical(outcome)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT payload FROM replay_reports WHERE episode=?", (episode,)
            ).fetchone()
            if row is None:
                self._assert_replay_ready(db, episode)
                db.execute("INSERT INTO replay_reports VALUES (?, ?)", (episode, encoded))
            elif row[0] != encoded:
                raise ValueError("immutable historical outcome already exists")

    def coverage(self):
        with closing(self.connect()) as db:
            result = dict(
                db.execute(
                    """SELECT arm || ':' || COALESCE(stage, 'unattempted'), COUNT(*)
                   FROM cases LEFT JOIN records ON cases.id=records.case_id
                   GROUP BY arm, stage"""
                ).fetchall()
            )
            for arm, payload in db.execute(
                "SELECT cases.arm, records.payload FROM cases JOIN records "
                "ON cases.id=records.case_id WHERE stage='attempt'"
            ):
                key = arm + ":" + json.loads(payload)["status"]
                result[key] = result.get(key, 0) + 1
            if (
                self.replay_split is not None
                and db.execute(
                    "SELECT 1 FROM sqlite_schema WHERE name='diagnostic_findings'"
                ).fetchone()
            ):
                result["diagnostic:blinding_rejected"] = sum(
                    json.loads(row[0])["blinding_rejected"]
                    for row in db.execute("SELECT body FROM diagnostic_findings")
                )
                result["diagnostic:unfinished"] = db.execute(
                    "SELECT COUNT(*) FROM diagnostic_calls WHERE receipt IS NULL"
                ).fetchone()[0]
            if self.replay_split is not None:
                result[self.replay_split + ":unresolved_provider"] = db.execute(
                    "SELECT COUNT(*) FROM replay_model_calls WHERE finished IS NULL"
                ).fetchone()[0]
            return result

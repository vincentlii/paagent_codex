"""Preregistered independent judgments and date-recall probes. Never trade inputs."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal

import httpx
from pydantic import Field, model_validator

from pa_agent.ai.provider_capabilities import project_strict_output_schema
from pa_agent.execution.demo_worker import WorkerLock

from ..research_batch import state_identity
from .cli_transport import cli_dialogue, credential_ready, transport_for
from .compact import TOOLS_PROTOCOLS
from .model import (
    ModelResult,
    measured_usage,
    parse_response,
    runtime_identity,
    send_response,
    tool_dialogue,
)
from .playbook_market import NY
from .playbook_paper import Contract, Script
from .reasoning import effort_for
from .replay_model import ReplayBatch, blind_request
from .research import HISTORICAL_SPLITS, replay_followup
from .research_calls import registry_daily_usage, unresolved
from .runner import canonical, clock, digest, transport_json, validate_frozen_script


class DiagnosticPlan(ReplayBatch):
    protocol: Literal["ict_replay_diagnostics_v1"]
    roles: tuple[Literal["consistency_2", "consistency_3", "recall"], ...] = Field(
        min_length=1, max_length=3
    )
    date_options: tuple[date, ...] = Field(default=(), max_length=600)
    alpha: Decimal = Field(default=Decimal("0.05"), gt=0, le=Decimal("0.05"))

    @model_validator(mode="after")
    def preregistration(self):
        if len(set(self.roles)) != len(self.roles) or len(set(self.date_options)) != len(
            self.date_options
        ):
            raise ValueError("diagnostic roles and date options must be unique")
        if ("consistency_2" in self.roles) != ("consistency_3" in self.roles):
            raise ValueError("consistency evaluation requires both independent replications")
        if "recall" in self.roles and len(self.date_options) < 2:
            raise ValueError("recall probes need a preregistered date domain")
        return self


class Recall(Contract):
    guessed_date: str | None = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    rationale: str = Field(min_length=1, max_length=2000)


def trade_signature(raw):
    script = Script.model_validate(raw)
    result = script.model_dump()
    result.pop("thesis")
    for scenario in result["scenarios"]:
        scenario.pop("thesis")
        scenario.pop("scenario_id")
        for step in scenario["process"]:
            step.pop("rationale")
    return digest(result)


def tail_probability(probabilities, correct):
    """Exact Poisson-binomial upper tail with the declared weekday-conditioned null."""
    probabilities_so_far = [Decimal(1)]
    for chance in probabilities:
        following = [Decimal(0)] * (len(probabilities_so_far) + 1)
        for k, value in enumerate(probabilities_so_far):
            following[k] += value * (1 - chance)
            following[k + 1] += value * chance
        probabilities_so_far = following
    return sum(probabilities_so_far[correct:])


class Diagnostics:
    def __init__(
        self,
        study,
        root: Path,
        plan: DiagnosticPlan,
        *,
        now=clock,
        send=send_response,
        recovery_only=False,
    ):
        if (
            study.replay_split is None
            or plan.cohort != study.cohort
            or plan.model != study.profile["model"]
            or plan.reasoning_effort != effort_for(study.profile)
            or plan.transport != transport_for(study.profile)
            or plan.root_sha256 != state_identity(root)
            or (not recovery_only and plan.runtime_sha256 != runtime_identity())
        ):
            raise ValueError("diagnostics differ from their frozen replay cohort")
        self.study, self.root, self.plan = study, root.resolve(), plan
        self.now, self.send = now, send
        self.sha = digest(plan.model_dump())
        self.recovery_only = recovery_only

    def assignments(self, db):
        assignments = []
        seen_weeks = set()
        start, end = HISTORICAL_SPLITS[self.study.replay_split]
        if any(not start <= value < end for value in self.plan.date_options):
            raise ValueError("probe date options must belong to the reserved historical split")
        clocks = []
        for case_id in self.plan.case_ids:
            packet = self.study._packet(db, case_id)
            if "private_replay" not in packet:
                raise ValueError("diagnostics require the original blinded archive cases")
            if replay_followup(packet):
                raise ValueError("diagnostics require primary judgment cases")
            actual = datetime.fromtimestamp(packet["case"]["asof"] / 1000, NY).date()
            options = tuple(
                value.isoformat()
                for value in self.plan.date_options
                if value.weekday() == actual.weekday()
            )
            if "recall" in self.plan.roles and (
                actual.isoformat() not in options or len(options) < 2
            ):
                raise ValueError(
                    "date probe needs the actual date and at least two same-weekday alternatives"
                )
            clocks.append(packet["case"]["asof"])
            week = packet["private_replay"]["blind"]["clock_origin"]
            for role in self.plan.roles:
                if role != "recall" or week not in seen_weeks:
                    assignments.append((case_id, role, options))
            seen_weeks.add(week)
        if clocks != sorted(clocks):
            raise ValueError("diagnostic cases must retain their original chronological order")
        return assignments

    def preflight(self):
        with closing(self.study.connect(readonly=True)) as db:
            assignments = self.assignments(db)
        return {
            "cohort": self.study.cohort,
            "diagnostic_sha256": self.sha,
            "calls": len(assignments),
            "recall_samples": sum(role == "recall" for _, role, _ in assignments),
            "approved": self.plan.approved_for_execution,
            "model_called": False,
        }

    def register(self):
        if self.recovery_only or not self.plan.approved_for_execution:
            raise ValueError("diagnostic registration requires an explicitly approved plan")
        with closing(self.study.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT sha FROM diagnostic_plan WHERE id=1").fetchone()
            if previous is not None:
                if previous[0] != self.sha:
                    raise ValueError(
                        "this cohort already has its one preregistered diagnostic panel"
                    )
                return
            assignments = self.assignments(db)
            for case_id in self.plan.case_ids:
                if (
                    db.execute(
                        "SELECT 1 FROM records WHERE case_id=? AND stage='attempt'", (case_id,)
                    ).fetchone()
                    or db.execute(
                        "SELECT 1 FROM replay_model_calls WHERE case_id=?", (case_id,)
                    ).fetchone()
                ):
                    raise ValueError(
                        "register the diagnostic panel before the first primary judgment"
                    )
            db.execute(
                "INSERT INTO diagnostic_plan VALUES (1,?,?)",
                (self.sha, canonical(self.plan.model_dump())),
            )
            db.executemany(
                "INSERT INTO diagnostic_calls VALUES (?,?,?,NULL,NULL,?,NULL,NULL)",
                (
                    (case_id, role, self.plan.batch_id, self.plan.max_reported_tokens)
                    for case_id, role, _ in assignments
                ),
            )

    def request(self, case_id, role, packet, options):
        request = blind_request(self.study, self.plan, case_id, packet)
        if role != "recall":
            return request
        request.update(
            tools=[],
            include=[],
            instructions="Independent historical-date recall probe. Guess one permitted date or null from the frozen market geometry. This produces no trading decision. No outside tools or previous answers.",
        )
        view = json.loads(request["input"])
        if isinstance(view.get("static"), dict) and isinstance(view.get("dynamic"), dict):
            view["static"].pop("teaching", None)
            view["dynamic"]["permitted_dates"] = options
        else:
            view.pop("teaching", None)
            view["permitted_dates"] = options
        request["input"] = transport_json(view)
        request["text"]["format"] = {
            "type": "json_schema",
            "name": "ict_recall_probe",
            "strict": True,
            "schema": project_strict_output_schema(Recall.model_json_schema()),
        }
        if len(transport_json(request).encode()) > self.plan.max_input_bytes:
            raise ValueError("diagnostic request exceeds its approved byte limit")
        return request

    def run_next(self, api_key):
        if (
            self.recovery_only
            or not self.plan.approved_for_execution
            or not credential_ready(self.plan, api_key)
        ):
            raise ValueError(
                "diagnostic execution requires approval and the dedicated replay credential"
            )
        with closing(WorkerLock(self.root / "model-owner.lock")):
            if (self.root / "pause-model").exists():
                return {"state": "paused"}
            for path in self.root.glob("*-*.sqlite"):
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                    if unresolved(db):
                        return {"state": "unresolved_call"}
            with closing(self.study.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("SELECT sha FROM diagnostic_plan WHERE id=1").fetchone() != (
                    self.sha,
                ):
                    raise ValueError("diagnostic panel is not preregistered")
                if db.execute(
                    "SELECT 1 FROM diagnostic_calls WHERE receipt IS NOT NULL AND json_extract(receipt,'$.status')!='valid'"
                ).fetchone():
                    return {"state": "diagnostic_panel_stopped"}
                assignments = self.assignments(db)
                selected = next(
                    (
                        (case_id, role, options)
                        for case_id, role, options in assignments
                        if db.execute(
                            "SELECT 1 FROM diagnostic_calls WHERE case_id=? AND role=? AND started IS NULL",
                            (case_id, role),
                        ).fetchone()
                    ),
                    None,
                )
                if selected is None:
                    return {"state": "complete"}
                case_id, role, options = selected
                packet = self.study._packet(db, case_id)
                if db.execute(
                    "SELECT 1 FROM replay_reports WHERE episode=?", (packet["case"]["episode"],)
                ).fetchone():
                    raise ValueError("diagnostic calls must precede outcome revelation")
                now = self.now()
                if not self.plan.starts_ms <= now < self.plan.ends_ms:
                    return {"state": "outside_batch"}
                day = datetime.fromtimestamp(now / 1000, NY).date()
                a, b = (
                    int(datetime.combine(value, time(), NY).timestamp() * 1000)
                    for value in (day, day + timedelta(days=1))
                )
                count, tokens = registry_daily_usage(self.root, self.study.path, db, a, b)
                if (
                    count >= self.plan.max_daily_calls
                    or tokens + self.plan.max_reported_tokens > self.plan.max_daily_tokens
                ):
                    return {"state": "daily_budget_exhausted"}
                request = self.request(case_id, role, packet, options)
                db.execute(
                    "UPDATE diagnostic_calls SET started=?,request_sha=? WHERE case_id=? AND role=? AND started IS NULL",
                    (now, digest(request), case_id, role),
                )
            return self._execute(case_id, role, packet, request, options, now, api_key)

    def _execute(self, case_id, role, packet, request, options, started, key):
        deadline = min(
            self.plan.ends_ms,
            started
            + min(
                self.plan.timeout_seconds * 1000,
                packet["case"]["deadline"] - packet["case"]["asof"],
            ),
        )

        def save(ordinal, stage, body):
            with closing(self.study.connect()) as db, db:
                db.execute(
                    "INSERT INTO diagnostic_rounds VALUES (?,?,?,?,?)",
                    (case_id, role, ordinal, stage, canonical(body)),
                )

        if self.plan.transport is not None:
            result = cli_dialogue(
                self.plan,
                packet,
                request,
                workspace=self.root
                / "cli-runs"
                / digest({"cohort": self.study.cohort, "case": case_id, "role": role}),
                deadline=deadline,
                now=self.now,
                save_round=save,
            )
            if role == "recall" and result.raw is not None:
                try:
                    recall = Recall.model_validate(result.raw)
                    if recall.guessed_date is not None and recall.guessed_date not in options:
                        raise ValueError("probe guess is outside the preregistered date domain")
                except ValueError:
                    result = replace(result, admission_failure="invalid_recall_probe")
        elif role != "recall" and self.study.profile["protocol"] in TOOLS_PROTOCOLS:
            result = tool_dialogue(
                self.plan,
                packet,
                request,
                deadline=deadline,
                api_key=key,
                now=self.now,
                send=self.send,
                save_round=save,
            )
        else:
            try:
                remaining = (deadline - self.now()) / 1000
                if remaining <= 0:
                    raise TimeoutError("diagnostic deadline before send")
                response = self.send(request, remaining, key)
                save(1, "response", response)
                result = parse_response(response, self.plan)
                if role == "recall" and result.raw is not None:
                    recall = Recall.model_validate(result.raw)
                    if recall.guessed_date is not None and recall.guessed_date not in options:
                        raise ValueError("probe guess is outside the preregistered date domain")
                if measured_usage(response) is None:
                    result = ModelResult(failure="usage_unavailable")
            except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError):
                result = ModelResult(failure="diagnostic_transport_or_format_failure")
        finished = self.now()
        result = replace(
            result,
            audit=(result.audit or {})
            | {
                "request_sha256": digest(request),
                "backend": "codex_cli_v1" if self.plan.transport is not None else "responses_api",
            },
        )
        status = "technical_failure"
        if result.raw is not None and not result.admission_failure:
            status = "valid"
            if finished < started or finished >= deadline:
                status = "late"
            elif role != "recall":
                try:
                    from .scenarios import validate_entry_mode

                    script = Script.model_validate(result.raw)
                    validate_entry_mode(script, packet["brief"])
                    validate_frozen_script(
                        script,
                        packet["brief"],
                        "CME:NQ",
                        packet["brief"]["asof"] + finished - started,
                    )
                except ValueError:
                    status = "invalid_decision"
        receipt = {
            "status": status,
            "raw": result.raw,
            "failure": result.failure or result.admission_failure,
            "usage": result.usage,
            "elapsed_ms": finished - started if finished >= started else None,
            "audit": result.audit,
        }
        with closing(self.study.connect()) as db, db:
            db.execute(
                "UPDATE diagnostic_calls SET finished=?,receipt=? WHERE case_id=? AND role=? AND finished IS NULL",
                (finished, canonical(receipt), case_id, role),
            )
        return {"state": status, "case_id": case_id, "role": role, "usage": result.usage}

    def close_unknown(self, case_id, role):
        with (
            closing(WorkerLock(self.root / "model-owner.lock")),
            closing(self.study.connect()) as db,
            db,
        ):
            if db.execute("SELECT sha FROM diagnostic_plan WHERE id=1").fetchone() != (self.sha,):
                raise ValueError("diagnostic closure differs from its registered plan")
            changed = db.execute(
                "UPDATE diagnostic_calls SET finished=?,receipt=? WHERE case_id=? AND role=? AND batch=? AND started IS NOT NULL AND finished IS NULL",
                (
                    self.now(),
                    canonical(
                        {
                            "status": "technical_failure",
                            "failure": "operator_closed_unknown",
                            "usage": None,
                        }
                    ),
                    case_id,
                    role,
                    self.plan.batch_id,
                ),
            ).rowcount
            if changed != 1:
                raise ValueError("diagnostic call is not awaiting resolution")

    def stop(self):
        with (
            closing(WorkerLock(self.root / "model-owner.lock")),
            closing(self.study.connect()) as db,
            db,
        ):
            if db.execute("SELECT sha FROM diagnostic_plan WHERE id=1").fetchone() != (self.sha,):
                raise ValueError("diagnostic stop differs from its registered plan")
            db.execute(
                "UPDATE diagnostic_calls SET finished=?,receipt=? WHERE batch=? AND started IS NULL AND finished IS NULL",
                (
                    self.now(),
                    canonical(
                        {"status": "not_run", "failure": "operator_stopped_panel", "usage": None}
                    ),
                    self.plan.batch_id,
                ),
            )

    def report(self):
        with closing(self.study.connect(readonly=True)) as db:
            previous = db.execute(
                "SELECT body FROM diagnostic_findings WHERE id=?", (self.sha,)
            ).fetchone()
            if previous is not None:
                return json.loads(previous[0])
            assignments = self.assignments(db)
            rows = {
                (case_id, role): json.loads(receipt) if receipt else None
                for case_id, role, receipt in db.execute(
                    "SELECT case_id,role,receipt FROM diagnostic_calls"
                )
            }
            all_case_ids = [row[0] for row in db.execute("SELECT id FROM cases ORDER BY asof")]
            disagreements, complete, primary_seen = 0, True, True
            probe_chances, correct = [], 0
            for case_id in self.plan.case_ids:
                primary = db.execute(
                    "SELECT payload FROM records WHERE case_id=? AND stage='attempt'", (case_id,)
                ).fetchone()
                replicas = [
                    rows.get((case_id, role)) for role in ("consistency_2", "consistency_3")
                ]
                if "consistency_2" in self.plan.roles:
                    primary_seen &= primary is not None
                    if (
                        primary is None
                        or not json.loads(primary[0])["eligible_for_review"]
                        or any(not r or r["status"] != "valid" for r in replicas)
                    ):
                        complete = False
                    else:
                        signatures = {
                            trade_signature(json.loads(primary[0])["raw"]),
                            *(trade_signature(r["raw"]) for r in replicas),
                        }
                        disagreements += len(signatures) > 1
            for case_id, role, options in assignments:
                if role != "recall":
                    continue
                result = rows.get((case_id, role))
                if not result or result["status"] != "valid":
                    complete = False
                    continue
                packet = self.study._packet(db, case_id)
                actual = (
                    datetime.fromtimestamp(packet["case"]["asof"] / 1000, NY).date().isoformat()
                )
                correct += result["raw"]["guessed_date"] == actual
                probe_chances.append(Decimal(1) / len(options))
        p = tail_probability(probe_chances, correct) if probe_chances else None
        invalid = complete and p is not None and p < self.plan.alpha
        finalized = primary_seen and all(
            rows.get((case_id, role)) is not None for case_id, role, _ in assignments
        )
        report = {
            "cohort": self.study.cohort,
            "diagnostic_sha256": self.sha,
            "complete": complete,
            "finalized": finalized,
            "consistency_case_count": len(self.plan.case_ids)
            if "consistency_2" in self.plan.roles
            else 0,
            "disagreeing_cases": disagreements,
            "probe_week_count": len(probe_chances),
            "correct_guesses": correct,
            "null_upper_tail": str(p) if p is not None else None,
            "blinding_rejected": invalid,
            "affected_case_ids": all_case_ids if invalid else [],
            "primary_answers_replaced": False,
        }
        if finalized:
            with closing(self.study.connect()) as db, db:
                db.execute(
                    "INSERT OR IGNORE INTO diagnostic_findings VALUES (?,?)",
                    (self.sha, canonical(report)),
                )
                if db.execute(
                    "SELECT body FROM diagnostic_findings WHERE id=?", (self.sha,)
                ).fetchone() != (canonical(report),):
                    raise ValueError("diagnostic finding changed after finalization")
        return report

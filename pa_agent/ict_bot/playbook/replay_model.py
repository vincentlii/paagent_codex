"""Bounded, separately authorized provider calls for historical ICT replay."""

import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from datetime import time as day_start
from decimal import DecimalException

import httpx
from pydantic import Field, model_validator

from pa_agent.execution.demo_worker import WorkerLock

from ..research_batch import state_identity
from .cli_transport import cli_dialogue, credential_ready, transport_for
from .compact import CACHE_FIRST_PROTOCOL, TOOLS_PROTOCOLS
from .compact import PROTOCOL as TOOLS_PROTOCOL
from .model import (
    MAX_INPUT_BYTES,
    REQUEST_LIMIT_FIELDS,
    SHA,
    ModelResult,
    cache_first_request,
    measured_usage,
    parse_response,
    runtime_identity,
    send_response,
    structured_request,
    tool_dialogue,
    tool_request,
)
from .playbook_market import NY
from .reasoning import ReasonedContract, effort_for
from .replay_confirmation import INSTRUCTIONS, POLICY, verify_confirmation
from .replay_source import BLIND_CONTRACT, check_blind_view
from .research import Case, replay_followup
from .research_calls import registry_daily_usage, unresolved
from .runner import blind_brief, canonical, clock, digest


class ReplayBatch(ReasonedContract):
    batch_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    approved_for_execution: bool = Field(strict=True)
    cohort: str = Field(pattern=SHA)
    root_sha256: str = Field(pattern=SHA)
    runtime_sha256: str = Field(pattern=SHA)
    model: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,100}$")
    case_ids: tuple[str, ...] = Field(min_length=1, max_length=100)
    starts_ms: int = Field(ge=0, strict=True)
    ends_ms: int = Field(gt=0, strict=True)
    max_daily_calls: int = Field(ge=1, le=100, strict=True)
    max_daily_tokens: int = Field(ge=128, le=10_000_000, strict=True)
    max_input_bytes: int = Field(ge=1, le=MAX_INPUT_BYTES, strict=True)
    max_output_tokens: int = Field(ge=128, le=64_000, strict=True)
    max_reported_tokens: int = Field(ge=128, le=800_000, strict=True)
    timeout_seconds: int = Field(ge=1, le=120, strict=True)

    @model_validator(mode="after")
    def limits(self):
        if (
            len(set(self.case_ids)) != len(self.case_ids)
            or any(not re.fullmatch(SHA, case_id) for case_id in self.case_ids)
            or not 0 < self.ends_ms - self.starts_ms <= 7 * 86_400_000
            or not self.max_output_tokens <= self.max_reported_tokens <= self.max_daily_tokens
        ):
            raise ValueError("invalid replay batch bounds")
        return self


def blind_request(study, batch, case_id, packet, *, output_format=None):
    if batch.reasoning_effort != effort_for(study.profile) or batch.transport != transport_for(
        study.profile
    ):
        raise ValueError("request reasoning differs from its frozen cohort")
    if "private_replay" not in packet:
        raise ValueError("only cases generated from the verified replay source can call a model")
    view = study.model_packet(packet)
    masked = view["brief"]
    private = packet["private_replay"]
    original = private["brief"]
    projected, _ = blind_brief(original, private["blind"])
    check_blind_view(original, projected)
    management = "management" in private
    confirmation = "confirmation" in private
    if "replan_context" in private and (
        private.get("replan_not_dispatched") or management or confirmation
    ):
        raise ValueError("only a dispatchable historical replan can call a model")
    contract = BLIND_CONTRACT
    if management:
        from .replay_management import BLIND_MANAGEMENT_CONTRACT, blind_context

        expected_context, expected_trigger = blind_context(
            private["original_management"],
            private["original_management_trigger"],
            private["blind"],
            "CME:NQ",
        )
        if canonical(expected_context) != canonical(private["management"]) or canonical(
            expected_trigger
        ) != canonical(private["management_trigger"]):
            raise ValueError("blinded management differs from original frozen context")
        contract = BLIND_MANAGEMENT_CONTRACT
    if confirmation:
        if management:
            raise ValueError("confirmation cannot also be a management task")
        verify_confirmation(packet)
        contract += INSTRUCTIONS
    if "replan_context" in private:
        from .host import REPLAN_INSTRUCTIONS

        contract += REPLAN_INSTRUCTIONS
    if (
        study.case_identity(Case.model_validate(packet["case"])) != case_id
        or packet["case"]["snapshot"] != masked["snapshot"]
        or canonical(masked) != canonical(projected)
        or (not confirmation and packet["case"]["asof"] != original["asof"])
        or view["contract"] != contract
        or hashlib.sha256(view["teaching"].encode()).hexdigest() != study.profile["teaching_sha256"]
    ):
        raise ValueError("blinded model packet differs from the registered source")
    deadline = masked["asof"] + view["decision_window_ms"]
    if confirmation:
        deadline = view["confirmation_deadline"]
    constructor = (
        cache_first_request
        if study.profile["protocol"] == CACHE_FIRST_PROTOCOL
        else tool_request
        if study.profile["protocol"] == TOOLS_PROTOCOL
        else structured_request
    )
    payload = {"brief": masked, "teaching": view["teaching"], "deadline": deadline}
    if "execution_context" in view:
        payload["execution_context"] = view["execution_context"]
    if "replan_context" in view:
        payload["replan_context"] = view["replan_context"]
        payload["replan_history"] = view["replan_history"]
    if management:
        payload |= {
            "management": view["management"],
            "management_trigger": view["management_trigger"],
        }
    if confirmation:
        payload |= {
            "confirmation": view["confirmation"],
            "confirmation_trigger": view["confirmation_trigger"],
        }
    request = constructor(
        batch,
        payload,
        view["contract"],
        output_format=output_format,
    )
    check_blind_request(packet, request)
    return request


def blind_privacy(packet):
    private = packet["private_replay"]
    original = private["brief"]
    # Only inspect known date spellings, leaving the full frozen teaching intact.
    date = datetime.fromtimestamp(original["asof"] / 1000, NY)
    dates = (
        date.strftime("%Y-%m-%d"),
        date.strftime("%Y/%m/%d"),
        date.strftime("%B %d, %Y"),
        f"{date.year}年{date.month}月{date.day}日",
    )
    clocks = (
        original["asof"],
        private["blind"]["clock_origin"],
        packet["case"]["asof"],
        packet["case"]["deadline"],
    )
    return {"secrets": [private["blind"]["secret"]], "dates": list(dates), "clocks": list(clocks)}


def check_blind_text(outbound, privacy):
    if (
        any(value in outbound for value in privacy["secrets"])
        or any(value.lower() in outbound.lower() for value in privacy["dates"])
        or any(re.search(rf"(?<!\d){value}(?!\d)", outbound) for value in privacy["clocks"])
    ):
        raise ValueError("replay request contains a private clock, date or secret")


def check_blind_request(packet, request):
    check_blind_text(request["input"] + "\n" + request["instructions"], blind_privacy(packet))


def comparison_lineage(study, db):
    """Require original, accounted provider attempts under the compared runtime."""
    rows = db.execute("""
        SELECT c.id, c.payload, a.payload, m.batch, m.started, m.request_sha,
               m.reserved_tokens, m.finished, m.receipt, b.sha
        FROM cases c JOIN records a ON c.id=a.case_id AND a.stage='attempt'
        LEFT JOIN replay_model_calls m ON c.id=m.case_id
        LEFT JOIN replay_model_batches b ON m.batch=b.id
        WHERE NOT COALESCE(json_extract(c.payload, '$.private_replay.confirmation_not_dispatched'), 0)
          AND NOT COALESCE(json_extract(c.payload, '$.private_replay.replan_not_dispatched'), 0)
    """)
    runtime = runtime_identity()
    effort, transport = effort_for(study.profile), transport_for(study.profile)
    missing = 0
    limits = set()
    for case, encoded, attempt_json, batch_id, started, request_sha, reserve, end, raw, sha in rows:
        receipt = json.loads(raw) if raw else {}
        if "approved_batch" not in receipt:
            missing += 1
            continue
        batch = ReplayBatch.model_validate(receipt["approved_batch"])
        if (
            not batch.approved_for_execution
            or batch.batch_id != batch_id
            or batch.cohort != study.cohort
            or batch.root_sha256 != state_identity(study.path.parent)
            or batch.runtime_sha256 != runtime
            or batch.model != study.profile["model"]
            or batch.reasoning_effort != effort
            or batch.transport != transport
            or case not in batch.case_ids
            or digest(batch.model_dump()) != sha
            or reserve != batch.max_reported_tokens
            or not batch.starts_ms <= started <= end < batch.ends_ms
        ):
            missing += 1
            continue
        attempt, packet = json.loads(attempt_json), json.loads(encoded)
        audit = receipt.get("model_audit") or {}
        usage = measured_usage(receipt)
        elapsed = receipt.get("elapsed_ms")
        if (
            not attempt["eligible_for_review"]
            or receipt.get("status") != "timely_decision"
            or receipt.get("reason") is not None
            or receipt.get("send_initiated") is not True
            or receipt.get("raw_sha256") != digest(attempt["raw"])
            or usage is None
            or usage["total_tokens"] > batch.max_reported_tokens
            or (transport is not None and usage["output_tokens"] > batch.max_output_tokens)
            or type(elapsed) is not int
            or elapsed < 0
            or attempt["delivered"] != packet["case"]["asof"] + elapsed
            or audit.get("backend") != ("codex_cli_v1" if transport else "responses_api")
            or audit.get("request_sha256") != request_sha
            or digest(blind_request(study, batch, case, packet)) != request_sha
        ):
            missing += 1
            continue
        limits.add(tuple(getattr(batch, key) for key in REQUEST_LIMIT_FIELDS))
    return {
        "state": "incomplete" if missing else "verified",
        "unverified_attempts": missing,
        "request_limits": [
            dict(zip(REQUEST_LIMIT_FIELDS, values, strict=True)) for values in sorted(limits)
        ],
    }


class ReplayModel:
    """Consume first attempts once. Completed responses and admission commit together."""

    def __init__(
        self,
        study,
        root,
        batch,
        *,
        recovery_only=False,
        now=clock,
        monotonic=time.monotonic_ns,
        send=send_response,
        sources=None,
    ):
        if (
            study.replay_split is None
            or batch.cohort != study.cohort
            or batch.root_sha256 != state_identity(root)
            or (not recovery_only and batch.runtime_sha256 != runtime_identity())
            or batch.model != study.profile["model"]
            or batch.reasoning_effort != effort_for(study.profile)
            or batch.transport != transport_for(study.profile)
        ):
            raise ValueError("model batch does not match the frozen historical cohort")
        self.study, self.batch, self.root = study, batch, root
        self.now, self.monotonic, self.send = now, monotonic, send
        self.recovery_only = recovery_only
        self.sources = sources
        self.batch_sha = digest(batch.model_dump())

    def preflight(self):
        with closing(self.study.connect(readonly=True)) as db:
            identity = db.execute(
                "SELECT sha FROM replay_model_batches WHERE id=?", (self.batch.batch_id,)
            ).fetchone()
            if identity is not None and identity != (self.batch_sha,):
                raise ValueError("replay batch identity cannot be changed")
            clocks = []
            for case_id in self.batch.case_ids:
                used = db.execute(
                    """SELECT calls.batch, records.stage FROM cases
                       LEFT JOIN replay_model_calls AS calls ON cases.id=calls.case_id
                       LEFT JOIN records ON cases.id=records.case_id AND records.stage='attempt'
                       WHERE cases.id=?""",
                    (case_id,),
                ).fetchone()
                if used is not None and (
                    used[0] not in (None, self.batch.batch_id) or (used[0] is None and used[1])
                ):
                    raise ValueError("case already has a first attempt outside this batch")
                packet = self.study._packet(db, case_id)
                clocks.append(packet["case"]["asof"])
                blind_request(self.study, self.batch, case_id, packet)
            if clocks != sorted(set(clocks)):
                raise ValueError("replay batch cases must be ordered by unique cutoffs")
        return {
            "state": "verified",
            "approved": self.batch.approved_for_execution,
            "cases": len(clocks),
            "cohort": self.study.cohort,
        }

    def _claim(self):
        b = self.batch
        with closing(self.study.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = self.now()
            if not b.starts_ms <= now < b.ends_ms:
                return "outside_batch", None
            if (self.root / "pause-model").exists():
                return "paused", None
            db.execute(
                "INSERT OR IGNORE INTO replay_model_batches VALUES (?, ?, NULL)",
                (b.batch_id, self.batch_sha),
            )
            sha, stopped = db.execute(
                "SELECT sha, stopped FROM replay_model_batches WHERE id=?", (b.batch_id,)
            ).fetchone()
            if sha != self.batch_sha:
                raise ValueError("replay batch identity cannot be changed")
            if unresolved(db):
                return "unresolved_call", None
            if stopped:
                return stopped, None
            for case_id in b.case_ids:
                existing = db.execute(
                    "SELECT batch FROM replay_model_calls WHERE case_id=?", (case_id,)
                ).fetchone()
                if existing is not None:
                    if existing[0] != b.batch_id:
                        raise ValueError("case already consumed by another approved batch")
                    continue
                if db.execute(
                    "SELECT 1 FROM records WHERE case_id=? AND stage='attempt'", (case_id,)
                ).fetchone():
                    raise ValueError("a separately recorded attempt already owns this case")
                break
            else:
                return "complete", None
            day = datetime.fromtimestamp(now / 1000, NY).date()
            start, end = (
                int(datetime.combine(value, day_start(), NY).timestamp() * 1000)
                for value in (day, day + timedelta(days=1))
            )
            count, total = registry_daily_usage(self.root, self.study.path, db, start, end)
            if count >= b.max_daily_calls or total + b.max_reported_tokens > b.max_daily_tokens:
                return "daily_budget_exhausted", None
            packet = self.study._packet(db, case_id)
            if block := self.study.replay_order_block(db, packet):
                return block["state"], None
            request = blind_request(self.study, b, case_id, packet)
            db.execute(
                "INSERT INTO replay_model_calls VALUES (?, ?, ?, ?, ?, NULL, NULL)",
                (case_id, b.batch_id, now, digest(request), b.max_reported_tokens),
            )
            return "claimed", (case_id, packet, request, now)

    def run_next(self, api_key):
        if (
            self.recovery_only
            or not self.batch.approved_for_execution
            or not credential_ready(self.batch, api_key)
        ):
            raise ValueError("replay model requires explicit approval and its dedicated credential")
        with closing(WorkerLock(self.root / "model-owner.lock")):
            for path in self.root.glob("*-*.sqlite"):
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                    if unresolved(db):
                        return {"state": "unresolved_call"}
            if gate := self.management_gate():
                return gate
            return self._run_claim(api_key)

    def management_gate(self):
        """Do not step over a declared event merely because it needs another batch."""
        import json

        with closing(self.study.connect(readonly=True)) as db:
            packets = [self.study._packet(db, identity) for identity in self.batch.case_ids]
            next_packet = next(
                (
                    packet
                    for identity, packet in zip(self.batch.case_ids, packets, strict=True)
                    if not db.execute(
                        "SELECT 1 FROM records WHERE case_id=? AND stage='attempt'", (identity,)
                    ).fetchone()
                ),
                packets[-1],
            )
            episode = next_packet["case"]["episode"]
            order = self.study.replay_order_block(db, next_packet)
            if order and order["state"] in (
                "prior_replay_episode_required",
                "prior_analysis_attempt_required",
            ):
                return order
            rows = db.execute(
                "SELECT cases.payload,records.payload FROM cases JOIN records ON cases.id=records.case_id "
                "WHERE episode=? AND stage='attempt' AND cases.asof<=? ORDER BY asof",
                (episode, next_packet["case"]["asof"]),
            ).fetchall()
        from .playbook_paper import Script

        def declared_roles(packet, raw):
            attempt = json.loads(raw)
            if not attempt["eligible_for_review"]:
                return set()
            try:
                script = Script.model_validate(attempt["raw"])
            except ValueError:
                return set()  # A valid management reply is not an entry script.
            roles = (
                {"management"}
                if any(rule.action == "review" for rule in script.management)
                else set()
            )
            private = json.loads(packet).get("private_replay", {})
            if private.get("confirmation_policy") == POLICY and any(
                scenario.confirm_by_llm for scenario in script.scenarios
            ):
                roles.add("confirmation")
            return roles

        declared = set().union(*(declared_roles(packet, raw) for packet, raw in rows))
        if rows and next_packet.get("private_replay", {}).get("afternoon_replan_policy"):
            declared.add("replan")
        if not declared:
            return None
        if self.sources is None:
            # The immutable follow-up case already carries verified source
            # evidence. Continuing ordinary analysis requires the event frontier.
            return (
                None
                if replay_followup(next_packet)
                else {
                    "state": "replan_source_required"
                    if "replan" in declared
                    else (
                        "confirmation_source_required"
                        if "confirmation" in declared
                        else "management_source_required"
                    ),
                    "episode": episode,
                }
            )
        source = self.sources(episode)
        if source.study.cohort != self.study.cohort or source.episode != episode:
            raise ValueError("intraday event source differs from its frozen cohort")
        state = source.next_management(source._teaching())
        if state["state"] == "no_management_due":
            return None
        if state["state"] in (
            "management_ready",
            "confirmation_ready",
            "replan_ready",
            "analysis_attempt_required",
        ):
            if state["case_id"] == self.study.case_identity(
                Case.model_validate(next_packet["case"])
            ):
                return None
            role = state["state"].removesuffix("_ready")
            response = state | {"state": "prior_analysis_attempt_required"}
            if role in ("management", "confirmation", "replan"):
                response["state"] = f"{role}_batch_required"
                response["candidate_batch"] = self.batch.model_copy(
                    update={
                        "batch_id": f"{role}-"
                        + digest({"parent": self.batch_sha, "case": state["case_id"]})[:24],
                        "case_ids": (state["case_id"],),
                        "approved_for_execution": False,
                    }
                ).model_dump()
            return response
        return state

    def _run_claim(self, api_key):
        status, claim = self._claim()
        if claim is None:
            return {"state": status}
        case_id, packet, request, started = claim
        before = self.monotonic()
        case = packet["case"]
        remaining = min(
            (case["deadline"] - case["asof"]) / 1000,
            (self.batch.ends_ms - self.now()) / 1000,
            self.batch.timeout_seconds,
        )
        response = None
        sent = False
        if remaining <= 0 or (self.root / "pause-model").exists():
            result = ModelResult(failure="stopped_before_send")
        else:
            sent = True
            try:
                if self.batch.transport is not None:
                    result = cli_dialogue(
                        self.batch,
                        self.study.model_packet(packet),
                        request,
                        workspace=self.root
                        / "cli-runs"
                        / digest({"cohort": self.study.cohort, "case": case_id, "role": "primary"}),
                        deadline=self.now() + int(remaining * 1000),
                        now=self.now,
                        save_round=lambda ordinal, stage, body: self.save_round(
                            case_id, ordinal, stage, body
                        ),
                    )
                elif self.study.profile["protocol"] in TOOLS_PROTOCOLS:
                    result = tool_dialogue(
                        self.batch,
                        self.study.model_packet(packet),
                        request,
                        deadline=self.now() + int(remaining * 1000),
                        api_key=api_key,
                        now=self.now,
                        send=self.send,
                        save_round=lambda ordinal, stage, body: self.save_round(
                            case_id, ordinal, stage, body
                        ),
                    )
                else:
                    response = self.send(request, remaining, api_key)
                    try:
                        canonical(response)
                    except (TypeError, ValueError):
                        response = None
                        raise
                    result = parse_response(response, self.batch)
            except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                result = ModelResult(failure="provider_transport_or_format_failure")
        finished = self.now()
        result = replace(
            result,
            audit=(result.audit or {})
            | {
                "request_sha256": digest(request),
                "backend": "codex_cli_v1" if self.batch.transport is not None else "responses_api",
            },
        )
        elapsed = max(0, (self.monotonic() - before + 999_999) // 1_000_000)
        admission_failure = result.admission_failure
        if result.raw is not None and not started <= finished < self.batch.ends_ms:
            admission_failure = "wall_clock_outside_batch"
        return self._finish(
            case_id,
            packet,
            finished=finished,
            elapsed=elapsed,
            result=result,
            admission_failure=admission_failure,
            response=response,
            sent=sent,
        )

    def save_round(self, case_id, ordinal, stage, body):
        with closing(self.study.connect()) as db, db:
            db.execute(
                "INSERT INTO replay_model_rounds VALUES (?, ?, ?, ?)",
                (case_id, ordinal, stage, canonical(body)),
            )

    def close_unknown(self, case_id):
        """Record an interrupted claim as unresolved provider evidence and prohibit retries."""
        with closing(WorkerLock(self.root / "model-owner.lock")):
            with closing(self.study.connect(readonly=True)) as db:
                row = db.execute(
                    """SELECT replay_model_batches.sha FROM replay_model_calls
                       JOIN replay_model_batches ON replay_model_calls.batch=replay_model_batches.id
                       WHERE case_id=? AND batch=? AND finished IS NULL""",
                    (case_id, self.batch.batch_id),
                ).fetchone()
                if row != (self.batch_sha,):
                    raise ValueError("no unknown call for this exact approved batch and case")
                packet = self.study._packet(db, case_id)
            return self._finish(
                case_id,
                packet,
                finished=self.now(),
                elapsed=None,
                result=ModelResult(failure="interrupted_provider_outcome_unknown"),
                admission_failure=None,
                response=None,
                sent=None,
            )

    def _finish(
        self, case_id, packet, *, finished, elapsed, result, admission_failure, response, sent
    ):
        with closing(self.study.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            try:
                status = self.study._record_attempt(
                    db,
                    case_id,
                    packet,
                    delivered=packet["case"]["asof"] + (elapsed or 0),
                    raw=result.raw,
                    failure=result.failure,
                    admission_failure=admission_failure,
                )
            except DecimalException:
                status = self.study._record_attempt(
                    db,
                    case_id,
                    packet,
                    delivered=packet["case"]["asof"] + (elapsed or 0),
                    raw=result.raw,
                    failure=result.failure,
                    admission_failure="invalid_numeric_input",
                )
            receipt = {
                "usage": result.usage,
                "elapsed_ms": elapsed,
                "status": status,
                "reason": result.failure or admission_failure,
                "provider_response": response,
                "send_initiated": sent,
                "model_audit": result.audit,
                "approved_batch": self.batch.model_dump(),
                "raw_sha256": digest(result.raw) if result.raw is not None else None,
            }
            changed = db.execute(
                """UPDATE replay_model_calls SET finished=?, receipt=?
                   WHERE case_id=? AND batch=? AND finished IS NULL""",
                (finished, canonical(receipt), case_id, self.batch.batch_id),
            ).rowcount
            if changed != 1:
                raise ValueError("replay receipt no longer owns the first attempt")
            if status != "timely_decision":
                db.execute(
                    "UPDATE replay_model_batches SET stopped=? WHERE id=?",
                    (status, self.batch.batch_id),
                )
        return {"state": status, "case_id": case_id, "usage": result.usage, "elapsed_ms": elapsed}

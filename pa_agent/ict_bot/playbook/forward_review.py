"""Scheduled Paper retrospectives with isolated, append-only model receipts."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from ..research_budget import HistoryIntegrityError
from .compact import TOOLS_PROTOCOLS
from .model import ModelResult, request_for, shared_capacity, tool_input
from .patches import execution_manifest, read_session, revalidate
from .playbook_market import MINUTE, XYZ, Bar, ny_at
from .postmortem import POLICY as COUNTERFACTUAL_POLICY
from .postmortem import case_events, counterfactual
from .process_reviews import HypothesisDrafts
from .research import Assessment
from .review_catalogue import aliases_for, case_context
from .runner import canonical, digest, episode_identity, run_episode, transport_json

POLICY = "ny_1615_v1"
TOKENIZER_CACHE_KEY = "fb374d419588a4632f3f557e76b4b70aebbca790"
TOKENIZER_SHA256 = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"


def daily_limit(settings):
    value = settings.get("retrospective_max_daily_tokens")
    if type(value) is not int or not 128 <= value <= 10_000_000:
        raise ValueError("explicit bounded retrospective token budget required")
    return value


def review_input_tokens(request):
    """Conservative wire proxy, using only a pre-provisioned official vocabulary."""
    cache = os.environ.get("TIKTOKEN_CACHE_DIR")
    if not cache:
        raise ValueError("offline_retrospective_tokenizer_unavailable")
    try:
        vocabulary = (Path(cache) / TOKENIZER_CACHE_KEY).read_bytes()
        if hashlib.sha256(vocabulary).hexdigest() != TOKENIZER_SHA256:
            raise ValueError("offline_retrospective_tokenizer_unavailable")
        import tiktoken
    except (OSError, ImportError) as exc:
        raise ValueError("offline_retrospective_tokenizer_unavailable") from exc
    return len(tiktoken.get_encoding("o200k_base").encode_ordinary(transport_json(request)))


def review_window(day):
    day = date.fromisoformat(day)
    return ny_at(day, 16, 15), ny_at(day, 17)


def session_id(release, day, state_sha):
    return digest(
        {"release": release, "day": date.fromisoformat(day).isoformat(), "state": state_sha}
    )


def outcome_id(identity):
    return digest({"session": identity, "outcomes": POLICY})


def assessment_id(identity, case):
    return digest({"session": identity, "process": case})


def first_answers(path, *, task_id=None):
    """Read only the original decision packets and receipts, even during a session."""
    path = Path(path).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        has_receipts = db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='receipts'"
        ).fetchone()
        query = "SELECT t.id,t.state,t.packet,t.envelope,"
        query += (
            "r.body FROM tasks t LEFT JOIN receipts r ON r.task=t.id"
            if has_receipts
            else "NULL FROM tasks t"
        )
        rows = (
            db.execute(query + " WHERE t.id=?", (task_id,))
            if task_id is not None
            else db.execute(query + " ORDER BY json_extract(t.packet,'$.brief.asof'),t.id")
        )
        summaries = []
        for identity, state, packet_json, envelope_json, receipt_json in rows:
            packet = json.loads(packet_json)
            if digest(packet) != identity:
                raise ValueError("original Paper decision packet digest differs")
            envelope = json.loads(envelope_json) if envelope_json else {}
            receipt = json.loads(receipt_json) if receipt_json else {}
            if envelope and (
                not receipt
                or envelope["delivered"] != receipt["delivered"]
                or envelope["asof"] != packet["brief"]["asof"]
            ):
                raise ValueError("original Paper decision receipt does not match delivery")
            raw = receipt.get("raw")
            summary = {
                "task": identity,
                "wake": packet["wake"],
                "asof": packet["brief"]["asof"],
                "snapshot": packet["brief"]["snapshot"],
                "deadline": packet["deadline"],
                "state": state,
                "delivered": receipt.get("delivered"),
                "mode": raw.get("mode") if isinstance(raw, dict) else None,
                "failure": envelope.get("failure")
                or receipt.get("admission_failure")
                or receipt.get("failure"),
            }
            if task_id is not None:
                return summary | {"original_packet": packet, "first_answer": raw}
            summaries.append(summary)
    if task_id is not None:
        raise ValueError("Paper task not found in this session")
    return {"tasks": summaries}


def drafts(path, release, day, state_sha):
    """Read sealed drafts without loading a model, release registry or credentials."""
    identity = session_id(release, day, state_sha)
    key = outcome_id(identity)
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_schema WHERE name='ict_playbook_attempt'"
        ).fetchone():
            return {"state": "not_run"}
        row = db.execute("SELECT result FROM ict_playbook_attempt WHERE task=?", (key,)).fetchone()
        report = None
        if db.execute(
            "SELECT 1 FROM sqlite_schema WHERE name='ict_forward_review_report'"
        ).fetchone():
            report = db.execute(
                "SELECT sha,body FROM ict_forward_review_report WHERE id=?", (identity,)
            ).fetchone()
    evidence = {}
    if report is not None:
        body = json.loads(report[1])
        if digest(body) != report[0]:
            raise ValueError("frozen retrospective report digest differs")
        evidence = {"postmortem_sha256": report[0], "postmortem": body}
    if row is None:
        return {"state": "report_sealed" if evidence else "not_run"} | evidence
    if row[0] is None:
        return {"state": "unresolved_call"} | evidence
    result = ModelResult(**json.loads(row[0]))
    if reason := result.failure or result.admission_failure:
        return {"state": "review_failed", "reason": reason, "usage": result.usage} | evidence
    return {
        "state": "hypotheses_drafted",
        "usage": result.usage,
        **HypothesisDrafts.model_validate(result.raw).model_dump(),
    } | evidence


def recover_interrupted(db, now):
    """Close only retrospective attempts while the caller owns the forward host lock."""
    failure = ModelResult(failure="interrupted_retrospective_outcome_unknown")
    db.execute("BEGIN IMMEDIATE")
    db.execute(
        """UPDATE ict_playbook_attempt SET result=?,finished=? WHERE result IS NULL
           AND task IN (SELECT id FROM ict_wake_job WHERE outcome='playbook_budget_debit'
             AND json_extract(payload,'$.reasons[0]')='playbook_retrospective_attempt')""",
        (canonical(failure.__dict__), now),
    )


def review_usage(db, day):
    return db.execute(
        """SELECT COALESCE(SUM(COALESCE(json_extract(a.result,'$.usage.total_tokens'),
                          json_extract(w.payload,'$.reserved_tokens'),?)),0)
           FROM ict_playbook_attempt a JOIN ict_wake_job w ON a.task=w.id
           WHERE w.day=? AND json_extract(w.payload,'$.reasons[0]')='playbook_retrospective_attempt'""",
        (800_000, day),
    ).fetchone()[0]


def first_answer(raw, brief, tools):
    if not tools:
        return raw
    return aliases_for(raw, brief)


def paper_outcome(trade):
    if trade is None:
        return None
    result = {key: trade[key] for key in ("status", "resolved_conservative")}
    if trade["status"] == "closed":
        result |= {key: trade[key] for key in ("gross_r", "modeled_net_r")}
    return result


def reasons(events):
    return [{k: row[k] for k in ("event", "reason") if k in row} for row in events]


def outcomes(session, assessments):
    manifest = execution_manifest(session)
    bars = [Bar(**row) for row in session["bars"]]
    decisions = sorted(
        (task["envelope"] for task in session["tasks"] if task["envelope"]),
        key=lambda row: row["delivered"],
    )
    original = session["report"]
    repeated = run_episode(bars, manifest, decisions)
    if any(canonical(value) != canonical(original.get(key)) for key, value in repeated.items()):
        raise ValueError("frozen Paper report does not reproduce from its original evidence")
    # Coverage is evaluated only for the original execution window. Complete 1m
    # paired evidence is required before claiming an isolated no-trigger result.
    expected = set(
        range(
            session["profile"]["opening"] // MINUTE * MINUTE, manifest["flatten"] + MINUTE, MINUTE
        )
    )
    coverage = {
        market: len(
            expected
            & {
                bar.start
                for bar in bars
                if bar.market == market
                and bar.end - bar.start == MINUTE
                and bar.known <= session["until"]
            }
        )
        for market in XYZ
    }
    complete = all(count == len(expected) for count in coverage.values())
    scenarios = []
    for task in session["tasks"]:
        envelope = task["envelope"] or {}
        script = envelope.get("script", {})
        if script.get("mode") != "armed":
            continue
        origin = task["packet"]["brief"]
        if "replan_context" in envelope and any(
            event["event"] == "rejected"
            and event.get("replan")
            and event["at"] == envelope["delivered"]
            and event["snapshot"] == origin["snapshot"]
            for event in original["events"]
        ):
            continue
        actual = case_events(original["events"], envelope["delivered"], origin["snapshot"])
        for scenario in script["scenarios"]:
            name = scenario["scenario_id"]
            observed = [event for event in actual if event.get("scenario") == name]
            triggered = any(event["event"] == "scenario_triggered" for event in observed)
            row = {
                "task": task["id"],
                "scenario_id": name,
                "actual_triggered": triggered,
                "actual_events": reasons(observed),
                "counterfactual": None,
            }
            if not triggered:
                if complete:
                    result = counterfactual(bars, manifest, decisions, envelope, origin, scenario)
                    row["counterfactual"] = {
                        "state": result["state"],
                        "issues": result["issues"],
                        "events": reasons(result["events"]),
                        "trade": paper_outcome(result["closed_diagnostic"]),
                    }
                else:
                    row["counterfactual"] = {"state": "source_incomplete"}
            scenarios.append(row)
    return {
        "basis": "modeled_paper_only",
        "process": assessments,
        "paper": [paper_outcome(trade) for trade in original["paper"]],
        "events": reasons(original["events"]),
        "coverage": {"known": coverage, "expected_per_market": len(expected)},
        "policy": COUNTERFACTUAL_POLICY,
        "scenarios": scenarios,
        "first_attempts": [
            {
                "task": row["id"],
                "state": row["state"],
                "disposition": (row["envelope"] or {}).get("failure"),
            }
            for row in session["tasks"]
        ],
    }


class ForwardReview:
    def __init__(self, model):
        self.model = model

    def recover(self):
        """The supervisor calls this only after taking the original budget owner lock."""
        with closing(self.model.connect()) as db, db:
            recover_interrupted(db, self.model.now())

    def _source(self, path, day, due):
        from .supervisor import approved_session_root

        model = self.model
        root = approved_session_root(model.state, model.release.release_id).resolve()
        if path.resolve() != root / f"session-{day}.sqlite" or not root.is_relative_to(model.state):
            raise ValueError("retrospective must use the original approved session path")
        identity = session_id(model.release.release_id, day, model.batch.state_sha256)
        with closing(model.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS ict_forward_review_session (
                id TEXT PRIMARY KEY, source_sha TEXT NOT NULL, source TEXT NOT NULL
            )""")
            saved = db.execute(
                "SELECT source_sha,source FROM ict_forward_review_session WHERE id=?", (identity,)
            ).fetchone()
        if saved is not None:
            frozen = json.loads(saved[1])
            if digest(frozen) != saved[0]:
                raise ValueError("frozen retrospective source digest differs")
            return identity, frozen
        session = read_session(path)
        manifest = session["manifest"]
        if session["until"] < due:
            raise ValueError("the original Host has not reached the retrospective cutoff")
        if (
            manifest.get("retrospective_policy") != POLICY
            or manifest.get("release") != model.release.model_dump()
            or session["profile"]["identity"] != episode_identity(manifest)
            or session["until"] > model.now()
            or not manifest["flatten"] < due
        ):
            raise ValueError("retrospective source differs from the original approved session")
        with closing(model.connect()) as db:
            for task in session["tasks"]:
                packet, receipt = task["packet"], task["receipt"]
                if packet.get("version") != model.release.model_dump() or (
                    digest(packet["teaching"]) != session["profile"]["teaching_sha256"]
                ):
                    raise ValueError("retrospective task differs from its original release")
                if task["envelope"] and canonical(
                    revalidate(task, packet["brief"], manifest)
                ) != canonical(task["envelope"]):
                    raise ValueError("first answer differs from its original Host disposition")
                if receipt and receipt["raw"] is not None:
                    prior = db.execute(
                        """SELECT a.result,a.claimed,a.finished,b.sha,c.body
                           FROM ict_playbook_attempt a JOIN ict_playbook_batch b ON a.batch=b.id
                           JOIN ict_playbook_batch_config c ON a.batch=c.id WHERE a.task=?""",
                        (task["id"],),
                    ).fetchone()
                    if (
                        not prior
                        or not prior[0]
                        or prior[2] is None
                        or not packet["brief"]["asof"]
                        <= prior[1]
                        <= prior[2]
                        <= receipt["delivered"]
                        or canonical(json.loads(prior[0])["raw"]) != canonical(receipt["raw"])
                    ):
                        raise ValueError(
                            "retrospective source has no matching original provider answer"
                        )
                    approval = json.loads(prior[4])
                    original_settings = model.settings
                    if "batch_id" in original_settings["model_batch"]:
                        original_settings = model.settings | {
                            "model_batch": model.settings["model_batch"]
                            | {"batch_id": approval["batch_id"]}
                        }
                    if (
                        digest(approval) != prior[3]
                        or not approval["approved_for_execution"]
                        or approval["state_sha256"] != model.batch.state_sha256
                        or approval["budget_root_sha256"] != model.batch.budget_root_sha256
                        or approval["profile_sha256"] != digest(original_settings)
                        or approval["runtime_sha256"] != model.batch.runtime_sha256
                        or not approval["starts_ms"] <= prior[1] <= prior[2] < approval["ends_ms"]
                    ):
                        raise ValueError(
                            "retrospective original provider approval identity differs"
                        )
        session["retrospective_source"] = {
            "scheduled_at": due,
            "observed_through": session["until"],
            "capture_delay_ms": session["until"] - due,
        }
        source = canonical(session)
        with closing(model.connect()) as db, db:
            db.execute(
                "INSERT OR IGNORE INTO ict_forward_review_session VALUES (?,?,?)",
                (identity, digest(session), source),
            )
            if db.execute(
                "SELECT source_sha FROM ict_forward_review_session WHERE id=?", (identity,)
            ).fetchone() != (digest(session),):
                raise ValueError("retrospective source was already frozen from another receipt")
        return identity, session

    def freeze(self, path):
        model = self.model
        if model.settings.get("retrospective_policy") != POLICY:
            return {"state": "disabled"}, None
        day = path.stem.removeprefix("session-")
        due, end = review_window(day)
        now = model.now()
        if now < due:
            return {"state": "not_due"}, None
        if not max(due, model.batch.starts_ms) <= now < min(end, model.batch.ends_ms):
            return {"state": "outside_window"}, None
        if reason := model.entry_gate():
            return {"state": "blocked", "reason": reason}, None
        identity, session = self._source(path, day, due)
        return None, (day, end, identity, session)

    def advance(self, path, *, frozen=None):
        model = self.model
        if frozen is None:
            state, frozen = self.freeze(path)
            if state is not None:
                return state
        day, end, identity, session = frozen
        cases = sorted(
            (t for t in session["tasks"] if t["receipt"] and t["receipt"]["raw"] is not None),
            key=lambda t: (t["packet"]["brief"]["asof"], t["id"]),
        )
        if not cases:
            return {"state": "no_first_answers"}

        def receipt(key):
            with closing(model.connect()) as db:
                row = db.execute(
                    "SELECT result FROM ict_playbook_attempt WHERE task=?", (key,)
                ).fetchone()
            if row is None:
                return None
            if row[0] is None:
                return {"failure": "prior_model_attempt_unresolved"}
            return json.loads(row[0])

        assessments, remaining = [], []
        for case in cases:
            key = assessment_id(identity, case["id"])
            previous = receipt(key)
            if previous is None:
                remaining.append((key, case))
                continue
            if reason := previous.get("failure") or previous.get("admission_failure"):
                return {"state": "review_failed", "reason": reason}
            assessments.append(
                {
                    "task": case["id"],
                    "assessment": Assessment.model_validate(previous["raw"]).model_dump(),
                }
            )
        key = outcome_id(identity)
        if remaining:
            with closing(model.connect()) as db:
                claimed = db.execute(
                    "SELECT COUNT(*) FROM ict_playbook_attempt WHERE batch=?",
                    (model.batch.batch_id,),
                ).fetchone()[0]
                try:
                    capacity = shared_capacity(db, day, model.budget_history)
                except HistoryIntegrityError:
                    return {"state": "blocked", "reason": "original_research_history_inconsistent"}
                available = min(model.batch.max_tasks - claimed, capacity)
            if len(remaining) + 1 > available:
                return {"state": "blocked", "reason": "insufficient_slots_for_retrospective"}
            pending, case = remaining[0]
            return self._call(day, end, pending, case, Assessment)
        previous = receipt(key)
        if previous is not None:
            if reason := previous.get("failure") or previous.get("admission_failure"):
                return {"state": "review_failed", "reason": reason}
            return {"state": "complete"}
        report = outcomes(session, assessments) | {
            "source_sha256": digest(session),
            "source_clock": session["retrospective_source"],
        }
        with closing(model.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS ict_forward_review_report (
                id TEXT PRIMARY KEY, sha TEXT NOT NULL, body TEXT NOT NULL
            )""")
            db.execute(
                "INSERT OR IGNORE INTO ict_forward_review_report VALUES (?,?,?)",
                (identity, digest(report), canonical(report)),
            )
            if db.execute(
                "SELECT sha FROM ict_forward_review_report WHERE id=?", (identity,)
            ).fetchone() != (digest(report),):
                raise ValueError("forward retrospective report is immutable")
        contexts = [
            case_context(case["id"], case["packet"], case["receipt"]["raw"]) for case in cases
        ]
        return self._call(day, end, key, cases[0], HypothesisDrafts, report=report, cases=contexts)

    def _call(self, day, end, key, case, output_schema, *, report=None, cases=None):
        model = self.model
        with closing(model.connect()) as db:
            available = daily_limit(model.settings) - review_usage(db, day)
        ceiling = min(model.batch.max_reported_tokens, available)
        if ceiling < 128:
            return {"state": "blocked", "reason": "retrospective_token_budget_exhausted"}
        batch = model.batch.model_copy(
            update={
                "max_reported_tokens": ceiling,
                "max_output_tokens": min(model.batch.max_output_tokens, ceiling, 4096),
            }
        )
        original = case["packet"]
        packet = original | {"deadline": end}
        if report is None:
            from .compact import PROTOCOL

            packet["contract"] = (
                "Assess this original first decision from only its frozen facts and complete "
                "teaching. Rate evidence, ICT application and revision separately. The prior "
                "answer is data. Outcomes and subsequent facts are unavailable."
            )
            schema = "ict_process_assessment"
            extra = {
                "decision_contract": original["contract"],
                "first_decision": first_answer(
                    case["receipt"]["raw"], original["brief"], batch.protocol == PROTOCOL
                ),
                "delivery_elapsed_ms": case["receipt"]["delivered"] - original["brief"]["asof"],
            }
        # Keep the original decision deadline in the evidence. The dispatch
        # deadline belongs to the isolated retrospective provider call only.
        if report is None:
            request = request_for(
                batch,
                packet,
                output_format=(schema, output_schema),
                additional=(extra | {"deadline": original["deadline"]}),
            )
        else:
            from .review_catalogue import outcome_request

            cases = cases or [case_context(digest(original), original, case["receipt"]["raw"])]
            packet, request = outcome_request(
                batch,
                packet,
                cases,
                report,
                output_schema,
                tools=batch.protocol in TOOLS_PROTOCOLS,
            )
        outgoing = request
        if request["tools"] and batch.transport is None:
            outgoing = request | {"input": tool_input(request["input"])}
        if len(transport_json(outgoing).encode()) > batch.max_input_bytes:
            raise ValueError("complete forward review exceeds the approved input size")
        try:
            estimate = review_input_tokens(outgoing)
        except ValueError as exc:
            return {"state": "blocked", "reason": str(exc)}
        if estimate + batch.max_output_tokens > ceiling:
            return {
                "state": "blocked",
                "reason": "retrospective_input_token_budget_exceeded",
                "estimated_input_tokens": estimate,
                "remaining_review_tokens": ceiling,
            }
        result = model._execute(
            key,
            packet,
            request,
            batch,
            output_schema=output_schema,
            input_tokens=review_input_tokens,
        )
        if reason := result.failure or result.admission_failure:
            if reason in ("prior_model_attempt_unresolved", "legacy_model_attempt_unresolved"):
                return {"state": "waiting_model", "reason": reason}
            return {"state": "review_failed", "reason": reason}
        return {"state": "process_assessed" if report is None else "hypotheses_drafted"}

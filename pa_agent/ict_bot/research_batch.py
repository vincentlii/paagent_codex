"""Finite local-Paper batch admission, independent of trading interpretation."""

import hashlib
import json
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .curated import EDITION_MANIFEST
from .delivery import CURATED
from .managed_wake import ManagedWakePolicy
from .research_budget import HISTORY_SHA256, _digest
from .wake import _integer


def state_identity(path):
    return hashlib.sha256(os.path.normcase(str(Path(path).resolve())).encode()).hexdigest()


@dataclass(frozen=True)
class ResearchBatch:
    sha256: str
    _json: str

    @classmethod
    def from_dict(cls, value):
        fields = {
            "schema_version",
            "batch_id",
            "approved_for_execution",
            "state_root_sha256",
            "runtime_sha256",
            "knowledge_manifest_sha256",
            "catalog_sha256",
            "history_sha256",
            "data_profile",
            "model",
            "reasoning_effort",
            "execution_route",
            "knowledge_delivery",
            "evidence_transport",
            "starts_ms",
            "ends_ms",
            "max_new_tasks",
            "max_new_opportunity_tasks",
            "max_reported_tokens_per_task",
            "max_model_seconds",
            "slow_end_to_end_ms",
            "slow_task_limit",
            "wake_policy",
        }
        if (
            set(value) != fields
            or value["schema_version"] != "ict_research_batch_v1"
            or type(value["approved_for_execution"]) is not bool
        ):
            raise ValueError("unsupported explicit research batch")
        if (
            not isinstance(value["batch_id"], str)
            or not 1 <= len(value["batch_id"]) <= 120
            or any(
                c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
                for c in value["batch_id"]
            )
        ):
            raise ValueError("invalid batch identity")
        for key in (
            "state_root_sha256",
            "runtime_sha256",
            "knowledge_manifest_sha256",
            "catalog_sha256",
            "history_sha256",
        ):
            if not _digest(value[key]):
                raise ValueError("invalid batch digest")
        if (
            value["knowledge_manifest_sha256"] != EDITION_MANIFEST
            or value["history_sha256"] != HISTORY_SHA256
            or value["data_profile"] != "ict_structured_market_v1"
            or value["model"] != "gpt-6-luna"
            or value["reasoning_effort"] != "xhigh"
            or value["execution_route"] != "local_paper_v1"
            or value["knowledge_delivery"] != CURATED
            or value["evidence_transport"] != "direct_mcp_batches_v1"
        ):
            raise ValueError("batch expands the supported runtime or market scope")
        policy = ManagedWakePolicy(**value["wake_policy"])
        for key in (
            "starts_ms",
            "ends_ms",
            "max_new_tasks",
            "max_new_opportunity_tasks",
            "max_reported_tokens_per_task",
            "max_model_seconds",
            "slow_end_to_end_ms",
            "slow_task_limit",
        ):
            _integer(value[key], key)
        if (
            not 0 < value["ends_ms"] - value["starts_ms"] <= 7 * 86400000
            or not 1
            <= value["max_new_opportunity_tasks"]
            <= value["max_new_tasks"]
            <= policy.max_total_jobs
            or not 1 <= value["max_model_seconds"] <= 120
            or not 1 <= value["max_reported_tokens_per_task"] <= 100000
            or not 1 <= value["slow_task_limit"] <= 3
            or not 1 <= value["slow_end_to_end_ms"] <= 90000
        ):
            raise ValueError("batch timing or resource limits exceed the candidate policy")
        raw = json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        )
        return cls(hashlib.sha256(raw.encode()).hexdigest(), raw)

    @classmethod
    def load(cls, path):
        raw = Path(path).read_bytes()
        if len(raw) > 32768:
            raise ValueError("batch manifest exceeds bound")
        return cls.from_dict(json.loads(raw))

    def to_dict(self):
        return json.loads(self._json)

    def check(self, *, state_root, require_approved):
        from .study import runtime_digest

        value = self.to_dict()
        if require_approved and not value["approved_for_execution"]:
            raise ValueError("research batch is not approved for execution")
        if state_identity(state_root) != value["state_root_sha256"]:
            raise ValueError("batch state root differs; no budget reset is permitted")
        if runtime_digest() != value["runtime_sha256"]:
            raise ValueError("batch runtime identity differs")


def register_batch(db, batch):
    value = batch.to_dict()
    if not value["approved_for_execution"]:
        raise ValueError("batch is not approved")
    old = db.execute(
        "SELECT sha256 FROM ict_research_batch WHERE batch_id=?", (value["batch_id"],)
    ).fetchone()
    if old and old["sha256"] != batch.sha256:
        raise ValueError("registered batch identity cannot be changed")
    active = active_batch(db)
    if (
        active
        and active["batch_id"] != value["batch_id"]
        and db.execute("SELECT 1 FROM ict_wake_job WHERE outcome IS NULL LIMIT 1").fetchone()
    ):
        raise ValueError("unresolved task prevents a research batch change")
    history = db.execute("SELECT sha256 FROM ict_research_history_state WHERE id=1").fetchone()
    if history is None or history["sha256"] != value["history_sha256"]:
        raise ValueError("batch lacks pinned historical budget")
    db.execute(
        "INSERT OR IGNORE INTO ict_research_batch VALUES(?,?,?,NULL)",
        (value["batch_id"], batch.sha256, batch._json),
    )
    db.execute("INSERT OR REPLACE INTO ict_research_active_batch VALUES(1,?)", (value["batch_id"],))


def active_batch(db):
    return db.execute(
        "SELECT b.* FROM ict_research_batch b JOIN ict_research_active_batch a ON a.batch_id=b.batch_id WHERE a.id=1"
    ).fetchone()


def batch_allocation(db, item, *, management):
    row = active_batch(db)
    if row is None:
        return {}
    value = json.loads(row["manifest"])
    if row["stop_reason"]:
        return "batch_stopped"
    if not value["starts_ms"] <= item.observed_at_ms < value["ends_ms"]:
        return "batch_outside_window"
    jobs = db.execute(
        "SELECT payload FROM ict_wake_job WHERE json_extract(payload,'$.scheduling_context.batch_id')=?",
        (row["batch_id"],),
    ).fetchall()
    if len(jobs) >= value["max_new_tasks"]:
        return "batch_budget_exhausted"
    used = sum(json.loads(j[0])["scheduling_context"]["budget_kind"] == "opportunity" for j in jobs)
    if not management and used >= value["max_new_opportunity_tasks"]:
        return "batch_opportunity_budget_exhausted"
    return {
        "batch_id": row["batch_id"],
        "batch_sha256": row["sha256"],
        "batch_remaining_before": value["max_new_tasks"] - len(jobs),
        "batch_ends_ms": value["ends_ms"],
        "batch_termination_policy": "stop_model_calls_continue_existing_local_protection",
    }


def task_stop_reason(plan, *, outcome, response, metrics):
    if outcome in ("failed", "expired", "cancelled") or response.get("status") == "failed":
        return "technical_or_delivery_stop"
    total = metrics.get("usage", {}).get("total_tokens")
    if type(total) is not int or total < 0 or metrics.get("usage_tail_unknown") is not False:
        return "unmeasured_usage_stop"
    if total > plan["max_reported_tokens_per_task"]:
        return "reported_token_limit"
    from .metrics import nonnegative

    if nonnegative(metrics.get("end_to_end_ms")) is None:
        return "unmeasured_latency_stop"
    return None


def finish_batch(db, job, terminal):
    identity = job.get("scheduling_context", {}).get("batch_id")
    if not identity:
        return
    row = db.execute("SELECT * FROM ict_research_batch WHERE batch_id=?", (identity,)).fetchone()
    if row is None:
        raise ValueError("frozen research batch is missing")
    plan = json.loads(row["manifest"])
    saved = terminal.get("result") or {}
    reason = task_stop_reason(
        plan,
        outcome=terminal["outcome"],
        response=saved.get("response", {}),
        metrics=saved.get("metrics", {}),
    )
    if reason is None:
        slow = 0
        for (raw,) in db.execute(
            "SELECT receipt FROM ict_wake_job WHERE json_extract(payload,'$.scheduling_context.batch_id')=? AND receipt IS NOT NULL",
            (identity,),
        ):
            elapsed = (json.loads(raw).get("result") or {}).get("metrics", {}).get("end_to_end_ms")
            if type(elapsed) in (int, float) and elapsed > plan["slow_end_to_end_ms"]:
                slow += 1
        if slow >= plan["slow_task_limit"]:
            reason = "repeated_slow_tasks"
    if reason:
        db.execute(
            "UPDATE ict_research_batch SET stop_reason=COALESCE(stop_reason,?) WHERE batch_id=?",
            (reason, identity),
        )


def entry_admission_reason(db, identity, *, response, metrics, delivered_at_ms):
    row = db.execute("SELECT * FROM ict_research_batch WHERE batch_id=?", (identity,)).fetchone()
    if row is None:
        raise ValueError("current batch admission state is unavailable")
    if row["stop_reason"]:
        return row["stop_reason"]
    plan = json.loads(row["manifest"])
    if not plan["starts_ms"] <= delivered_at_ms < plan["ends_ms"]:
        return "batch_outside_window"
    reason = task_stop_reason(plan, outcome="completed", response=response, metrics=metrics)
    if reason:
        return reason
    slow = int(
        type(metrics.get("end_to_end_ms")) in (int, float)
        and metrics["end_to_end_ms"] > plan["slow_end_to_end_ms"]
    )
    for (raw,) in db.execute(
        "SELECT receipt FROM ict_wake_job WHERE json_extract(payload,'$.scheduling_context.batch_id')=? AND receipt IS NOT NULL",
        (identity,),
    ):
        elapsed = (json.loads(raw).get("result") or {}).get("metrics", {}).get("end_to_end_ms")
        slow += type(elapsed) in (int, float) and elapsed > plan["slow_end_to_end_ms"]
    return "repeated_slow_tasks" if slow >= plan["slow_task_limit"] else None


def claim_model_start(state_root, runs_root, batch, job, *, now_ms):
    """One durable start per original reservation, even if a workspace is moved."""
    root = Path(state_root).resolve()
    if Path(runs_root).resolve() != root / "runs":
        raise ValueError("research runs root differs from the registered state")
    plan = batch.to_dict()
    try:
        db = sqlite3.connect((root / "observations.sqlite").as_uri() + "?mode=rw", uri=True)
    except sqlite3.Error:
        raise ValueError("research start state is unavailable") from None
    db.row_factory = sqlite3.Row
    try:
        db.execute("BEGIN IMMEDIATE")
        active = active_batch(db)
        if (
            active is None
            or active["batch_id"] != plan["batch_id"]
            or active["sha256"] != batch.sha256
            or active["stop_reason"]
            or not plan["starts_ms"] <= now_ms < plan["ends_ms"]
        ):
            raise ValueError("research batch is not currently admitted")
        task = db.execute(
            "SELECT payload,outcome FROM ict_wake_job WHERE id=?", (job["job_id"],)
        ).fetchone()
        if task is None or task["outcome"] is not None:
            raise ValueError("original research task is missing or terminal")
        original = json.loads(task["payload"])
        context = original["frozen_context"]
        if (
            original.get("scheduling_context") != job.get("scheduling_context")
            or context["packet_digest"] != job["packet_digest"]
            or any(
                context[key] != job[key]
                for key in ("runtime_sha256", "catalog_sha256", "knowledge_manifest_sha256")
            )
        ):
            raise ValueError("frozen job differs from its original research reservation")
        db.execute(
            "INSERT INTO ict_research_attempt VALUES(?,?,?)",
            (job["job_id"], plan["batch_id"], now_ms),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        raise ValueError(
            "research model start already claimed; reconcile instead of rerunning"
        ) from None
    except sqlite3.Error:
        db.rollback()
        raise ValueError("research start state is unavailable") from None
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()

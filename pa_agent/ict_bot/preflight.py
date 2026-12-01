"""Read-only local-Paper readiness: no reservations, model, network or state writes."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .managed_wake import ManagedWakePolicy
from .research_batch import ResearchBatch
from .research_budget import ResearchHistory
from .study import CATALOG, SOURCE, inspect_input, load_curated_knowledge
from .wake import _integer


def _host_idle(path):
    """Probe the existing lock through a read-only handle; never create a lock."""
    if not path.exists():
        return True
    with path.open("rb") as stream:
        if os.name == "nt":
            import msvcrt

            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBRLCK, 1)
            except OSError:
                return False
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            try:
                fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except OSError:
                return False
            fcntl.flock(stream, fcntl.LOCK_UN)
    return True


def _state(root, history, plan, blockers):
    rows, active = [], None
    path = root / "observations.sqlite"
    if path.exists():
        # WAL inspection can create shared-memory sidecars even with mode=ro.
        # Require the owner to reconcile/checkpoint it before an offline preflight.
        if Path(str(path) + "-wal").exists():
            raise ValueError("state_wal_requires_owner_reconciliation")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            rows = [
                dict(r)
                for r in db.execute("SELECT id,day,payload,outcome,receipt FROM ict_wake_job")
            ]
            if "ict_research_history_state" in tables:
                old = db.execute(
                    "SELECT sha256 FROM ict_research_history_state WHERE id=1"
                ).fetchone()
                if old and old[0] != history.sha256:
                    raise ValueError("state_history_identity_differs")
                if old:
                    saved = {
                        r[0]: json.loads(r[1])
                        for r in db.execute("SELECT slot_id,payload FROM ict_research_carryover")
                    }
                    if saved != {r["slot_id"]: r for r in history.to_dict()["slots"]}:
                        raise ValueError("state_history_slots_differ")
            if "ict_research_batch" in tables:
                old = db.execute(
                    "SELECT sha256 FROM ict_research_batch WHERE batch_id=?", (plan["batch_id"],)
                ).fetchone()
                if old and old[0] != ResearchBatch.from_dict(plan).sha256:
                    blockers.append("registered_batch_identity_differs")
                active_row = db.execute(
                    "SELECT b.* FROM ict_research_batch b JOIN ict_research_active_batch a ON a.batch_id=b.batch_id WHERE a.id=1"
                ).fetchone()
                active = dict(active_row) if active_row else None
    if any(r["outcome"] is None for r in rows) or (root / "pending.json").exists():
        blockers.append("pending_reconciliation_required")
    if active and active["batch_id"] == plan["batch_id"] and active["stop_reason"]:
        blockers.append("batch_stopped:" + active["stop_reason"])
    return rows, active


def _budget(rows, history, plan, now_ms):
    aliases = {r["id"] for r in rows}
    inherited = [r for r in history.to_dict()["slots"] if not aliases.intersection(r["aliases"])]
    day = datetime.fromtimestamp(now_ms / 1000, ZoneInfo("America/New_York")).date().isoformat()
    policy = ManagedWakePolicy(**plan["wake_policy"])
    payloads = [json.loads(r["payload"]) for r in rows]
    current = [
        p for p in payloads if p.get("scheduling_context", {}).get("batch_id") == plan["batch_id"]
    ]

    def opportunity(p):
        return p.get("scheduling_context", {}).get("budget_kind", "opportunity") == "opportunity"

    remaining = max(0, policy.max_total_jobs - len(rows) - len(inherited))
    daily = max(
        0,
        policy.max_daily_jobs
        - sum(r["day"] == day for r in rows)
        - sum(r["day"] == day for r in inherited),
    )
    batch_free = max(0, plan["max_new_tasks"] - len(current))
    entry = max(
        0,
        min(
            remaining,
            daily,
            batch_free,
            policy.max_total_jobs
            - policy.management_reserve
            - sum(map(opportunity, payloads))
            - len(inherited),
            policy.max_daily_jobs
            - policy.management_reserve
            - sum(opportunity(p) for r, p in zip(rows, payloads, strict=True) if r["day"] == day)
            - sum(r["day"] == day for r in inherited),
            plan["max_new_opportunity_tasks"] - sum(map(opportunity, current)),
        ),
    )
    return {
        "inherited_task_slots": len(inherited),
        "current_state_tasks": len(rows),
        "global_slots_remaining": remaining,
        "daily_slots_remaining": daily,
        "batch_slots_remaining": batch_free,
        "new_opportunity_slots_remaining": entry,
        "management_slots_remaining": min(remaining, daily, batch_free),
        "history_sha256": history.sha256,
        "historical_slots_are_not_new_permission": True,
    }


def inspect_readiness(
    batch, *, state_root, now_ms, catalog_path=CATALOG, source_root=SOURCE, input_payload=None
):
    """Audit historical configuration without reauthorizing its retired route."""
    _integer(now_ms, "preflight time")
    root, catalog_path = Path(state_root).resolve(), Path(catalog_path)
    plan = batch.to_dict()
    blockers, warnings, budget = ["legacy_model_route_retired"], [], None
    configuration_valid = True
    input_summary = None
    stage = "identity"
    if not plan["approved_for_execution"]:
        blockers.append("approval_required")
    if not plan["starts_ms"] <= now_ms < plan["ends_ms"]:
        blockers.append("outside_batch_window")
    try:
        batch.check(state_root=root, require_approved=False)
        knowledge = load_curated_knowledge(catalog_path, source_root)
        if knowledge["catalog_sha256"] != plan["catalog_sha256"]:
            raise ValueError("batch_catalog_identity_differs")
        history = ResearchHistory.from_bytes(
            (catalog_path.parent / "research_history.json").read_bytes()
        )
        stage = "historical_evidence"
        # Verify archived proof bytes without mutating or reconciling the old jobs.
        for slot in history.to_dict()["slots"]:
            for proof in slot["evidence"]:
                if (
                    hashlib.sha256(
                        (catalog_path.parent.parent / proof["path"]).read_bytes()
                    ).hexdigest()
                    != proof["sha256"]
                ):
                    raise ValueError("historical_evidence_identity_differs")
        stage = "state"
        if not _host_idle(root / "host.lock"):
            blockers.append("host_running_or_lock_unavailable")
            # Do not inspect a live owner's changing database or journal.
            raise ValueError("state_requires_idle_owner")
        rows, active = _state(root, history, plan, blockers)
        budget = _budget(rows, history, plan, now_ms)
        from .service import Journal

        state = Journal(root / "journal.json").state()
        if state and state["status"] in ("pending", "open", "ambiguous"):
            warnings.append("existing_protection_must_continue_even_if_batch_stops")
            if not active or active["batch_id"] != plan["batch_id"]:
                blockers.append("active_plan_requires_explicit_continuation")
        if not budget["management_slots_remaining"]:
            blockers.append("task_budget_exhausted")
        elif not budget["new_opportunity_slots_remaining"] and not (
            state and state["status"] in ("pending", "open", "ambiguous")
        ):
            blockers.append("new_opportunity_budget_exhausted")
        if input_payload is not None:
            stage = "input"
            if (
                input_payload.get("schema_version") != "ict_study_input_v2"
                or input_payload.get("data_profile") != plan["data_profile"]
            ):
                raise ValueError("fresh_input_requires_the_structured_market_profile")
            observation = inspect_input(
                input_payload,
                state_path=root / "observations.sqlite",
                catalog_path=catalog_path,
                source_root=source_root,
                knowledge_bundle=knowledge,
                knowledge_delivery=plan["knowledge_delivery"],
                evidence_transport=plan["evidence_transport"],
                wake_policy=ManagedWakePolicy(**plan["wake_policy"]),
                reserve=False,
            )
            packet = observation["packet"]
            capture = packet.get("market_context", {}).get("capture_started_at_ms")
            if type(capture) is not int or not 0 <= capture <= packet["frozen_at_ms"]:
                blockers.append("capture_start_unavailable")
            input_summary = {
                "packet_digest": observation["packet_digest"],
                "data_ready": packet["data_ready"],
                "cutoff_ms": packet["cutoff_ms"],
                "frozen_at_ms": packet["frozen_at_ms"],
                "expires_ms": packet["expires_ms"],
            }
            if not packet["data_ready"]:
                blockers.append("input_data_unavailable")
            if not packet["frozen_at_ms"] <= now_ms < packet["expires_ms"]:
                blockers.append("input_not_current")
            session = input_payload["session"]
            from .calendar import session_for

            verified = session_for(session["day"]) if session else None
            if session != (asdict(verified) if verified else None):
                blockers.append("session_identity_differs")
            if (
                not session
                or not session["open_ms"] < packet["cutoff_ms"] <= session["close_ms"]
                or now_ms >= session["close_ms"]
            ):
                blockers.append("outside_verified_research_session")
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
        configuration_valid = False
        blockers.append(stage + "_verification_failed")
    if input_payload is None:
        blockers.append("fresh_input_required")
    return {
        "schema_version": "ict_readonly_preflight_v1",
        "checked_at_ms": now_ms,
        "configuration_valid": configuration_valid,
        "model_start_permitted": not blockers,
        "batch_id": plan["batch_id"],
        "batch_sha256": batch.sha256,
        "execution_route": plan["execution_route"],
        "budget": budget,
        "input": input_summary,
        "blockers": list(dict.fromkeys(blockers)),
        "warnings": warnings,
        "limits": {
            "source_body_gaps": 5,
            "unresolved_claims": 62,
            "pairing": "unverified",
            "costs": "unknown_not_zero",
            "supported_execution": "local_paper_only",
            "evidence_budget_policy": "mandatory_page_and_sdk_receipts_plus_128_investigation_events_v1",
        },
        "state_written": False,
        "tasks_reserved": 0,
        "models_started": 0,
        "exchange_execution_enabled": False,
        "runtime_ready": False,
        "note": "Readiness snapshot only; no model-call approval, credential check or authorization is created by this report.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-plan", type=Path, required=True)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--input", type=Path)
    args = parser.parse_args(argv)
    result = inspect_readiness(
        ResearchBatch.load(args.batch_plan),
        state_root=args.state_root,
        now_ms=int(time.time() * 1000),
        catalog_path=args.catalog,
        source_root=args.source,
        input_payload=json.loads(args.input.read_bytes()) if args.input else None,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["model_start_permitted"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

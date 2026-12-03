"""Explicit low-frequency policy; stable factual events and global local-study budgets."""

import json
from dataclasses import dataclass
from decimal import Decimal

from .wake import FIVE_MINUTES, WakePolicy, WakeStore, Watch, _hash, _integer, _json


@dataclass(frozen=True)
class ManagedWakePolicy(WakePolicy):
    protocol: str = "ict_managed_wake_v1"
    full_review_interval_ms: int = 3600000
    pending_review_interval_ms: int = 1800000
    active_review_interval_ms: int = 900000
    management_reserve: int = 8

    def __post_init__(self):
        super().__post_init__()
        if (
            self.protocol != "ict_managed_wake_v1"
            or self.full_review_interval_ms > 3600000
            or self.max_total_jobs > 20
            or self.max_daily_jobs > 20
            or type(self.management_reserve) is not int
            or not 0 < self.management_reserve < min(self.max_daily_jobs, self.max_total_jobs)
        ):
            raise ValueError("managed research policy must retain the bounded batch and reserve")
        for value in (self.pending_review_interval_ms, self.active_review_interval_ms):
            if type(value) is not int or not FIVE_MINUTES <= value <= self.full_review_interval_ms:
                raise ValueError("managed review intervals must be finite and within the panorama")


def policy_from_dict(value):
    return (ManagedWakePolicy if value.get("protocol") == "ict_managed_wake_v1" else WakePolicy)(
        **value
    )


def wake_store(path, scope, policy):
    return (ManagedWakeStore if isinstance(policy, ManagedWakePolicy) else WakeStore)(
        path, scope, policy
    )


def watch_identity(watch):
    definition = {"market": ["OKX", "last", "5m", watch.symbol], "kind": watch.kind}
    for field in ("lower", "upper", "level", "due_ms"):
        value = getattr(watch, field)
        definition[field] = format(value.normalize(), "f") if isinstance(value, Decimal) else value
    return _hash(definition)


class ManagedWakeStore(WakeStore):
    def __init__(self, path, scope, policy):
        if not isinstance(policy, ManagedWakePolicy):
            raise TypeError("managed store requires its explicit policy")
        super().__init__(path, scope, policy)
        with self._transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS ict_managed_watch (
                  identity TEXT PRIMARY KEY, armed INTEGER NOT NULL, last_cutoff INTEGER,
                  first_fired INTEGER, last_fired INTEGER, last_exit INTEGER,
                  suppressed INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS ict_managed_expiry (
                  identity TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS ict_managed_deadline (
                  scope TEXT PRIMARY KEY, due_ms INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS ict_managed_lifecycle (
                  id TEXT PRIMARY KEY, payload TEXT NOT NULL, observed_at_ms INTEGER NOT NULL,
                  market_at_ms INTEGER NOT NULL, consumed_job TEXT);
                CREATE TABLE IF NOT EXISTS ict_research_history_state (
                  id INTEGER PRIMARY KEY CHECK(id=1), sha256 TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS ict_research_carryover (
                  slot_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS ict_research_batch (
                  batch_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, manifest TEXT NOT NULL, stop_reason TEXT);
                CREATE TABLE IF NOT EXISTS ict_research_active_batch (
                  id INTEGER PRIMARY KEY CHECK(id=1), batch_id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS ict_research_attempt (
                  job_id TEXT PRIMARY KEY, batch_id TEXT NOT NULL, claimed_at_ms INTEGER NOT NULL);
            """)

    def install_history(self, history):
        from .research_budget import install_history

        with self._transaction() as db:
            install_history(db, history)

    def register_batch(self, batch):
        from .research_batch import register_batch

        with self._transaction() as db:
            register_batch(db, batch)

    def entry_admission_reason(self, identity, *, response, metrics, delivered_at_ms):
        from .research_batch import entry_admission_reason

        with self._transaction() as db:
            return entry_admission_reason(
                db, identity, response=response, metrics=metrics, delivered_at_ms=delivered_at_ms
            )

    def notify_lifecycle(self, event_id, payload, *, observed_at_ms):
        _integer(observed_at_ms, "event observation")
        _integer(payload["market_at_ms"], "event market time")
        if (
            not isinstance(event_id, str)
            or not 1 <= len(event_id) <= 160
            or len(_json(payload)) > 8000
        ):
            raise ValueError("lifecycle notification must have a bounded identity and payload")
        if payload["market_at_ms"] > observed_at_ms:
            raise ValueError("lifecycle observation precedes event")
        with self._transaction() as db:
            row = db.execute(
                "SELECT payload FROM ict_managed_lifecycle WHERE id=?", (event_id,)
            ).fetchone()
            if row:
                if row["payload"] != _json(payload):
                    raise ValueError("conflicting lifecycle event")
                return False
            db.execute(
                "INSERT INTO ict_managed_lifecycle VALUES(?,?,?,?,NULL)",
                (event_id, _json(payload), observed_at_ms, payload["market_at_ms"]),
            )
            return True

    @staticmethod
    def _eligible_events(db, item):
        return db.execute(
            "SELECT * FROM ict_managed_lifecycle WHERE consumed_job IS NULL "
            "AND observed_at_ms<=? AND market_at_ms<=? ORDER BY id",
            (item.observed_at_ms, item.cutoff_ms),
        ).fetchall()

    def _event_reasons(self, db, state, item):
        reasons = set()
        deadline = db.execute(
            "SELECT due_ms FROM ict_managed_deadline WHERE scope=?", (self.scope,)
        ).fetchone()
        if state["last_review"] is None:
            reasons.add("initial_review")
        elif deadline and item.cutoff_ms >= deadline["due_ms"]:
            reasons.add("review_due")
        for event in self._eligible_events(db, item):
            reasons.add("lifecycle:" + event["id"])
        for raw in json.loads(state["watches"]):
            watch = Watch.parse(raw)
            if item.cutoff_ms < watch.available_ms:
                continue
            key = watch_identity(watch)
            row = db.execute("SELECT * FROM ict_managed_watch WHERE identity=?", (key,)).fetchone()
            if row is None:
                raise ValueError("managed watch lacks its durable installation")
            if item.cutoff_ms >= watch.expires_ms:
                expiry = _hash([key, watch.expires_ms])
                if not db.execute(
                    "SELECT 1 FROM ict_managed_expiry WHERE identity=?", (expiry,)
                ).fetchone():
                    reasons.add(f"watch:{watch.id}:expired")
                    db.execute("INSERT INTO ict_managed_expiry VALUES(?)", (expiry,))
                continue
            if row["last_cutoff"] is not None and item.cutoff_ms <= row["last_cutoff"]:
                continue
            event = self._event(watch, item, state)
            armed = bool(row["armed"])
            if armed and event:
                reasons.add(f"watch:{watch.id}:{event}")
                db.execute(
                    "UPDATE ict_managed_watch SET armed=0,last_cutoff=?,first_fired=COALESCE(first_fired,?),last_fired=? WHERE identity=?",
                    (item.cutoff_ms, item.cutoff_ms, item.cutoff_ms, key),
                )
            else:
                outside = (
                    (watch.kind == "zone_touch" and not watch.lower <= item.close <= watch.upper)
                    or (watch.kind == "close_cross_above" and item.close <= watch.level)
                    or (watch.kind == "close_cross_below" and item.close >= watch.level)
                )
                # Rearm on a later confirmed outside close, never infer two intrabar events.
                rearm = (
                    not armed
                    and outside
                    and (row["last_fired"] is None or item.cutoff_ms > row["last_fired"])
                )
                db.execute(
                    "UPDATE ict_managed_watch SET armed=?,last_cutoff=?,last_exit=CASE WHEN ? THEN ? ELSE last_exit END,suppressed=suppressed+? WHERE identity=?",
                    (
                        int(armed or rearm),
                        item.cutoff_ms,
                        int(rearm),
                        item.cutoff_ms,
                        int(bool(event) and not armed),
                        key,
                    ),
                )
        return reasons

    def _has_active(self, db, state):
        return (
            db.execute("SELECT 1 FROM ict_wake_job WHERE outcome IS NULL LIMIT 1").fetchone()
            is not None
        )

    def _allocation(self, db, session, item, context, reasons):
        from .research_budget import missing_history_slots

        inherited = missing_history_slots(db)
        total = db.execute("SELECT COUNT(*) FROM ict_wake_job").fetchone()[0]
        used = db.execute(
            "SELECT COUNT(*) FROM ict_wake_job WHERE day=?", (session.day,)
        ).fetchone()[0]
        opportunities = db.execute(
            "SELECT COUNT(*) FROM ict_wake_job WHERE day=? AND COALESCE(json_extract(payload,'$.scheduling_context.budget_kind'),'opportunity')='opportunity'",
            (session.day,),
        ).fetchone()[0]
        batch_opportunities = db.execute(
            "SELECT COUNT(*) FROM ict_wake_job WHERE COALESCE(json_extract(payload,'$.scheduling_context.budget_kind'),'opportunity')='opportunity'"
        ).fetchone()[0]
        total += len(inherited)
        batch_opportunities += len(inherited)
        inherited_today = sum(r["day"] == session.day for r in inherited)
        used += inherited_today
        opportunities += inherited_today
        management = (context or {}).get("execution_state_status") in (
            "pending",
            "open",
            "ambiguous",
        ) or any(r.startswith("lifecycle:") for r in reasons)
        from .research_batch import batch_allocation

        batch = batch_allocation(db, item, management=management)
        if isinstance(batch, str):
            return batch
        if total >= self.policy.max_total_jobs:
            return "budget_exhausted"
        if used >= self.policy.max_daily_jobs:
            return "management_budget_exhausted" if management else "entry_budget_exhausted"
        if not management and (
            opportunities >= self.policy.max_daily_jobs - self.policy.management_reserve
            or batch_opportunities >= self.policy.max_total_jobs - self.policy.management_reserve
        ):
            return "entry_budget_exhausted"
        events = self._eligible_events(db, item)
        return {
            "scheduling_context": {
                "protocol": self.policy.protocol,
                "policy": self.policy.__dict__,
                **batch,
                "budget_kind": "management" if management else "opportunity",
                "entry_allowed": not management,
                "lifecycle_event_ids": [r["id"] for r in events],
                "lifecycle_events": [
                    json.loads(r["payload"]) | {"observed_at_ms": r["observed_at_ms"]}
                    for r in events
                ],
                "global_batch_used_before": total,
                "day_used_before": used,
                "inherited_task_slots": len(inherited),
                "history_sha256": (
                    db.execute(
                        "SELECT sha256 FROM ict_research_history_state WHERE id=1"
                    ).fetchone()
                    or {"sha256": None}
                )["sha256"],
            }
        }

    def metrics(self, day):
        from .research_budget import missing_history_slots

        with self._transaction() as db:
            inherited = missing_history_slots(db)
            rows = db.execute("SELECT day,payload,outcome,receipt FROM ict_wake_job").fetchall()
            payloads = [json.loads(r["payload"]) for r in rows]
            opportunities = sum(
                p.get("scheduling_context", {}).get("budget_kind", "opportunity") == "opportunity"
                for p in payloads
            )
            day_rows = [(r, p) for r, p in zip(rows, payloads, strict=True) if r["day"] == day]
            day_opportunities = sum(
                p.get("scheduling_context", {}).get("budget_kind", "opportunity") == "opportunity"
                for _, p in day_rows
            )
            free = max(
                0,
                min(
                    self.policy.max_total_jobs - len(rows) - len(inherited),
                    self.policy.max_daily_jobs
                    - len(day_rows)
                    - sum(r["day"] == day for r in inherited),
                ),
            )
            entry_free = max(
                0,
                min(
                    free,
                    self.policy.max_total_jobs
                    - self.policy.management_reserve
                    - opportunities
                    - len(inherited),
                    self.policy.max_daily_jobs
                    - self.policy.management_reserve
                    - day_opportunities
                    - sum(r["day"] == day for r in inherited),
                ),
            )
            reasons = {}
            known_calls = 0
            unknown_calls = 0
            all_metrics = []
            daily_metrics = []
            for row, payload in zip(rows, payloads, strict=True):
                for reason in payload["reasons"]:
                    category = (
                        "watch"
                        if reason.startswith("watch:")
                        else "lifecycle"
                        if reason.startswith("lifecycle:")
                        else reason
                    )
                    reasons[category] = reasons.get(category, 0) + 1
                result = (json.loads(row["receipt"]) if row["receipt"] else {}).get("result", {})
                called = result.get("response", {}).get("model_called", result.get("model_called"))
                known_calls += called is True
                unknown_calls += called is None
                all_metrics.append(result.get("metrics"))
                if row["day"] == day:
                    daily_metrics.append(result.get("metrics"))
            deadline = db.execute(
                "SELECT due_ms FROM ict_managed_deadline WHERE scope=?", (self.scope,)
            ).fetchone()
            from .research_batch import active_batch

            active = active_batch(db)
            batch_status = None
            if active:
                plan = json.loads(active["manifest"])
                used = [
                    p
                    for p in payloads
                    if p.get("scheduling_context", {}).get("batch_id") == active["batch_id"]
                ]
                batch_status = {
                    "batch_id": active["batch_id"],
                    "sha256": active["sha256"],
                    "stop_reason": active["stop_reason"],
                    "starts_ms": plan["starts_ms"],
                    "ends_ms": plan["ends_ms"],
                    "remaining_tasks": max(0, plan["max_new_tasks"] - len(used)),
                    "remaining_opportunity_tasks": max(
                        0,
                        plan["max_new_opportunity_tasks"]
                        - sum(
                            p["scheduling_context"]["budget_kind"] == "opportunity" for p in used
                        ),
                    ),
                }
            return {
                "protocol": self.policy.protocol,
                "scope": "all_scopes_in_this_ict_state_database",
                "claimed_tasks": len(rows),
                "inherited_task_slots": len(inherited),
                "charged_task_slots": len(rows) + len(inherited),
                "research_batch": batch_status,
                "known_model_calls": known_calls,
                "model_call_status_unknown_tasks": unknown_calls,
                "day_claimed_tasks": len(day_rows),
                "entry_tasks_remaining": entry_free,
                "management_tasks_remaining": free,
                "management_claimed_tasks": len(rows) - opportunities,
                "trigger_counts": reasons,
                "suppressed_watch_observations": db.execute(
                    "SELECT COALESCE(SUM(suppressed),0) FROM ict_managed_watch"
                ).fetchone()[0],
                "pending_lifecycle_events": db.execute(
                    "SELECT COUNT(*) FROM ict_managed_lifecycle WHERE consumed_job IS NULL"
                ).fetchone()[0],
                "next_review_ms": deadline["due_ms"] if deadline else None,
                "failed_tasks": sum(r["outcome"] in ("failed", "expired") for r in rows),
                "model_cost": None,
                "daily_policy_is_engineering_candidate": True,
                "analysis_metrics": self._metric_summary(all_metrics, daily_metrics),
            }

    @staticmethod
    def _metric_summary(all_metrics, daily_metrics):
        from .metrics import summarize_metrics

        return {
            "all_claimed_tasks": summarize_metrics(all_metrics),
            "day_claimed_tasks": summarize_metrics(daily_metrics),
            "day_basis": "new_york_task_claim_day_not_token_event_time",
        }

    def _interval(self, status, watches=False):
        if status in ("open", "ambiguous"):
            return self.policy.active_review_interval_ms
        if status == "pending" or watches:
            return self.policy.pending_review_interval_ms
        return self.policy.full_review_interval_ms

    def _after_claim(self, db, job_id, payload):
        context = payload.get("frozen_context", {})
        due = payload["cutoff_ms"] + self._interval(context.get("execution_state_status"))
        db.execute("INSERT OR REPLACE INTO ict_managed_deadline VALUES(?,?)", (self.scope, due))
        for identity in payload["scheduling_context"]["lifecycle_event_ids"]:
            db.execute(
                "UPDATE ict_managed_lifecycle SET consumed_job=? WHERE id=? AND consumed_job IS NULL",
                (job_id, identity),
            )

    def _after_finish(self, db, job, terminal):
        from .research_batch import finish_batch

        finish_batch(db, job, terminal)
        if terminal["outcome"] != "completed":
            return
        cutoff = job["cutoff_ms"]
        close = Decimal(job["prices"][2])
        for raw in terminal["watches"]:
            watch = Watch.parse(raw)
            key = watch_identity(watch)
            row = db.execute("SELECT * FROM ict_managed_watch WHERE identity=?", (key,)).fetchone()
            if row is None:
                satisfied = watch.kind == "zone_touch" and watch.lower <= close <= watch.upper
                db.execute(
                    "INSERT INTO ict_managed_watch(identity,armed,last_cutoff) VALUES(?,?,?)",
                    (key, int(not satisfied), cutoff),
                )
            elif (
                not row["armed"]
                and watch.kind == "zone_touch"
                and not watch.lower <= close <= watch.upper
                and (row["last_fired"] is None or cutoff > row["last_fired"])
            ):
                db.execute(
                    "UPDATE ict_managed_watch SET armed=1,last_exit=?,last_cutoff=MAX(last_cutoff,?) WHERE identity=?",
                    (cutoff, cutoff, key),
                )
        validated = (terminal.get("result") or {}).get("validated", {})
        draft = validated.get("draft", {})
        status = job.get("frozen_context", {}).get("execution_state_status")
        if draft.get("action") == "propose_entry" and validated.get(
            "execution_disposition", {}
        ).get("eligible", True):
            status = "pending"
        cap = cutoff + self._interval(status, bool(terminal["watches"]))
        model_due = draft.get("handoff", {}).get("review_by_ms", cap)
        _integer(model_due, "model review deadline")
        db.execute(
            "INSERT OR REPLACE INTO ict_managed_deadline VALUES(?,?)",
            (self.scope, min(cap, model_due)),
        )

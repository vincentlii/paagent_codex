"""Local ICT study host: frozen decisions, durable simulation and observation."""

from __future__ import annotations

import argparse
import copy
import json
import signal
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from pa_agent.config.paths import resolve_runtime_paths
from pa_agent.execution.demo_worker import WorkerLock
from pa_agent.ict_bot.calendar import session_for
from pa_agent.ict_bot.decision import validate_decision
from pa_agent.ict_bot.delivery import CURATED, POLICIES, TRANSPORTS
from pa_agent.ict_bot.managed_wake import (
    ManagedWakePolicy,
    ManagedWakeStore,
    policy_from_dict,
    wake_store,
)
from pa_agent.ict_bot.market import OkxStudySource
from pa_agent.ict_bot.presentation import publish_observation
from pa_agent.ict_bot.replay import decimal_fields
from pa_agent.ict_bot.runtime import RunnerConfig, freeze_job, run_codex
from pa_agent.ict_bot.simulation import Command, Plan, Simulation, _payload
from pa_agent.ict_bot.snapshot import Candle, PricePacket
from pa_agent.ict_bot.study import (
    CATALOG,
    SOURCE,
    inspect_input,
    load_curated_knowledge,
    load_knowledge,
)
from pa_agent.ict_bot.wake import WakePolicy, WakeStore, _hash
from pa_agent.operations.runtime_state import _atomic_write_json


class NotificationUnavailable(ValueError):
    """New entries stop while the independent protection path continues."""


class Journal:
    """One Host-owned normalized-unit simulation, with immutable replay inputs."""

    def __init__(self, path):
        self.path = Path(path)
        self.data = (
            json.loads(self.path.read_text(encoding="utf-8"))
            if self.path.exists()
            else {
                "schema_version": "ict_simulation_journal_v1",
                "plans": {},
                "active": None,
                "applied_jobs": [],
                "last_decision": None,
            }
        )
        if self.data["schema_version"] != "ict_simulation_journal_v1":
            raise ValueError("unsupported ICT simulation journal")
        self.generation = 0

    @contextmanager
    def _update(self):
        previous = self.data
        self.data = copy.deepcopy(previous)
        try:
            yield
            if self.data != previous:
                _atomic_write_json(self.path, self.data)
                self.generation += 1
        except BaseException:
            self.data = previous
            raise

    def _simulation(self, plan_id=None):
        plan_id = plan_id or self.data["active"]
        if plan_id is None:
            return None
        document = self.data["plans"][plan_id]
        result = Simulation(Plan(**decimal_fields(document["plan"], ("entry", "stop", "target"))))
        for event in document["events"]:
            if event["kind"] == "bar":
                result.advance(Candle.from_dict(event["value"]))
            else:
                result.queue(Command(**decimal_fields(event["value"], ("fraction", "new_stop"))))
        return result

    def state(self):
        value = self._simulation()
        return value.to_dict() if value else None

    def apply(self, job_id, result):
        if job_id in self.data["applied_jobs"]:
            return
        with self._update():
            self._apply(job_id, result)

    def _apply(self, job_id, result):
        if result.plan is not None:
            old = self.state()
            if old is not None and old["status"] not in ("closed", "expired", "cancelled"):
                raise ValueError("cannot replace an active or uncertain simulation")
            self.data["plans"][result.plan.id] = {"plan": _payload(result.plan), "events": []}
            self.data["active"] = result.plan.id
        if result.command is not None:
            sim = self._simulation()
            if sim is None:
                raise ValueError("missing managed simulation")
            sim.queue(result.command)
            self.data["plans"][self.data["active"]]["events"].append(
                {"kind": "command", "value": _payload(result.command)}
            )
        self.data["applied_jobs"].append(job_id)
        self.data["last_decision"] = result.to_dict()

    def advance(self, bars):
        with self._update():
            self._advance(bars)

    def _advance(self, bars):
        sim = self._simulation()
        if sim is None:
            return
        events = self.data["plans"][self.data["active"]]["events"]
        seen = {event["value"]["open_ms"] for event in events if event["kind"] == "bar"}
        for bar in sorted(bars, key=lambda b: b.open_ms):
            if bar.open_ms < (sim.plan.available_ms // 60_000 + 1) * 60_000:
                continue
            sim.advance(bar)  # Revising an already-consumed price is an error.
            if bar.open_ms not in seen:
                events.append({"kind": "bar", "value": bar.to_dict()})
                seen.add(bar.open_ms)
        if len(events) > 100_000:
            raise ValueError("simulation journal requires explicit archival")

    def summary(self):
        state = self.state()
        outcomes = [self._simulation(key).to_dict() for key in self.data["plans"]]
        return {
            "status": state["status"] if state else "not_started",
            "revision": state["revision"] if state else None,
            "gross_r": state["gross_r"] if state else None,
            "net_r": None,
            "closed_trades": sum(x["status"] == "closed" for x in outcomes),
            "ambiguous": sum(x["status"] == "ambiguous" for x in outcomes),
            "cost_coverage": "unknown",
            "fill_basis": "ohlc_counterfactual",
        }

    def lifecycle_notifications(self):
        """Replay durable inputs; bind changes to the bar that made them knowable."""
        notifications = []
        for plan_id, document in self.data["plans"].items():
            sim = Simulation(Plan(**decimal_fields(document["plan"], ("entry", "stop", "target"))))
            commands = {}
            for event in document["events"]:
                if event["kind"] == "command":
                    command = Command(**decimal_fields(event["value"], ("fraction", "new_stop")))
                    commands[command.id] = command
                    sim.queue(command)
                    continue
                bar = Candle.from_dict(event["value"])
                previous_events, previous_results = len(sim.events), len(sim.command_results)
                sim.advance(bar)
                for index in range(previous_events, len(sim.events)):
                    source = sim.events[index]
                    payload = {
                        "plan_id": plan_id,
                        "kind": source["kind"],
                        "market_at_ms": source["at_ms"],
                        "source_known_at_ms": bar.known_at_ms,
                        "source_event": source,
                        "event_index": index,
                        "state_after_bar": sim.status,
                    }
                    notifications.append((_hash(payload), payload))
                for source in sim.command_results[previous_results:]:
                    command = commands[source["id"]]
                    if source["status"] == "applied" and command.action != "cancel":
                        continue
                    payload = {
                        "plan_id": plan_id,
                        "kind": (
                            "cancelled" if source["status"] == "applied" else "management_rejected"
                        ),
                        "market_at_ms": source["effective_ms"],
                        "source_known_at_ms": bar.known_at_ms,
                        "source_event": source,
                    }
                    notifications.append((_hash(payload), payload))
        return notifications


class StudyHost:
    def __init__(
        self,
        root,
        *,
        runner_config=None,
        model_runner=run_codex,
        catalog_path=CATALOG,
        source_root=SOURCE,
        clock_ms=None,
        knowledge_delivery=None,
        wake_policy=None,
    ):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = WorkerLock(self.root / "host.lock")
        self.config, self.model_runner = runner_config, model_runner
        self.knowledge_delivery = knowledge_delivery or (
            runner_config.knowledge_delivery if runner_config else "full_research_v1"
        )
        if self.knowledge_delivery not in (*POLICIES, CURATED) or (
            runner_config is not None
            and self.knowledge_delivery != runner_config.knowledge_delivery
        ):
            raise ValueError("ICT Host knowledge delivery differs from its runner")
        self.wake_policy = wake_policy or (
            ManagedWakePolicy() if self.knowledge_delivery == CURATED else WakePolicy()
        )
        if isinstance(self.wake_policy, ManagedWakePolicy) and self.knowledge_delivery != CURATED:
            raise ValueError("managed scheduling requires the explicit curated decision chain")
        self._notified_generation = None
        self._lifecycle_store = None
        self.catalog_path, self.source_root = catalog_path, source_root
        self.knowledge = (
            load_curated_knowledge(catalog_path, source_root)
            if self.knowledge_delivery == CURATED
            else load_knowledge(
                catalog_path, source_root, include_reference=runner_config is not None
            )
        )
        self.clock = clock_ms or (lambda: int(time.time() * 1000))
        self.journal = Journal(self.root / "journal.json")
        self.pool, self.future = ThreadPoolExecutor(max_workers=1), None
        self.pending_path = self.root / "pending.json"
        self.pending = (
            json.loads(self.pending_path.read_text(encoding="utf-8"))
            if self.pending_path.exists()
            else None
        )
        self.last_observation = None
        self.failure = None
        self.batch = None
        if runner_config is not None and runner_config.batch_plan is not None:
            from .research_batch import ResearchBatch
            from .research_budget import ResearchHistory

            if self.knowledge_delivery != CURATED:
                raise ValueError("research batch requires the curated pipeline")
            self.batch = ResearchBatch.load(runner_config.batch_plan)
            self.batch.check(state_root=self.root, require_approved=True)
            plan = self.batch.to_dict()
            if (
                plan["wake_policy"] != asdict(self.wake_policy)
                or plan["catalog_sha256"] != self.knowledge["catalog_sha256"]
            ):
                raise ValueError("batch knowledge or scheduler differs from Host")
            store = ManagedWakeStore(
                self.root / "observations.sqlite", "ict-batch-registration-v1", self.wake_policy
            )
            store.install_history(
                ResearchHistory.from_bytes(
                    (Path(catalog_path).parent / "research_history.json").read_bytes()
                )
            )
            store.register_batch(self.batch)
        self._recover_orphans()
        # Starting new models and reading source evidence for recovery are
        # different permissions. A saved receipt must remain recoverable when
        # the operator restarts in observe-only mode.
        self._recovery_knowledge = None
        if (
            self.pending is not None
            and self.pending["observation"].get("knowledge_delivery") != CURATED
            and "reference_knowledge" not in self.knowledge
        ):
            if self.knowledge_delivery == CURATED:
                self._recovery_knowledge = load_knowledge(
                    catalog_path, source_root, include_reference=True
                )
            else:
                self.knowledge = load_knowledge(catalog_path, source_root, include_reference=True)

    def _recover_orphans(self):
        for reserved in WakeStore.unfinished(self.root / "observations.sqlite"):
            if self.pending and self.pending["observation"]["wake"]["job_id"] == reserved["id"]:
                continue
            store = wake_store(
                self.root / "observations.sqlite",
                reserved["scope"],
                policy_from_dict(reserved["policy"]),
            )
            job_root = self.root / "jobs" / reserved["id"]
            if not (job_root / "job.json").exists():
                # A model starts only after job + pending have been persisted.
                store.finish(
                    reserved["id"],
                    "failed",
                    finished_at_ms=self.clock(),
                    result={"reason": "interrupted_before_job_publication", "model_called": False},
                )
                continue
            from pa_agent.ict_bot.runtime import open_job

            job = open_job(job_root)
            runs_root = self.config.runs_root if self.config else self.root / "runs"
            run_path = Path(runs_root).resolve() / job["job_digest"]
            if not run_path.exists():
                store.finish(
                    reserved["id"],
                    "failed",
                    finished_at_ms=self.clock(),
                    result={"reason": "interrupted_before_model_start", "model_called": False},
                )
                continue
            if self.pending is not None:
                raise ValueError("multiple unresolved ICT attempts require reconciliation")
            observation = {
                **reserved["frozen_context"],
                "scope": reserved["scope"],
                "wake": {
                    "status": "busy",
                    "job_id": reserved["id"],
                    "reasons": reserved["reasons"],
                },
            }
            self.pending = {
                "observation": observation,
                "job_root": str(job_root),
                "run_path": str(run_path),
            }
            _atomic_write_json(self.pending_path, self.pending)

    def _store(self, observation):
        policy = policy_from_dict(observation.get("scheduling_policy", {}))
        return wake_store(self.root / "observations.sqlite", observation["scope"], policy)

    def _queue_lifecycle(self):
        if (
            not isinstance(self.wake_policy, ManagedWakePolicy)
            or self._notified_generation == self.journal.generation
        ):
            return
        if self._lifecycle_store is None:
            self._lifecycle_store = ManagedWakeStore(
                self.root / "observations.sqlite",
                "ict-lifecycle-queue-v1:" + _hash(asdict(self.wake_policy)),
                self.wake_policy,
            )
        now = self.clock()
        pending_future = False
        for identity, payload in self.journal.lifecycle_notifications():
            if payload["source_known_at_ms"] > now:
                pending_future = True
                continue
            self._lifecycle_store.notify_lifecycle(identity, payload, observed_at_ms=now)
        if not pending_future:
            self._notified_generation = self.journal.generation

    def _validate_result(self, payload, *, observation, response, delivered_at_ms):
        if observation.get("knowledge_delivery") == CURATED:
            from .curated_decision import validate_curated_decision
            from .curated_session import CuratedGateway
            from .runtime import open_job

            gateway = CuratedGateway(
                open_job(self.pending["job_root"]),
                audit_path=Path(self.pending["run_path"]) / "audit.json",
            )
            if gateway.job["packet_digest"] != observation["packet_digest"]:
                raise ValueError("curated Host observation differs from frozen task")
            return validate_curated_decision(
                payload,
                gateway=gateway,
                delivered_at_ms=delivered_at_ms,
                simulation=self.journal.state(),
            )
        return validate_decision(
            payload,
            job_id=observation["wake"]["job_id"],
            packet=PricePacket(
                json.dumps(observation["packet"], sort_keys=True, separators=(",", ":"))
            ),
            knowledge=self._recovery_knowledge or self.knowledge,
            delivered_at_ms=delivered_at_ms,
            simulation=self.journal.state(),
            read_unit_ids=response.get("read_unit_ids", ()),
            read_claim_ids=response.get("read_claim_ids", ()),
            read_case_ids=response.get("read_case_ids", ()),
            knowledge_delivery=observation.get("knowledge_delivery", "full_research_v1"),
        )

    def reconcile(self):
        if self.pending is None:
            return
        observation = self.pending["observation"]
        store = self._store(observation)
        job_id = observation["wake"]["job_id"]
        existing = store.job(job_id)
        if existing["outcome"] is not None:
            saved = (existing["receipt"] or {}).get("result", {})
            if saved.get("validated") and job_id not in self.journal.data["applied_jobs"]:
                decision = saved["validated"]
                # Restore the already-validated historical delivery, never rebase.
                result = self._validate_result(
                    decision["draft"],
                    observation=observation,
                    response=saved.get("response", {}),
                    delivered_at_ms=decision["delivered_at_ms"],
                )
                admission = decision.get("execution_disposition", {}).get("admission_stop_reason")
                if admission:
                    from .paper import refuse_new_entry

                    result = refuse_new_entry(result, admission)
                self.journal.apply(job_id, result)
            self.pending_path.unlink(missing_ok=True)
            self.pending = None
            return
        if self.future is not None:
            if not self.future.done():
                return
            try:
                response = self.future.result()
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                response = {"status": "failed", "failure": "model_attempt_failed", "usage": None}
            self.future = None
        else:
            result_path = Path(self.pending["run_path"]) / "result.json"
            if not result_path.exists():
                self.failure = "interrupted_attempt_requires_reconciliation"
                return  # Unknown running process/result is never auto-recalled.
            response = json.loads(result_path.read_text(encoding="utf-8"))
        delivered = self.clock()
        saved = {"response": response}
        from .metrics import decision_metrics

        saved["metrics"] = decision_metrics(
            observation["packet"], response, delivered_at_ms=delivered
        )
        outcome, watches, validated = "failed", (), None
        try:
            if response["status"] == "completed":
                validated = self._validate_result(
                    response["draft"],
                    observation=observation,
                    response=response,
                    delivered_at_ms=delivered,
                )
                batch_id = observation.get("scheduling_context", {}).get("batch_id")
                if batch_id:
                    from .paper import refuse_new_entry

                    stop = store.entry_admission_reason(
                        batch_id,
                        response=response,
                        metrics=saved["metrics"],
                        delivered_at_ms=delivered,
                    )
                    if stop:
                        validated = refuse_new_entry(validated, stop)
                saved["validated"] = validated.to_dict()
                outcome, watches = "completed", validated.watches
            else:
                self.failure = response.get("failure", "model_failure")
        except (ValueError, TypeError, KeyError):
            outcome = "expired" if delivered >= observation["packet"]["expires_ms"] else "failed"
            self.failure = "expired_or_invalid_decision"
        # Receipt + new watches are atomic. Applying its simulation command is
        # replayable after a crash using this immutable saved receipt.
        store.finish(job_id, outcome, finished_at_ms=delivered, watches=watches, result=saved)
        if validated:
            self.journal.apply(job_id, validated)
            self.failure = None
        self.pending_path.unlink(missing_ok=True)
        self.pending = None

    def advance_path(self, bars):
        self.reconcile()  # Recover accepted commands before consuming later prices.
        self.journal.advance(bars)
        try:
            self._queue_lifecycle()
        except (OSError, ValueError, sqlite3.Error):
            self.failure = "management_notification_unavailable"

    def step(self, payload):
        self.reconcile()
        try:
            self._queue_lifecycle()
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.failure = "management_notification_unavailable"
            raise NotificationUnavailable("management_notification_unavailable") from exc
        state = self.journal.state()
        observation = inspect_input(
            payload,
            state_path=self.root / "observations.sqlite",
            catalog_path=self.catalog_path,
            source_root=self.source_root,
            knowledge_bundle=self.knowledge,
            knowledge_delivery=self.knowledge_delivery,
            wake_policy=self.wake_policy,
            execution_state_status=state["status"] if state else None,
            evidence_transport=(
                self.config.evidence_transport
                if self.config
                else (
                    "direct_mcp_batches_v1"
                    if self.knowledge_delivery == CURATED
                    else "code_mode_pages_v1"
                )
            ),
        )
        self.last_observation = observation
        if isinstance(self.wake_policy, ManagedWakePolicy):
            day = (
                datetime.fromtimestamp(
                    observation["packet"]["cutoff_ms"] / 1000, ZoneInfo("America/New_York")
                )
                .date()
                .isoformat()
            )
            observation["scheduling"] = self._store(observation).metrics(day)
            if observation["wake"]["status"] in (
                "budget_exhausted",
                "entry_budget_exhausted",
                "management_budget_exhausted",
                "batch_stopped",
                "batch_outside_window",
                "batch_budget_exhausted",
                "batch_opportunity_budget_exhausted",
            ):
                self.failure = (
                    "llm_management_stopped_protection_continues"
                    if state and state["status"] in ("pending", "open", "ambiguous")
                    else observation["wake"]["status"]
                )
        if observation["wake"]["status"] == "ready" and self.config is not None:
            if self.pending is not None:
                raise ValueError("a prior ICT scope still has an unresolved attempt")
            job_id = observation["wake"]["job_id"]
            jobs_root = self.root / "jobs"
            if jobs_root.exists() and len(list(jobs_root.iterdir())) >= 20:
                self._store(observation).finish(
                    job_id,
                    "cancelled",
                    finished_at_ms=self.clock(),
                    result={"reason": "total_diagnostic_budget_exhausted"},
                )
            else:
                try:
                    self._start(observation, jobs_root / job_id)
                except (OSError, ValueError, RuntimeError):
                    # No worker can start before the pending pointer is durable.
                    # Startup also reconciles this gap if the process is killed.
                    if self.future is None:
                        self._store(observation).finish(
                            job_id,
                            "failed",
                            finished_at_ms=self.clock(),
                            result={"reason": "job_publication_failed", "model_called": False},
                        )
                        self.pending = None
                        self.pending_path.unlink(missing_ok=True)
                    raise
        return observation

    def _start(self, observation, root):
        packet = PricePacket(
            json.dumps(observation["packet"], sort_keys=True, separators=(",", ":"))
        )
        if self.knowledge_delivery == CURATED:
            from .curated_session import freeze_curated_job

            job = freeze_curated_job(
                root,
                job_id=observation["wake"]["job_id"],
                packet=packet,
                knowledge=self.knowledge["curated"],
                scope=self.knowledge["support"],
                catalog_bytes=self.knowledge["catalog_bytes"],
                previous=self.journal.data["last_decision"],
                simulation=self.journal.state(),
                audit_scope_bytes=self.knowledge["audit_scope_bytes"],
                discovery_terms_bytes=self.knowledge["discovery_terms_bytes"],
                context_delivery="scoped_context_v1",
                decision_protocol="ict_decision_draft_v2",
                scheduling_context=observation.get("scheduling_context"),
                price_delivery=(
                    "lossless_price_table_v1"
                    if packet.to_dict().get("market_context")
                    else "raw_json_v1"
                ),
            )
        else:
            job = freeze_job(
                root,
                job_id=observation["wake"]["job_id"],
                packet=packet,
                knowledge=self.knowledge,
                source_root=self.source_root,
                previous=self.journal.data["last_decision"],
                simulation=self.journal.state(),
                knowledge_delivery=self.config.knowledge_delivery,
                evidence_transport=self.config.evidence_transport,
            )
        self.pending = {
            "observation": observation,
            "job_root": job["root"],
            "run_path": str(Path(self.config.runs_root).resolve() / job["job_digest"]),
        }
        _atomic_write_json(self.pending_path, self.pending)
        self.future = self.pool.submit(self.model_runner, job, self.config)

    def publish(self, paths):
        if self.last_observation is None:
            return
        observation = self.last_observation
        failure = self.failure
        if observation.get("scheduling_policy", {}).get("protocol") == "ict_managed_wake_v1":
            day = (
                datetime.fromtimestamp(self.clock() / 1000, ZoneInfo("America/New_York"))
                .date()
                .isoformat()
            )
            try:
                observation = observation | {"scheduling": self._store(observation).metrics(day)}
            except (OSError, ValueError, sqlite3.Error):
                observation = observation | {"scheduling": {}}
                failure = failure or "scheduling_metrics_unavailable"
        publish_observation(
            paths,
            observation,
            now_ms=self.clock(),
            decision=self.journal.data["last_decision"],
            simulation=self.journal.summary(),
            model_connected=self.journal.data["last_decision"] is not None,
            failure=failure,
        )

    def close(self):
        # Local simulation has no broker exposure. Do not destroy a running
        # thread: its bounded worker owns cleanup and persists the raw response.
        self.pool.shutdown(wait=True)
        try:
            self.reconcile()
        finally:
            self.lock.close()


def live_input(source, required_windows, *, data_profile=None):
    if data_profile is not None:
        from .market_context import DATA_PROFILE, PROFILE_WINDOWS

        if data_profile != DATA_PROFILE or required_windows != PROFILE_WINDOWS:
            raise ValueError("unsupported structured market data profile")
    capture = (
        source.collect(required_windows, include_market_context=True)
        if data_profile
        else source.collect(required_windows)
    )
    day = (
        datetime.fromtimestamp(capture["cutoff_ms"] / 1000, ZoneInfo("America/New_York"))
        .date()
        .isoformat()
    )
    session = session_for(day)
    return {
        "schema_version": "ict_study_input_v2" if data_profile else "ict_study_input_v1",
        "cutoff_ms": capture["cutoff_ms"],
        "frozen_at_ms": capture["frozen_at_ms"],
        "session": asdict(session) if session else None,
        "required_windows": required_windows,
        "bars": capture["bars"],
        "profile": {
            "bot_id": "zeussy_ict",
            "model": "gpt-6-luna",
            "effort": "xhigh",
            "mode": "offline_observation",
            "market_applicability_verified": False,
        },
        **(
            {"data_profile": data_profile, "market_context": capture["market_context"]}
            if data_profile
            else {}
        ),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-root", type=Path)
    parser.add_argument("--windows", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--run-model", action="store_true")
    parser.add_argument("--batch-plan", type=Path)
    parser.add_argument("--codex-home", type=Path)
    parser.add_argument("--codex-binary", default="codex")
    parser.add_argument(
        "--knowledge-delivery",
        choices=(*POLICIES, CURATED),
        default="full_research_v1",
    )
    parser.add_argument("--once", action="store_true")
    parser.add_argument(
        "--evidence-transport",
        choices=TRANSPORTS,
        default="code_mode_pages_v1",
    )
    args = parser.parse_args(argv)
    if args.run_model and args.codex_home is None:
        parser.error("--run-model requires an explicitly isolated --codex-home with ChatGPT login")
    if args.run_model and args.knowledge_delivery != CURATED:
        parser.error(
            "--run-model requires the current curated pipeline and an approved batch; old protocols remain read-only"
        )
    if args.run_model and args.knowledge_delivery == CURATED and args.batch_plan is None:
        parser.error(
            "curated --run-model requires an explicit approved --batch-plan; use preflight first"
        )
    paths = resolve_runtime_paths()
    root = args.state_root or paths.runtime_status_path.parent / "ict-study"
    config = (
        RunnerConfig(
            args.codex_home,
            root / "runs",
            args.codex_binary,
            knowledge_delivery=args.knowledge_delivery,
            evidence_transport=args.evidence_transport,
            timeout_seconds=120 if args.knowledge_delivery == CURATED else 240,
            batch_plan=args.batch_plan,
        )
        if args.run_model
        else None
    )
    request = json.loads(args.windows.read_text(encoding="utf-8"))
    if set(request) not in ({"required_windows"}, {"required_windows", "data_profile"}):
        parser.error(
            "windows file must declare required_windows and optional explicit data_profile"
        )
    if request.get("data_profile") and args.knowledge_delivery != CURATED:
        parser.error("structured market profile requires curated knowledge delivery")
    stop = threading.Event()
    for name in ("SIGINT", "SIGTERM"):
        signal.signal(getattr(signal, name), lambda *_: stop.set())
    source = OkxStudySource()
    host = StudyHost(
        root,
        runner_config=config,
        catalog_path=args.catalog,
        source_root=args.source,
        knowledge_delivery=args.knowledge_delivery,
    )
    last_cutoff, last_path_minute = None, None
    try:
        while not stop.is_set():
            try:
                path_minute = int(time.time() // 60)
                if path_minute != last_path_minute:
                    host.advance_path(source.collect_path())
                    last_path_minute = path_minute
                else:
                    host.reconcile()
                now_cutoff = int(time.time() * 1000) // 300_000 * 300_000
                if now_cutoff != last_cutoff:
                    observation = host.step(
                        live_input(
                            source,
                            request["required_windows"],
                            data_profile=request.get("data_profile"),
                        )
                    )
                    last_cutoff = observation["packet"]["cutoff_ms"]
                host.publish(paths)
            except NotificationUnavailable:
                host.failure = "management_notification_unavailable"
                host.publish(paths)
            except (OSError, ValueError, RuntimeError):
                host.failure = "input_or_recovery_unavailable"
                host.publish(paths)
            if args.once:
                break
            stop.wait(10)  # Wake checks are cheap; network paths refresh once/minute below.
    finally:
        host.close()
        source.disconnect()


if __name__ == "__main__":
    main()

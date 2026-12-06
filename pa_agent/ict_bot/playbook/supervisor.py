"""Poll public data and run the isolated forward Paper host."""

import argparse
import json
import os
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, suppress
from datetime import datetime, timedelta
from pathlib import Path

from . import first_paper
from .cost import CostPolicy, collect_quote
from .host import AFTERNOON_REPLAN, AFTERNOON_REPLAN_POLICY, Host, afternoon_replan_slot
from .measurements import (
    BRIEF_PROFILES,
    NATIVE_HISTORY_PROFILES,
    PRICING_SESSION_PROFILES,
    VOLATILITY_LOOKBACK_DAYS,
)
from .model import TOOLS_PROTOCOL, ApprovedModel, Batch, ModelResult, runtime_identity
from .playbook_market import MINUTE, NY, XYZ, ny_at
from .playbook_paper import PAPER_RECOVERY_ONLY, validate_cost_model
from .pricing_session import calendar_day_modes, nonexternal_xyz_mode
from .runner import (
    canonical,
    clock,
    collect_xyz,
    collect_xyz_background,
    digest,
    recent_archive,
    save_bars,
)
from .scenarios import MORNING_ENTRY_POLICIES


class Supervisor:
    """Advance Paper while the injected decision backend is busy."""

    def __init__(
        self,
        host,
        collect,
        cost,
        now,
        decide=None,
        background=None,
        economic=None,
        entry_gate=None,
        retrospective=None,
    ):
        self.host, self.collect, self.cost, self.now = host, collect, cost, now
        self.decide = decide
        self.background = background
        self.economic = economic
        self.entry_gate = entry_gate
        self.next_background = 0
        self.next_cost_sample = 0
        self.cost_blocker = "cost_inputs_unavailable" if cost is not None else None
        self.pool = ThreadPoolExecutor(max_workers=1) if decide else None
        self.pending = None
        self.pending_management = False
        self.retrospective = retrospective
        self.review_pending = None
        self.review_source = None
        self.review_status = {"state": "not_due"}

    def close(self):
        if self.pool is not None:
            self.pool.shutdown(wait=True, cancel_futures=True)

    def drain_pending(self, *, sleep=time.sleep):
        """Keep observations and Paper alive through one original delivery."""
        result = None
        while self.pending is not None:
            sleep(1)
            result = self.poll(allow_claim=False)
        return result

    def review_tick(self, *, wait=False):
        if self.retrospective is None:
            return {}
        from .forward_review import review_window

        day = self.host.path.stem.removeprefix("session-")
        due, _ = review_window(day)
        if self.now() < due or self.pending is not None:
            return self.review_status
        active = {
            "not_due",
            "process_assessed",
            "hypotheses_drafted",
            "source_unavailable",
            "waiting_model",
        }
        while self.review_status["state"] in active:
            try:
                if self.review_source is None:
                    state, self.review_source = self.retrospective.freeze(self.host.path)
                    if state is not None:
                        self.review_status = state
                        break
                if self.review_pending is None:
                    self.review_pending = self.pool.submit(
                        self.retrospective.advance,
                        self.host.path,
                        frozen=self.review_source,
                    )
                if not wait and not self.review_pending.done():
                    return {"state": "in_progress"}
                self.review_status = self.review_pending.result()
            except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
                self.review_status = {"state": "source_unavailable", "reason": str(exc)[:200]}
            self.review_pending = None
            if not wait or self.review_status["state"] in ("source_unavailable", "waiting_model"):
                break
        return self.review_status

    def sample_cost(self, errors):
        try:
            quote = self.cost() if self.cost is not None else None
            if quote is None:
                self.cost_blocker = "cost_inputs_unavailable"
                return False
            self.host.ingest((), quote, now=self.now())
        except (OSError, ValueError, TypeError, KeyError, ArithmeticError, sqlite3.Error) as exc:
            reason = getattr(exc, "reason", type(exc).__name__)
            self.cost_blocker = (
                "fee_terms_changed" if reason == "fee_terms_changed" else "cost_inputs_unavailable"
            )
            errors.append("cost:" + reason)
            return False
        self.cost_blocker = None
        return True

    def poll(self, *, allow_claim=True):
        errors = []
        if self.economic is not None:
            try:
                self.host.observe_calendar(self.economic(), now=self.now())
            except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
                errors.append("economic:" + type(exc).__name__)
        try:
            rows = self.collect(self.host.capture_from())
            self.host.ingest(rows, None, now=self.now())
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
            errors.append("market:" + type(exc).__name__)
        if self.background is not None and self.now() >= self.next_background:
            delay = 60 * MINUTE
            try:
                self.host.ingest(self.background(), None, now=self.now())
            except (OSError, ValueError, TypeError, KeyError) as exc:
                errors.append("background:" + type(exc).__name__)
                delay = 5 * MINUTE
            self.next_background = self.now() + delay
        if self.cost is not None and self.now() >= self.next_cost_sample:
            self.next_cost_sample = self.now() + 15_000
            self.sample_cost(errors)
        if self.pending is not None and self.pending[1].done():
            task, future = self.pending
            if (exc := future.exception()) is not None:
                self.host.receive(task, delivered=self.now(), failure=type(exc).__name__)
            else:
                returned = future.result()
                model = returned if isinstance(returned, ModelResult) else ModelResult(raw=returned)
                raw = model.raw
                admission_failure = model.admission_failure or "fresh_cost_inputs_unavailable"
                if self.pending_management and not model.admission_failure:
                    admission_failure = None
                elif raw is not None and not model.admission_failure:
                    admission_failure = None if self.sample_cost(errors) else self.cost_blocker
                if raw is None:
                    self.host.receive(
                        task, delivered=self.now(), failure=model.failure or "empty_response"
                    )
                else:
                    self.host.receive(
                        task,
                        delivered=self.now(),
                        raw=raw,
                        admission_failure="market_capture_failed"
                        if any(item.startswith("market:") for item in errors)
                        else admission_failure,
                    )
            self.pending = None
        if self.entry_gate is not None or self.cost is not None:
            release_reason = self.entry_gate() if self.entry_gate is not None else None
            self.host.observe_entry_gate(
                release_reason or self.cost_blocker, now=self.now(), before_advance=True
            )
        result = self.host.step(self.now())
        if (
            allow_claim
            and self.pool is not None
            and self.pending is None
            and self.review_pending is None
            and all(error.startswith("cost:") for error in errors)
        ):
            claim = self.host.claim(now=self.now())
            if claim is not None:
                task, packet = claim
                self.pending_management = "management" in packet
                self.pending = (task, self.pool.submit(self.decide, packet))
        return result | {"capture_errors": errors, "tasks": self.host.status()["tasks"]}


def session_settings(settings, day):
    """Use an independently verified calendar; unavailable dates cannot trade."""
    if settings.get(first_paper.DAY, day) != day:
        return None
    calendar = settings["calendar"]
    rows = calendar["days"]
    if not calendar["source"].strip() or not calendar["verified_at"].strip():
        raise ValueError("calendar source and verification date are required")
    selected = rows.get(day)
    if selected is None or selected.get("opening") is None:
        return None
    if not any(a <= selected["opening"] < selected["flatten"] < b for a, b in selected["sessions"]):
        raise ValueError("opening and flatten must be inside today's session")
    if datetime.fromtimestamp(selected["opening"] / 1000, NY).date().isoformat() != day:
        raise ValueError("calendar opening date mismatch")
    spans = [
        span
        for date in sorted(rows)
        if date <= day and rows[date] is not None
        for span in rows[date]["sessions"]
    ]
    manifest = settings["risk"] | {
        "engine": settings.get("engine", "scenario_v1"),
        "markets": list(XYZ),
        "sessions": spans[-40:],
        "flatten": selected["flatten"],
        "calendar_source": calendar["source"],
        "calendar_verified_at": calendar["verified_at"],
        "cost_policy": settings["cost_policy"],
    }
    if "cost_model" in settings:
        manifest["cost_model"] = validate_cost_model(settings["cost_model"])
    if "confirmation_policy" in settings:
        from .replay_confirmation import POLICY

        if settings["confirmation_policy"] != POLICY or manifest["engine"] != "scenario_v1":
            raise ValueError("unsupported confirmation policy")
        manifest["confirmation_policy"] = POLICY
    if first_paper.DAY in settings:
        manifest[first_paper.DAY] = day
    if "economic_policy" in settings:
        from .economic import source_policy

        manifest["economic_policy"] = source_policy(settings["economic_policy"])
    session_day = datetime.fromtimestamp(selected["opening"] / 1000, NY).date()
    if "retrospective_policy" in settings:
        from .forward_review import POLICY, daily_limit, review_window

        daily_limit(settings)
        due, _ = review_window(day)
        if (
            settings["retrospective_policy"] != POLICY
            or manifest["engine"] != "scenario_v1"
            or manifest["flatten"] >= due
        ):
            raise ValueError("unsupported forward retrospective policy or cutoff")
        manifest["retrospective_policy"] = POLICY
        manifest["retrospective_max_daily_tokens"] = settings["retrospective_max_daily_tokens"]
    if "brief_profile" in settings:
        if settings["brief_profile"] not in BRIEF_PROFILES:
            raise ValueError("unknown Brief profile")
        first_day = ny_at(session_day - timedelta(days=VOLATILITY_LOOKBACK_DAYS), 0)
        manifest["brief_profile"] = settings["brief_profile"]
        manifest["sessions"] = [span for span in spans if span[1] > first_day]
        if settings["brief_profile"] in PRICING_SESSION_PROFILES:
            lower = (session_day - timedelta(days=VOLATILITY_LOOKBACK_DAYS)).isoformat()
            manifest["pricing_calendar_days"] = {
                key: mode
                for key, mode in calendar_day_modes(calendar).items()
                if lower <= key <= day
            }
    manifest["entry_start"] = ny_at(session_day, 7)
    manifest["entry_until"] = min(selected["flatten"], ny_at(session_day, 15, 30))
    if "entry_policy" in settings:
        if (
            settings["entry_policy"] not in MORNING_ENTRY_POLICIES
            or manifest["engine"] != "scenario_v1"
            or "afternoon_replan_policy" in settings
        ):
            raise ValueError("invalid morning reversal entry policy")
        manifest["entry_policy"] = settings["entry_policy"]
        manifest["entry_until"] = min(selected["flatten"], ny_at(session_day, 11, 30))
    if "afternoon_replan_policy" in settings:
        if (
            settings["afternoon_replan_policy"] != AFTERNOON_REPLAN_POLICY
            or manifest["engine"] != "scenario_v1"
        ):
            raise ValueError("unsupported afternoon replan policy")
        if afternoon := afternoon_replan_slot(
            session_day, selected["opening"], manifest["entry_until"], selected["sessions"]
        ):
            manifest[AFTERNOON_REPLAN] = afternoon
    if manifest["engine"] == "scenario_v1":
        manifest["risk_version"] = strategy_version(settings)
        manifest["economic_required"] = True
        if "release" in settings:
            manifest["release"] = settings["release"]
    return manifest, selected["opening"]


def strategy_version(settings):
    from .releases import statistics_version

    return statistics_version(settings)


def prior_unresolved(state, day):
    for path in sorted(state.glob("session-*.sqlite")):
        if not path.stem.removeprefix("session-") < day:
            continue
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute("SELECT clock, report FROM host_state WHERE id=1").fetchone()
            if db.execute("SELECT 1 FROM tasks WHERE state IN ('claimed', 'queued')").fetchone():
                return path
            latest = db.execute(
                "SELECT MAX(json_extract(envelope, '$.delivered')) FROM tasks"
            ).fetchone()[0]
            if latest is not None and (row is None or latest > row[0]):
                return path
            if row is not None:
                report = json.loads(row[1])
                if report.get("recovery_required") or any(
                    trade["status"] in ("open", "pending", "unknown_path")
                    for trade in report["paper"]
                ):
                    return path
    return None


def approved_session_root(state, release_id):
    return Path(state) / "approved-sessions" / release_id


def require_retired_paper_drained(state, release_id):
    """A new namespace cannot hide the previous release's live or unknown work."""
    parent = Path(state) / "approved-sessions"
    roots = (
        [parent, *(path for path in parent.iterdir() if path.is_dir() and path.name != release_id)]
        if parent.exists()
        else []
    )
    for root in roots:
        blocked = prior_unresolved(root, "9999-12-31")
        if blocked:
            raise ValueError(
                "prior Paper generation requires drain or recovery before a new release"
            )


@contextmanager
def exclusive_host(state):
    """SQLite's process lock is released automatically after a hard exit."""
    with closing(sqlite3.connect(state / "owner.sqlite", timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                raise RuntimeError("another Paper host owns this state directory") from exc
            raise
        try:
            yield
        finally:
            db.rollback()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path)
    parser.add_argument("config", type=Path)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--batch", type=Path, help="explicitly approved Paper model batch")
    parser.add_argument(
        "--candidate", action="store_true", help="print an unapproved batch candidate and exit"
    )
    args = parser.parse_args()
    from .resources import load_settings

    settings = load_settings(args.config)
    policy = (
        CostPolicy.model_validate(settings["cost_policy"])
        if settings.get("cost_policy") is not None
        else None
    )
    if args.candidate:
        if args.batch is not None:
            parser.error("candidate generation cannot start an approved batch")
        from ..research_batch import state_identity
        from ..research_budget import HISTORY_SHA256

        print(
            canonical(
                Batch.model_validate(
                    settings["model_batch"]
                    | {
                        "protocol": settings["model_batch"].get("protocol", TOOLS_PROTOCOL),
                        "approved_for_execution": False,
                        "state_sha256": state_identity(args.state),
                        "budget_root_sha256": state_identity(original_budget_root()),
                        "profile_sha256": digest(settings),
                        "runtime_sha256": runtime_identity(),
                        "history_sha256": HISTORY_SHA256,
                    }
                ).model_dump()
            )
        )
        return
    args.state.mkdir(parents=True, exist_ok=True)
    with exclusive_host(args.state):
        if args.batch is None:
            run_public(args.state, settings, policy, once=args.once)
        else:
            run_approved(args.state, settings, policy, args.batch, once=args.once)


def original_budget_root():
    from pa_agent.config.paths import resolve_runtime_paths

    return resolve_runtime_paths().runtime_status_path.parent / "ict-study"


def run_approved(state, settings, policy, batch_path, *, once):
    from pa_agent.execution.demo_worker import WorkerLock

    if batch_path.stat().st_size > 32_768:
        raise ValueError("approved batch file exceeds the size limit")
    batch = Batch.model_validate_json(batch_path.read_bytes())
    if settings.get("model_batch", {}).get("model") != batch.model:
        raise ValueError("approved model differs from the frozen strategy settings")
    if not batch.approved_for_execution:
        raise ValueError("batch approval is required before enabling model execution")
    if policy is None:
        raise ValueError("model execution requires an explicit verified cost policy")
    policy.require_entry_policy()
    original_budget = original_budget_root()
    budget_root = first_paper.budget_for(original_budget, settings)
    api_key = os.environ.get("ICT_PLAYBOOK_OPENAI_API_KEY")
    from .cli_transport import credential_ready

    if not credential_ready(batch, api_key) or not (budget_root / "observations.sqlite").is_file():
        raise ValueError(
            "the configured model credentials and approved budget database are required"
        )
    lock = WorkerLock(original_budget / "host.lock")
    try:
        model = ApprovedModel(batch, state, budget_root, settings, api_key)
        from .forward_review import ForwardReview

        ForwardReview(model).recover()
        require_retired_paper_drained(state, model.release.release_id)
        sessions = approved_session_root(state, model.release.release_id)
        sessions.mkdir(parents=True, exist_ok=True)
        run_public(
            sessions,
            settings,
            policy,
            once=once,
            model=model,
            archive_path=state / "market-archive.sqlite",
            risk_root=state / "risk",
            risk_sources=state,
        )
    finally:
        lock.close()


def existing_approved_host(state, settings, day):
    """Reopen an existing frozen session while the caller holds the Paper owner lock."""
    from .releases import ReleaseBinding

    release = ReleaseBinding.model_validate(settings["release"])
    path = approved_session_root(state, release.release_id) / f"session-{day}.sqlite"
    if not path.is_file():
        raise ValueError("no original approved Paper session for this date")
    expected = session_settings(settings, day)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        manifest = json.loads(db.execute("SELECT body FROM host_manifest WHERE id=1").fetchone()[0])
        profile = json.loads(db.execute("SELECT body FROM host_profile WHERE id=1").fetchone()[0])
    if (
        expected is None
        or manifest.get("engine") != "scenario_v1"
        or digest({k: v for k, v in manifest.items() if k not in ("risk_history", "risk_stop")})
        != digest(expected[0])
    ):
        raise ValueError("original Paper session differs from the approved profile")
    return Host(
        path,
        manifest,
        opening=expected[1],
        teaching=settings["teaching"],
        max_tasks=profile["max_tasks"],
    )


def recover_session(state, settings, day, *, once):
    """Resume one frozen Paper session using the original public execution path."""
    from .paper_risk import PaperRiskBook

    host = existing_approved_host(state, settings, day)
    manifest = host.manifest
    host.observe_entry_gate(PAPER_RECOVERY_ONLY, now=clock(), before_advance=True)
    archive = state / "market-archive.sqlite"

    def capture_market(rows):
        # Commit each market independently so a missing paired feed cannot hold up exits.
        host.ingest(save_bars(archive, rows), None, now=clock())
        return ()

    service = Supervisor(host, lambda start: collect_xyz(start, accept=capture_market), None, clock)
    risk = None
    while True:
        report = service.poll(allow_claim=False) | {"day": day, "mode": PAPER_RECOVERY_ONLY}
        try:
            if risk is None:
                risk = PaperRiskBook(
                    state / "risk",
                    manifest["risk_version"],
                    manifest["risk_cash"],
                    manifest.get("risk_limits"),
                )
            risk.record(host.path.name, report, now=clock())
        except (OSError, sqlite3.Error, ValueError) as exc:
            report["risk_record_error"] = type(exc).__name__
        publish_report(report, service)
        if (
            once
            or report.get("recovery_required")
            or not any(trade["status"] in ("open", "pending") for trade in report["paper"])
        ):
            return
        time.sleep(15)


def publish_report(report, service, model=None):
    from pa_agent.config.paths import resolve_runtime_paths

    from .status import publish_forward

    print(canonical(report), flush=True)
    with suppress(OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        publish_forward(
            resolve_runtime_paths(),
            report,
            now=clock(),
            calls=model.public_status() if model else None,
            **(service.host.public_status() if service is not None else {}),
        )


def run_public(
    state,
    settings,
    policy,
    *,
    once,
    model=None,
    archive_path=None,
    risk_root=None,
    risk_sources=None,
):
    from .economic import EconomicFeed
    from .forward_review import POLICY as RETROSPECTIVE_POLICY
    from .forward_review import ForwardReview
    from .native_backfill import NativeBackfill
    from .paper_risk import PaperRiskBook
    from .public_stream import MinuteWake

    risk = (
        PaperRiskBook(
            risk_root or state / "risk",
            strategy_version(settings),
            settings["risk"]["risk_cash"],
            settings["risk"].get("risk_limits"),
        )
        if settings.get("engine", "scenario_v1") == "scenario_v1"
        else None
    )
    if risk is not None:
        risk.sync(risk_sources or state, now=clock())
    active = None
    service = None
    first_paper_day = settings.get(first_paper.DAY) if model is not None else None
    archive = Path(archive_path) if archive_path is not None else state / "market-archive.sqlite"
    native = (
        NativeBackfill(archive, clock)
        if settings.get("brief_profile") in NATIVE_HISTORY_PROFILES
        else None
    )
    economic = (
        EconomicFeed(state / "economic.sqlite", policy=settings.get("economic_policy"))
        if risk is not None
        else None
    )
    stream = None if once else MinuteWake()
    archive_ends = {}
    native_ready = {}
    pricing_calendar = (
        calendar_day_modes(settings["calendar"])
        if settings.get("brief_profile") in PRICING_SESSION_PROFILES
        else None
    )

    def remember(rows):
        for row in rows:
            if row.market in XYZ and row.end - row.start == MINUTE:
                archive_ends[row.market] = max(row.end, archive_ends.get(row.market, 0))

    def persist(rows):
        accepted = save_bars(archive, rows)
        remember(accepted)
        return accepted

    def accept_native(host, rows, report):
        native_ready.update((row.id, row) for row in rows)
        if not native_ready:
            return
        try:
            host.ingest(native_ready.values(), None, now=clock())
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
            report["native_ingest_error"] = type(exc).__name__
        else:
            native_ready.clear()
            report.pop("native_ingest_error", None)

    try:
        if stream is not None:
            stream.start()
        while True:
            day = datetime.fromtimestamp(clock() / 1000, NY).date().isoformat()
            blocked = prior_unresolved(state, day)
            if first_paper_day and day > first_paper_day and blocked is None:
                return
            native_rows, native_state = native.poll() if native is not None else ((), None)
            chosen = blocked.stem.removeprefix("session-") if blocked else day
            session = session_settings(settings, chosen)
            if session is None:
                report = {
                    "status": "prior_session_unresolved" if blocked else "no_verified_session",
                    "day": chosen,
                    "mode": "public_observation",
                }
                try:
                    if len(archive_ends) != len(XYZ):
                        remember(recent_archive(archive, clock()))
                    start = (
                        min(archive_ends.values()) - MINUTE
                        if len(archive_ends) == len(XYZ)
                        else None
                    )
                    report["captured_candles"] = len(collect_xyz(start, accept=persist))
                except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
                    report["capture_errors"] = ["market:" + type(exc).__name__]
            else:
                if chosen != active:
                    if service is not None:
                        service.close()
                    manifest, opening = session
                    if risk is not None:
                        manifest = manifest | risk.history(chosen)
                    session_path = state / f"session-{chosen}.sqlite"
                    is_new = not session_path.exists()
                    host = Host(
                        session_path,
                        manifest,
                        opening=opening,
                        teaching=settings["teaching"],
                        max_tasks=model.batch.max_tasks if model else 0,
                    )
                    if is_new or native is not None:
                        now = clock()
                        host.ingest(
                            recent_archive(
                                archive,
                                now,
                                brief_profile=manifest.get("brief_profile"),
                                native_only=not is_new,
                            ),
                            None,
                            now=now,
                        )
                    if model:
                        model.recover(host)
                    service = Supervisor(
                        host,
                        lambda start: collect_xyz(start, accept=persist),
                        (lambda: collect_quote(policy, cost_model=settings.get("cost_model")))
                        if policy is not None
                        else None,
                        clock,
                        decide=model,
                        background=lambda: persist(collect_xyz_background()),
                        economic=economic.poll if economic else None,
                        entry_gate=model.entry_gate if model else None,
                        retrospective=ForwardReview(model)
                        if model and manifest.get("retrospective_policy") == RETROSPECTIVE_POLICY
                        else None,
                    )
                    active = chosen
                native_ingest = {}
                accept_native(service.host, native_rows, native_ingest)
                outcome = service.poll() | native_ingest
                if once and native is not None:
                    while native_state["pending"]:
                        native.wait(timeout=5)
                        extra, native_state = native.poll(schedule=False)
                        accept_native(service.host, extra, native_ingest)
                        outcome = service.poll(allow_claim=False) | native_ingest
                if once and service.pending is not None:
                    outcome = service.drain_pending() | native_ingest
                if risk is not None:
                    risk.record(service.host.path.name, outcome, now=clock())
                if service.retrospective is not None:
                    outcome["retrospective"] = service.review_tick(wait=once)
                report = outcome | {
                    "day": chosen,
                    "mode": "approved_paper" if model else "public_observation",
                }
            if native is not None:
                if once and session is None:
                    native.wait()
                    _, native_state = native.poll(schedule=False)
                report["native_backfill"] = native_state
            if pricing_calendar is not None:
                stamp = clock()
                date_key = datetime.fromtimestamp(stamp / 1000, NY).date().isoformat()
                schedule = settings["calendar"]["days"].get(date_key)
                report["session_mode"] = (
                    "external"
                    if schedule and any(a <= stamp < b for a, b in schedule["sessions"])
                    else nonexternal_xyz_mode(stamp, pricing_calendar)
                )
            if stream is not None:
                report["public_stream"] = stream.state
            # A status file failure must not take protection away from the owner.
            publish_report(report, service, model)
            if once:
                return
            if (
                first_paper_day
                and session is not None
                and clock() >= session[0]["flatten"]
                and service.pending is None
                and prior_unresolved(state, "9999-12-31") is None
            ):
                return
            stream.wait(15)
    except KeyboardInterrupt:
        return
    finally:
        if stream is not None:
            stream.close()
        if service is not None:
            service.close()
        if economic is not None:
            economic.close()
        if native is not None:
            native.close()


if __name__ == "__main__":
    main()

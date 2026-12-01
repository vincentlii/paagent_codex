"""Fixed local P2 entry point for one explicitly approved forward receipt."""

import argparse
import json
import os
import signal
import sqlite3
import time
from contextlib import ExitStack, closing, suppress
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, DecimalException
from pathlib import Path

from pydantic import Field, model_validator

from pa_agent.config.paths import resolve_runtime_paths
from pa_agent.execution.demo_worker import WorkerLock

from ..research_batch import state_identity
from .account import AccountSource
from .cashbook import Cashbook, RiskLimits
from .cli_transport import credential_ready, transport_for
from .cost import CostPolicy, from_public, market_observation
from .execution import EntryAdmissionError, ExecutionPolicy, round_adverse_price
from .execution_host import ExecutionHost, account_state_root
from .first_paper import DAY as FIRST_PAPER_DAY
from .measurements import MARKET_HEADER_PROFILES
from .model import SHA, Batch, runtime_identity
from .playbook_market import MINUTE, NY, XYZ
from .playbook_paper import PAPER_RECOVERY_ONLY, Contract, Script
from .reasoning import effort_for
from .runner import canonical, clock, digest, episode_identity, validate_frozen_script
from .scenarios import MORNING_ENTRY_POLICIES
from .status import publish_execution
from .supervisor import (
    approved_session_root,
    original_budget_root,
    session_settings,
    strategy_version,
)
from .venue import SignedTransport


class Approval(Contract):
    policy: ExecutionPolicy
    signer: str = Field(pattern=r"^0x[0-9a-f]{40}$")
    asset: int = Field(ge=110_000, strict=True)
    owner_root_sha256: str = Field(pattern=SHA)
    batch_sha256: str = Field(pattern=SHA)
    task: str | None = Field(default=None, pattern=SHA)
    follow_batch: bool = Field(default=False, strict=True)
    entry_until: int = Field(gt=0, strict=True)
    approved_for_exchange: bool = Field(strict=True)
    risk_limits: RiskLimits | None = None
    management_reviews: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def agent_only(self):
        if self.signer == self.policy.account:
            raise ValueError("execution requires a dedicated API signer")
        if (self.task is None) != self.follow_batch:
            raise ValueError("approve either one task or following the bounded Paper batch")
        return self


@dataclass(frozen=True)
class EntryReceipt:
    task: str
    script: Script
    frozen: dict
    delivered: int
    flatten: int


def read_sqlite(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1))


class EntryWithdrawalSource:
    """Read original entry invalidations while new-entry authority is paused or expired."""

    def __init__(self, paper, settings):
        self.sessions = (
            approved_session_root(paper, settings["release"]["release_id"])
            if "release" in settings
            else (paper / "approved-sessions" if (paper / "approved-sessions").is_dir() else paper)
        )

    def withdrawal(self, task, expires, now):
        day = datetime.fromtimestamp(expires / 1000, NY).date().isoformat()
        path = self.sessions / f"session-{day}.sqlite"
        if not path.is_file():
            return None
        with read_sqlite(path) as db:
            db.execute("BEGIN")
            origin = db.execute(
                "SELECT packet,envelope FROM tasks WHERE id=? AND state='received'", (task,)
            ).fetchone()
            state = db.execute("SELECT clock,report FROM host_state WHERE id=1").fetchone()
        if origin is None or state is None or state[0] > now:
            return None
        packet, envelope = (json.loads(value) for value in origin)
        if digest(packet) != task:
            raise ValueError("withdrawal origin identity differs")
        for event in json.loads(state[1])["events"]:
            if (
                event["event"] == "conditional_entry_withdrawn"
                and event["origin_snapshot"] == packet["brief"]["snapshot"]
            ) or (
                event["event"] == "confirmed_entry_invalidated"
                and event["confirmation_event"] == packet.get("confirmation_event")
            ):
                return {
                    "known": event["at"],
                    "source": event["id"],
                    "reason": "declared_invalidation",
                }
            if event["event"] == "no_trade" and event["at"] > envelope["delivered"]:
                return {"known": event["at"], "source": event["id"], "reason": "model_no_trade"}
        return None


class ForwardReceiptSource(EntryWithdrawalSource):
    """Join the trusted provider result and the original Host delivery."""

    def __init__(self, approval, paper, settings, batch, budget_root):
        if FIRST_PAPER_DAY in settings:
            raise ValueError("first Paper approval cannot authorize exchange execution")
        if (
            not batch.approved_for_execution
            or batch.reasoning_effort != effort_for(settings.get("model_batch", {}))
            or batch.transport != transport_for(settings.get("model_batch", {}))
            or (
                settings.get("model_batch", {}).get("model") != batch.model
                and ("model_batch" in settings or approval.risk_limits is not None)
            )
            or approval.batch_sha256 != digest(batch.model_dump())
            or batch.state_sha256 != state_identity(paper)
            or batch.budget_root_sha256 != state_identity(budget_root)
            or batch.profile_sha256 != digest(settings)
            or batch.runtime_sha256 != runtime_identity()
            or approval.policy.cost_model != settings.get("cost_model")
            or not batch.starts_ms < approval.entry_until <= batch.ends_ms
            or (
                approval.risk_limits is not None
                and approval.risk_limits.version != strategy_version(settings)
            )
        ):
            raise ValueError("execution receipt source differs from the approved Paper batch")
        self.approval, self.paper, self.settings, self.batch = approval, paper, settings, batch
        super().__init__(paper, settings)
        self.budget = budget_root / "observations.sqlite"
        if approval.risk_limits is not None:
            from .releases import Releases

            Releases(budget_root / "playbook-releases.sqlite", create=False).require(settings)

    def read(self, now):
        approval, batch = self.approval, self.batch
        if not batch.starts_ms <= now < approval.entry_until:
            return None
        day = datetime.fromtimestamp(now / 1000, NY).date().isoformat()
        session = session_settings(self.settings, day)
        if session is None:
            return None
        manifest, _ = session
        if (
            manifest.get("retrospective_policy")
            or manifest.get("entry_policy") in MORNING_ENTRY_POLICIES
        ) and now >= manifest["entry_until"]:
            return None
        path = self.sessions / f"session-{day}.sqlite"
        if not path.is_file() or not self.budget.is_file():
            return None
        with read_sqlite(path) as db:
            ignored = rejected_replans(db, now)
        with read_sqlite(self.budget) as db:
            task = approval.task
            if approval.follow_batch:
                if db.execute("SELECT 1 FROM ict_playbook_attempt WHERE result IS NULL").fetchone():
                    return None
                latest = next(
                    (
                        row
                        for row in db.execute(
                            "SELECT task FROM ict_playbook_attempt WHERE batch=? ORDER BY finished DESC",
                            (batch.batch_id,),
                        )
                        if row[0] not in ignored
                    ),
                    None,
                )
                if latest is None:
                    return None
                task = latest[0]
            result = db.execute(
                """SELECT result, finished, claimed FROM ict_playbook_attempt
                   JOIN ict_playbook_batch ON ict_playbook_batch.id=ict_playbook_attempt.batch
                   WHERE task=? AND batch=? AND sha=? AND stop_reason IS NULL""",
                (task, batch.batch_id, approval.batch_sha256),
            ).fetchone()
        if result is None or result[0] is None:
            return None
        provider = json.loads(result[0])
        if provider["failure"] or provider["admission_failure"] or not provider["usage"]:
            return None
        with read_sqlite(path) as db:
            db.execute("BEGIN")
            ignored = rejected_replans(db, now)
            if task in ignored or self.paper_recovery_gate(db, now):
                return None
            if (
                db.execute(
                    "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='receipts'"
                ).fetchone()
                is None
            ):
                return None
            row = db.execute(
                """SELECT packet, envelope, receipts.body, claimed FROM tasks
                   JOIN receipts ON receipts.task=tasks.id WHERE tasks.id=? AND state='received'
                   AND NOT EXISTS (SELECT 1 FROM tasks outstanding WHERE outstanding.state IN ('queued','claimed'))
                   AND NOT EXISTS (
                       SELECT 1 FROM tasks newer WHERE newer.state='received'
                       AND newer.id NOT IN (SELECT value FROM json_each(?))
                       AND json_extract(newer.envelope, '$.delivered') >
                           json_extract(tasks.envelope, '$.delivered')
                   )""",
                (task, canonical(sorted(ignored))),
            ).fetchone()
        if row is None:
            return None
        packet, envelope, receipt = (json.loads(value) for value in row[:3])
        frozen, delivered = packet["brief"], envelope["delivered"]
        if (
            digest(packet) != task
            or canonical(provider["raw"]) != canonical(receipt["raw"])
            or receipt["failure"]
            or receipt["admission_failure"]
            or envelope.get("failure")
            or envelope.get("admission_failure")
            or envelope["asof"] != frozen["asof"]
            or delivered != receipt["delivered"]
            or not frozen["asof"] <= row[3] <= result[2] <= result[1] <= delivered <= now
            or not batch.starts_ms
            <= result[2]
            <= delivered
            < min(packet["deadline"], batch.ends_ms)
        ):
            raise ValueError("forward receipt lineage or timing differs")
        if self.entry_gate():
            return None
        if self.calendar_block(path, manifest, now):
            return None
        if (
            frozen["identity"] != episode_identity(manifest)
            or frozen["venue_sessions"]
            != [s for s in manifest["sessions"] if s[0] <= frozen["asof"]]
            or approval.policy.risk_cash > Decimal(manifest["risk_cash"])
        ):
            raise ValueError("forward receipt calendar, runtime or risk differs")
        if "management" in envelope:
            return None
        script = Script.model_validate(envelope["script"])
        if script != Script.model_validate(receipt["raw"]):
            raise ValueError("persisted script differs from the received answer")
        validate_frozen_script(script, frozen, XYZ[0], delivered)
        confirmation_event = packet.get("confirmation_event")
        if (
            frozen.get("entry_policy") in MORNING_ENTRY_POLICIES
            and script.mode == "approved"
            and not confirmation_event
        ):
            return None
        if script.mode == "armed" or confirmation_event:
            activated = self.conditional_receipt(
                path, task, frozen, manifest, now, confirmation_event=confirmation_event
            )
            if activated is None:
                return None
            script, frozen, delivered = activated
        if script.mode != "approved" or now >= min(script.expires, manifest["flatten"]):
            return None
        return EntryReceipt(task, script, frozen, delivered, manifest["flatten"])

    @staticmethod
    def paper_recovery_gate(db, now):
        if not db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='entry_controls'"
        ).fetchone():
            return False
        reason = db.execute(
            "SELECT reason FROM entry_controls WHERE known<=? ORDER BY known DESC LIMIT 1", (now,)
        ).fetchone()
        return reason == (PAPER_RECOVERY_ONLY,)

    def entry_gate(self):
        from .releases import Releases

        if "release" not in self.settings:
            return "release_not_active" if self.approval.risk_limits is not None else None
        try:
            Releases(self.budget.parent / "playbook-releases.sqlite", create=False).require(
                self.settings
            )
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
            return "release_not_active"
        return None

    def review_packet(self, ledger, context, trigger, deadline, now):
        """Freeze public evidence beside the original receipt, without Paper trade state."""
        from .management import CONTRACT
        from .playbook_market import Bar
        from .runner import episode_brief

        if not self.approval.management_reviews or self.entry_gate():
            raise ValueError("native model management was not explicitly approved")
        with read_sqlite(ledger.path) as db:
            row = db.execute(
                "SELECT body FROM intents WHERE id=?", (context["position"],)
            ).fetchone()
        if row is None:
            raise ValueError("native review has no owned execution intent")
        origin = json.loads(row[0]).get("source_task")
        day = datetime.fromtimestamp(now / 1000, NY).date().isoformat()
        path = self.sessions / f"session-{day}.sqlite"
        with read_sqlite(path) as db:
            db.execute("BEGIN")
            if (
                not origin
                or db.execute(
                    "SELECT 1 FROM tasks WHERE id=? AND state='received'", (origin,)
                ).fetchone()
                is None
            ):
                raise ValueError("native position is not bound to this approved session")
            manifest = json.loads(
                db.execute("SELECT body FROM host_manifest WHERE id=1").fetchone()[0]
            )
            bars = [
                Bar(**json.loads(raw)) for (raw,) in db.execute("SELECT body FROM observations")
            ]
            manifest["economic_snapshots"] = [
                {"known": known, "value": json.loads(raw)}
                for known, raw in db.execute(
                    "SELECT known,body FROM economic_observations ORDER BY known"
                )
            ]
            if manifest.get("brief_profile") in MARKET_HEADER_PROFILES:
                from .host import Host

                manifest["quotes"] = [
                    json.loads(raw) for (raw,) in db.execute("SELECT body FROM quotes")
                ]
                manifest["entry_controls"] = Host.entry_inputs(db)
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
            raise ValueError("native review requires fresh paired public evidence")
        frozen = episode_brief(
            bars,
            manifest,
            now,
            identity=digest(
                {
                    "episode": episode_identity(manifest),
                    "native_position": context["position"],
                    "native_revision": context["revision"],
                }
            ),
        )
        return {
            "brief": frozen,
            "management": context,
            "management_trigger": trigger,
            "contract": CONTRACT,
            "teaching": self.settings["teaching"],
            "wake": "native-review:"
            + digest({"position": context["position"], "trigger": trigger}),
            "deadline": deadline,
            "version": self.settings["release"],
        }

    @staticmethod
    def calendar_block(path, manifest, now):
        from .economic import calendar_at, entry_block
        from .host import Host

        if not manifest.get("economic_required"):
            return None
        with read_sqlite(path) as db:
            if (
                db.execute(
                    "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='economic_observations'"
                ).fetchone()
                is None
            ):
                return "economic_calendar_unavailable"
            return entry_block(
                calendar_at(Host.economic_inputs(db), now), now, (now // MINUTE + 1) * MINUTE
            )

    @staticmethod
    def conditional_receipt(path, task, origin, manifest, now, *, confirmation_event=None):
        from .playbook_market import Bar
        from .runner import run_episode

        with read_sqlite(path) as db:
            db.execute("BEGIN")
            ignored = rejected_replans(db, now)
            # Recheck supersession in the same read snapshot as the activation.
            if db.execute(
                "SELECT 1 FROM tasks WHERE state IN ('queued','claimed') OR "
                "(state='received' AND id NOT IN (SELECT value FROM json_each(?)) "
                "AND json_extract(envelope,'$.delivered') > "
                "(SELECT json_extract(envelope,'$.delivered') FROM tasks WHERE id=?))",
                (canonical(sorted(ignored)), task),
            ).fetchone():
                return None
            state = db.execute("SELECT clock,report FROM host_state WHERE id=1").fetchone()
            if state is None or state[0] > now:
                return None
            report = json.loads(state[1])
            if confirmation_event and any(
                event["event"] == "confirmed_entry_invalidated"
                and event["confirmation_event"] == confirmation_event
                for event in report["events"]
            ):
                return None
            candidates = [
                item
                for item in report.get("activations", ())
                if (
                    item.get("confirmation_event") == confirmation_event
                    if confirmation_event
                    else item["origin_snapshot"] == origin["snapshot"]
                )
            ]
            if len(candidates) != 1 or not 0 <= now - candidates[0]["at"] < 120_000:
                return None
            if origin.get("entry_policy") in MORNING_ENTRY_POLICIES and any(
                event["event"] == "conditional_entry_withdrawn"
                and event["origin_snapshot"] == origin["snapshot"]
                and event.get("activation_at") == candidates[0]["at"]
                and event["scenario"] == candidates[0]["scenario_id"]
                for event in report["events"]
            ):
                return None
            bars = [
                Bar(**json.loads(row[0])) for row in db.execute("SELECT body FROM observations")
            ]
            quotes = [json.loads(row[0]) for row in db.execute("SELECT body FROM quotes")]
            if manifest.get("economic_required"):
                from .host import Host

                stored = json.loads(
                    db.execute("SELECT body FROM host_manifest WHERE id=1").fetchone()[0]
                )
                if episode_identity(stored) != episode_identity(manifest):
                    raise ValueError("conditional receipt manifest differs from its Host")
                manifest = stored | {
                    "economic_snapshots": Host.economic_inputs(db),
                    "entry_controls": Host.entry_inputs(db),
                }
            decisions = sorted(
                (
                    json.loads(row[0])
                    for row in db.execute("SELECT envelope FROM tasks WHERE envelope IS NOT NULL")
                ),
                key=lambda item: item["delivered"],
            )
        verified = run_episode(bars, manifest | {"quotes": quotes, "until": state[0]}, decisions)
        activation = candidates[0]
        if not any(digest(item) == digest(activation) for item in verified["activations"]):
            raise ValueError(
                "conditional activation does not match its original scenario and observations"
            )
        script = Script.model_validate(activation["script"])
        validate_frozen_script(script, activation["frozen"], XYZ[0], activation["at"])
        return script, activation["frozen"], activation["at"]


def rejected_replans(db, now):
    """Only a committed Host rejection can make an afternoon answer non-superseding."""
    row = db.execute("SELECT clock,report FROM host_state WHERE id=1").fetchone()
    if row is None or row[0] > now:
        return set()
    rejected = {
        (event["at"], event["snapshot"])
        for event in json.loads(row[1])["events"]
        if event["event"] == "rejected" and event.get("replan")
    }
    return {
        identity
        for identity, packet, envelope in db.execute(
            "SELECT id,packet,envelope FROM tasks WHERE wake='afternoon_replan' AND state='received' AND envelope IS NOT NULL"
        )
        if (json.loads(envelope)["delivered"], json.loads(packet)["brief"]["snapshot"]) in rejected
    }


def account_quote(source, cost, book, metadata, now, *, requested_at=None, cost_model=None):
    quote = from_public(cost, book, metadata, now, requested_at=requested_at, cost_model=cost_model)
    if quote.multiplier != 1:
        raise ValueError("XYZ100 execution requires the venue's unit contract multiplier")
    fees = source.fee_tier()
    scale = cost.deployer_fee_scale
    scale = scale + 1 if scale < 1 else scale * 2
    if cost.growth_mode == "enabled":
        scale *= Decimal("0.1")
    elif cost.growth_mode != "disabled":
        raise ValueError("unknown growth mode for account fee calculation")
    # Conservatively omit referral and aligned-collateral discounts and maker rebates.
    maker, taker = (Decimal(fees[key]) for key in ("userAddRate", "userCrossRate"))
    if not maker.is_finite() or not taker.is_finite() or taker <= 0:
        raise ValueError("account fee evidence is unavailable")
    if maker * scale > quote.maker or taker * scale > quote.taker:
        raise ValueError("account rates exceed the priced cost policy")
    return quote.model_copy(
        update={
            "public_evidence": quote.public_evidence
            | {
                "account_fee_basis": {
                    "maker": str(maker),
                    "taker": str(taker),
                    "hip3_scale": str(scale),
                },
            },
        }
    )


class ExecutionService:
    def __init__(
        self,
        host,
        receipts,
        approval,
        cost,
        *,
        paused,
        cashbook=None,
        now=clock,
        reviews=None,
        status_sink=None,
        withdrawals=None,
    ):
        self.host, self.receipts, self.approval = host, receipts, approval
        self.cost, self.paused, self.now = cost, paused, now
        self.cashbook = cashbook
        self.stopping = False
        self.used_tasks = set()
        self.next_management_prices = {}
        self.reviews = reviews
        self.status_sink = status_sink
        self.withdrawals = receipts if withdrawals is None else withdrawals

    def entry_disabled(self):
        return (
            self.receipts is None
            or self.cashbook is None
            or self.stopping
            or self.paused()
            or self.now() >= self.approval.entry_until
            or (
                getattr(self.receipts, "entry_gate", None) is not None
                and self.receipts.entry_gate() is not None
            )
        )

    def poll(self):
        host = self.host
        source = host.source
        intent = host.ledger.current()
        if intent is not None and intent["state"] != "prepared":
            warning = None
            if any(
                rule["when"] in ("price_beyond", "opposite_swing_close")
                for rule in intent["plan"]["script"].get("management", ())
            ) and self.now() >= self.next_management_prices.get(intent["id"], 0):
                try:
                    prices = source.management_prices(
                        host.ledger.management_capture_from(intent["id"])
                    )
                    host.ledger.observe_management_prices(intent["id"], prices, now=self.now())
                    self.next_management_prices[intent["id"]] = (
                        self.now() // 60_000 + 1
                    ) * 60_000 + 1000
                except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
                    warning = "declared_management_price_feed_unavailable"
                    self.next_management_prices[intent["id"]] = self.now() + 15_000
            withdrawal = getattr(self.withdrawals, "withdrawal", None)
            if withdrawal is not None and intent["plan"].get("source_task"):
                try:
                    signal = withdrawal(
                        intent["plan"]["source_task"],
                        intent["plan"]["script"]["expires"],
                        self.now(),
                    )
                    if signal:
                        host.ledger.request_entry_withdrawal(intent["id"], **signal)
                except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
                    warning = "pending_invalidation_feed_unavailable"
            try:
                requested_at = self.now()
                book, metadata = source.market_data()
                quote, _, _ = market_observation(
                    self.cost,
                    book,
                    metadata,
                    self.now(),
                    management=True,
                    requested_at=requested_at,
                )
            except (OSError, ValueError, DecimalException, TypeError, KeyError):
                quote = None
            result = host.step(
                quote, **({"reviews": self.reviews} if self.reviews is not None else {})
            )
            return result | {"warning": warning} if warning else result
        if intent is not None:
            # Any prepared entry left across a poll or restart loses its price/fee observation.
            return host.step(stopping=lambda: True)
        report = host.step()
        if self.reviews is not None and self.reviews.pending is not None:
            # A position may finish while its model call runs. Close that
            # original reply against the fresh flat account before any entry.
            account = source.read().account
            review = self.reviews.poll(self.reviews.pending[0][0], account, None)
            return report | {"review": review}
        if report["state"] == "flat" and (
            self.cashbook is not None or (self.receipts is None and self.approval is not None)
        ):
            contexts = host.ledger.accounting_contexts()
            if contexts:
                if self.cashbook is None:
                    self.cashbook = Cashbook.recover(
                        host.cashbook_path, statistics_version=host.statistics_version
                    )
                recorded = self.cashbook.recorded()
                for context in contexts:
                    if context["id"] not in recorded:
                        if context["plan"].get("risk_version") != self.cashbook.limits.version:
                            return {"state": "prior_risk_version_accounting_required"}
                        self.cashbook.record(context["id"], source.settlement(context))
        if report["state"] != "flat" or self.entry_disabled():
            return report
        receipt = self.receipts.read(self.now())
        if receipt is None or receipt.task in self.used_tasks or self.entry_disabled():
            return report
        risk_stop = self.cashbook.admit(self.now())
        if risk_stop:
            return {"state": risk_stop}
        requested_at = self.now()
        book, metadata = source.market_data()
        quote = account_quote(
            source,
            self.cost,
            book,
            metadata,
            self.now(),
            requested_at=requested_at,
            cost_model=self.approval.policy.cost_model,
        )
        script = receipt.script
        stop_limit = round_adverse_price(
            script.stop - script.sign * quote.slippage, quote, script.sign
        )
        if self.entry_disabled():
            return report
        host.prepare(
            script,
            quote,
            frozen=receipt.frozen,
            delivered=receipt.delivered,
            asset=self.approval.asset,
            stop_limit=stop_limit,
            initial_margin=Decimal(1),
            flatten=receipt.flatten,
            source_task=receipt.task,
            risk_version=self.cashbook.limits.version,
            **(
                {"allow_reviews": True}
                if self.reviews is not None and self.approval.management_reviews
                else {}
            ),
        )
        self.used_tasks.add(receipt.task)
        if host.ledger.current() is None:
            return {"state": "approved_receipt_already_consumed"}
        if self.receipts.read(self.now()) != receipt:
            return host.step(stopping=lambda: True)
        return host.step(permit_entry=True, stopping=self.entry_disabled)

    def run(self, *, interval=2, sleep=time.sleep, emit=print):
        last = None
        while True:
            try:
                result = self.poll()
            except (
                OSError,
                sqlite3.Error,
                ValueError,
                DecimalException,
                KeyError,
                TypeError,
            ) as exc:
                result = {"state": "reconciliation_or_admission_blocked"}
                if getattr(exc, "reason", None):
                    result["warning"] = exc.reason
                if isinstance(exc, EntryAdmissionError):
                    result["cost"] = exc.cost
            record = result | {"draining": self.stopping}
            if self.status_sink is not None:
                with suppress(OSError, ValueError, TypeError):
                    self.status_sink(record)
            if record != last:
                # A closed status stream cannot take ownership away from active orders.
                with suppress(OSError):
                    emit(canonical(record), flush=True)
                last = record
            if self.stopping and result["state"] == "flat":
                return
            sleep(interval)


def settle_native_model_reviews(root, approval, paper, settings, batch, budget, *, now=clock):
    from .execution_versions import original_ledger_path
    from .native_reviews import settle_interrupted_reviews
    from .releases import ReleaseBinding

    release = ReleaseBinding.model_validate(settings["release"])
    if (
        not approval.approved_for_exchange
        or not approval.management_reviews
        or not batch.approved_for_execution
        or approval.owner_root_sha256 != state_identity(root)
        or approval.batch_sha256 != digest(batch.model_dump())
        or batch.state_sha256 != state_identity(paper)
        or batch.profile_sha256 != digest(settings)
        or batch.budget_root_sha256 != state_identity(budget)
        or batch.runtime_sha256 != runtime_identity()
        or not batch.matches_model_settings(settings.get("model_batch", {}))
    ):
        raise ValueError("settlement requires the original approved model management bindings")
    database = (budget / "observations.sqlite").resolve()
    owner = account_state_root(root, approval.policy)
    if not database.is_file() or not owner.is_dir():
        raise ValueError("original budget and execution owner directories are required")
    with (
        closing(WorkerLock(owner / "owner.lock")),
        closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True)) as db,
    ):
        ledger = original_ledger_path(owner, release)
        results = settle_interrupted_reviews(db, ledger, approval.policy, release, batch, now=now())
    return {"reviews": results, "exchange_enabled": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("approval", type=Path)
    parser.add_argument("paper_state", type=Path)
    parser.add_argument("paper_settings", type=Path)
    parser.add_argument("paper_batch", type=Path)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--manage-only", action="store_true")
    parser.add_argument("--model-management", action="store_true")
    parser.add_argument("--settle-model-reviews", action="store_true")
    args = parser.parse_args()
    approval = Approval.model_validate_json(args.approval.read_bytes())
    from .resources import load_settings

    settings = load_settings(args.paper_settings)
    if FIRST_PAPER_DAY in settings:
        parser.error("first Paper approval cannot authorize exchange execution")
    paper = args.paper_state.resolve()
    root = (resolve_runtime_paths().runtime_dir / "ict-xyz-execution").resolve()
    budget = original_budget_root().resolve()
    if root == paper or root.is_relative_to(paper) or paper.is_relative_to(root):
        parser.error("Paper and execution state must be isolated")
    if args.settle_model_reviews:
        if args.execute or args.manage_only or args.model_management:
            parser.error("settlement runs independently of exchange execution")
        batch = Batch.model_validate_json(args.paper_batch.read_bytes())
        print(
            canonical(settle_native_model_reviews(root, approval, paper, settings, batch, budget))
        )
        return
    cost = CostPolicy.model_validate(settings["cost_policy"])
    receipts = None
    if not args.manage_only or args.model_management:
        batch = Batch.model_validate_json(args.paper_batch.read_bytes())
        receipts = ForwardReceiptSource(approval, paper, settings, batch, budget)
    if args.model_management and not approval.management_reviews:
        parser.error("model management requires explicit approval in the execution profile")
    if approval.owner_root_sha256 != state_identity(root):
        parser.error("execution ownership directory differs from approval")
    if not args.execute:
        print(canonical({"state": "configuration_verified", "exchange_enabled": False}))
        return
    if not approval.approved_for_exchange:
        parser.error("exchange execution requires explicit approval")
    if not args.manage_only and approval.risk_limits is None:
        parser.error("entry requires frozen risk limits")
    model_key = None
    if args.model_management:
        model_key = os.environ.get("ICT_PLAYBOOK_OPENAI_API_KEY")
        if not credential_ready(batch, model_key):
            parser.error("configured model credentials are unavailable for approved management")
    from eth_account import Account
    from hyperliquid.utils import (
        signing,  # noqa: F401 -- fail before any venue requests if unavailable
    )

    key = os.environ.get("ICT_XYZ_EXECUTION_AGENT_KEY")
    if not key:
        parser.error("dedicated API signer credential is missing")
    wallet = Account.from_key(key)
    source = AccountSource(approval.policy)
    if wallet.address.lower() != approval.signer or not source.signer_matches(approval.signer):
        parser.error("API signer is not bound to the approved account")
    owner = digest({"network": approval.policy.network, "signer": approval.signer})
    with closing(WorkerLock(root / "signers" / owner / "signer.lock")):
        transport = SignedTransport(
            root / "nonces.sqlite",
            approval.policy,
            wallet=wallet,
            asset=approval.asset,
            approved=True,
        )
        binding = settings.get("release") if not args.manage_only else None
        with (
            ExecutionHost(
                root,
                approval.policy,
                source,
                transport,
                approved=True,
                version=binding["release_id"] if binding else None,
                statistics_version=binding["statistics_version"] if binding else None,
            ) as host,
            ExitStack() as resources,
        ):
            reviews = None
            if args.model_management:
                from .model import ApprovedModel
                from .native_reviews import NativeReviews

                model = ApprovedModel(batch, paper, budget, settings, model_key)
                reviews = resources.enter_context(
                    NativeReviews(
                        host.ledger,
                        lambda context, trigger, deadline, now: receipts.review_packet(
                            host.ledger, context, trigger, deadline, now
                        ),
                        model,
                    )
                )
            cashbook = (
                Cashbook(host.cashbook_path, approval.risk_limits, approval.policy.risk_cash)
                if approval.risk_limits is not None and not args.manage_only
                else None
            )
            service = ExecutionService(
                host,
                None if args.manage_only else receipts,
                approval,
                cost,
                paused=lambda: (root / "pause-entry").exists(),
                cashbook=cashbook,
                reviews=reviews,
                status_sink=lambda record: publish_execution(
                    resolve_runtime_paths(), record, now=clock()
                ),
                withdrawals=EntryWithdrawalSource(paper, settings),
            )

            def stop(*_):
                service.stopping = True

            signal.signal(signal.SIGINT, stop)
            signal.signal(signal.SIGTERM, stop)
            service.run()


if __name__ == "__main__":
    main()

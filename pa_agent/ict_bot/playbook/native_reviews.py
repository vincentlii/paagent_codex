"""One-shot model management bound to reconciled venue exposure, never Paper fills."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from decimal import Decimal

from .management import ManagementDecision, position_context, review_due, validate_decision
from .model import ModelResult, settle_provider_attempt
from .playbook_market import Bar
from .playbook_paper import Script
from .runner import canonical, clock, digest


def context_at(db, plan_id, account, quote, now):
    from .execution import OrderView, fresh_quote, protection_floor, target_fills, target_lots

    row = db.execute("SELECT body,state FROM intents WHERE id=?", (plan_id,)).fetchone()
    last = db.execute(
        "SELECT body FROM execution_events WHERE intent=? AND kind='reconcile' ORDER BY seq DESC LIMIT 1",
        (plan_id,),
    ).fetchone()
    if row is None or row[1] != "protected" or last is None or not fresh_quote(quote, now):
        return None
    plan, view = json.loads(row[0]), json.loads(last[0])
    if not plan.get("native_reviews") or not account.position:
        return None
    if canonical(view["account"]) != canonical(account.model_dump()):
        raise ValueError("native review requires the last reconciled account context")
    if db.execute(
        "SELECT 1 FROM execution_management WHERE intent=? AND state='sent_unknown'", (plan_id,)
    ).fetchone():
        return None
    script = Script.model_validate(plan["script"])
    parent = OrderView.model_validate(view["parent"])
    if parent.state not in ("filled", "cancelled", "rejected"):
        return None
    managed = db.execute(
        "SELECT id,operation,cloid,state,body FROM execution_management WHERE intent=?", (plan_id,)
    ).fetchall()
    stop = protection_floor(managed, script)
    fills, completed, cumulative = target_fills(db, plan_id), 0, Decimal(0)
    for i, target in enumerate(script.targets):
        before, cumulative = cumulative, cumulative + target.fraction
        size = (
            target_lots(parent.filled, cumulative, quote.lot)
            - target_lots(parent.filled, before, quote.lot)
        ) * quote.lot
        if size <= 0 or fills.get(f"reduce_target:{i}", Decimal(0)) < size:
            break
        completed += 1
    opened = next(
        (
            json.loads(raw)["account"]["known"]
            for (raw,) in db.execute(
                "SELECT body FROM execution_events WHERE intent=? AND kind='reconcile' ORDER BY seq",
                (plan_id,),
            )
            if Decimal(json.loads(raw)["account"]["position"]) != 0
        ),
        None,
    )
    context = position_context(
        position=plan_id,
        direction=script.direction,
        entry=script.entry,
        stop=stop,
        remaining=abs(account.position),
        tick=quote.tick,
        target=completed,
        targets=[target.model_dump() for target in script.targets],
        opened=opened,
        basis="venue_actual",
    )
    # The account adapter does not supply an audited average fill price. Do not
    # label the submitted entry level as an actual execution price.
    context.pop("revision")
    context["entry_basis"] = "submitted_plan"
    context["parent_filled"] = str(parent.filled)
    context["revision"] = digest(context)
    return plan, script, context


def accepted_actions(db, plan_id, stop, sign):
    """Accepted instructions persist through partial IOC fills and protection repair."""
    exit_rule, desired = None, None
    for index, raw in db.execute(
        "SELECT rule,receipt FROM execution_reviews WHERE intent=? AND state='accepted' ORDER BY rule",
        (plan_id,),
    ):
        receipt = json.loads(raw)
        decision = ManagementDecision.model_validate(receipt["decision"])
        if decision.action == "exit_all":
            exit_rule = f"review:{index}"
        elif (
            decision.action == "tighten_stop"
            and sign * (decision.stop - stop) > 0
            and (desired is None or sign * (decision.stop - desired[1]) > 0)
        ):
            desired = (f"review:{index}", decision.stop)
    return exit_rule, desired


def interrupt_reviews(ledger, now):
    """Only the exclusive account owner may close stranded deliveries; never resend."""
    with closing(sqlite3.connect(ledger.path)) as db, db:
        db.execute(
            "UPDATE execution_reviews SET state='rejected',receipt=? WHERE state IN ('due','claimed')",
            (canonical({"failure": "interrupted_before_native_delivery", "delivered": now}),),
        )


def settle_interrupted_reviews(db, ledger, policy, release, batch, *, now):
    """Reconcile only the caller-owned venue reviews, never related Paper attempts."""
    unknown = "interrupted_native_provider_outcome_unknown"
    with closing(sqlite3.connect(ledger.as_uri() + "?mode=rw", uri=True)) as session:
        if session.execute("SELECT body FROM execution_policy WHERE id=1").fetchone() != (
            canonical(policy.model_dump()),
        ):
            raise ValueError("execution policy differs from the original ledger")
        candidates = session.execute(
            """SELECT r.intent,r.rule,r.packet,r.state,r.claimed FROM execution_reviews r
               JOIN intents i ON i.id=r.intent
               WHERE json_extract(i.body,'$.native_reviews')=1
               AND (r.state='claimed' OR (r.state='rejected'
                   AND json_extract(r.receipt,'$.failure')='interrupted_before_native_delivery'))
               ORDER BY r.claimed,r.intent,r.rule"""
        ).fetchall()
        results = []
        for intent, rule, raw, state, claimed in candidates:
            packet = json.loads(raw)
            if packet.get("version") != release.model_dump() or "brief" not in packet:
                continue
            context = packet["management"]
            if (
                context["basis"] != "venue_actual"
                or context["position"] != intent
                or not packet["wake"].startswith("native-review:")
                or not packet["brief"]["asof"] <= claimed <= now
            ):
                raise ValueError("original native review claim differs")
            task = digest(packet)
            owner = db.execute(
                "SELECT batch FROM ict_playbook_attempt WHERE task=?", (task,)
            ).fetchone()
            if owner is None or owner[0] != batch.batch_id:
                continue
            failure = settle_provider_attempt(db, batch, task, packet, claimed, unknown, now=now)
            if failure is not None and state == "claimed":
                with session:
                    session.execute(
                        "UPDATE execution_reviews SET state='rejected',receipt=? WHERE intent=? AND rule=? AND state='claimed'",
                        (canonical({"failure": failure, "delivered": now}), intent, rule),
                    )
            results.append({"task": task, "state": failure or "provider_window_open"})
    return results


class NativeReviews:
    """The account owner polls while one independently approved model call runs."""

    def __init__(self, ledger, freeze, decide, *, now=clock):
        self.ledger, self.freeze, self.decide, self.now = ledger, freeze, decide, now
        self.pending = None
        self.pool = ThreadPoolExecutor(max_workers=1)
        interrupt_reviews(ledger, now())

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)
        interrupt_reviews(self.ledger, self.now())

    def poll(self, plan_id, account, quote):
        now = self.now()
        self.ledger._check_account(account, now)
        if self.pending is not None:
            key, future = self.pending
            if not future.done():
                return "review_pending"
            with closing(sqlite3.connect(self.ledger.path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                saved = db.execute(
                    "SELECT intent,packet FROM execution_reviews WHERE intent=? AND rule=? AND state='claimed'",
                    key,
                ).fetchone()
                if saved is None:
                    raise ValueError("native review claim is unavailable")
                packet = json.loads(saved[1])
                failure, decision = None, None
                if (exc := future.exception()) is not None:
                    failure = "provider_" + type(exc).__name__
                else:
                    returned = future.result()
                    result = (
                        returned if isinstance(returned, ModelResult) else ModelResult(raw=returned)
                    )
                    failure = result.failure or result.admission_failure
                    try:
                        if failure:
                            raise ValueError(failure)
                        decision = ManagementDecision.model_validate(result.raw)
                        validate_decision(decision, packet, now)
                        current = context_at(db, saved[0], account, quote, now)
                        if current is None or digest(current[2]) != digest(packet["management"]):
                            raise ValueError("actual_position_context_changed")
                    except (ValueError, TypeError):
                        failure = failure or "stale_invalid_or_late_native_review"
                receipt = {
                    "delivered": now,
                    "failure": failure,
                    "decision": decision.model_dump() if decision else None,
                }
                db.execute(
                    "UPDATE execution_reviews SET state=?,receipt=? WHERE intent=? AND rule=?",
                    ("rejected" if failure else "accepted", canonical(receipt), *key),
                )
            self.pending = None
            return "review_rejected" if failure else "review_accepted"
        with closing(sqlite3.connect(self.ledger.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            current = context_at(db, plan_id, account, quote, now)
            if current is None:
                return "actual_context_unavailable"
            plan, script, context = current
            if now >= plan.get("flatten", 2**63 - 1):
                return "review_window_ended"
            bars = [
                Bar(**json.loads(raw))
                for (raw,) in db.execute(
                    "SELECT body FROM execution_prices WHERE intent=?", (plan_id,)
                )
            ]
            for index, rule in enumerate(script.management):
                if rule.action != "review":
                    continue
                existing = db.execute(
                    "SELECT packet,state FROM execution_reviews WHERE intent=? AND rule=?",
                    (plan_id, index),
                ).fetchone()
                if existing and existing[1] != "due":
                    continue
                if existing:
                    event = json.loads(existing[0])
                    if now >= event["deadline"] or digest(event["management"]) != digest(context):
                        db.execute(
                            "UPDATE execution_reviews SET state='rejected',receipt=? WHERE intent=? AND rule=?",
                            (
                                canonical(
                                    {
                                        "failure": "native_review_event_expired_or_changed",
                                        "delivered": now,
                                    }
                                ),
                                plan_id,
                                index,
                            ),
                        )
                        continue
                else:
                    trigger = review_due(
                        rule, script, bars, now, context["opened"], context["target_completed"]
                    )
                    if trigger is None:
                        continue
                    event = {
                        "management": context,
                        "management_trigger": trigger,
                        "asof": now,
                        "deadline": min(now + 90000, plan.get("flatten", 2**63 - 1)),
                    }
                    db.execute(
                        "INSERT INTO execution_reviews VALUES (?,?,?,?,?,NULL)",
                        (plan_id, index, canonical(event), "due", now),
                    )
                key = (plan_id, index)
                break
            else:
                return "no_review_due"
        # First event time is durable even if public evidence is unavailable.
        # Capturing again may not move its deadline or consume later facts.
        packet = self.freeze(
            event["management"], event["management_trigger"], event["deadline"], event["asof"]
        )
        if (
            digest(packet.get("management")) != digest(event["management"])
            or packet["management"]["basis"] != "venue_actual"
            or packet["brief"]["asof"] != event["asof"]
            or packet["deadline"] != event["deadline"]
        ):
            raise ValueError("native frozen review context differs")
        with closing(sqlite3.connect(self.ledger.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self.now() >= event["deadline"]:
                db.execute(
                    "UPDATE execution_reviews SET state='rejected',receipt=? WHERE intent=? AND rule=? AND state='due'",
                    (
                        canonical(
                            {"failure": "native_review_event_expired", "delivered": self.now()}
                        ),
                        *key,
                    ),
                )
                return "review_rejected"
            updated = db.execute(
                "UPDATE execution_reviews SET state='claimed',packet=?,claimed=? WHERE intent=? AND rule=? AND state='due'",
                (canonical(packet), self.now(), *key),
            )
            if updated.rowcount != 1:
                raise ValueError("native review event is already consumed")
        # Claim is committed before any paid call can start. Never retry a
        # stranded claim, including failures before budget admission.
        self.pending = key, self.pool.submit(self.decide, packet)
        return "review_pending"

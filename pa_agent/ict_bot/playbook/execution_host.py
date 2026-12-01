"""Local P2 account owner and reconciliation-first execution loop."""

import sqlite3
from pathlib import Path

from pa_agent.execution.demo_worker import WorkerLock

from .execution_versions import select_ledger
from .runner import clock, digest


def account_state_root(root, policy):
    return root.resolve() / digest({"account": policy.account, "network": policy.network})


class ExecutionHost:
    """The only application owner of one account/network within a fixed state root."""

    def __init__(
        self,
        owner_root: Path,
        policy,
        source,
        transport,
        *,
        approved,
        now=clock,
        version=None,
        statistics_version=None,
    ):
        if approved is not True:
            raise ValueError("explicit execution host approval required")
        if source.policy != policy or (transport.account, transport.network) != (
            policy.account,
            policy.network,
        ):
            raise ValueError("execution account dependencies do not match policy")
        account_root = account_state_root(owner_root, policy)
        self.lock = WorkerLock(account_root / "owner.lock")
        try:
            self.ledger, self.cashbook_path, self.statistics_version = select_ledger(
                account_root,
                policy,
                source,
                version=version,
                statistics_version=statistics_version,
                now=now,
            )
            from .native_reviews import interrupt_reviews

            interrupt_reviews(self.ledger, now())
        except BaseException:
            self.lock.close()
            raise
        self.source, self.transport, self.now = source, transport, now

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.lock.close()

    def _owned(self):
        if self.lock.stream.closed:
            raise RuntimeError("execution host no longer owns the account")

    def prepare(
        self,
        script,
        quote,
        *,
        frozen,
        delivered,
        asset,
        stop_limit,
        initial_margin,
        flatten=None,
        source_task=None,
        risk_version=None,
        allow_reviews=False,
    ):
        self._owned()
        if self.ledger.current() is not None:
            raise ValueError("existing intent must reconcile before new admission")
        if asset != self.source.entry_asset():
            raise ValueError("order asset differs from venue metadata")
        account = self.source.read().account
        return self.ledger.prepare(
            script,
            quote,
            account,
            frozen=frozen,
            now=self.now(),
            delivered=delivered,
            asset=asset,
            stop_limit=stop_limit,
            initial_margin=initial_margin,
            flatten=flatten,
            source_task=source_task,
            risk_version=risk_version,
            allow_reviews=allow_reviews,
        )

    def step(self, quote=None, *, permit_entry=False, stopping=lambda: False, reviews=None):
        """Poll once. With entry paused, still repair and cancel owned orders."""
        self._owned()
        intent = self.ledger.current()
        if intent is None:
            account = self.source.read().account
            return {
                "state": "account_conflict" if account.position or account.open_orders else "flat"
            }
        plan_id = intent["id"]
        if intent["state"] == "prepared":
            if stopping():
                self.ledger.abandon_prepared(plan_id, now=self.now())
                return {"state": "withdrawn_before_submission"}
            if self.now() >= intent["plan"]["valid_until"]:
                self.ledger.abandon_prepared(plan_id, now=self.now())
                return {"state": "expired_before_submission"}
            if permit_entry is not True:
                return {"state": "entry_paused"}
            if self.source.entry_asset() != intent["plan"]["action"]["orders"][0]["a"]:
                return {"state": "asset_mapping_changed"}
            account = self.source.read().account
            if stopping():
                self.ledger.abandon_prepared(plan_id, now=self.now())
                return {"state": "withdrawn_before_submission"}
            result = self.ledger.submit_once(
                plan_id,
                clock=self.now,
                account=account,
                transport=self.transport,
            )
            state = "expired_before_submission" if result[0] == "not_sent" else "submitted_unknown"
            return {"state": state, "receipt": result}
        reading = self.source.read(intent)
        if reading.parent is None:
            return {"state": "parent_status_unknown"}
        state = self.ledger.reconcile(
            plan_id,
            reading.account,
            reading.parent,
            now=self.now(),
            settled=reading.settled,
        )
        review = None
        if reviews is not None:
            try:
                review = reviews.poll(plan_id, reading.account, quote)
            except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
                review = "native_review_unavailable_protection_continues"
        action = self.ledger.prepare_management(
            plan_id, reading.account, now=self.now(), quote=quote
        )
        if action is None:
            return {"state": state, **({"review": review} if review else {})}
        action_id, body = action
        result = self.ledger.submit_management_once(
            action_id,
            reading.account,
            clock=self.now,
            transport=self.transport,
        )
        return {
            "state": state,
            "operation": body["operation"],
            "receipt": result,
            **({"review": review} if review else {}),
        }

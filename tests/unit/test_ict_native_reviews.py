"""Actual venue positions own their reviews, delivery and reduce-only protection."""

import json
import sqlite3
from contextlib import closing
from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.execution import (
    AccountView,
    ExecutionPolicy,
    Ledger,
    OrderView,
    cloid,
)
from pa_agent.ict_bot.playbook.playbook_paper import Quote
from pa_agent.ict_bot.playbook.runner import brief, episode_identity
from tests.unit.test_ict_management import inputs


def test_execution_checks_frozen_cli_login_before_contacting_account(tmp_path, monkeypatch, capsys):
    import builtins
    from hashlib import sha256
    from types import SimpleNamespace

    from pa_agent.ict_bot.playbook import execution_service
    from pa_agent.ict_bot.playbook.model import TOOLS_PROTOCOL, Batch, runtime_identity
    from pa_agent.ict_bot.playbook.runner import canonical, digest
    from pa_agent.ict_bot.research_batch import state_identity
    from pa_agent.ict_bot.research_budget import HISTORY_SHA256

    runtime, paper, budget = (tmp_path / name for name in ("runtime", "paper", "budget"))
    binary = tmp_path / "codex-fixture"
    binary.write_bytes(b"test executable identity, never launched")
    dedicated_home = tmp_path / "dedicated"
    dedicated_home.mkdir()
    model_settings = {
        "model": "gpt-6-luna",
        "reasoning_effort": "xhigh",
        "transport": {
            "kind": "codex_cli_v1",
            "binary": str(binary),
            "binary_sha256": sha256(binary.read_bytes()).hexdigest(),
            "codex_home": str(dedicated_home),
            "login_method": "chatgpt",
            "output_limit": "reported_only",
        },
    }
    settings = {
        "teaching": "fixture",
        "model_batch": model_settings,
        "cost_policy": {
            "valid_until": 1000,
            "growth_mode": "enabled",
            "deployer_fee_scale": "1",
            "maker": "0.001",
            "taker": "0.002",
            "min_notional": "10",
            "multiplier": "1",
            "max_spread": "2",
            "slippage_points": "1",
            "funding_rate_stress": "0.001",
            "funding_periods": 1,
            "price_tick": "1",
            "max_age_ms": 500,
        },
    }
    batch = Batch(
        **model_settings,
        protocol=TOOLS_PROTOCOL,
        approved_for_execution=True,
        batch_id="credentials",
        state_sha256=state_identity(paper),
        budget_root_sha256=state_identity(budget),
        profile_sha256=digest(settings),
        runtime_sha256=runtime_identity(),
        history_sha256=HISTORY_SHA256,
        starts_ms=1,
        ends_ms=1000,
        max_tasks=2,
        max_input_bytes=100000,
        max_output_tokens=128,
        max_reported_tokens=128,
        timeout_seconds=15,
    )
    policy = ExecutionPolicy(
        account="0x" + "a" * 40,
        market="xyz:XYZ100",
        network="testnet",
        max_notional="10000",
        risk_cash="110",
        max_account_age_ms=5000,
    )
    approval = execution_service.Approval(
        policy=policy,
        signer="0x" + "b" * 40,
        asset=110000,
        owner_root_sha256=state_identity(runtime / "ict-xyz-execution"),
        batch_sha256=digest(batch.model_dump()),
        follow_batch=True,
        entry_until=batch.ends_ms,
        approved_for_exchange=True,
        management_reviews=True,
    )
    paths = [tmp_path / name for name in ("approval.json", "settings.json", "batch.json")]
    for path, data in zip(
        paths, (approval.model_dump(), settings, batch.model_dump()), strict=True
    ):
        path.write_text(canonical(data), encoding="utf-8")
    monkeypatch.setattr(execution_service, "original_budget_root", lambda: budget)
    monkeypatch.setattr(
        execution_service, "resolve_runtime_paths", lambda: SimpleNamespace(runtime_dir=runtime)
    )
    monkeypatch.setenv("ICT_PLAYBOOK_OPENAI_API_KEY", "unrelated-test-api-key")
    original_import = builtins.__import__

    def guard_account_import(name, *args, **kwargs):
        if name == "eth_account":
            pytest.fail("account setup started before the frozen CLI credential check")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guard_account_import)
    monkeypatch.setattr(
        "sys.argv",
        [
            "execution",
            str(paths[0]),
            str(paper),
            str(paths[1]),
            str(paths[2]),
            "--manage-only",
            "--execute",
            "--model-management",
        ],
    )
    with pytest.raises(SystemExit) as exc:
        execution_service.main()
    assert exc.value.code == 2
    assert "configured model credentials are unavailable" in capsys.readouterr().err
    assert not runtime.exists()


def fixture(tmp_path):
    rows, manifest, seed = inputs()
    at = [15 * 60000 + 1]
    policy = ExecutionPolicy(
        account="0x" + "a" * 40,
        market="xyz:XYZ100",
        network="testnet",
        max_notional="10000",
        risk_cash="110",
        max_account_age_ms=5000,
    )
    quote = Quote.model_validate(manifest["quotes"][0]).model_copy(
        update={"public_evidence": {"mark_price": "105"}}
    )
    account = AccountView(
        account=policy.account,
        market=policy.market,
        network=policy.network,
        known=at[0],
        complete=True,
        position="0",
        available_margin="10000",
        open_orders=(),
    )
    ledger = Ledger(tmp_path / "execution.sqlite", policy)
    frozen = brief(
        rows, manifest["markets"], 15 * 60000, manifest["sessions"], episode_identity(manifest)
    )
    plan, body = ledger.prepare(
        seed.trade.script,
        quote,
        account,
        frozen=frozen,
        now=at[0],
        delivered=at[0],
        asset=110000,
        stop_limit=Decimal(89),
        initial_margin=Decimal("0.1"),
        flatten=40 * 60000,
        allow_reviews=True,
    )
    ledger.take_once(plan, now=at[0], account=account)
    parent = OrderView(
        client_id=cloid(plan, "entry"),
        state="filled",
        quantity=body["qty"],
        filled=body["qty"],
        reduce_only=False,
        is_buy=True,
    )
    stop = OrderView(
        client_id=cloid(plan, "stop"),
        state="open",
        quantity=body["qty"],
        filled="0",
        reduce_only=True,
        is_buy=False,
        trigger_price="90",
        trigger_active=True,
    )
    at[0] += 1
    account = account.model_copy(
        update={"known": at[0], "position": parent.filled, "open_orders": (stop,)}
    )
    ledger.reconcile(plan, account, parent, now=at[0])
    return rows, manifest, at, quote, account, ledger, parent, plan


def test_native_price_rejects_paper_grid_price_and_rounds_an_urgent_exit(tmp_path):
    from pa_agent.ict_bot.playbook.execution import reduce_action, round_adverse_price
    from pa_agent.ict_bot.playbook.playbook_paper import Script
    from tests.unit.test_ict_playbook_p0 import inputs as direct_inputs

    rows, config, reply = direct_inputs()
    frozen = brief(
        rows, config["markets"], reply["asof"], config["sessions"], episode_identity(config)
    )
    now = reply["delivered"]
    policy = ExecutionPolicy(
        account="0x" + "a" * 40,
        market="xyz:XYZ100",
        network="testnet",
        max_notional="10000",
        risk_cash="220",
        max_account_age_ms=5000,
    )
    account = AccountView(
        account=policy.account,
        market=policy.market,
        network=policy.network,
        known=now,
        complete=True,
        position="0",
        available_margin="10000",
        open_orders=(),
    )
    ledger = Ledger(tmp_path / "execution.sqlite", policy)
    script = Script.model_validate(reply["script"])
    quote = Quote.model_validate(config["quotes"][0]).model_copy(
        update={"tick": Decimal("0.01"), "lot": Decimal("0.000001")}
    )
    with pytest.raises(ValueError, match="Hyperliquid price grid"):
        ledger.prepare(
            script,
            quote,
            account,
            frozen=frozen,
            now=now,
            delivered=now,
            asset=110000,
            initial_margin=Decimal("0.1"),
            stop_limit=Decimal("179.95"),
        )
    assert ledger.current() is None
    plan, body = ledger.prepare(
        script,
        quote,
        account,
        frozen=frozen,
        now=now,
        delivered=now,
        asset=110000,
        initial_margin=Decimal("0.1"),
        stop_limit=Decimal(179),
    )
    urgent = quote.model_copy(
        update={
            "bid": Decimal(26277),
            "ask": Decimal(26278),
            "slippage": Decimal("1.3"),
            "lot": Decimal("0.0001"),
        }
    )
    with closing(sqlite3.connect(ledger.path)) as db:
        operation, _, action = reduce_action(
            db,
            plan,
            body,
            script,
            None,
            account.model_copy(update={"position": Decimal(1)}),
            urgent,
            now,
            urgent=True,
        )
    assert operation == "reduce_unprotected" and action["orders"][0]["p"] == "26276"
    assert round_adverse_price(Decimal("26279.3"), urgent, -1) == 26279
    non_decimal_grid = urgent.model_copy(update={"tick": Decimal("0.03")})
    assert round_adverse_price(Decimal("9999.97"), non_decimal_grid, 1) == 10002
    assert round_adverse_price(Decimal("10000.1"), non_decimal_grid, -1) == Decimal("9999.9")


def actual_target(fx):
    rows, manifest, at, quote, account, ledger, parent, plan = fx
    at[0] += 1
    quote = quote.model_copy(
        update={"known": at[0], "expires": at[0] + 60000, "bid": Decimal(111), "ask": Decimal(112)}
    )
    action, body = ledger.prepare_management(plan, account, now=at[0], quote=quote)

    class Transport:
        account = ledger.policy.account
        network = ledger.policy.network

        def submit(self, *args, **kwargs):
            return {}

    ledger.submit_management_once(action, account, clock=lambda: at[0], transport=Transport())
    wire = body["action"]["orders"][0]
    filled = OrderView(
        client_id=wire["c"],
        state="filled",
        quantity=wire["s"],
        filled=wire["s"],
        reduce_only=True,
        is_buy=False,
    )
    at[0] += 1
    account = account.model_copy(
        update={"known": at[0], "position": account.position - filled.filled}
    )
    ledger.reconcile(plan, account, parent, now=at[0], settled=(filled,))
    return rows, manifest, at, quote, account, ledger, parent, plan


def packet_factory(rows, manifest):
    from pa_agent.ict_bot.playbook.management import CONTRACT

    def freeze(context, trigger, deadline, now):
        return {
            "brief": brief(
                rows, manifest["markets"], now, manifest["sessions"], episode_identity(manifest)
            ),
            "management": context,
            "management_trigger": trigger,
            "deadline": deadline,
            "teaching": "engineering",
            "wake": "native-review:" + context["position"],
            "contract": CONTRACT,
        }

    return freeze


def answer(packet, action="tighten_stop"):
    return {
        "snapshot": packet["brief"]["snapshot"],
        "position": packet["management"]["position"],
        "revision": packet["management"]["revision"],
        "action": action,
        "stop": "95" if action == "tighten_stop" else None,
        "refs": [packet["brief"]["markets"]["xyz:XYZ100"]["frames"]["15"][-1]["id"]],
        "rationale": "engineering structure",
    }


def test_review_requires_confirmed_actual_target_not_modeled_history(tmp_path):
    from pa_agent.ict_bot.playbook.native_reviews import NativeReviews

    fx = fixture(tmp_path)
    rows, manifest, at, quote, account, ledger, _parent, plan = fx
    calls = []

    def decide(packet):
        calls.append(packet)
        return answer(packet)

    with NativeReviews(
        ledger, packet_factory(rows, manifest), decide, now=lambda: at[0]
    ) as reviews:
        assert reviews.poll(plan, account, quote) == "no_review_due"
        assert not calls
        rows, manifest, at, quote, account, ledger, _parent, plan = actual_target(fx)
        assert reviews.poll(plan, account, quote) == "review_pending"
        reviews.pending[1].result(timeout=2)
        at[0] += 1
        assert reviews.poll(plan, account, quote) == "review_accepted"
        assert calls[0]["management"]["basis"] == "venue_actual"
        assert calls[0]["management"]["remaining"] == "5"
        assert not {"account", "net_cash", "fees", "risk_history"} & calls[0]["management"].keys()
        _request, body = ledger.prepare_management(plan, account, now=at[0], quote=quote)
        assert body["operation"] == "tighten_stop"
        assert body["action"]["orders"][0]["t"]["trigger"]["triggerPx"] == "95"
        assert body["action"]["orders"][0]["r"]
        # Existing stop remains until the new one is independently observed active.
        assert account.open_orders[0].trigger_price == 90
    with NativeReviews(
        ledger, packet_factory(rows, manifest), decide, now=lambda: at[0]
    ) as reviews:
        assert reviews.poll(plan, account, quote) == "no_review_due"
    assert len(calls) == 1


@pytest.mark.parametrize("change", ["position", "late", "paper_basis"])
def test_changed_actual_position_late_or_paper_response_never_authorizes_action(tmp_path, change):
    from pa_agent.ict_bot.playbook.native_reviews import NativeReviews

    rows, manifest, at, quote, account, ledger, parent, plan = actual_target(fixture(tmp_path))
    freeze = packet_factory(rows, manifest)

    def packet(context, *args):
        if change == "paper_basis":
            context = context | {"basis": "modeled_paper"}
        return freeze(context, *args)

    with NativeReviews(ledger, packet, answer, now=lambda: at[0]) as reviews:
        if change == "paper_basis":
            with pytest.raises(ValueError, match="context"):
                reviews.poll(plan, account, quote)
            return
        reviews.poll(plan, account, quote)
        reviews.pending[1].result(timeout=2)
        at[0] += 90000 if change == "late" else 1
        account = account.model_copy(
            update={"known": at[0], **({"position": Decimal(4)} if change == "position" else {})}
        )
        ledger.reconcile(plan, account, parent, now=at[0])
        assert reviews.poll(plan, account, quote) == "review_rejected"
        with closing(sqlite3.connect(ledger.path)) as db:
            receipt = json.loads(db.execute("SELECT receipt FROM execution_reviews").fetchone()[0])
        assert receipt["failure"]
        assert not any(o.trigger_price == 95 for o in account.open_orders)


def test_unknown_review_is_closed_on_restart_without_retry_or_fake_hold(tmp_path):
    from pa_agent.ict_bot.playbook.native_reviews import NativeReviews

    rows, manifest, at, quote, account, ledger, _parent, plan = actual_target(fixture(tmp_path))
    calls = []

    def interrupted(packet):
        calls.append(1)
        raise SystemExit("fixture unknown transport")

    reviews = NativeReviews(ledger, packet_factory(rows, manifest), interrupted, now=lambda: at[0])
    reviews.poll(plan, account, quote)
    with pytest.raises(SystemExit):
        reviews.pending[1].result(timeout=2)
    reviews.close()
    with NativeReviews(
        ledger, packet_factory(rows, manifest), answer, now=lambda: at[0]
    ) as recovered:
        assert recovered.poll(plan, account, quote) == "no_review_due"
    assert calls == [1]
    with closing(sqlite3.connect(ledger.path)) as db:
        assert "interrupted" in db.execute("SELECT receipt FROM execution_reviews").fetchone()[0]


@pytest.mark.parametrize("owner_restarted", [False, True])
def test_execution_cli_settles_the_original_native_budget_claim(
    tmp_path, monkeypatch, capsys, owner_restarted
):
    from types import SimpleNamespace

    from pa_agent.execution.demo_worker import WorkerLock
    from pa_agent.ict_bot.playbook import execution_service
    from pa_agent.ict_bot.playbook.execution_host import account_state_root
    from pa_agent.ict_bot.playbook.model import PROTOCOL, ApprovedModel, Batch, runtime_identity
    from pa_agent.ict_bot.playbook.native_reviews import NativeReviews, interrupt_reviews
    from pa_agent.ict_bot.playbook.runner import canonical, digest
    from pa_agent.ict_bot.research_batch import state_identity
    from pa_agent.ict_bot.research_budget import HISTORY_SHA256
    from pa_agent.ict_bot.wake import WakePolicy, WakeStore
    from tests.unit.test_ict_playbook_p0 import fixture_release

    runtime = tmp_path / "runtime"
    root = runtime / "ict-xyz-execution"
    original = ExecutionPolicy(
        account="0x" + "a" * 40,
        market="xyz:XYZ100",
        network="testnet",
        max_notional="10000",
        risk_cash="110",
        max_account_age_ms=5000,
    )
    owner_root = account_state_root(root, original)
    owner_root.mkdir(parents=True)
    rows, manifest, at, quote, account, ledger, _parent, intent = actual_target(fixture(owner_root))
    assert ledger.policy == original
    paper, budget = tmp_path / "paper", tmp_path / "budget"
    settings = {"teaching": "engineering", "cost_policy": None}
    WakeStore(budget / "observations.sqlite", "engineering", WakePolicy())
    fixture_release(settings, budget, protocol=PROTOCOL)
    if owner_restarted:
        release = settings["release"]
        relative = f"versions/{release['release_id']}/execution.sqlite"
        registered = owner_root / relative
        registered.parent.mkdir(parents=True)
        ledger.path.replace(registered)
        ledger.path = registered
        with closing(sqlite3.connect(owner_root / "generations.sqlite")) as db, db:
            db.execute("CREATE TABLE generations(id TEXT PRIMARY KEY,body TEXT NOT NULL)")
            db.execute(
                "INSERT INTO generations VALUES (?,?)",
                (
                    release["release_id"],
                    canonical(
                        {"ledger": relative, "statistics_version": release["statistics_version"]}
                    ),
                ),
            )
    batch = Batch.model_validate(
        settings["model_batch"]
        | {
            "approved_for_execution": True,
            "batch_id": "native-interrupted",
            "state_sha256": state_identity(paper),
            "budget_root_sha256": state_identity(budget),
            "profile_sha256": digest(settings),
            "runtime_sha256": runtime_identity(),
            "history_sha256": HISTORY_SHA256,
            "starts_ms": 0,
            "ends_ms": 60 * 60000,
            "max_tasks": 2,
            "max_input_bytes": 250000,
            "max_reported_tokens": 1000,
        }
    )
    model = ApprovedModel(batch, paper, budget, settings, "fixture", now=lambda: at[0])
    freeze = packet_factory(rows, manifest)

    def bound(*args):
        return freeze(*args) | {"version": settings["release"]}

    def interrupted(packet):
        task = digest(packet)
        assert model._claim(task, packet)[1] is None
        model.save_round(task, 0, "request", {"fixture": "original native round"})
        raise SystemExit("fixture provider outcome unknown")

    reviews = NativeReviews(ledger, bound, interrupted, now=lambda: at[0])
    assert reviews.poll(intent, account, quote) == "review_pending"
    with pytest.raises(SystemExit):
        reviews.pending[1].result(timeout=2)
    reviews.pool.shutdown(wait=True)
    if owner_restarted:
        interrupt_reviews(ledger, at[0])

    approval = execution_service.Approval(
        policy=original,
        signer="0x" + "b" * 40,
        asset=110000,
        owner_root_sha256=state_identity(root),
        batch_sha256=digest(batch.model_dump()),
        follow_batch=True,
        entry_until=batch.ends_ms,
        approved_for_exchange=True,
        management_reviews=True,
    )
    paths = [tmp_path / name for name in ("approval.json", "settings.json", "batch.json")]
    for path, data in zip(
        paths, (approval.model_dump(), settings, batch.model_dump()), strict=True
    ):
        path.write_text(canonical(data), encoding="utf8")
    monkeypatch.setattr(execution_service, "original_budget_root", lambda: budget)
    monkeypatch.setattr(
        execution_service, "resolve_runtime_paths", lambda: SimpleNamespace(runtime_dir=runtime)
    )
    production_settle = execution_service.settle_native_model_reviews
    monkeypatch.setattr(
        execution_service,
        "settle_native_model_reviews",
        lambda *args: production_settle(*args, now=lambda: at[0]),
    )
    monkeypatch.delenv("ICT_XYZ_EXECUTION_AGENT_KEY", raising=False)
    monkeypatch.delenv("ICT_PLAYBOOK_OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(
        "sys.argv",
        [
            "execution",
            str(paths[0]),
            str(paper),
            str(paths[1]),
            str(paths[2]),
            "--settle-model-reviews",
        ],
    )
    with (
        closing(WorkerLock(owner_root / "owner.lock")),
        pytest.raises(RuntimeError, match="worker_already_running"),
    ):
        execution_service.main()
    execution_service.main()
    staged = json.loads(capsys.readouterr().out)
    (candidate,) = staged["reviews"]
    assert candidate["state"] == "provider_window_open"
    task = candidate["task"]
    at[0] += 31_000
    execution_service.main()
    sealed = json.loads(capsys.readouterr().out)
    failure = "interrupted_native_provider_outcome_unknown"
    assert sealed == {"reviews": [{"task": task, "state": failure}], "exchange_enabled": False}
    with closing(model.connect()) as db:
        (raw,) = db.execute(
            "SELECT result FROM ict_playbook_attempt WHERE task=?", (task,)
        ).fetchone()
        assert json.loads(raw)["failure"] == failure and json.loads(raw)["usage"] is None
        assert db.execute("SELECT outcome FROM ict_wake_job WHERE id=?", (task,)).fetchone() == (
            "playbook_budget_debit",
        )
        assert db.execute(
            "SELECT COUNT(*) FROM ict_playbook_round WHERE task=?", (task,)
        ).fetchone() == (1,)
    assert model.entry_gate() == "batch_stopped"
    with closing(sqlite3.connect(ledger.path)) as db:
        state, raw = db.execute("SELECT state,receipt FROM execution_reviews").fetchone()
        assert state == "rejected"
        assert json.loads(raw)["failure"] == (
            "interrupted_before_native_delivery" if owner_restarted else failure
        )


@pytest.mark.parametrize("action", ["hold", "exit_all"])
def test_hold_is_not_an_order_and_exit_uses_owned_reduce_only_ioc(tmp_path, action):
    from pa_agent.ict_bot.playbook.native_reviews import NativeReviews

    rows, manifest, at, quote, account, ledger, _parent, plan = actual_target(fixture(tmp_path))
    with NativeReviews(
        ledger,
        packet_factory(rows, manifest),
        lambda packet: answer(packet, action),
        now=lambda: at[0],
    ) as reviews:
        reviews.poll(plan, account, quote)
        reviews.pending[1].result(timeout=2)
        at[0] += 1
        assert reviews.poll(plan, account, quote) == "review_accepted"
        result = ledger.prepare_management(plan, account, now=at[0], quote=quote)
        if action == "hold":
            assert result is None
        else:
            _key, body = result
            assert body["operation"] == "reduce_rule:review:0"
            wire = body["action"]["orders"][0]
            assert wire["r"] and not wire["b"]
            assert wire["s"] == "5" and wire["t"] == {"limit": {"tif": "Ioc"}}
            assert len(account.open_orders) == 1


def test_native_review_wait_never_blocks_required_protection(tmp_path):
    from threading import Event

    from pa_agent.ict_bot.playbook.native_reviews import NativeReviews

    rows, manifest, at, quote, account, ledger, parent, plan = actual_target(fixture(tmp_path))
    finish = Event()

    def slow(packet):
        assert finish.wait(5)
        return answer(packet)

    with NativeReviews(ledger, packet_factory(rows, manifest), slow, now=lambda: at[0]) as reviews:
        try:
            assert reviews.poll(plan, account, quote) == "review_pending"
            at[0] += 1
            account = account.model_copy(update={"known": at[0], "open_orders": ()})
            assert ledger.reconcile(plan, account, parent, now=at[0]) == "protection_required"
            assert reviews.poll(plan, account, quote) == "review_pending"
            _key, body = ledger.prepare_management(plan, account, now=at[0], quote=quote)
            assert body["operation"] == "repair_stop"
            assert body["action"]["orders"][0]["t"]["trigger"]["triggerPx"] == "90"
        finally:
            finish.set()


def test_missing_public_facts_cannot_renew_the_first_native_review_deadline(tmp_path):
    from pa_agent.ict_bot.playbook.native_reviews import NativeReviews

    rows, manifest, at, quote, account, ledger, parent, plan = actual_target(fixture(tmp_path))
    calls = []

    def unavailable(*args):
        raise ValueError("paired evidence unavailable")

    with NativeReviews(
        ledger, unavailable, lambda packet: calls.append(packet), now=lambda: at[0]
    ) as reviews:
        with pytest.raises(ValueError, match="paired evidence"):
            reviews.poll(plan, account, quote)
        at[0] += 90001
        account = account.model_copy(update={"known": at[0]})
        ledger.reconcile(plan, account, parent, now=at[0])
        quote = quote.model_copy(update={"known": at[0], "expires": at[0] + 60000})
        reviews.freeze = packet_factory(rows, manifest)
        assert reviews.poll(plan, account, quote) == "no_review_due"
        assert not calls
        with closing(sqlite3.connect(ledger.path)) as db:
            assert db.execute("SELECT state FROM execution_reviews").fetchone()[0] == "rejected"

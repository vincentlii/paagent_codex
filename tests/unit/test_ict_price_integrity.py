"""Entry price integrity is independent from ongoing protection."""

from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.cost import CostPolicy, from_public, market_observation
from pa_agent.ict_bot.playbook.playbook_market import XYZ


def inputs():
    policy = CostPolicy(
        valid_until=10000,
        growth_mode="enabled",
        deployer_fee_scale="1",
        maker="0.00003",
        taker="0.00009",
        min_notional="10",
        multiplier="1",
        max_spread="2",
        slippage_points="2",
        funding_rate_stress="0.0001",
        funding_periods=2,
        price_tick="1",
        max_age_ms=3000,
    )
    book = {
        "coin": XYZ[0],
        "time": 1000,
        "levels": [[{"px": "199", "sz": "3"}], [{"px": "200", "sz": "4"}]],
    }
    meta = [
        {
            "universe": [
                {"name": XYZ[0], "growthMode": "enabled", "deployerFeeScale": "1", "szDecimals": 4}
            ]
        },
        [{"funding": "0", "markPx": "200", "oraclePx": "200"}],
    ]
    return policy, book, meta


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("in_window", "quote_matches_policy"),
        ("at_cutoff", "outside_entry_window"),
        ("crossed_cutoff", "quote_outside_entry_window"),
        ("changed_fee", "quote_rejected"),
    ],
)
def test_operator_captures_replayable_public_cost_evidence(
    tmp_path, monkeypatch, capsys, case, expected
):
    import json
    from datetime import date

    from pa_agent.ict_bot.playbook import cost, operator
    from pa_agent.ict_bot.playbook.calendar import observed_xyz_calendar
    from pa_agent.ict_bot.playbook.playbook_market import MINUTE, ny_at
    from pa_agent.ict_bot.playbook.playbook_paper import EXPECTED_COST_MODEL
    from pa_agent.ict_bot.research_batch import state_identity

    day = date(2026, 11, 9)
    stamp = ny_at(day, 11, 30) - {"at_cutoff": 0, "crossed_cutoff": 100}.get(case, MINUTE)
    budget = tmp_path / "original-budget"
    profile = {
        "calendar": observed_xyz_calendar(2026),
        "cost_model": EXPECTED_COST_MODEL,
        "entry_policy": "morning_reversal_v2",
        "cost_policy": None,
        "risk": {"risk_cash": "50", "max_loss_cash": "100"},
        "teaching": "engineering fixture",
    }
    operator.write_new(
        tmp_path / "operator.json",
        {
            "protocol": "ict_playbook_operator_v1",
            "day": day.isoformat(),
            "state": "paper",
            "budget_root_sha256": state_identity(budget),
        },
    )
    operator.write_new(tmp_path / "profile.json", profile)
    before = (tmp_path / "profile.json").read_bytes()
    policy, book, metadata = inputs()
    policy = CostPolicy.model_validate(
        policy.model_dump()
        | {
            "valid_until": stamp + MINUTE,
            "max_mark_oracle_bps": 30,
        }
    )
    operator.write_new(tmp_path / "cost.json", policy.model_dump(mode="json"))
    book["time"] = stamp + 20
    if case == "changed_fee":
        metadata[0]["universe"][0]["growthMode"] = "disabled"
    seen = []

    def sample(request):
        seen.append(request)
        return metadata if request["type"] == "metaAndAssetCtxs" else book

    cost_times = iter((stamp + 1, stamp + 200))
    monkeypatch.setattr(operator, "clock", lambda: stamp)
    monkeypatch.setattr(operator, "original_budget_root", lambda: budget)
    monkeypatch.setattr(cost, "clock", lambda: next(cost_times))
    monkeypatch.setattr(cost, "public_info", sample)
    output = tmp_path / "capture.json"
    monkeypatch.setattr(
        "sys.argv",
        ["operator", "capture-cost", str(tmp_path), str(tmp_path / "cost.json"), str(output)],
    )
    if expected == "quote_matches_policy":
        operator.main()
    else:
        with pytest.raises(SystemExit) as exc:
            operator.main()
        assert exc.value.code == 2
    summary = json.loads(capsys.readouterr().out)
    capture = json.loads(output.read_bytes())
    assert capture["state"] == summary["state"] == expected
    assert capture["model_enabled"] is capture["exchange_enabled"] is False
    assert "metadata" not in summary and "book" not in summary
    if case == "at_cutoff":
        assert not seen and "book" not in capture
    else:
        assert seen == [
            {"type": "metaAndAssetCtxs", "dex": "xyz"},
            {"type": "l2Book", "coin": XYZ[0]},
        ]
        assert capture["metadata"] == metadata and capture["book"] == book
    if case == "changed_fee":
        assert capture["failure"] == "fee_terms_changed"
    if expected == "quote_matches_policy":
        recomputed = from_public(
            CostPolicy.model_validate(capture["policy"]),
            capture["book"],
            capture["metadata"],
            capture["received_at"],
            requested_at=capture["started_at"],
            cost_model=capture["cost_model"],
        )
        assert capture["quote"] == recomputed.model_dump(mode="json")
    assert before == (tmp_path / "profile.json").read_bytes()
    assert not budget.exists() and not (tmp_path / "paper").exists()


def test_missing_deviation_policy_blocks_new_entry_but_preserves_old_dump():
    policy, book, meta = inputs()
    assert "max_mark_oracle_bps" not in policy.model_dump()
    with pytest.raises(ValueError, match="mark/oracle"):
        from_public(policy, book, meta, 1200)
    assert market_observation(policy, book, meta, 1200, management=True)[0].bid == 199


@pytest.mark.parametrize("mark,accepted", [("201", True), ("201.000001", False)])
def test_exact_approved_deviation_boundary(mark, accepted):
    policy, book, meta = inputs()
    policy = CostPolicy.model_validate(policy.model_dump() | {"max_mark_oracle_bps": "50"})
    meta[1][0]["markPx"] = mark
    if accepted:
        quote = from_public(policy, book, meta, 1200)
        assert quote.public_evidence["mark_oracle_bps"] == "50.000"
        assert quote.public_evidence["oracle_price"] == "200"
    else:
        with pytest.raises(ValueError, match="deviation"):
            from_public(policy, book, meta, 1200)
        assert market_observation(policy, book, meta, 1200, management=True)[0].tick == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("oraclePx", None),
        ("markPx", None),
        ("oraclePx", "0"),
        ("oraclePx", "NaN"),
        ("oraclePx", "Infinity"),
        ("markPx", "bad"),
        ("markPx", "-1"),
        ("markPx", True),
    ],
)
def test_unknown_or_invalid_price_cannot_be_admitted(field, value):
    policy, book, meta = inputs()
    policy = CostPolicy.model_validate(policy.model_dump() | {"max_mark_oracle_bps": "50"})
    if value is None:
        meta[1][0].pop(field)
    else:
        meta[1][0][field] = value
    with pytest.raises(ValueError, match="mark/oracle"):
        from_public(policy, book, meta, 1200)


def test_live_collection_rejects_metadata_that_aged_during_collection(monkeypatch):
    from pa_agent.ict_bot.playbook import cost

    policy, book, meta = inputs()
    policy = CostPolicy.model_validate(policy.model_dump() | {"max_mark_oracle_bps": "50"})
    clock = iter([1000, 4000])
    monkeypatch.setattr(cost, "clock", lambda: next(clock))
    book["time"] = 3999
    monkeypatch.setattr(
        cost, "public_info", lambda request: meta if request["type"] == "metaAndAssetCtxs" else book
    )
    with pytest.raises(ValueError, match="collection"):
        cost.collect_quote(policy)


def test_native_entry_applies_identical_gate_before_account_fee_query():
    from pa_agent.ict_bot.playbook.execution_service import account_quote

    class Source:
        def fee_tier(self):
            pytest.fail("invalid public prices must not reach account fee lookup")

    policy, book, meta = inputs()
    policy = CostPolicy.model_validate(policy.model_dump() | {"max_mark_oracle_bps": "50"})
    meta[1][0]["oraclePx"] = "190"
    with pytest.raises(ValueError, match="deviation"):
        account_quote(Source(), policy, book, meta, 1200, requested_at=1000)


@pytest.mark.parametrize(
    ("oracle", "expected", "stress"),
    [("200", "0.004", "0.04"), ("200.08", "0.0040016", "0.040016")],
)
def test_expected_funding_and_stress_are_both_frozen_from_the_same_public_quote(
    oracle, expected, stress
):
    from pa_agent.ict_bot.playbook.execution_service import account_quote

    class Source:
        def fee_tier(self):
            return {"userAddRate": "0.00001", "userCrossRate": "0.0002"}

    policy, book, meta = inputs()
    policy = CostPolicy.model_validate(policy.model_dump() | {"max_mark_oracle_bps": "5"})
    meta[1][0]["funding"] = "-0.00001"
    meta[1][0]["oraclePx"] = oracle
    paper = from_public(policy, book, meta, 1200, cost_model="expected_p035_v1")
    native = account_quote(Source(), policy, book, meta, 1200, cost_model="expected_p035_v1")
    assert paper.expected_funding_per_unit == native.expected_funding_per_unit == Decimal(expected)
    assert paper.funding_per_unit == native.funding_per_unit == Decimal(stress)
    legacy = from_public(policy, book, meta, 1200)
    assert "expected_funding_per_unit" not in legacy.model_dump()
    assert legacy.funding_per_unit == Decimal(stress)


def test_live_quote_expires_from_oldest_collection_clock(monkeypatch):
    from pa_agent.ict_bot.playbook import cost

    policy, book, meta = inputs()
    policy = CostPolicy.model_validate(policy.model_dump() | {"max_mark_oracle_bps": "50"})
    clock = iter([1000, 1500])
    book["time"] = 1400
    monkeypatch.setattr(cost, "clock", lambda: next(clock))
    monkeypatch.setattr(
        cost, "public_info", lambda request: meta if request["type"] == "metaAndAssetCtxs" else book
    )
    quote = cost.collect_quote(policy)
    assert quote.known == 1500 and quote.expires == 4000
    assert quote.public_evidence["collection_started_at"] == 1000
    assert quote.public_evidence["metadata_sha256"] == cost.digest(meta)


@pytest.mark.parametrize("failure", ["stale_collection", "invalid_mark", None])
def test_native_management_continues_account_poll_when_market_inputs_fail(failure):
    from types import SimpleNamespace

    from pa_agent.ict_bot.playbook.execution_service import ExecutionService

    policy, book, meta = inputs()
    time = [1000]

    def market_data():
        time[0] += policy.max_age_ms if failure == "stale_collection" else 500
        book["time"] = time[0] - 100
        # Management checks the prices independently of the fee and oracle data.
        meta[0]["universe"][0].pop("growthMode")
        meta[1][0].pop("oraclePx")
        if failure == "invalid_mark":
            meta[1][0]["markPx"] = "not a price"
        return book, meta

    received = []

    def step(quote):
        received.append(quote)
        return {"state": "pending_or_unknown", "operation": "cancel_entry"}

    intent = {"id": "fixture", "state": "submitted_unknown", "plan": {"script": {}}}
    host = SimpleNamespace(
        source=SimpleNamespace(market_data=market_data),
        ledger=SimpleNamespace(current=lambda: intent),
        step=step,
    )
    service = ExecutionService(host, None, None, policy, paused=lambda: False, now=lambda: time[0])
    assert service.poll()["operation"] == "cancel_entry"
    (quote,) = received
    if failure:
        assert quote is None
    else:
        assert quote.expires == 1000 + policy.max_age_ms
        assert quote.public_evidence["collection_started_at"] == 1000


@pytest.mark.parametrize("management", [False, True])
def test_repeated_l2_price_cannot_inflate_executable_depth(management):
    policy, book, meta = inputs()
    book["levels"][0].append({"px": "199.00", "sz": "3"})
    with pytest.raises(ValueError, match="duplicate L2 price"):
        market_observation(policy, book, meta, 1200, management=management)


@pytest.mark.parametrize(
    "growth,delay,release",
    [
        ("enabled", 0, None),
        ("disabled", 0, None),
        ("disabled", 250, None),
        ("enabled", 250, "release_not_active"),
        ("enabled", 250, "batch_stopped"),
    ],
)
def test_host_fee_mode_observation_gates_a_fresh_cached_conditional_quote(
    tmp_path, growth, delay, release
):
    import sqlite3
    from contextlib import closing

    from pa_agent.ict_bot.playbook.host import Host
    from pa_agent.ict_bot.playbook.playbook_market import MINUTE
    from pa_agent.ict_bot.playbook.playbook_paper import Quote
    from pa_agent.ict_bot.playbook.runner import run_episode
    from pa_agent.ict_bot.playbook.supervisor import Supervisor
    from tests.unit.test_ict_scenarios import scenario_inputs

    rows, config, _, envelope = scenario_inputs()
    manifest = {key: value for key, value in config.items() if key not in ("quotes", "until")}
    host = Host(
        tmp_path / "paper.sqlite",
        manifest,
        opening=45 * MINUTE,
        teaching="engineering",
        max_tasks=1,
    )
    host.ingest(
        [row for row in rows if row.known <= 45 * MINUTE],
        Quote.model_validate(config["quotes"][0]),
        now=45 * MINUTE,
    )
    host.step(45 * MINUTE)
    task, packet = host.claim(now=45 * MINUTE + 1)
    host.receive(
        task,
        delivered=45 * MINUTE + 2,
        raw=envelope["script"] | {"snapshot": packet["brief"]["snapshot"]},
    )
    host.ingest([row for row in rows if row.known <= 64 * MINUTE], None, now=64 * MINUTE)
    host.step(64 * MINUTE)

    trigger = 65 * MINUTE
    now = trigger + delay
    policy, book, metadata = inputs()
    policy = CostPolicy.model_validate(
        policy.model_dump()
        | {
            "valid_until": 95 * MINUTE,
            "max_age_ms": 30000,
            "max_mark_oracle_bps": "50",
            "slippage_points": "1",
        }
    )
    book.update(
        time=now - 5000, levels=[[{"px": "114", "sz": "1000"}], [{"px": "115", "sz": "1000"}]]
    )
    metadata[1][0].update(markPx="115", oraclePx="115")
    cached = from_public(policy, book, metadata, now - 4000, requested_at=now - 5000)
    host.ingest((), cached, now=now - 4000)
    assert cached.expires > now
    metadata[0]["universe"][0]["growthMode"] = growth
    received = trigger
    service = Supervisor(
        host,
        lambda _: [row for row in rows if row.known == received],
        lambda: from_public(policy, book, metadata, now),
        lambda: now,
        entry_gate=lambda: release,
    )
    result = service.poll()
    if growth == "enabled" and release is None:
        assert result["paper"][0]["status"] == "pending"
        assert not result["capture_errors"]
        host.ingest(
            [row for row in rows if 65 * MINUTE < row.known <= 71 * MINUTE], None, now=71 * MINUTE
        )
        assert host.step(71 * MINUTE)["paper"][0]["status"] == "open"
        now = 72 * MINUTE
        received = now
        book["time"] = now
        metadata[0]["universe"][0]["growthMode"] = "disabled"
        held = service.poll()
        assert held["entry_authority"]["reason"] == "fee_terms_changed"
        assert held["paper"][0]["status"] == "open"
        host.ingest(
            [row for row in rows if 72 * MINUTE < row.known <= 80 * MINUTE], None, now=80 * MINUTE
        )
        now = 80 * MINUTE
        result = host.step(now)
        closed = result["paper"][0]
        assert closed["status"] == "closed" and closed["gross_r"] == "2"
    else:
        assert not result["paper"]
        reason = release or "fee_terms_changed"
        assert result["entry_authority"]["known"] == now
        assert result["entry_authority"]["reason"] == reason
        assert any(
            event.get("reason") == reason and event["at"] == now for event in result["events"]
        )
        assert not result["activations"]
        restored = Host(
            host.path, manifest, opening=45 * MINUTE, teaching="engineering", max_tasks=1
        )
        assert not restored.step(now)["paper"]
    with closing(sqlite3.connect(host.path)) as db:
        observed, quotes, decisions = host._inputs(db)
        controls = host.entry_inputs(db)
    replayed = run_episode(
        observed,
        manifest | {"quotes": quotes, "entry_controls": controls, "until": now},
        decisions,
    )
    assert replayed["events"] == result["events"]
    assert replayed["paper"] == result["paper"]

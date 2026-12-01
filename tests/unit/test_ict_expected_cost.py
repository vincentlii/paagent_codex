"""Independent arithmetic examples for the P0 0.1R entry policy."""

from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.execution import (
    AccountView,
    EntryAdmissionError,
    ExecutionPolicy,
    Ledger,
)
from pa_agent.ict_bot.playbook.playbook_market import XYZ
from pa_agent.ict_bot.playbook.playbook_paper import Quote, Script, admit


def inputs():
    plan = Script(
        snapshot="fixture",
        mode="approved",
        thesis="arithmetic fixture",
        refs=("anchor",),
        structure_ref="anchor",
        expires=200,
        direction="long",
        entry="1000",
        stop="980",
        targets=[{"price": "1040", "fraction": "0.25"}, {"price": "1060", "fraction": "0.75"}],
    )
    quote = Quote(
        market=XYZ[0],
        known=100,
        expires=200,
        basis="historical_assumption",
        bid="1000",
        ask="1001",
        maker="0.0001",
        taker="0.0005",
        slippage="3",
        funding_per_unit="0.6",
        expected_funding_per_unit="0.1",
        depth_quantity="1000",
        tick="1",
        lot="1",
        multiplier="1",
        min_notional="1",
    )
    return plan, quote


def test_expected_gate_and_stress_quantity_are_distinct():
    plan, quote = inputs()
    evidence = {}
    reason, accepted = admit(
        plan,
        quote,
        XYZ[0],
        100,
        Decimal(980),
        cost_model="expected_p035_v1",
        evidence=evidence,
    )
    assert reason is None and accepted == (40, Decimal("0.08527125"))
    assert Decimal(evidence["stress_cost_r"]) == Decimal("0.211575")
    assert evidence["p"] == "0.35" and evidence["stop_slippage_points"] == "1"
    assert admit(plan, quote, XYZ[0], 100, Decimal(980)) == ("cost_over_0.1R", None)
    short = Script.model_validate(
        plan.model_dump()
        | {
            "direction": "short",
            "stop": "1020",
            "targets": [{"price": "960", "fraction": "0.25"}, {"price": "940", "fraction": "0.75"}],
        }
    )
    short_book = quote.model_copy(update={"bid": Decimal(999), "ask": Decimal(1000)})
    assert admit(short, short_book, XYZ[0], 100, Decimal(980), cost_model="expected_p035_v1") == (
        None,
        (40, Decimal("0.08572875")),
    )


def test_exact_threshold_and_missing_expected_funding():
    plan, quote = inputs()
    model = "expected_p035_v1"
    at_boundary = quote.model_copy(update={"expected_funding_per_unit": Decimal("0.394575")})
    over_boundary = quote.model_copy(update={"expected_funding_per_unit": Decimal("0.394576")})
    missing = quote.model_copy(update={"expected_funding_per_unit": None})
    assert admit(plan, at_boundary, XYZ[0], 100, Decimal(980), cost_model=model)[1][1] == Decimal(
        "0.1"
    )
    assert (
        admit(plan, over_boundary, XYZ[0], 100, Decimal(980), cost_model=model)[0]
        == "cost_over_0.1R"
    )
    assert (
        admit(plan, missing, XYZ[0], 100, Decimal(980), cost_model=model)[0]
        == "cost_inputs_unavailable"
    )


def test_p2_persists_the_same_cost_terms_on_its_unsigned_intent(tmp_path):
    from pa_agent.ict_bot.playbook.playbook_market import MINUTE
    from pa_agent.ict_bot.playbook.runner import brief
    from tests.unit.test_ict_playbook_p0 import inputs as candle_inputs

    plan, quote = inputs()
    rows, config, _ = candle_inputs()
    now = 15 * MINUTE
    frozen = brief(rows, XYZ, now, config["sessions"], "engineering")
    anchor = frozen["markets"][XYZ[0]]["frames"]["15"][0]["id"]
    script = plan.model_copy(
        update={
            "snapshot": frozen["snapshot"],
            "refs": (anchor,),
            "structure_ref": anchor,
            "expires": now + MINUTE,
        }
    )
    observed = quote.model_copy(
        update={"known": now, "expires": now + MINUTE, "basis": "paper_observed_inputs"}
    )
    policy = ExecutionPolicy(
        account="0x" + "a" * 40,
        market=XYZ[0],
        network="testnet",
        max_notional="100000",
        risk_cash="980",
        max_account_age_ms=5000,
        cost_model="expected_p035_v1",
    )
    account = AccountView(
        account=policy.account,
        market=XYZ[0],
        network=policy.network,
        known=now,
        complete=True,
        position="0",
        available_margin="100000",
        open_orders=(),
    )
    ledger = Ledger(tmp_path / "execution.sqlite", policy)
    args = {
        "frozen": frozen,
        "now": now,
        "delivered": now,
        "asset": 110000,
        "stop_limit": Decimal(977),
        "initial_margin": Decimal(1),
    }
    over = observed.model_copy(update={"expected_funding_per_unit": Decimal("0.394576")})
    with pytest.raises(EntryAdmissionError, match=r"cost_over_0\.1R") as rejected:
        ledger.prepare(script, over, account, **args)
    assert rejected.value.cost["entry_cost_r"] == "0.10000005"
    with pytest.raises(EntryAdmissionError, match=r"venue_target_cost_over_0\.1R") as route:
        ledger.prepare(
            script,
            observed.model_copy(update={"expected_funding_per_unit": Decimal("0.394575")}),
            account,
            **args,
        )
    assert route.value.cost["entry_cost_r"] == "0.10000000"
    assert Decimal(route.value.cost["route_cost_r"]) == Decimal("0.107385")
    assert ledger.current() is None
    _, intent = ledger.prepare(script, observed, account, **args)
    assert intent["qty"] == "40" and intent["cost_r"] == "0.08527125"
    assert intent["cost"]["stress_cost_r"] == "0.211575"
    assert Decimal(intent["cost"]["route_cost_r"]) == Decimal("0.09265625")
    assert Ledger(ledger.path, policy).current() is not None

"""Micro interface rejects wrong products/prices and acknowledgement as a fill."""

from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.cme_execution import FuturesOrder, FuturesOrderView, MicroContract


def contract(root="MNQ"):
    return MicroContract(
        broker="engineering",
        broker_contract_id="fixture-dec-2026",
        exchange="CME",
        root=root,
        expiry="2026-12-18",
        currency="USD",
        tick="0.25",
        point_value_usd="2" if root == "MNQ" else "5",
        qualified_at=1000,
        specification_sha256="a" * 64,
    )


def order():
    return {
        "client_id": "one-original-intent",
        "plan_id": "one-plan",
        "version": "b" * 64,
        "snapshot": "c" * 64,
        "account": "engineering",
        "environment": "paper",
        "contract": contract(),
        "price_market": "CME:MNQ",
        "price_basis": "cme_native_unadjusted",
        "role": "entry",
        "side": "buy",
        "quantity": 1,
        "order_type": "limit",
        "price": "20000.25",
        "submitted_before": 2000,
    }


@pytest.mark.parametrize("root,tick_value", [("MNQ", "0.50"), ("MES", "1.25")])
def test_micro_contract_dollars_are_distinct_from_index_points(root, tick_value):
    value = contract(root)
    assert value.tick * value.point_value_usd == Decimal(tick_value)
    with pytest.raises(ValueError):
        MicroContract.model_validate(value.model_dump() | {"point_value_usd": "20"})


@pytest.mark.parametrize(
    "change",
    [
        {"price_basis": "blinded"},
        {"price_market": "xyz:XYZ100"},
        {"price_market": "CME:MES"},
        {"quantity": "1"},
        {"quantity": 0.5},
        {"price": "20000.10"},
        {"role": "stop"},
    ],
)
def test_continuous_blind_wrong_venue_and_fractional_inputs_cannot_form_orders(change):
    assert FuturesOrder.model_validate(order()).quantity == 1
    with pytest.raises(ValueError):
        FuturesOrder.model_validate(order() | change)


def test_acknowledgement_and_unknown_do_not_imply_a_fill():
    receipt = {
        "client_id": "one-original-intent",
        "broker_order_id": None,
        "state": "acknowledged",
        "quantity": 2,
        "observed_at": 2000,
        "evidence_sha256": "d" * 64,
    }
    assert FuturesOrderView.model_validate(receipt).filled is None
    assert FuturesOrderView.model_validate(receipt | {"state": "unknown"}).filled is None
    with pytest.raises(ValueError):
        FuturesOrderView.model_validate(receipt | {"state": "filled"})

"""Compare the shared engine with thirty literal independent expected results."""

import json
from decimal import Decimal as D
from pathlib import Path

import pytest

from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar
from pa_agent.ict_bot.playbook.playbook_paper import Quote, Script
from pa_agent.ict_bot.playbook.scenario_engine import ConservativePaper

CORPUS = json.loads(
    (Path(__file__).parents[1] / "fixtures/ict_execution_reference.json").read_bytes()
)


@pytest.mark.parametrize("case", CORPUS["cases"], ids=lambda case: case["id"])
def test_independent_execution_reference(case):
    path = CORPUS["paths"][case["path"]]
    sign = 1 if case["direction"] == "long" else -1

    def price(value):
        value = D(str(value))
        return value if sign == 1 else 200 - value

    plan = Script(
        snapshot="engineering-reference",
        mode="approved",
        thesis="literal reference",
        refs=("fixture-bar",),
        structure_ref="fixture-bar",
        direction=case["direction"],
        entry=price(100),
        stop=price(90),
        expires=path.get("expires_minute", 10) * MINUTE,
        targets=({"price": price(110), "fraction": "0.5"}, {"price": price(120), "fraction": "0.5"})
        if path.get("split")
        else ({"price": price(120), "fraction": "1"},),
        break_even_after_first=path.get("break_even", False),
        invalidation=price(path["invalidation"]) if "invalidation" in path else None,
        management=tuple(
            {
                "when": "time",
                "at": at * MINUTE,
                "action": "move_stop",
                "stop": {"value": price(stop)},
            }
            for at, stop in path.get("management", [])
        ),
    )
    tick = D(path.get("tick", "1"))
    quote = Quote(
        market=XYZ[0],
        known=0,
        expires=20 * MINUTE,
        basis="historical_assumption",
        bid=100 if sign == 1 else 100 - tick,
        ask=100 + tick if sign == 1 else 100,
        maker=path.get("maker", "0"),
        taker=path.get("taker", "0"),
        slippage=tick,
        funding_per_unit=path.get("funding", "0"),
        depth_quantity=100,
        tick=tick,
        lot=1,
        multiplier=1,
        min_notional=1,
    )
    trade = ConservativePaper(
        plan,
        quote,
        D(CORPUS["quantity"]),
        XYZ[0],
        XYZ[0],
        0,
        path.get("flatten_minute", 10) * MINUTE,
    )
    for minute, opening, high, low, close in path["bars"]:
        floor, ceiling = sorted((price(low), price(high)))
        bar = Bar(
            XYZ[0],
            minute * MINUTE,
            (minute + 1) * MINUTE,
            (minute + 1) * MINUTE,
            str(price(opening)),
            str(ceiling),
            str(floor),
            str(price(close)),
            XYZ[0],
        )
        if "withdraw_at_ms" in path:
            trade.withdraw(path["withdraw_at_ms"], bar)
        else:
            trade.advance(bar)
    report = trade.report()
    assert report["status"] == case["status"]
    for actual, expected in (
        ("gross_r", "gross_r"),
        ("modeled_net_r", "net_r"),
        ("modeled_net_cash", "net_cash"),
    ):
        if case[expected] is None:
            assert report[actual] is None
        else:
            assert D(report[actual]) == D(case[expected]), case["calculation"]
    if "stop" in case:
        assert trade.stop == D(case["stop"])
    if case.get("conservative"):
        assert report["resolved_conservative"]

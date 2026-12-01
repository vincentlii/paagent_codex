"""Frozen-seed executable-script fuzz; engineering paths, not trading samples."""

from decimal import Decimal as D
from random import Random

import pytest

from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar
from pa_agent.ict_bot.playbook.playbook_paper import Quote, Script
from pa_agent.ict_bot.playbook.scenario_engine import ConservativePaper


def trajectory(seed, sign):
    rng = Random(seed)
    tick = rng.choice([D("0.25"), D(1)])
    entry = D(rng.randrange(1000, 3000))
    tightened = tick * rng.randrange(10, 40)
    first = tick * rng.randrange(70, 100)
    second = first + tick * rng.randrange(30, 70)
    stop = entry - sign * tick * rng.randrange(40, 80)
    strongest = entry + sign * tightened
    fraction = rng.choice(["0.25", "0.5", "0.75"])
    plan = Script(
        snapshot="engineering-seeded-script",
        mode="approved",
        thesis="engine invariant",
        refs=("engineering-bar",),
        structure_ref="engineering-bar",
        expires=10 * MINUTE,
        direction="long" if sign == 1 else "short",
        entry=entry,
        stop=stop,
        targets=(
            {"price": entry + sign * first, "fraction": fraction},
            {"price": entry + sign * second, "fraction": 1 - D(fraction)},
        ),
        break_even_after_first=True,
        management=(
            {"when": "time", "at": 2 * MINUTE, "action": "move_stop", "stop": {"value": strongest}},
        ),
    )
    quote = Quote(
        market=XYZ[0],
        known=0,
        expires=20 * MINUTE,
        basis="historical_assumption",
        bid=entry,
        ask=entry + tick,
        maker=0,
        taker=0,
        slippage=tick,
        funding_per_unit=0,
        depth_quantity=100,
        tick=tick,
        lot=1,
        multiplier=1,
        min_notional=1,
    )
    trade = ConservativePaper(plan, quote, D(4), XYZ[0], XYZ[0], 0, 4 * MINUTE)

    def bar(i, lower, upper, close):
        low, high = sorted([entry + sign * lower, entry + sign * upper])
        return Bar(
            XYZ[0],
            i * MINUTE,
            (i + 1) * MINUTE,
            (i + 1) * MINUTE,
            str((low + high) / 2),
            str(high),
            str(low),
            str(entry + sign * close),
            XYZ[0],
        )

    bars = [
        bar(1, -tick, tightened + 20 * tick, tightened + 10 * tick),
        bar(2, tightened + 5 * tick, first + tick, first),
        bar(3, tightened + 5 * tick, second + tick, second),
        bar(4, tightened + 5 * tick, second + tick, second),
    ]
    return trade, bars, strongest


@pytest.mark.parametrize("sign", [1, -1])
def test_tp1_break_even_cannot_undo_a_stronger_declared_stop(sign):
    trade, bars, strongest = trajectory(101, sign)
    trade.advance(bars[0])
    assert trade.status == "open" and trade.stop == strongest
    trade.advance(bars[1])
    assert trade.target == 1 and trade.status == "open"
    assert trade.stop == strongest


def test_1000_seeded_scripts_preserve_stops_replay_and_finish():
    for index in range(1000):
        sign = 1 if index % 2 else -1
        trade, bars, _ = trajectory(20261106 + index, sign)
        previous = trade.stop
        for bar in bars:
            trade.advance(bar)
            assert sign * (trade.stop - previous) >= 0, index
            previous = trade.stop
            assert 0 <= trade.remaining <= trade.quantity, index
        assert trade.status == "closed" and trade.remaining == 0, index
        repeat, repeated_bars, _ = trajectory(20261106 + index, sign)
        for bar in repeated_bars:
            repeat.advance(bar)
        assert repeat.report() == trade.report(), index
        assert repeat.events == trade.events, index

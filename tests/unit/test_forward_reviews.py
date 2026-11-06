"""Synthetic execution-product paths; no provider, database or runtime imports."""

import copy
import importlib
import importlib.util
import json

import pytest

H = 3_600_000
AS_OF = 10 * H
IDENTITY = {"execution_venue": "OKX", "inst_id": "BTC-USDT-SWAP", "verified": True}


def review(plan, fills, bars, **kwargs):
    name = "pa_agent.operations.forward_reviews"
    assert importlib.util.find_spec(name) is not None, "C5 facts module is missing"
    return importlib.import_module(name).review_trade_path(
        plan,
        fills,
        bars,
        path_identity=kwargs.pop("path_identity", IDENTITY),
        observed_at_ms=kwargs.pop("observed_at_ms", AS_OF),
        **kwargs,
    )


def plan(side="buy"):
    return {
        "side": side,
        "entry": "100",
        "stop": "90" if side == "buy" else "110",
        "tp1": "120" if side == "buy" else "80",
        "source_bar_ms": 0,
        "generated_at_ms": H + 1,
        "inst_id": "BTC-USDT-SWAP",
        "execution_venue": "OKX",
        "timeframe": "1h",
        "entry_order_ids": ["entry"],
        "exit_order_ids": ["exit"],
    }


def fill(order, when, *, px="100", size="1", side=None, trade=None, observed=None):
    return {
        "ordId": order,
        "instId": "BTC-USDT-SWAP",
        "tradeId": trade or order,
        "fillPx": px,
        "fillSz": size,
        "fillTime": str(when),
        "side": side or ("buy" if order == "entry" else "sell"),
        "observed_at_ms": when + 10 if observed is None else observed,
    }


def bar(start, *, high="110", low="95", duration=H, observed=None, closed=True):
    return {
        "ts_open": start,
        "duration_ms": duration,
        "open": "100",
        "high": high,
        "low": low,
        "close": "100",
        "closed": closed,
        "observed_at_ms": start + duration + 20 if observed is None else observed,
    }


def path(side="buy"):
    fills = [
        fill("entry", 2 * H, side=side),
        fill(
            "exit",
            4 * H,
            px="105" if side == "buy" else "95",
            side="sell" if side == "buy" else "buy",
        ),
    ]
    bars = [bar(2 * H), bar(3 * H, high="115", low="94")]
    bars += [bar(i * H, high="109") for i in range(4, 9)]
    return plan(side), fills, bars


@pytest.mark.parametrize("side, mae, mfe", [("buy", 0.6, 1.5), ("sell", 1.5, 0.6)])
def test_complete_boundary_aligned_execution_path(side, mae, mfe):
    result = review(*path(side))
    assert result["protocol"] == "trade_review_v1"
    assert result["metrics_status"] == "available" and result["reasons"] == []
    assert (result["entry_time_ms"], result["exit_time_ms"]) == (2 * H, 4 * H)
    assert result["source_close_ms"] == H
    assert (result["bars_to_entry"], result["bars_to_exit"]) == (1, 3)
    assert result["mae_r"] == pytest.approx(mae)
    assert result["mfe_r"] == pytest.approx(mfe)
    assert result["entry_avg_px"] == 100 and result["r_unit_price_distance"] == 10
    assert result["r_basis"] == "actual_entry_vwap_to_frozen_structure_stop_price_distance"
    assert result["excursions_known_at_ms"] == 4 * H + 20
    assert result["review_known_at_ms"] == 9 * H + 20
    assert result["entry_time_known_at_ms"] == 2 * H + 10
    assert result["exit_time_known_at_ms"] == 4 * H + 10
    assert result["observed_coverage"]["holding"]["covered_ms"] == 2 * H
    assert result["observed_coverage"]["holding"]["complete"] is True
    assert result["post_exit"]["tp1_touched"] is False
    assert result["post_exit"]["stop_touched"] is False
    json.dumps(result, allow_nan=False)


def test_mirrored_long_short_paths_have_identical_excursions():
    long = review(*path())
    p, fills, bars = path("sell")
    bars = [dict(b, high=str(200 - int(b["low"])), low=str(200 - int(b["high"]))) for b in bars]
    short = review(p, fills, bars)
    assert (short["mae_r"], short["mfe_r"]) == (long["mae_r"], long["mfe_r"])


def test_same_time_split_fills_merge_by_actual_quantity_and_duplicate_once():
    p, _, bars = path()
    fills = [
        fill("entry", 2 * H, px="100", size="1", trade="e1"),
        fill("entry", 2 * H, px="104", size="3", trade="e2"),
        fill("exit", 4 * H, size="4", px="105"),
    ]
    original = copy.deepcopy((p, fills, bars))
    result = review(p, [*fills, dict(fills[0])], bars)
    assert result["entry_avg_px"] == 103
    assert result["r_unit_price_distance"] == 13
    assert result["mae_r"] == pytest.approx(9 / 13)
    assert result["mfe_r"] == pytest.approx(12 / 13)
    assert result["observed_coverage"]["fills_duplicate_count"] == 1
    assert result == review(p, [*list(reversed(fills)), dict(fills[0])], list(reversed(bars)))
    assert (p, fills, bars) == original


@pytest.mark.parametrize(
    "change", [{"fillPx": "999"}, {"ordId": "exit"}, {"fillTime": str(2 * H + 1)}]
)
def test_conflicting_trade_identity_cannot_choose_a_fill(change):
    p, fills, bars = path()
    result = review(p, [*fills, dict(fills[0], **change)], bars)
    assert result["mae_r"] is None and result["entry_time_ms"] is None
    assert "conflicting_fill" in result["reasons"]


@pytest.mark.parametrize(
    "update",
    [
        {"ordId": "unowned"},
        {"instId": "ETH-USDT-SWAP"},
        {"tradeId": ""},
        {"side": "sell"},
        {"fillPx": "NaN"},
        {"fillSz": "0"},
        {"fillSz": "-1"},
        {"fillPx": True},
        {"fillPx": "0"},
        {"fillPx": "Infinity"},
        {"fillPx": "1e-999"},
        {"fillTime": "1.5"},
        {"fillTime": str(H)},
        {"observed_at_ms": 2 * H - 1},
    ],
)
def test_illegal_fill_is_not_a_reliable_lifecycle(update):
    p, fills, bars = path()
    result = review(p, [dict(fills[0], **update), fills[1]], bars)
    assert result["metrics_status"] == "unknown"
    assert result["entry_time_ms"] is None and result["exit_time_ms"] is None
    assert result["mae_r"] is None and result["mfe_r"] is None
    assert result["reasons"]


def test_partial_exit_keeps_entry_timing_but_does_not_claim_an_exit_or_excursions():
    p, fills, bars = path()
    fills[1]["fillSz"] = "0.5"
    result = review(p, fills, bars)
    assert result["entry_time_ms"] == 2 * H
    assert result["exit_time_ms"] is None and result["bars_to_exit"] is None
    assert result["mae_r"] is None and result["mfe_r"] is None
    assert result["post_exit"]["tp1_touched"] is None
    assert "position_not_fully_exited" in result["reasons"]


def test_no_fills_has_unknown_timing_and_no_zero_metrics():
    p, _, bars = path()
    result = review(p, [], bars)
    assert result["entry_time_ms"] is None and result["bars_to_entry"] is None
    assert result["mae_r"] is None and result["mfe_r"] is None
    assert result["review_known_at_ms"] is None


@pytest.mark.parametrize(
    "identity",
    [
        {"execution_venue": "BINANCE", "inst_id": "BTC-USDT-SWAP", "verified": True},
        dict(IDENTITY, inst_id="ETH-USDT-SWAP"),
        dict(IDENTITY, verified=False),
        {},
        None,
    ],
)
def test_unverified_or_signal_product_path_does_not_erase_valid_fill_timing(identity):
    result = review(*path(), path_identity=identity)
    assert result["entry_time_ms"] == 2 * H and result["exit_time_ms"] == 4 * H
    assert result["mae_r"] is None and result["mfe_r"] is None
    assert result["post_exit"]["tp1_touched"] is None
    assert "path_identity_unverified_or_mismatched" in result["reasons"]


@pytest.mark.parametrize(
    "entry_offset, exit_offset, reason",
    [(1, 0, "partial_entry_bar"), (0, 1, "partial_exit_bar"), (1, -1, "partial_entry_bar")],
)
def test_partial_boundary_bars_do_not_claim_whole_bar_extremes(entry_offset, exit_offset, reason):
    p, fills, bars = path()
    fills[0] = fill("entry", 2 * H + entry_offset)
    fills[1] = fill("exit", 4 * H + exit_offset, px="105")
    result = review(p, fills, bars)
    assert result["mae_r"] is None and result["mfe_r"] is None
    assert result["metrics_status"] == "ambiguous"
    assert reason in result["reasons"]
    assert result["bars_to_entry"] == 1
    assert result["bars_to_exit"] == (2 if exit_offset < 0 else 3)


def test_explicit_finer_closed_bars_can_prove_intrahour_boundaries():
    p, _, bars = path()
    fills = [fill("entry", 2 * H + H // 2), fill("exit", 4 * H, px="105")]
    bars = [bar(2 * H + H // 2, duration=H // 2), bar(3 * H, high="115", low="94"), *bars[2:]]
    result = review(p, fills, bars)
    assert result["mae_r"] == 0.6 and result["mfe_r"] == 1.5
    assert result["observed_coverage"]["holding"]["complete"] is True


@pytest.mark.parametrize("which", ["entry", "exit"])
def test_staggered_lifecycle_is_ambiguous_even_when_totals_match(which):
    p, fills, bars = path()
    index = 0 if which == "entry" else 1
    fills[index]["fillSz"] = "0.5"
    fills.append(
        dict(
            fills[index],
            tradeId="split",
            fillTime=str(int(fills[index]["fillTime"]) + 1),
            observed_at_ms=int(fills[index]["fillTime"]) + 11,
        )
    )
    result = review(p, fills, bars)
    assert result["mae_r"] is None and result["mfe_r"] is None
    assert "staggered_position_lifecycle" in result["reasons"]


@pytest.mark.parametrize(
    "change, reason",
    [
        ("missing", "holding_path_gap"),
        ("forming", "holding_path_gap"),
        ("future", "holding_path_gap"),
        ("bad_ohlc", "invalid_bar"),
        ("bad_identity", "bar_identity_mismatch"),
        ("conflict", "conflicting_bar"),
    ],
)
def test_unreliable_holding_bars_keep_excursions_unknown(change, reason):
    p, fills, bars = path()
    if change == "missing":
        bars.pop(0)
    elif change == "forming":
        bars[0]["closed"] = False
    elif change == "future":
        bars[0]["observed_at_ms"] = AS_OF + 1
    elif change == "bad_ohlc":
        bars[0]["high"] = "90"
    elif change == "bad_identity":
        bars[0]["execution_venue"] = "BINANCE"
    else:
        bars.append(dict(bars[0], high="999"))
    result = review(p, fills, bars)
    assert result["mae_r"] is None and result["mfe_r"] is None
    assert reason in result["reasons"]
    assert result["entry_time_ms"] == 2 * H


def test_overlapping_resolutions_do_not_choose_a_convenient_path():
    p, fills, bars = path()
    bars.append(bar(2 * H, duration=H // 2, high="999"))
    result = review(p, fills, bars)
    assert result["mae_r"] is None and result["mfe_r"] is None
    assert "overlapping_path_bars" in result["reasons"]


def test_missing_fill_receipt_time_is_not_replaced_with_exchange_execution_time():
    p, fills, bars = path()
    fills[0].pop("observed_at_ms")
    result = review(p, fills, bars)
    assert result["entry_time_ms"] is None and result["mae_r"] is None
    assert "fill_observation_time_missing" in result["reasons"]


def test_future_fill_cannot_complete_a_position_as_of_earlier_observation():
    p, fills, bars = path()
    fills[1]["observed_at_ms"] = AS_OF + 1
    result = review(p, fills, bars)
    assert result["entry_time_ms"] == 2 * H and result["exit_time_ms"] is None
    assert result["mae_r"] is None
    assert result["review_known_at_ms"] == 2 * H + 10


@pytest.mark.parametrize("change", ["missing", "not_observed", "not_elapsed"])
def test_incomplete_post_exit_window_cannot_record_false_touch(change):
    p, fills, bars = path()
    kwargs = {}
    if change == "missing":
        bars.pop()
    elif change == "not_observed":
        bars[-1]["observed_at_ms"] = AS_OF + 1
    else:
        kwargs["observed_at_ms"] = 8 * H + 30
    result = review(p, fills, bars, **kwargs)
    assert result["mae_r"] == 0.6 and result["mfe_r"] == 1.5
    assert result["post_exit"]["tp1_touched"] is None
    assert result["post_exit"]["stop_touched"] is None
    assert result["post_exit"]["known_at_ms"] is None
    assert result["excursions_known_at_ms"] == 4 * H + 20
    assert result["review_known_at_ms"] == 8 * H + 20


@pytest.mark.parametrize("side", ["buy", "sell"])
def test_post_exit_tp_and_stop_touches_are_independent_without_order_claim(side):
    p, fills, bars = path(side)
    bars[2] = bar(4 * H, high="125", low="75")
    result = review(p, fills, bars)
    assert result["post_exit"]["tp1_touched"] is True
    assert result["post_exit"]["stop_touched"] is True
    assert result["post_exit"]["touch_order"] == "unknown"
    assert result["post_exit"]["known_at_ms"] == 9 * H + 20


def test_partial_exit_hour_is_excluded_from_post_exit_full_bar_window():
    p, fills, bars = path()
    fills[1] = fill("exit", 4 * H + 1, px="105")
    bars[2] = bar(4 * H, high="125", low="75")
    bars.append(bar(9 * H, observed=10 * H))
    result = review(p, fills, bars)
    assert result["post_exit"]["from_ms"] == 5 * H
    assert result["post_exit"]["through_ms"] == 10 * H
    assert result["post_exit"]["tp1_touched"] is False
    assert result["post_exit"]["stop_touched"] is False


@pytest.mark.parametrize(
    "updates",
    [
        {"stop": "100"},
        {"side": "flat"},
        {"timeframe": "4h"},
        {"generated_at_ms": 0},
        {"exit_order_ids": ["entry"]},
    ],
)
def test_invalid_frozen_plan_does_not_generate_a_review(updates):
    p, fills, bars = path()
    result = review(dict(p, **updates), fills, bars)
    assert result["metrics_status"] == "unknown"
    assert result["mae_r"] is None and "invalid_plan" in result["reasons"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"post_exit_bars": 0},
        {"post_exit_bars": -1},
        {"post_exit_bars": True},
        {"observed_at_ms": None},
        {"observed_at_ms": True},
    ],
)
def test_invalid_calculation_options_raise_value_error(kwargs):
    with pytest.raises(ValueError):
        review(*path(), **kwargs)


def test_unrepresentable_r_ratio_stays_unknown_instead_of_overflowing():
    p, fills, bars = path()
    p["stop"] = "99.9999999999999999999999999999999999999999999999999999999999999999"
    bars[0]["high"] = "1e308"
    result = review(p, fills, bars)
    assert result["mae_r"] is None and result["mfe_r"] is None
    assert "nonfinite_excursions" in result["reasons"]
    json.dumps(result, allow_nan=False)


def test_coverage_timestamps_also_bound_when_the_review_itself_became_known():
    p, fills, bars = path()
    bars[-1]["observed_at_ms"] = AS_OF + 1
    result = review(p, fills, bars)
    coverage = result["observed_coverage"]["post_exit"]
    assert coverage["known_at_ms"] == 8 * H + 20
    assert result["review_known_at_ms"] == coverage["known_at_ms"]
    assert result["post_exit"]["known_at_ms"] is None


def test_over_exit_and_exit_before_entry_are_not_complete_lifecycles():
    p, fills, bars = path()
    for bad_exit in [dict(fills[1], fillSz="2"), fill("exit", H + 10)]:
        result = review(p, [fills[0], bad_exit], bars)
        assert result["entry_time_ms"] is None and result["exit_time_ms"] is None
        assert result["mae_r"] is None
        assert "invalid_position_quantity_or_chronology" in result["reasons"]


def test_duplicate_bar_receipt_is_deduplicated_at_earliest_real_observation():
    p, fills, bars = path()
    duplicate = dict(bars[-1], observed_at_ms=AS_OF)
    result, original = review(p, fills, [*bars, duplicate]), review(p, fills, bars)
    assert result["review_known_at_ms"] == original["review_known_at_ms"] == 9 * H + 20
    assert result["mae_r"] == original["mae_r"] == 0.6
    assert result["mfe_r"] == original["mfe_r"] == 1.5
    assert result["observed_coverage"]["bars_eligible"] == 7
    assert result["observed_coverage"]["bars_received"] == 8


def test_future_bar_revision_cannot_poison_the_current_verified_path():
    p, fills, bars = path()
    result = review(p, fills, [*bars, dict(bars[0], high="999", observed_at_ms=AS_OF + 1)])
    assert result["mae_r"] == 0.6 and result["mfe_r"] == 1.5
    assert result["review_known_at_ms"] == 9 * H + 20
    assert result["observed_coverage"]["bars_excluded_future"] == 1


def test_genuine_flat_price_path_can_have_exact_zero_excursions():
    p, fills, bars = path()
    fills[1]["fillPx"] = "100"
    bars[:2] = [bar(2 * H, high="100", low="100"), bar(3 * H, high="100", low="100")]
    result = review(p, fills, bars)
    assert result["mae_r"] == 0 and result["mfe_r"] == 0
    assert result["metrics_status"] == "available"

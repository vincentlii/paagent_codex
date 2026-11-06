"""Pure synthetic statistics: no ledgers, providers or execution runtime."""

import importlib
import importlib.util
import json
import math
import random
from decimal import Decimal, localcontext

import pytest


def statistics():
    name = "pa_agent.operations.forward_statistics"
    assert importlib.util.find_spec(name) is not None, "C2 statistics module is missing"
    return importlib.import_module(name)


def episode(key, close, status="closed", net="1", fee="-0.1", **extra):
    return dict(episode_id=key, source_close_ms=close, status=status, net_r=net, fee_r=fee, **extra)


def test_probability_retains_legacy_fields_and_adds_ece():
    result = statistics().probability_summary([(0, 1), (10, 0), (90, 1), (100, 0)])
    assert result["sample_count"] == 4
    assert result["brier_score"] == pytest.approx(0.505)
    assert result["ece"] == pytest.approx(0.5)
    assert result["interpretation"] == "descriptive_uncalibrated_prior_only"
    assert result["sample_unit"] == "closed_plan_not_independent_episode"
    assert [(b["lower_percent"], b["upper_percent"], b["count"]) for b in result["bins"]] == [
        (0, 10, 1),
        (10, 20, 1),
        (90, 100, 2),
    ]
    assert result["bins"][-1]["mean_prior"] == pytest.approx(0.95)
    assert result["bins"][-1]["observed_tp_first_rate"] == 0.5
    assert all(b["sample_sufficient"] is False for b in result["bins"])


@pytest.mark.parametrize(
    ("wins", "n", "lower", "upper"),
    [
        (0, 1, 0.0, 0.975),
        (1, 1, 0.025, 1.0),
        (0, 10, 0.0, 0.3084971078187608),
        (10, 10, 0.6915028921812392, 1.0),
        (5, 10, 0.1870860284473985, 0.8129139715526015),
        (1, 10, 0.0025285785444618, 0.4450161170281954),
        (50, 100, 0.398321129503301, 0.601678870496699),
    ],
)
def test_clopper_pearson_known_exact_intervals(wins, n, lower, upper):
    result = statistics().probability_summary([(55, 1)] * wins + [(55, 0)] * (n - wins))
    bucket = result["bins"][0]
    assert bucket["ci_lower"] == pytest.approx(lower, rel=0, abs=2e-12)
    assert bucket["ci_upper"] == pytest.approx(upper, rel=0, abs=2e-12)
    assert bucket["sample_sufficient"] is (n >= 20)


def test_probability_ignores_invalid_samples_without_losing_valid_extremes():
    samples = [
        (None, 1),
        ("bad", 0),
        (True, 1),
        (float("nan"), 0),
        (float("inf"), 1),
        (-1, 1),
        (101, 0),
        (5, None),
        (5, 2),
        (5, "1"),
        (5, True),
        None,
        (5,),
        (0, 0),
        ("100", 1),
        (Decimal("0.000000001"), 0),
        (99.999999999, 1),
    ]
    result = statistics().probability_summary(iter(samples))
    assert result["sample_count"] == 4
    assert [b["count"] for b in result["bins"]] == [2, 2]
    assert result["brier_score"] < 1e-20
    json.dumps(result, allow_nan=False)


def test_probability_empty_is_unknown_and_twenty_is_descriptive_only():
    empty = statistics().probability_summary([(None, None)])
    assert empty["sample_count"] == 0 and empty["bins"] == []
    assert empty["brier_score"] is None and empty["ece"] is None
    result = statistics().probability_summary([(60, 1)] * 20)
    assert result["bins"][0]["sample_sufficient"] is True
    assert result["interpretation"] == "descriptive_uncalibrated_prior_only"


def test_probability_checks_decimal_range_and_bin_before_float_rounding():
    result = statistics().probability_summary(
        [
            ("-1e-999", 0),
            ("100.000000000000000000001", 1),
            ("9.99999999999999999999999", 0),
            ("10", 1),
        ]
    )
    assert result["sample_count"] == 2
    assert [b["lower_percent"] for b in result["bins"]] == [0, 10]


def test_large_sparse_bin_stays_finite_and_symmetric():
    summary = statistics().probability_summary
    low = summary([(1, 1)] + [(1, 0)] * 9999)["bins"][0]
    high = summary([(99, 0)] + [(99, 1)] * 9999)["bins"][0]
    assert 0 < low["ci_lower"] < 0.0001 < low["ci_upper"] < 0.001
    assert high["ci_lower"] == pytest.approx(1 - low["ci_upper"], abs=1e-12)
    assert high["ci_upper"] == pytest.approx(1 - low["ci_lower"], abs=1e-12)


def test_complete_episodes_include_only_explicit_zero_outcomes():
    rows = [
        episode("a", 1, "no_trade", None, None),
        episode("b", 2, "entry_not_filled", None, None),
        episode("c", 3, net="1.2", fee="-0.2"),
        episode("d", 4, net="-1.2", fee="-0.1"),
    ]
    result = statistics().episode_summary(rows, bootstrap_samples=200, seed=7)
    assert result["episode_count"] == 4
    assert result["status_counts"] == {"no_trade": 1, "entry_not_filled": 1, "closed": 2}
    assert (result["intents"], result["filled"]) == (3, 2)
    assert (result["known_count"], result["censored_count"], result["missing_count"]) == (4, 0, 0)
    assert result["known_net_r_mean"] == 0
    assert result["itt_net_r_mean"] == 0
    assert result["itt_ci_95"][0] < 0 < result["itt_ci_95"][1]
    fees = result["fee_r"]
    assert fees["count"] == 2 and fees["missing_count"] == 2
    assert fees["mean"] == pytest.approx(-0.15)
    assert (fees["min"], fees["max"]) == (-0.2, -0.1)
    assert result["bootstrap"] == {
        "samples": 200,
        "seed": 7,
        "method": "cluster_percentile",
        "sample_unit": "source_close_ms",
        "cluster_count": 4,
    }


@pytest.mark.parametrize("status", ["open", "ambiguous", "partial", "unknown"])
def test_unresolved_episodes_are_censored_even_if_a_number_is_supplied(status):
    result = statistics().episode_summary([episode("a", 1), episode("b", 2, status, "9", None)])
    assert result["known_count"] == 1 and result["censored_count"] == 1
    assert result["known_net_r_mean"] == 1
    assert result["itt_net_r_mean"] is None and result["itt_ci_95"] is None
    assert result["fee_r"]["missing_count"] == 1


@pytest.mark.parametrize(
    "status, net",
    [
        ("missing", None),
        ("unsupported", "8"),
        ("closed", None),
        ("closed", "NaN"),
        ("closed", "Infinity"),
        ("closed", "bad"),
    ],
)
def test_missing_results_never_become_zero(status, net):
    result = statistics().episode_summary([episode("a", 1), episode("b", 2, status, net)])
    assert result["known_count"] == 1 and result["missing_count"] == 1
    assert result["known_net_r_mean"] == 1
    assert result["itt_net_r_mean"] is None and result["itt_ci_95"] is None


def test_unknown_fee_is_separate_from_an_explicit_known_net_result():
    result = statistics().episode_summary([episode("a", 1, fee=None), episode("b", 2, fee="NaN")])
    assert result["itt_net_r_mean"] == 1  # Explicit net_r is not reconstructed from fees.
    assert result["fee_r"] == {
        "count": 0,
        "missing_count": 2,
        "mean": None,
        "min": None,
        "max": None,
        "p50": None,
        "p90": None,
    }


def test_empty_and_single_cluster_do_not_claim_a_reliable_interval():
    empty = statistics().episode_summary([])
    assert empty["episode_count"] == empty["known_count"] == 0
    assert empty["known_net_r_mean"] is None
    assert empty["itt_net_r_mean"] is None and empty["itt_ci_95"] is None
    one = statistics().episode_summary([episode("a", 1), episode("b", 1, net="-1")])
    assert one["itt_net_r_mean"] == 0 and one["itt_ci_95"] is None
    assert one["bootstrap"]["cluster_count"] == 1


def test_identical_duplicates_are_removed_without_mutation_and_conflicts_raise():
    row = episode("a", 1, note={"original": [1]})
    original = json.dumps(row, sort_keys=True)
    result = statistics().episode_summary([row, dict(row)])
    assert result["episode_count"] == 1
    assert result["status_counts"] == {"closed": 1}
    assert json.dumps(row, sort_keys=True) == original
    for replacement in [
        dict(row, net_r="2"),
        dict(row, source_close_ms=2),
        dict(row, note={"original": [2]}),
    ]:
        with pytest.raises(ValueError, match="conflict"):
            statistics().episode_summary([row, replacement])


def test_cluster_bootstrap_keeps_correlated_episodes_together_and_weights_episodes():
    # Two closes, 20 correlated wins and one loss. The negative cluster remains
    # 50% of cluster draws; sampling 21 records independently would hide this tail.
    rows = [episode(f"win-{i}", 1, net="1") for i in range(20)]
    rows.append(episode("loss", 2, net="-1"))
    before = random.getstate()
    result = statistics().episode_summary(rows, bootstrap_samples=200, seed=19)
    assert result["itt_net_r_mean"] == pytest.approx(19 / 21)
    assert result["itt_ci_95"] == [-1, 1]
    assert result["bootstrap"]["cluster_count"] == 2
    assert statistics().episode_summary(reversed(rows), bootstrap_samples=200, seed=19) == result
    assert random.getstate() == before


def test_bootstrap_seed_and_interpolated_percentiles_are_reproducible():
    rows = [episode("a", 1, net="0"), episode("b", 2, net="2")]
    # Random(0), two draws for each of 3 replicates: [1,1], [0,1], [1,1].
    result = statistics().episode_summary(rows, bootstrap_samples=3, seed=0)
    assert result["itt_ci_95"] == pytest.approx([1.05, 2])
    assert statistics().episode_summary(rows, bootstrap_samples=3, seed=0) == result


@pytest.mark.parametrize(
    "updates",
    [
        {"episode_id": None},
        {"episode_id": ""},
        {"source_close_ms": None},
        {"source_close_ms": True},
        {"source_close_ms": 1.5},
        {"source_close_ms": -1},
    ],
)
def test_unusable_episode_or_cluster_identity_is_rejected(updates):
    with pytest.raises(ValueError):
        statistics().episode_summary([dict(episode("a", 1), **updates)])


@pytest.mark.parametrize("status", ["no_trade", "entry_not_filled"])
def test_explicit_zero_status_cannot_discard_contradictory_numbers(status):
    with pytest.raises(ValueError):
        statistics().episode_summary([episode("a", 1, status, "1", None)])
    with pytest.raises(ValueError):
        statistics().episode_summary([episode("a", 1, status, None, "-0.1")])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"bootstrap_samples": 0},
        {"bootstrap_samples": -1},
        {"bootstrap_samples": True},
        {"bootstrap_samples": 1.5},
        {"seed": None},
        {"seed": True},
    ],
)
def test_invalid_bootstrap_settings_are_rejected(kwargs):
    with pytest.raises(ValueError):
        statistics().episode_summary([], **kwargs)


def test_decimal_inputs_and_distributions_are_json_finite():
    rows = [episode("a", 1, net="0.1", fee="-0.01"), episode("b", 2, net="0.2", fee="0")]
    result = statistics().episode_summary(rows)
    assert result["known_net_r_mean"] == 0.15
    assert result["fee_r"]["mean"] == -0.005
    assert math.isfinite(result["itt_ci_95"][0])
    json.dumps(result, allow_nan=False)


def test_decimal_cancellation_and_bootstrap_do_not_depend_on_ambient_precision():
    rows = [
        episode("a", 1, net="1e30", fee="-1e30"),
        episode("b", 2, net="1", fee="-1"),
        episode("c", 3, net="-1e30", fee="1e30"),
    ]
    result = statistics().episode_summary(rows, bootstrap_samples=20)
    assert result["known_net_r_mean"] == pytest.approx(1 / 3)
    assert result["fee_r"]["mean"] == pytest.approx(-1 / 3)
    with localcontext() as context:
        context.prec = 6
        assert statistics().episode_summary(rows, bootstrap_samples=20) == result


def test_large_finite_decimal_values_do_not_overflow_bootstrap_or_mean():
    result = statistics().episode_summary(
        [episode("a", 1, net="1e308"), episode("b", 2, net="1e308")]
    )
    assert result["known_net_r_mean"] == 1e308
    assert result["itt_ci_95"] == [1e308, 1e308]
    json.dumps(result, allow_nan=False)

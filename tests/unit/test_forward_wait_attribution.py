import json

from pa_agent.operations.forward_wait_attribution import (
    build_decision_funnel,
    suppressed_candidate_counterfactuals,
)
from tests.unit.test_forward_counterfactual import BASE, HOUR, scenario


def slot(index, name, *, cohort="cohort", gate="proceed", node=None, order="限价单"):
    source = BASE + index * HOUR
    task = {
        "task_id": name, "run_id": name, "asset_key": "BTC1h", "source_open": source,
        "cohort_id": cohort, "symbol": "BTCUSDT", "timeframe": "1h",
        "task_created_at_ms": source + HOUR + 1, "completed_at_ms": source + HOUR + 2,
        "first_submission_status": "accepted", "analysis_success": 1,
    }
    analysis = {"run_id": name, "order_type": order, "stage1_gate_result": gate}
    if node is not None:
        analysis["canonical_review"] = {"decision_review": {"terminal": {"node_id": node}}}
    return task, analysis


def test_first_accepted_terminal_buckets_keep_unknown_and_duplicate_coverage_separate():
    cases = [
        slot(0, "gate", gate="wait", node="7.1", order="不下单"),
        slot(1, "setup", node="9.0P", order="不下单"),
        slot(2, "prohibition", node="7.1", order="不下单"),
        slot(3, "equation", node="10.3", order="不下单"),
        slot(4, "legacy", order="不下单"),
        slot(5, "refused"),
        slot(6, "canceled"),
        slot(7, "filled"),
        slot(8, "unknown"),
        slot(7, "later-same-slot", node="14", order="不下单"),
        slot(9, "wrong-cohort-plan"),
    ]
    cases[9][0]["task_created_at_ms"] += 1
    tasks = [task for task, _ in cases]
    analyses = {task["task_id"]: analysis for task, analysis in cases}

    def plan(index, **facts):
        task = tasks[index]
        return dict(
            task_id=task["task_id"], run_id=task["run_id"], cohort_id=task["cohort_id"],
            symbol="BTC-USDT-SWAP", source_bar_ms=task["source_open"], **facts,
        )

    known = BASE + 11 * HOUR
    target_only = dict(
        scope="closed_ohlc_level_range_contains_not_order_execution", paired_hours=1,
        unknown_hours=0, pending_hours=0, partial_boundary_hours=0,
        levels={"entry": dict(source_only=0, target_only=1, both=0, neither=0)},
    )
    plans = [
        plan(6, exchange_submitted=True, submitted_zero_entry_known_at_ms=known,
            cross_venue_touches=target_only),
        plan(7, entry_fill_known_at_ms=known),
        plan(8, exchange_submitted=True, submitted_zero_entry_known_at_ms=known + 1),
        plan(10, entry_fill_known_at_ms=known) | {"cohort_id": "other"},
    ]
    dispatch = [plan(5, pre_submit_reject_known_at_ms=known, reason="instrument_disabled")]
    [group] = build_decision_funnel(tasks, analyses, plans, dispatch, now_ms=known)
    assert group["sample_count"] == 10
    assert {key: n for key, n in group["buckets"].items() if n} == {
        "stage1_gate_stop": 1, "stage2_no_setup_wait": 1,
        "stage2_policy_prohibition_wait": 1, "stage2_risk_or_gross_eq_reject": 1,
        "legacy_unclassified_wait": 1, "demo_pre_submit_rejected": 1,
        "demo_submitted_unfilled_ttl": 1, "demo_filled": 1,
        "execution_pending_or_unobserved": 2,
    }
    assert group["policy_prohibition_nodes"] == {"7.1": 1}
    assert group["pre_submit_reject_reasons"] == {"instrument_disabled": 1}
    assert group["unfilled_entry_touch_counts"]["target_only_touched"] == 1


def test_suppressed_replay_uses_existing_clock_and_cost_validation():
    tasks, analyses, outcomes, *_ = scenario()
    tasks[1]["run_id"] = "1"
    frozen = json.loads(analyses["1"]["review_json"])
    account = frozen["forward_execution"]
    account["effective_candidate"]["order_type"] = "限价单"
    account["qualification"] = dict(
        status="suppressed", effective_order_type="不下单",
        reason_codes=["commission_net_equation_failed"],
    )
    analyses["1"]["review_json"] = json.dumps(frozen)
    now = BASE + 8 * HOUR
    [group] = build_decision_funnel(tasks[1:2], analyses, [], [], now_ms=now)
    assert group["buckets"]["host_disposition_suppressed"] == 1
    assert group["host_suppression_reasons"] == {"commission_net_equation_failed": 1}
    [diagnostic] = suppressed_candidate_counterfactuals(
        tasks[1:2], analyses, {"1": outcomes[0]}, now_ms=now,
    )
    assert diagnostic["scope"] == "diagnostic_suppressed_candidates_only"
    assert diagnostic["hypothetical_fill_rate"] == 1
    assert diagnostic["gross_r"]["mean"] == 2
    assert diagnostic["net_r"]["mean"] == 1.899
    [missing] = suppressed_candidate_counterfactuals(tasks[1:2], analyses, {}, now_ms=now)
    assert missing["reasons"] == {"counterfactual_result_missing": 1}
    assert missing["hypothetical_fill_rate"] is None and missing["net_r"]["mean"] is None

    changed = outcomes[0] | {"entry_bar_ts": outcomes[0]["exit_bar_ts"]}
    [ambiguous] = suppressed_candidate_counterfactuals(
        tasks[1:2], analyses, {"1": changed}, now_ms=now,
    )
    assert ambiguous["statuses"] == {"ambiguous": 1}
    assert ambiguous["hypothetical_fill_rate"] is None

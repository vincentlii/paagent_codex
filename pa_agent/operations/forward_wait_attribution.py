"""Read-only attribution of first accepted source closes and suppressed OHLC replay."""

from collections import Counter, defaultdict

from pa_agent.execution.demo_contracts import MAPPINGS
from pa_agent.operations.forward_basis import _level_path
from pa_agent.operations.forward_costs import expected_cost
from pa_agent.operations.forward_counterfactual import project_suppressed_outcome
from pa_agent.operations.forward_labels import _bar_open_ms
from pa_agent.operations.forward_ledger import _costed_outcome
from pa_agent.operations.forward_selection import first_accepted
from pa_agent.operations.forward_statistics import cost_distribution, public_cost_distribution

_HOUR = 3_600_000
_BUCKETS = (
    "stage1_gate_stop", "stage2_no_setup_wait", "stage2_policy_prohibition_wait",
    "stage2_risk_or_gross_eq_reject", "host_disposition_suppressed",
    "demo_pre_submit_rejected", "demo_submitted_unfilled_ttl", "demo_filled",
    "legacy_unclassified_wait", "execution_pending_or_unobserved",
)
_WAIT = {"不下单", "no_trade"}
_PRE_SUBMIT = frozenset({
    "entry_disabled", "decision_expired", "opposite_plan_active", "mixed_exit_not_live_accepted",
    "skipped_cutover", "instrument_disabled", "instrument_not_live_accepted",
    "trigger_entry_not_live_accepted", "independent_protection_not_live_accepted",
    "attached_protection_not_live_accepted", "commission_unavailable", "commission_rate_increased",
    "leverage_mismatch", "contract_unavailable", "tick_mismatch", "position_exists",
    "superseded_before_submit", "target_price_beyond_original_stop", "target_price_already_crossed_trigger",
})
_TOUCHES = ("neither_touched", "source_only_touched", "target_only_touched", "both_touched", "unknown")


def _completed_slots(tasks, analyses, *, now_ms):
    by_close = defaultdict(list)
    for task in tasks:
        analysis = analyses.get(task["task_id"]) or {}
        source = task.get("source_open")
        if source is None:
            source = analysis.get("snapshot_latest_ts_open")
        source_open = _bar_open_ms(source)
        if (source_open is not None and task.get("asset_key") and task.get("cohort_id")
                and task.get("symbol") and task.get("timeframe") == "1h"):
            by_close[task["asset_key"], task["cohort_id"], source_open].append(task)
    for (_, _, source_open), versions in sorted(by_close.items()):
        task = first_accepted(versions)
        if not (task.get("submission_status") == "accepted" or task.get("first_submission_status") == "accepted"):
            continue
        analysis = analyses.get(task["task_id"])
        if not analysis or task.get("analysis_success") != 1 or analysis.get("run_id") != task.get("run_id"):
            continue
        close = source_open + _HOUR
        if close > now_ms or ("completed_at_ms" in task and not _known(task["completed_at_ms"], close, now_ms)):
            continue
        yield task, analysis, source_open


def _known(clock, earliest, now_ms):
    return type(clock) is int and earliest <= clock <= now_ms


def _wait_terminal(analysis):
    review = analysis.get("canonical_review")
    decision = review.get("decision_review") if isinstance(review, dict) else None
    terminal = decision.get("terminal") if isinstance(decision, dict) else None
    node = terminal.get("node_id") if isinstance(terminal, dict) else None
    if not isinstance(node, str):
        return "legacy_unclassified_wait", None
    major, separator, suffix = node.partition(".")
    if node == "14" or major in {"7", "8"} and separator and suffix.isascii() and suffix.isdigit():
        return "stage2_policy_prohibition_wait", node
    if node in {"10.1", "10.2", "10.3"}:
        return "stage2_risk_or_gross_eq_reject", node
    if node == "9.0P" or (major in {"3", "4", "5", "6", "9"} and separator
                           and suffix.isascii() and suffix.isdigit()):
        return "stage2_no_setup_wait", node
    return "legacy_unclassified_wait", None


def _entry_touch(plan):
    status, hours, touches = _level_path(plan.get("cross_venue_touches") or {}, "entry")
    if status == "unresolved" and hours["paired_hours"] is None:
        return "unknown"
    source = bool(touches["source_only"] or touches["both"])
    target = bool(touches["target_only"] or touches["both"])
    if source and target:
        return "both_touched"
    if not hours["paired_hours"] or any(hours[key] for key in
            ("unknown_hours", "pending_hours", "partial_boundary_hours")):
        return "unknown"
    return "source_only_touched" if source else "target_only_touched" if target else "neither_touched"


def build_decision_funnel(tasks, analyses, plans, unsubmitted, *, now_ms):
    """Count each observable completed first accepted close once; unresolved paths remain explicit."""
    by_task = defaultdict(list)
    for plan in (*plans, *unsubmitted):
        by_task[plan["task_id"]].append(plan)
    groups = {}
    for task, analysis, source in _completed_slots(tasks, analyses, now_ms=now_ms):
        key = task["cohort_id"], task["symbol"]
        group = groups.setdefault(key, dict(cohort_id=key[0], symbol=key[1], sample_count=0,
            buckets=dict.fromkeys(_BUCKETS, 0), policy_prohibition_nodes=Counter(),
            host_suppression_reasons=Counter(), pre_submit_reject_reasons=Counter(),
            pre_submit_observation_clock_unknown_count=0,
            unfilled_entry_touch_counts=dict.fromkeys(_TOUCHES, 0)))
        group["sample_count"] += 1
        close = source + _HOUR
        if analysis.get("stage1_gate_result") in ("wait", "unknown"):
            bucket = "stage1_gate_stop"
        elif analysis.get("order_type") in _WAIT:
            bucket, node = _wait_terminal(analysis)
            if bucket == "stage2_policy_prohibition_wait":
                group["policy_prohibition_nodes"][node] += 1
        else:
            cost = expected_cost(analysis, source_close_ms=close, symbol=key[1])
            candidates = by_task[task["task_id"]]
            plan = candidates[0] if len(candidates) == 1 else {}
            if (plan.get("cohort_id"), plan.get("run_id"), plan.get("symbol"), plan.get("source_bar_ms")) != (
                    key[0], analysis.get("run_id"), MAPPINGS.get(key[1]), source):
                plan = {}
            if cost and cost["status"] == "suppressed":
                bucket = "host_disposition_suppressed"
                group["host_suppression_reasons"].update(set(cost["reason_codes"]))
            elif _known(plan.get("entry_fill_known_at_ms"), close, now_ms):
                bucket = "demo_filled"
            elif plan.get("exchange_submitted") is True and _known(
                    plan.get("submitted_zero_entry_known_at_ms"), close, now_ms):
                bucket = "demo_submitted_unfilled_ttl"
                group["unfilled_entry_touch_counts"][_entry_touch(plan)] += 1
            elif _known(plan.get("pre_submit_reject_known_at_ms"), close, now_ms) or (
                    plan.get("pre_submit_reject_clock_unknown") is True
                    and _known(plan.get("prediction_known_by_ms"), close, now_ms)):
                bucket = "demo_pre_submit_rejected"
                reason = plan.get("reason")
                group["pre_submit_reject_reasons"][reason if reason in _PRE_SUBMIT else "other_worker_rejected"] += 1
                group["pre_submit_observation_clock_unknown_count"] += int(plan.get("pre_submit_reject_clock_unknown") is True)
            else:
                bucket = "execution_pending_or_unobserved"
        group["buckets"][bucket] += 1
    return [groups[key] for key in sorted(groups)]


def suppressed_candidate_counterfactuals(tasks, analyses, outcomes, *, now_ms):
    by_group = defaultdict(list)
    for task, analysis, source in _completed_slots(tasks, analyses, now_ms=now_ms):
        if analysis.get("stage1_gate_result") in ("wait", "unknown") or analysis.get("order_type") in _WAIT:
            continue
        cost = expected_cost(analysis, source_close_ms=source + _HOUR, symbol=task["symbol"])
        if not cost or cost["status"] != "suppressed":
            continue
        outcome = outcomes.get(analysis["run_id"])
        projected = project_suppressed_outcome(
            analysis, outcome, task, source_close_ms=source + _HOUR, now_ms=now_ms,
            cost_outcome=_costed_outcome,
        )
        by_group[task["cohort_id"], task["symbol"]].append(projected)
    result = []
    for (cohort, symbol), rows in sorted(by_group.items()):
        statuses = Counter(row.get("status", "missing") for row in rows)
        filled = sum(row.get("hypothetical_entry_filled") is True for row in rows)
        known = filled + statuses["entry_not_filled"]
        result.append(dict(
            scope="diagnostic_suppressed_candidates_only", cohort_id=cohort, symbol=symbol,
            candidate_count=len(rows), known_entry_outcome_count=known, hypothetical_filled_count=filled,
            hypothetical_fill_rate=filled / known if known else None, statuses=dict(statuses),
            reasons=dict(Counter(row["reason"] for row in rows if row.get("reason"))),
            gross_r=cost_distribution([row.get("gross_r") for row in rows]),
            net_r=cost_distribution([row.get("net_r") for row in rows]),
        ))
    return result


def public_wait_attribution(report):
    """Bound the public view to summaries and known diagnostic labels."""
    output = {}
    for name, scalars, maps in (
        ("decision_funnel_groups", ("sample_count", "pre_submit_observation_clock_unknown_count"),
         ("buckets", "policy_prohibition_nodes", "host_suppression_reasons", "pre_submit_reject_reasons",
          "unfilled_entry_touch_counts")),
        ("suppressed_candidate_counterfactuals",
         ("scope", "candidate_count", "known_entry_outcome_count", "hypothetical_filled_count",
          "hypothetical_fill_rate"), ("statuses", "reasons")),
    ):
        groups = report.get(name)
        output[name] = []
        for group in (groups if isinstance(groups, list) else [])[:100]:
            if not isinstance(group, dict):
                continue
            item = {key: group[key] for key in ("cohort_id", "symbol", *scalars)
                    if key in group and (group[key] is None or type(group[key]) in (str, int, float))}
            for key in maps:
                counts = group.get(key)
                if isinstance(counts, dict):
                    item[key] = {label: count for label, count in list(counts.items())[:100]
                                 if _public_label(key, label) and type(count) is int and 0 <= count < 2**63}
            for key in ("gross_r", "net_r"):
                if key in group:
                    item[key] = public_cost_distribution(group[key])
            output[name].append(item)
    return output


def _public_label(field, label):
    from pa_agent.operations.forward_costs import _REASONS

    if not isinstance(label, str):
        return False
    if field == "policy_prohibition_nodes":
        review = {"decision_review": {"terminal": {"node_id": label}}}
        return len(label) <= 8 and _wait_terminal({"canonical_review": review})[0] == "stage2_policy_prohibition_wait"
    keys = {
        "buckets": _BUCKETS, "host_suppression_reasons": _REASONS,
        "pre_submit_reject_reasons": _PRE_SUBMIT | {"other_worker_rejected"},
        "unfilled_entry_touch_counts": _TOUCHES,
        "statuses": {"missing", "entry_not_filled", "closed", "open", "ambiguous", "unsupported"},
        "reasons": {
            "counterfactual_result_missing", "counterfactual_not_known_at_report_time",
            "order_type_outside_registered_replay", "invalid_frozen_counterfactual_context",
            "frozen_accounting_version_missing_or_mismatched", "frozen_replay_policy_mismatch",
            "frozen_replay_version_missing_or_mismatched", "replay_availability_missing_or_future",
            "frozen_replay_prices_mismatch", "entry_expiry_path_missing_or_not_known",
            "entry_bar_outside_complete_delivery_window", "no_supported_decided_tp1_path",
            "tp1_path_chronology_missing_or_unknown", "unsupported_replay",
        },
    }
    return label in keys[field]

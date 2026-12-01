"""Read-only policy comparison on one preregistered historical panel."""

import json
from bisect import bisect_right
from collections import Counter, defaultdict
from contextlib import closing, nullcontext
from decimal import Decimal
from itertools import pairwise
from statistics import median

from .baselines import POLICY, Baselines, control_decisions
from .cost import COST_ENTRY_BLOCKERS
from .diagnostic_gate import diagnostic_status
from .paper_risk import replay_closed_history
from .playbook_market import MINUTE, Bar
from .replay_source import CME, ReplayArchive, ReplaySource, read_replay_store
from .research import PRIMARY_REPLAY_CASE, replay_followup
from .runner import canonical, digest, run_episode

CONTROLS = ("mechanical_all", "random_skip")
ARMS = ("primary", *CONTROLS)
GRADES = ("A+", "A", "B", "unknown")
UNAVAILABLE_REJECTIONS = {
    *COST_ENTRY_BLOCKERS,
    "invalid_book",
    "stale_primary_path",
    "unavailable_cost_or_external_session",
}


def execution_coverage(store, days, expected_hash):
    """Check the pair from the first cutoff through the flatten bar in one archive scan."""
    actual_hash, coverage = scan_execution_coverage(store, days)
    if actual_hash != expected_hash:
        raise ValueError("comparison archive differs from the reserved data")
    return coverage


def scan_execution_coverage(store, days):
    windows = sorted(
        (spec["decisions"][0][0] // MINUTE * MINUTE, spec["flatten"], episode, spec["until"])
        for episode, spec in days.items()
    )
    if (
        not windows
        or any(
            not 0 <= start <= flatten < until or flatten % MINUTE
            for start, flatten, _, until in windows
        )
        or any(left[1] >= right[0] for left, right in pairwise(windows))
    ):
        raise ValueError("invalid or overlapping comparison execution windows")
    # Include the minute closed at the opening cutoff to catch a switch on
    # the very first executable bar. It does not add an execution slot.
    starts = [window[0] - MINUTE for window in windows]
    masks = {
        episode: {market: bytearray((flatten - start) // MINUTE + 1) for market in CME}
        for start, flatten, episode, _ in windows
    }
    contracts = defaultdict(set)

    def observe(market, clock, identity, payload):
        index = bisect_right(starts, clock) - 1
        if index < 0:
            return
        start, flatten, episode, until = windows[index]
        if clock > flatten:
            return
        bar = Bar(**json.loads(payload))
        if bar.id != identity or clock % MINUTE:
            raise ValueError("invalid source bar within comparison window")
        if bar.known <= until:
            contracts[episode, market].add(bar.contract)
        if clock < start:
            return
        slots = masks[episode][market]
        slot = (clock - start) // MINUTE
        if slots[slot]:
            raise ValueError("ambiguous contract path within comparison window")
        slots[slot] = 1 if bar.known <= until else 2

    actual_hash, _ = read_replay_store(store, observe=observe)
    return actual_hash, {
        episode: {
            market: {"expected": len(slots), "known_by_report": slots.count(1)}
            | (
                {"execution_contracts": sorted(contracts[episode, market])}
                if len(contracts[episode, market]) > 1
                else {}
            )
            for market, slots in markets.items()
        }
        for episode, markets in masks.items()
    }


def coverage_issues(coverage):
    issues = []
    if any(row["known_by_report"] != row["expected"] for row in coverage.values()):
        issues.append("minute_coverage_incomplete")
    if any("execution_contracts" in row for row in coverage.values()):
        issues.append("execution_contract_roll")
    return issues


def replay_data_preflight(store, manifest):
    if tuple(manifest["markets"]) != CME:
        raise ValueError("data preflight requires the CME NQ/ES pair")
    fingerprint, coverage = scan_execution_coverage(store, manifest["days"])
    episodes = [
        {"episode": episode, "minute_coverage": value, "issues": coverage_issues(value)}
        for episode, value in coverage.items()
    ]
    return fingerprint, {
        "state": "incomplete" if any(row["issues"] for row in episodes) else "complete",
        "episodes": episodes,
    }


def mean(values):
    return sum(values, Decimal(0)) / len(values) if values else None


def trade_statistics(closed):
    net = [trade["net_r"] for trade in closed]
    losses = -sum(value for value in net if value < 0)
    return {
        "count": len(net),
        "mean_gross_r": mean([trade["gross_r"] for trade in closed]),
        "mean_net_r": mean(net),
        "median_net_r": median(net) if net else None,
        "win_rate": mean([Decimal(value > 0) for value in net]),
        "profit_factor": sum(value for value in net if value > 0) / losses if losses else None,
        "mean_estimated_entry_cost_r": mean([trade["estimated_cost_r"] for trade in closed]),
        "mean_modeled_fee_and_funding_r": mean(
            [trade["gross_r"] - trade["net_r"] for trade in closed]
        ),
        "conservative_resolution_count": sum(trade["conservative"] for trade in closed),
    }


def arm_outcome(report, direct_grades, confirmations, *, reviews=None):
    events = report["events"]
    admitted = [event for event in events if event["event"] == "admitted"]
    if len(admitted) != len(report["paper"]):
        raise ValueError("Paper rows differ from their recorded admissions")
    grades = {
        (row["scenario_id"], row["at"]): row["script"]["grade"] for row in report["activations"]
    }
    rejected = Counter(event["reason"] for event in events if event["event"] == "rejected")
    issues = set(rejected) & UNAVAILABLE_REJECTIONS
    if reviews is not None and "economic_calendar_unavailable" in rejected:
        issues.add("economic_calendar_unavailable")
    issues.update(
        event["event"] for event in events if event["event"] in ("technical_failure", "path_outage")
    )
    for event in events:
        if event["event"] == "review_required" and (
            reviews is None or "review:" + event["bar"] not in reviews
        ):
            issues.add("review_required")
        if (
            reviews is not None
            and event["event"] == "management_required"
            and ("manage:" + event["id"] not in reviews)
        ):
            issues.add("management_required")
        if event["event"] == "management_rejected":
            issues.add("management_rejected")
    for event in events:
        if event["event"] != "confirmation_required":
            continue
        receipt = confirmations.get(event["id"], {})
        if receipt.get("status") != "timely_decision":
            issues.add("confirmation_required")
        elif receipt["mode"] == "approved":
            direct_grades[receipt["delivered"]] = event["expected"]["grade"]
    closed = []
    statuses = Counter()
    for event, trade in zip(admitted, report["paper"], strict=True):
        status = trade["status"]
        statuses[status] += 1
        if any(row["reason"] == "missing_or_changed_contract_path" for row in trade["resolutions"]):
            issues.add("missing_or_changed_contract_path")
        if status in ("expired", "cancelled"):
            continue
        if status != "closed" or trade.get("closed_at") is None:
            issues.add("unresolved_paper_exposure")
            continue
        fields = ("gross_r", "modeled_net_r", "modeled_net_cash")
        if any(trade.get(key) is None for key in fields) or event.get("estimated_cost_r") is None:
            issues.add("closed_accounting_unavailable")
            continue
        gross, net, cash = (Decimal(trade[key]) for key in fields)
        cost = Decimal(event["estimated_cost_r"])
        if not all(value.is_finite() for value in (gross, net, cash, cost)):
            raise ValueError("invalid Paper accounting")
        scenario, at = event["scenario"], event["at"]
        grade = direct_grades.get(at) if scenario is None else grades.get((scenario, at))
        closed.append(
            {
                "gross_r": gross,
                "net_r": net,
                "net_cash": cash,
                "estimated_cost_r": cost,
                "grade": grade if grade in GRADES else "unknown",
                "conservative": trade["resolved_conservative"],
            }
        )
    return {
        "paper_statuses": dict(statuses),
        "rejections": dict(rejected),
        "issues": sorted(issues),
    }, closed


def paired_metrics(episodes, base_risk):
    result = {"episodes": len(episodes), "arms": {}}
    arm_means = {}
    for arm in ARMS:
        days = [episode[arm] for episode in episodes]
        closed = [trade for day in days for trade in day]
        by_episode = [
            sum((trade["net_cash"] for trade in day), Decimal(0)) / base_risk for day in days
        ]
        arm_means[arm] = mean(by_episode)
        result["arms"][arm] = {
            "zero_fill_episodes": sum(not day for day in days),
            "mean_net_base_r_per_episode": arm_means[arm],
            "closed": trade_statistics(closed),
        }
        if arm == "primary":
            result["arms"][arm]["grades"] = {
                grade: trade_statistics([trade for trade in closed if trade["grade"] == grade])
                for grade in GRADES
            }
    for arm in CONTROLS:
        result[f"primary_minus_{arm}_mean_base_r"] = arm_means["primary"] - arm_means[arm]
    return result


def judgment_evidence(db):
    """Read original attempts and process seals in the comparison's own transaction."""
    missing, reviews = defaultdict(list), defaultdict(dict)
    rows = db.execute(
        """SELECT c.id,c.episode,c.payload,a.payload,p.payload FROM cases c
           LEFT JOIN records a ON c.id=a.case_id AND a.stage='attempt'
           LEFT JOIN records p ON c.id=p.case_id AND p.stage='process'
           ORDER BY c.asof,c.id"""
    )
    for identity, episode, encoded, first, process in rows:
        packet = json.loads(encoded)
        private = packet.get("private_replay", {})
        attempt = json.loads(first) if first else None
        if (
            private.get("replan_not_dispatched")
            and attempt
            and attempt.get("failure") == "replan_original_execution_active"
        ):
            continue  # Existing exposure is a scheduled skip, not a missing judgment.
        reason = (
            "judgment_attempt_missing"
            if attempt is None
            else "judgment_attempt_failed"
            if not attempt["eligible_for_review"]
            else "process_review_missing"
            if process is None
            else None
        )
        if reason:
            missing[episode].append(
                {
                    "case_id": identity,
                    "role": replay_followup(packet) or "analysis",
                    "reason": reason,
                }
            )
        elif "management_event" in private:
            key = "manage:" + private["management_event"]
            if key in reviews[episode]:
                raise ValueError("multiple original management judgments share an event")
            reviews[episode][key] = {"case_id": identity, "status": attempt["status"]}
    return missing, reviews


def comparison(study, store, manifest, *, require_provider_lineage=False, connection=None):
    manifest_hash = digest(manifest)
    if study.replay_split is None or manifest_hash != study.profile.get("replay_manifest_sha256"):
        raise ValueError("comparison manifest differs from the reserved historical profile")
    days = manifest["days"]
    base_risk = Decimal(manifest["risk_cash"])
    if not days or tuple(manifest["markets"]) != CME or not base_risk.is_finite() or base_risk <= 0:
        raise ValueError("comparison requires declared CME sessions and positive base risk")
    data_hash = study.profile["data_sha256"]
    with (
        ReplayArchive(store, data_hash) as archive,
        (
            closing(study.connect(readonly=True)) if connection is None else nullcontext(connection)
        ) as db,
    ):
        if connection is None:
            db.execute("BEGIN")
        elif not db.in_transaction:
            raise ValueError("comparison requires a read snapshot")
        coverage = execution_coverage(archive, days, data_hash)
        diagnostic = diagnostic_status(db, study.cohort)
        result = {
            "protocol": "ict_replay_comparison_v1",
            "cohort": study.cohort,
            "split": study.replay_split,
            "manifest_sha256": manifest_hash,
            "data_sha256": data_hash,
            "basis": "modeled_paper_only",
            "base_risk_cash": base_risk,
            "diagnostics": diagnostic,
            "registered_episodes": len(days),
            "paired_complete_episodes": 0,
            "episodes": [],
            "paired": None,
        }
        if require_provider_lineage:
            from .replay_model import comparison_lineage

            result["provider_lineage"] = comparison_lineage(study, db)
        if diagnostic["blinding_rejected"] or (
            diagnostic["registered"] and not diagnostic["finalized"]
        ):
            return result | {"state": "diagnostics_blocked"}
        panel_row = db.execute("SELECT body FROM baseline_panel WHERE id=1").fetchone()
        if panel_row is None:
            return result | {"state": "baseline_not_registered"}
        panel = json.loads(panel_row[0])
        rows = db.execute(
            f"""SELECT cases.id, cases.episode, cases.asof, a.payload FROM cases
                LEFT JOIN records AS a ON cases.id=a.case_id AND a.stage='attempt'
                WHERE {PRIMARY_REPLAY_CASE} ORDER BY cases.asof"""
        ).fetchall()
        expected_schedule = sorted(
            (episode, cutoff) for episode, spec in days.items() for cutoff, _ in spec["decisions"]
        )
        if (
            panel["cohort"] != study.cohort
            or panel["policy_sha256"] != digest(POLICY)
            or panel["case_ids"] != [row[0] for row in rows]
            or expected_schedule != sorted((row[1], row[2]) for row in rows)
        ):
            raise ValueError("baseline panel differs from the frozen case schedule or policy")
        attempts = defaultdict(list)
        for _, episode, _, encoded in rows:
            attempts[episode].append(json.loads(encoded) if encoded else None)
        all_primary_eligible = all(
            attempt and attempt["eligible_for_review"]
            for group in attempts.values()
            for attempt in group
        )
        selected_count = None
        selected, baseline_attempts = set(), {}
        if all_primary_eligible:
            _, selected, baseline_attempts = Baselines(study).selection(db)
            selected_count = len(selected)
        result["primary_case_count"] = len(rows)
        result["random_selected_count"] = selected_count
        result["control_policy_sha256"] = panel["policy_sha256"]
        result["seed_commitment"] = panel["seed_commitment"]
        primary = dict(db.execute("SELECT episode,payload FROM replay_reports"))
        controls = dict(db.execute("SELECT episode,body FROM baseline_reports"))
        templates = {
            identity: json.loads(body)
            for identity, body in db.execute("SELECT case_id,body FROM baseline_templates")
        }
        judgment_issues, management_reviews = judgment_evidence(db)
        if (primary.keys() | controls.keys()) - days.keys():
            raise ValueError("stored report lies outside the frozen case schedule")
        complete = []
        histories = {arm: [] for arm in ARMS}
        unverified_history = set()
        for episode in sorted(days, key=lambda key: days[key]["decisions"][0][0]):
            issues = sorted({item["reason"] for item in judgment_issues[episode]})
            minute_coverage = coverage[episode]
            issues.extend(coverage_issues(minute_coverage))
            if any(
                not attempt or not attempt["eligible_for_review"] for attempt in attempts[episode]
            ):
                issues.append("primary_judgments_incomplete")
            if episode not in primary:
                issues.append("primary_report_missing")
            if episode not in controls:
                issues.append("control_reports_missing")
            row = {
                "episode": episode,
                "minute_coverage": minute_coverage,
                "judgment_issues": judgment_issues[episode],
                "report_reproduction": {},
                "issues": issues,
                "arms": {},
            }
            result["episodes"].append(row)
            if episode not in primary or episode not in controls:
                unverified_history.update(ARMS)
                continue
            original, control = json.loads(primary[episode]), json.loads(controls[episode])
            if manifest.get("afternoon_replan_policy"):
                row["afternoon_replan"] = original.get("afternoon_replan")
                replan = row["afternoon_replan"]
                if (
                    replan
                    and replan["state"] == "skipped"
                    and replan["reason"] != "replan_original_execution_active"
                ):
                    issues.append("afternoon_replan:" + replan["reason"])
            arms = {"primary": original["result"], **control["results"]}
            if (
                set(control["results"]) != set(CONTROLS)
                or any(
                    item["cohort"] != study.cohort or item["episode"] != episode
                    for item in (original, control)
                )
                or original["data_sha256"] != data_hash
                or original["manifest_sha256"] != manifest_hash
                or control["policy"] != POLICY
                or control["seed_commitment"] != panel["seed_commitment"]
                or control["universe_count"] != len(rows)
                or control["random_selected_count"] != selected_count
                or control["selection_uses_pnl"] is not False
                or len({value["identity"] for value in arms.values()}) != 1
                or any(
                    value["risk"]["version"] != study.profile["profile_sha256"]
                    for value in arms.values()
                )
            ):
                raise ValueError("stored arm reports disagree with the frozen comparison identity")
            source = ReplaySource(study, archive, manifest, episode)
            cases = db.execute(
                f"SELECT id,asof,json_extract(payload,'$.brief.snapshot') FROM cases "
                f"WHERE episode=? AND {PRIMARY_REPLAY_CASE} ORDER BY asof",
                (episode,),
            ).fetchall()
            for arm, report in arms.items():
                if arm in unverified_history:
                    issues.append(f"{arm}:risk_history_unverified")
                    row["report_reproduction"][arm] = "risk_history_unverified"
                    continue
                if arm != "primary" and not all_primary_eligible:
                    issues.append(f"{arm}:control_judgments_incomplete")
                    unverified_history.add(arm)
                    row["report_reproduction"][arm] = "control_judgments_incomplete"
                    continue
                try:
                    if any(item["closed_at"] > source.cutoffs[0][0] for item in histories[arm]):
                        raise ValueError("preceding modeled outcome is not yet known")
                    decisions = (
                        study.decisions(episode, db=db)
                        if arm == "primary"
                        else control_decisions(
                            cases,
                            templates,
                            selected,
                            baseline_attempts,
                            random_skip=arm == "random_skip",
                        )
                    )
                    reproduced = run_episode(
                        source.bars,
                        source.config | {"risk_history": histories[arm]},
                        decisions,
                        counterfactual=arm != "primary",
                    )
                    matches = canonical(
                        source.report(reproduced, db=db) if arm == "primary" else reproduced
                    ) == canonical(original if arm == "primary" else report)
                except ValueError as exc:
                    row.setdefault("reproduction_errors", {})[arm] = str(exc)
                    matches = False
                row["report_reproduction"][arm] = "verified" if matches else "not_reproduced"
                if not matches:
                    issues.append(f"{arm}:report_not_reproduced")
                    unverified_history.add(arm)
                    continue
                try:
                    histories[arm].extend(replay_closed_history(reproduced, days[episode]["until"]))
                    histories[arm].sort(key=lambda item: item["closed_at"])
                except ValueError:
                    unverified_history.add(arm)
            direct = {
                attempt["delivered"]: attempt["raw"].get("grade")
                for attempt in attempts[episode]
                if attempt
                and attempt["eligible_for_review"]
                and attempt["raw"]["mode"] == "approved"
            }
            closed = {}
            for arm, report in arms.items():
                summary, closed[arm] = arm_outcome(
                    report,
                    direct if arm == "primary" else {},
                    original.get("confirmations", {}) if arm == "primary" else {},
                    reviews=management_reviews[episode] if arm == "primary" else {},
                )
                row["arms"][arm] = summary
                issues.extend(f"{arm}:{issue}" for issue in summary["issues"])
            if not issues:
                complete.append(closed)
        result["paired_complete_episodes"] = len(complete)
        if len(complete) != len(days):
            return result | {"state": "incomplete"}
        return result | {"state": "complete", "paired": paired_metrics(complete, base_risk)}

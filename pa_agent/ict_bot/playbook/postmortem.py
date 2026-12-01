"""Read-only post-session attribution from sealed first answers and verified sources."""

import json
from contextlib import closing
from decimal import Decimal

from .diagnostic_gate import diagnostic_status
from .paper_risk import prior_replay_history
from .playbook_paper import Script
from .replay_comparison import UNAVAILABLE_REJECTIONS, execution_coverage
from .replay_source import ReplaySource
from .research import replay_followup
from .runner import canonical, digest, run_episode, unblind_script

POLICY = {
    "protocol": "ict_original_scenario_counterfactual_v1",
    "selection": "all_original_scenarios_without_an_observed_trigger",
    "prefix": "all_original_deliveries_before_the_selected_first_answer",
    "intervention": "retain_only_this_original_scenario_and_omit_later_deliveries",
    "conditions_prices_costs_risk_and_latency": "unchanged",
    "new_model_judgments": "unavailable",
    "decision_authority": "hypotheses_only",
}
MODES = {"armed", "approved", "observe", "no_trade", "afternoon_replan"}


def case_events(events, delivered, snapshot):
    start = next(
        (
            index
            for index, event in enumerate(events)
            if event.get("at") == delivered
            and event.get("snapshot") == snapshot
            and event["event"] == "armed"
        ),
        None,
    )
    if start is None:
        raise ValueError("original armed answer has no matching engine event")
    end = next(
        (index for index in range(start + 1, len(events)) if events[index]["event"] in MODES),
        len(events),
    )
    return events[start:end]


def counterfactual(bars, config, decisions, envelope, origin, scenario):
    script = envelope["script"] | {"scenarios": [scenario]}
    inputs = [prior for prior in decisions if prior["delivered"] < envelope["delivered"]] + [
        envelope | {"script": script}
    ]
    replayed = run_episode(bars, config, inputs)
    events = case_events(replayed["events"], envelope["delivered"], origin["snapshot"])
    activations = [
        row
        for row in replayed["activations"]
        if row["origin_snapshot"] == origin["snapshot"]
        and row["scenario_id"] == scenario["scenario_id"]
    ]
    admitted = [row for row in replayed["events"] if row["event"] == "admitted"]
    if len(admitted) != len(replayed["paper"]) or len(activations) > 1:
        raise ValueError("counterfactual Paper provenance differs from its admissions")
    trades = [
        trade
        for admission, trade in zip(admitted, replayed["paper"], strict=True)
        if any(admission["at"] == row["at"] for row in activations)
    ]
    issues = set()
    if any(
        event["event"]
        in (
            "confirmation_required",
            "management_required",
            "review_required",
        )
        for event in events
    ):
        issues.add("judgment_required")
    if any(event["event"] == "path_outage" for event in events):
        issues.add("path_outage")
    issues.update(
        event["reason"]
        for event in events
        if event["event"] == "rejected" and event["reason"] in UNAVAILABLE_REJECTIONS
    )
    if any(
        row["reason"] == "missing_or_changed_contract_path"
        for trade in trades
        for row in trade["resolutions"]
    ):
        issues.add("missing_or_changed_contract_path")
    diagnostic = None
    state = "no_trigger_observed"
    if issues:
        state = (
            "judgment_required"
            if "judgment_required" in issues
            else "execution_evidence_incomplete"
        )
    elif trades:
        (trade,) = trades
        state = trade["status"]
        if state == "closed":
            fields = ("gross_r", "modeled_net_r", "modeled_net_cash")
            if (
                trade.get("closed_at") is None
                or any(trade.get(field) is None for field in fields)
                or not all(Decimal(trade[field]).is_finite() for field in fields)
            ):
                issues.add("closed_accounting_unavailable")
                state = "execution_evidence_incomplete"
            else:
                state = "closed_diagnostic"
                diagnostic = trade
    elif any(event["event"] in ("scenario_triggered", "rejected") for event in events):
        state = "rejected_by_unchanged_gate"
    elif any(event["event"] == "scenario_invalidated" for event in events):
        state = "declared_invalidation"
    return {
        "state": state,
        "issues": sorted(issues),
        "events": events,
        "activations": activations,
        "paper_statuses": [trade["status"] for trade in trades],
        "closed_diagnostic": diagnostic,
    }


def historical_postmortem(study, store, manifest, episode):
    source = ReplaySource(study, store, manifest, episode)
    if source.config["engine"] != "scenario_v1":
        raise ValueError("scenario postmortem requires its original scenario engine")
    with closing(study.connect(readonly=True)) as db:
        db.execute("BEGIN")
        published = db.execute(
            "SELECT payload FROM replay_reports WHERE episode=?", (episode,)
        ).fetchone()
        if published is None:
            raise ValueError("a published original replay is required before postmortem")
        recorded = json.loads(published[0])
        if (
            recorded["cohort"] != study.cohort
            or recorded["episode"] != episode
            or recorded["data_sha256"] != study.profile["data_sha256"]
            or recorded["manifest_sha256"] != study.profile["replay_manifest_sha256"]
        ):
            raise ValueError("published replay differs from its original research identity")
        diagnostics = diagnostic_status(db, study.cohort)
        result = {
            "protocol": "ict_historical_postmortem_v1",
            "cohort": study.cohort,
            "episode": episode,
            "data_sha256": study.profile["data_sha256"],
            "manifest_sha256": study.profile["replay_manifest_sha256"],
            "primary_report_sha256": digest(recorded),
            "policy": POLICY,
            "decision_authority": "hypotheses_only",
            "diagnostics": diagnostics,
            "scenarios": [],
        }
        if diagnostics["blinding_rejected"] or (
            diagnostics["registered"] and not diagnostics["finalized"]
        ):
            return result | {"state": "diagnostics_blocked"}
        rows = db.execute(
            """SELECT c.id,c.payload,a.payload,p.payload FROM cases c
               LEFT JOIN records a ON a.case_id=c.id AND a.stage='attempt'
               LEFT JOIN records p ON p.case_id=c.id AND p.stage='process'
               WHERE c.episode=? ORDER BY c.asof""",
            (episode,),
        ).fetchall()
        primary_ids = [
            identity for identity, packet, _, _ in rows if not replay_followup(json.loads(packet))
        ]
        expected = [study.case_identity(case) for case, _, _ in source._briefs()]
        if primary_ids != expected:
            raise ValueError("postmortem case schedule differs from the reserved source")
        if any(
            not attempt or (json.loads(attempt)["eligible_for_review"] and not assessment)
            for _, _, attempt, assessment in rows
        ):
            raise ValueError(
                "freeze original first answers and process assessments before outcomes"
            )
        result["case_evidence"] = [
            {
                "case_id": identity,
                "packet_sha256": digest(json.loads(packet)),
                "attempt_sha256": digest(json.loads(attempt)),
                "process": json.loads(assessment) if assessment else None,
                "status": json.loads(attempt)["status"],
            }
            for identity, packet, attempt, assessment in rows
        ]
        decisions = study.decisions(episode, db=db)
    history = prior_replay_history(study, episode)
    config = source.config | {"risk_history": history}
    if canonical(run_episode(source.bars, config, decisions)) != canonical(recorded["result"]):
        raise ValueError("current engine does not reproduce the sealed original report")
    result["risk_history_sha256"] = digest(history)
    coverage = execution_coverage(
        store, {episode: manifest["days"][episode]}, study.profile["data_sha256"]
    )[episode]
    result["coverage"] = coverage
    if any("execution_contracts" in row for row in coverage.values()):
        return result | {"state": "source_incomplete", "reason": "execution_contract_roll"}
    if any(row["known_by_report"] != row["expected"] for row in coverage.values()):
        return result | {"state": "source_incomplete"}
    by_cutoff = {envelope["asof"]: envelope for envelope in decisions if "script" in envelope}
    for identity, encoded, attempt_body, _assessment in rows:
        packet = json.loads(encoded)
        attempt = json.loads(attempt_body)
        if (
            replay_followup(packet) in ("management", "confirmation")
            or not attempt["eligible_for_review"]
        ):
            continue
        script = Script.model_validate(attempt["raw"])
        if script.mode != "armed":
            continue
        private = packet["private_replay"]
        origin = private["brief"]
        if "replan_context" in private and any(
            event["event"] == "rejected"
            and event.get("replan")
            and event["at"] == attempt["delivered"]
            and event["snapshot"] == origin["snapshot"]
            for event in recorded["result"]["events"]
        ):
            continue
        restored = unblind_script(attempt["raw"], origin, private["blind"], "CME:NQ")
        actual = case_events(recorded["result"]["events"], attempt["delivered"], origin["snapshot"])
        envelope = by_cutoff[packet["case"]["asof"]]
        for raw, scene in zip(script.scenarios, restored.scenarios, strict=True):
            observed = [event for event in actual if event.get("scenario") == scene.scenario_id]
            triggered = any(event["event"] == "scenario_triggered" for event in observed)
            result["scenarios"].append(
                {
                    "case_id": identity,
                    "scenario_id": scene.scenario_id,
                    "scenario_sha256": digest(scene.model_dump()),
                    "origin_snapshot": origin["snapshot"],
                    "actual_triggered": triggered,
                    "actual_events": observed,
                    "state": "already_triggered" if triggered else "isolated_diagnostic",
                    "counterfactual": None
                    if triggered
                    else counterfactual(
                        source.bars, config, decisions, envelope, origin, raw.model_dump()
                    ),
                }
            )
    return result | {"state": "complete"}

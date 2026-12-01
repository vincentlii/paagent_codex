"""Compare preregistered forward Paper controls with the frozen historical study."""

import hashlib
import json
import secrets
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from ..research_batch import state_identity
from .baselines import POLICY, control_template, seeded_selection
from .forward_review import review_window
from .model import REQUEST_LIMIT_FIELDS, TOOLS_PROTOCOL, runtime_identity
from .patches import (
    SessionNotReady,
    execution_manifest,
    read_session,
    revalidate,
    signature,
    transport_metadata,
)
from .playbook_market import MINUTE, NY, XYZ, Bar
from .releases import ReleaseBinding, Releases
from .replay_comparison import ARMS, CONTROLS, GRADES, arm_outcome, comparison, paired_metrics
from .risk import RiskLimits
from .runner import canonical, clock, digest, episode_identity, run_episode
from .supervisor import approved_session_root, exclusive_host, session_settings

PROTOCOL = "ict_forward_comparison_v1"


def _panel_source(state, settings):
    root = Path(state).resolve()
    release = ReleaseBinding.model_validate(settings["release"])
    sessions = approved_session_root(root, release.release_id).resolve()
    if not sessions.is_relative_to(root) or sessions == root:
        raise ValueError("forward comparison source leaves its original state root")
    return root, release, sessions, sessions / "comparison-panel.json"


def _schedule(settings, days):
    if not days or len(days) > 366 or list(days) != sorted(set(days)):
        raise ValueError("forward comparison dates must be unique and chronological")
    if any(date.fromisoformat(day).isoformat() != day for day in days):
        raise ValueError("forward comparison requires canonical New York dates")
    calendar = settings["calendar"]["days"]
    start, end = date.fromisoformat(days[0]), date.fromisoformat(days[-1])
    span = (end - start).days + 1
    if span > 366:
        raise ValueError("forward comparison must fit inside a verified annual calendar")
    dates = [(start + timedelta(days=offset)).isoformat() for offset in range(span)]
    if any(day not in calendar for day in dates):
        raise ValueError("forward comparison calendar is missing a civil date in its range")
    expected = [
        day
        for day in dates
        if calendar[day] is not None and calendar[day].get("opening") is not None
    ]
    if expected != list(days):
        raise ValueError("forward comparison must cover all verified dates in its range")
    schedule = []
    for day in days:
        manifest, opening = session_settings(settings, day)
        due, _ = review_window(day)
        if (
            manifest["engine"] != "scenario_v1"
            or manifest["flatten"] + MINUTE > due
            or manifest["flatten"] - MINUTE <= opening
            or datetime.fromtimestamp(manifest["flatten"] / 1000, NY).date().isoformat() != day
        ):
            raise ValueError("forward comparison requires the scenario engine and closing evidence")
        schedule.append(
            {
                "day": day,
                "opening": opening,
                "flatten": manifest["flatten"],
                "decision_window_ms": min(120_000, manifest["flatten"] - MINUTE - opening),
                "due": due,
            }
        )
    return schedule


def register_panel(state, settings, budget, days, *, seed=None, now=None):
    now = clock() if now is None else now
    root, release, sessions, path = _panel_source(state, settings)
    Releases(Path(budget) / "playbook-releases.sqlite", create=False).require(settings)
    schedule = _schedule(settings, days)
    if not now < schedule[0]["opening"]:
        raise ValueError("register the comparison panel before its first opening")
    if seed is None:
        seed = secrets.token_hex(32)
    if len(seed.encode()) < 32 or len(seed.encode()) > 256:
        raise ValueError("forward comparison seed requires 32 to 256 bytes")
    panel = {
        "protocol": PROTOCOL,
        "release": release.model_dump(),
        "state": state_identity(root),
        "budget": state_identity(budget),
        "runtime_sha256": runtime_identity(),
        "created": now,
        "schedule": schedule,
        "seed": seed,
        "policy_sha256": digest(POLICY),
        "seed_commitment": hashlib.sha256(seed.encode()).hexdigest(),
    }
    root.mkdir(parents=True, exist_ok=True)
    with exclusive_host(root):
        if any(sessions.glob("session-*.sqlite")):
            raise ValueError(
                "register the forward panel before the release creates its first session"
            )
        sessions.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(canonical({"panel": panel, "sha256": digest(panel)}))
    return {
        "path": path,
        "panel_sha256": digest(panel),
        "seed_commitment": panel["seed_commitment"],
        "registered_episodes": len(schedule),
    }


def _coverage(bars, slot):
    start = slot["opening"] // MINUTE * MINUTE
    end = slot["flatten"]
    expected = (end - start) // MINUTE + 1
    coverage = {}
    for market in XYZ:
        rows = [
            bar
            for bar in bars
            if bar.market == market
            and start <= bar.start <= end
            and bar.end - bar.start == MINUTE
            and bar.known <= slot["due"]
        ]
        aligned = {bar.start for bar in rows if not bar.start % MINUTE}
        coverage[market] = {
            "expected": expected,
            "known_by_report": len(aligned),
            "conflicting": len(aligned) != len(rows) or len({bar.contract for bar in rows}) > 1,
        }
    return coverage


def _closed_risk(report):
    return [
        {
            "traded": True,
            "closed_at": trade["closed_at"],
            "net_cash": Decimal(trade["modeled_net_cash"]),
        }
        for trade in report["paper"]
        if trade["status"] == "closed"
    ]


def _history_prefix(manifest):
    return [
        {
            "traded": item["traded"],
            "closed_at": item["closed_at"],
            "net_cash": Decimal(item["net_cash"]),
        }
        for item in manifest.get("risk_history", ())
    ]


def _lost_release_authority(controls, opening, entry_until):
    for index, row in enumerate(controls):
        if row["reason"] != "release_not_active":
            continue
        start = min(row["known"], row.get("unprocessed_after", row["known"]))
        end = controls[index + 1]["known"] if index + 1 < len(controls) else entry_until
        if max(opening, start) < min(end, entry_until):
            return True
    return False


def _episode(session, slot, settings, state, budget):
    manifest = execution_manifest(session)
    expected, opening = session_settings(settings, slot["day"])
    expected |= {
        key: session["manifest"][key]
        for key in ("risk_history", "risk_stop")
        if key in session["manifest"]
    }
    if (
        canonical(expected) != canonical(session["manifest"])
        or session["profile"]["opening"] != opening
        or session["profile"]["identity"] != episode_identity(manifest)
        or session["profile"]["teaching_sha256"] != digest(settings["teaching"])
    ):
        raise ValueError("forward comparison session differs from its frozen release and calendar")
    if session["until"] < slot["due"]:
        raise SessionNotReady("forward comparison requires the original after-close watermark")
    tasks = session["tasks"]
    receipts = transport_metadata(
        budget, state, settings, tasks, runtime_sha=runtime_identity(), renewed_batches=True
    )
    valid = {}
    issues = []
    for task in tasks:
        packet, envelope = task["packet"], task["envelope"]
        if packet["version"] != settings["release"] or packet["teaching"] != settings["teaching"]:
            raise ValueError("forward comparison task differs from its release")
        if envelope and canonical(revalidate(task, packet["brief"], manifest)) != canonical(
            envelope
        ):
            raise ValueError("forward comparison original receipt differs from its disposition")
        if envelope and not envelope.get("failure") and not envelope.get("admission_failure"):
            if task["id"] not in receipts:
                raise ValueError("forward comparison has no original provider receipt")
            provider = receipts[task["id"]]["result"]
            if (
                provider.get("usage")
                and not provider.get("failure")
                and not provider.get("admission_failure")
            ):
                valid[packet["wake"]] = task
                continue
        issues.append("original_judgment_incomplete")
    opening_task = valid.get("opening")
    asof = None
    if opening_task is None:
        issues.append("opening_judgment_missing")
    else:
        packet = opening_task["packet"]
        asof = packet["brief"]["asof"]
        if not opening <= asof < opening + 5 * MINUTE:
            raise ValueError("forward opening judgment differs from the preregistered window")
        if packet["deadline"] - asof != slot["decision_window_ms"]:
            issues.append("opening_decision_window_differs")
    if _lost_release_authority(session["entry_controls"], opening, manifest["entry_until"]):
        issues.append("release_authority_unavailable")
    bars = [Bar(**row) for row in session["bars"]]
    coverage = _coverage(bars, slot)
    if any(
        row["known_by_report"] != row["expected"] or row["conflicting"] for row in coverage.values()
    ):
        issues.append("minute_coverage_incomplete")
    decisions = sorted(
        (task["envelope"] for task in tasks if task["envelope"]), key=lambda row: row["delivered"]
    )
    original = session["report"]
    if "afternoon_replan" in manifest and "afternoon_replan" not in valid:
        opportunity = next(
            (event for event in original["events"] if event["event"] == "afternoon_replan_due"),
            None,
        )
        if not opportunity or opportunity["reason"] != "replan_original_execution_active":
            issues.append("afternoon_judgment_missing")
    confirmations = {}
    for wake, task in valid.items():
        packet = task["packet"]
        if "confirmation" not in packet or not wake.startswith("confirm:"):
            continue
        event = wake.removeprefix("confirm:")
        if packet.get("confirmation_event", event) != event:
            raise ValueError("forward confirmation wake differs from its frozen event")
        confirmations[event] = {
            "status": "timely_decision",
            "mode": task["envelope"]["script"]["mode"],
            "delivered": task["envelope"]["delivered"],
        }
    direct = {
        row["delivered"]: row["script"]["grade"]
        for row in decisions
        if row.get("script", {}).get("mode") == "approved"
    }
    primary, closed = arm_outcome(original, direct, confirmations, reviews=valid)
    issues.extend(f"primary:{reason}" for reason in primary["issues"])
    outages = sum(event["event"] == "path_outage" for event in original["events"])
    if not set(issues) - {"primary:path_outage"}:
        repeated = run_episode(bars, manifest, decisions)
        if canonical(signature(repeated, {})) != canonical(signature(original, {})):
            if not outages:
                raise ValueError("forward comparison cannot reproduce its original Paper report")
            issues.append("path_recovery_differs")
        elif outages:
            issues.remove("primary:path_outage")
            primary["issues"].remove("path_outage")
    row = {
        "episode": slot["day"],
        "opening_snapshot_asof": asof,
        "observed_path_outages": outages,
        "minute_coverage": coverage,
        "issues": sorted(set(issues)),
        "arms": {"primary": primary},
        "source_sha256": digest(session),
    }
    return row, opening_task, closed


def forward_comparison(state, settings, budget, *, now=None):
    now = clock() if now is None else now
    root, release, sessions, path = _panel_source(state, settings)
    if path.resolve() != path:
        raise ValueError("forward comparison panel path escapes the original directory")
    payload = json.loads(path.read_bytes())
    panel = payload["panel"]
    schedule = _schedule(settings, [row["day"] for row in panel["schedule"]])
    if (
        payload["sha256"] != digest(panel)
        or panel["protocol"] != PROTOCOL
        or panel["policy_sha256"] != digest(POLICY)
        or panel["release"] != release.model_dump()
        or panel["state"] != state_identity(root)
        or panel["budget"] != state_identity(budget)
        or panel["runtime_sha256"] != runtime_identity()
        or panel["schedule"] != schedule
        or not panel["created"] < schedule[0]["opening"]
        or panel["seed_commitment"] != hashlib.sha256(panel["seed"].encode()).hexdigest()
    ):
        raise ValueError("forward comparison panel differs from its preregistered scope")
    base_risk = Decimal(settings["risk"]["risk_cash"])
    if not base_risk.is_finite() or base_risk <= 0:
        raise ValueError("comparison requires positive base risk")
    episodes, inputs = [], {}
    primary_risk = []
    primary_prefix_known = True
    for slot in schedule:
        day = slot["day"]
        session_path = sessions / f"session-{day}.sqlite"
        if session_path.resolve() != session_path:
            raise ValueError("forward comparison session path escapes the original directory")
        missing = "session_missing" if not session_path.is_file() else "session_not_ready"
        if now >= slot["due"] and session_path.is_file():
            try:
                session = read_session(session_path)
                if session["until"] > now:
                    raise ValueError("forward comparison session watermark is in the future")
                item = _episode(session, slot, settings, root, budget)
            except SessionNotReady:
                pass
            else:
                row, opening_task, closed = item
                manifest = session["manifest"]
                if not primary_prefix_known:
                    row["issues"].append("prior_primary_risk_unavailable")
                elif _history_prefix(manifest) != primary_risk:
                    row["issues"].append("original_primary_risk_prefix_differs")
                if not episodes and manifest.get("risk_stop"):
                    row["issues"].append("baseline_initial_risk_unavailable")
                if not row["issues"]:
                    primary_risk.extend(_closed_risk(session["report"]))
                else:
                    primary_prefix_known = False
                episodes.append(row)
                if opening_task is not None:
                    inputs[day] = (
                        opening_task["id"],
                        opening_task["envelope"]["script"]["mode"],
                        closed,
                    )
                continue
        primary_prefix_known = False
        episodes.append({"episode": day, "issues": [missing], "arms": {}})
    result = {
        "protocol": PROTOCOL,
        "release": release.model_dump(),
        "panel_sha256": payload["sha256"],
        "basis": "modeled_paper_only",
        "base_risk_cash": base_risk,
        "registered_episodes": len(schedule),
        "paired_complete_episodes": 0,
        "episodes": episodes,
        "paired": None,
        "random_selected_count": None,
        "seed_commitment": panel["seed_commitment"],
        "control_policy_sha256": panel["policy_sha256"],
        "selection_uses_pnl": False,
        "schedule": schedule,
    }
    if any(row["issues"] for row in episodes):
        return result | {"state": "incomplete"}
    allowed = sum(mode in ("approved", "armed") for _, mode, _ in inputs.values())
    case_ids = {day: digest({"panel": payload["sha256"], "day": day}) for day in inputs}
    selected = seeded_selection(case_ids.values(), panel["seed"], allowed)
    result["random_selected_count"] = len(selected)
    risk = {arm: [] for arm in CONTROLS}
    complete = []
    for slot, row in zip(schedule, episodes, strict=True):
        day = slot["day"]
        task_id, _, closed = inputs[day]
        try:
            session = read_session(sessions / f"session-{day}.sqlite")
        except (OSError, SessionNotReady):
            row["issues"].append("forward_source_changed_during_comparison")
            break
        if digest(session) != row["source_sha256"]:
            row["issues"].append("forward_source_changed_during_comparison")
            break
        opening = next(task for task in session["tasks"] if task["id"] == task_id)
        bars = [Bar(**bar) for bar in session["bars"]]
        manifest = execution_manifest(session)
        packet, original = opening["packet"], opening["envelope"]
        template = control_template(
            packet["brief"], XYZ, packet["deadline"] + MINUTE, packet["execution_context"]
        )
        if "unavailable_reason" in template:
            row["issues"].append(template["unavailable_reason"])
            break
        outcomes = {"primary": closed}
        for arm in CONTROLS:
            raw = template
            if arm == "random_skip" and case_ids[day] not in selected:
                raw = {
                    "snapshot": template["snapshot"],
                    "mode": "no_trade",
                    "refs": [],
                    "expires": template["expires"],
                    "thesis": "Preregistered seeded random control skip.",
                }
            execution = manifest | {"risk_history": risk[arm], "risk_stop": None}
            baseline = run_episode(
                bars,
                execution,
                [{"asof": original["asof"], "delivered": original["delivered"], "script": raw}],
                counterfactual=True,
            )
            summary, outcomes[arm] = arm_outcome(baseline, {}, {}, reviews={})
            row["arms"][arm] = summary
            row["issues"].extend(f"{arm}:{reason}" for reason in summary["issues"])
            if not summary["issues"]:
                risk[arm].extend(_closed_risk(baseline))
        if row["issues"]:
            break
        complete.append(outcomes)
    result["paired_complete_episodes"] = len(complete)
    if len(complete) != len(schedule):
        for row in episodes[len(complete) + 1 :]:
            row["issues"].append("prior_control_risk_unavailable")
        return result | {"state": "incomplete"}
    return result | {"state": "complete", "paired": paired_metrics(complete, base_risk)}


def cross_comparison(study, store, manifest, state, settings, budget, *, now=None):
    """Compare completed sources without pooling episodes or optimizing either policy."""
    from .cli_transport import transport_for
    from .reasoning import effort_for

    forward = forward_comparison(state, settings, budget, now=now)
    historical = comparison(study, store, manifest, require_provider_lineage=True)
    result = {
        "protocol": "ict_forward_historical_comparison_v1",
        "basis": "two_distinct_modeled_paper_sources",
        "forward": forward,
        "historical": historical,
        "historical_minus_forward": None,
    }
    profile = study.profile
    model = settings["model_batch"]
    lineage = historical["provider_lineage"]
    issues = []

    def transport_policy(config):
        spec = transport_for(config)
        return spec.model_dump(exclude={"binary", "codex_home"}) if spec else None

    if (
        profile["profile_sha256"] != forward["release"]["fingerprint"]
        or profile["teaching_sha256"] != hashlib.sha256(settings["teaching"].encode()).hexdigest()
        or profile["model"] != model["model"]
        or profile["protocol"] != model.get("protocol", TOOLS_PROTOCOL)
        or effort_for(profile) != effort_for(model)
        or transport_policy(profile) != transport_policy(model)
    ):
        issues.append("frozen_strategy_or_model_differs")
    configured_limits = {key: model[key] for key in REQUEST_LIMIT_FIELDS if key in model}
    if lineage["state"] == "verified" and any(
        any(limits[key] != value for key, value in configured_limits.items())
        for limits in lineage["request_limits"]
    ):
        issues.append("approved_model_request_limits_differ")
    if (
        manifest.get("engine", "scenario_v1") != settings.get("engine", "scenario_v1")
        or any(
            manifest.get(key) != settings.get(key)
            for key in (
                "brief_profile",
                "cost_model",
                "confirmation_policy",
                "entry_policy",
                "afternoon_replan_policy",
            )
        )
        or Decimal(manifest["max_loss_cash"]) / Decimal(manifest["risk_cash"])
        != Decimal(settings["risk"]["max_loss_cash"]) / forward["base_risk_cash"]
        or RiskLimits(version=profile["profile_sha256"], **settings["risk"].get("risk_limits", {}))
        != RiskLimits(version=profile["profile_sha256"])
        or historical.get("control_policy_sha256", digest(POLICY))
        != forward["control_policy_sha256"]
    ):
        issues.append("frozen_execution_policy_differs")

    def local(value):
        return datetime.fromtimestamp(value / 1000, NY)

    history_days = manifest["days"].values()
    if any(row["until"] >= forward["schedule"][0]["opening"] for row in history_days):
        issues.append("historical_data_overlaps_forward_start")
    if (
        any(
            len(row["decisions"]) != 1
            or local(row["decisions"][0][0]).date() != local(row["decisions"][0][1]).date()
            or local(row["decisions"][0][0]).date() != local(row["flatten"]).date()
            for row in history_days
        )
        or {
            (local(asof).time(), local(row["flatten"]).time(), deadline - asof)
            for row in history_days
            for asof, deadline in row["decisions"]
        }
        != {
            (local(row["opening"]).time(), local(row["flatten"]).time(), row["decision_window_ms"])
            for row in forward["schedule"]
        }
        or any(
            item.get("opening_snapshot_asof") is not None
            and item["opening_snapshot_asof"] // MINUTE != slot["opening"] // MINUTE
            for item, slot in zip(forward["episodes"], forward["schedule"], strict=True)
        )
    ):
        issues.append("preregistered_opportunity_schedule_differs")
    if issues:
        return result | {"state": "incomparable", "issues": issues}
    if (
        forward["state"] != "complete"
        or historical["state"] != "complete"
        or (lineage["state"] != "verified")
    ):
        return result | {
            "state": "incomplete",
            "issues": [
                f"{name}:{report['state']}"
                for name, report in (("forward", forward), ("historical", historical))
                if report["state"] != "complete"
            ]
            + (
                ["historical_provider_lineage_unavailable"]
                if lineage["state"] != "verified"
                else []
            ),
        }
    before, after = historical["paired"], forward["paired"]

    def delta(left, right):
        return left - right if left is not None and right is not None else None

    def closed_differences(left, right):
        return {"historical_count": left["count"], "forward_count": right["count"]} | {
            key: delta(left[key], right[key])
            for key in (
                "mean_gross_r",
                "mean_net_r",
                "win_rate",
                "mean_estimated_entry_cost_r",
                "mean_modeled_fee_and_funding_r",
            )
        }

    differences = {
        f"primary_minus_{arm}_mean_base_r": delta(
            before[f"primary_minus_{arm}_mean_base_r"], after[f"primary_minus_{arm}_mean_base_r"]
        )
        for arm in CONTROLS
    }
    differences["arms"] = {
        arm: closed_differences(before["arms"][arm]["closed"], after["arms"][arm]["closed"])
        for arm in ARMS
    }
    differences["primary_grades"] = {
        grade: closed_differences(
            before["arms"]["primary"]["grades"][grade], after["arms"]["primary"]["grades"][grade]
        )
        for grade in GRADES
    }
    return result | {"state": "complete", "issues": [], "historical_minus_forward": differences}

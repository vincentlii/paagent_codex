"""Isolated mechanical and seeded-selection controls for the same replay engine."""

import hashlib
import json
import secrets
from contextlib import closing

from .playbook_paper import Script
from .research import PRIMARY_REPLAY_CASE
from .runner import canonical, digest, run_episode, validate_frozen_script

POLICY = {
    "protocol": "ict_mechanical_control_v1",
    "setup": "PB-REV-AM",
    "reference": "london",
    "stop_buffer_ticks": 2,
    "reclaim_bars": 6,
    "swing_window_bars": 12,
    "order_bars": 6,
    "grade": "A+",
    "latency": "matched_primary",
    "selection": "exact_count_sha256_rank",
    "meaning": "research control only; mechanically supplied context is not an ICT professional judgment",
}


def mechanical_template(packet):
    """Build the original blind control using its source-neutral geometry."""
    frozen = packet["brief"]
    context = packet.get("private_replay", {}).get("execution_context")
    start = frozen["asof"] + packet["case"]["deadline"] - packet["case"]["asof"] + 60_000
    return control_template(frozen, ("CME:NQ", "CME:ES"), start, context)


def control_template(frozen, markets, start, context):
    """Produce a research control in one source's original time and price domain."""
    primary, paired = markets
    a, b = (frozen["markets"][market] for market in (primary, paired))
    first, other = a["levels"].get("london"), b["levels"].get("london")
    anchors = a["frames"]["15"]
    if context is None or first is None or other is None or not anchors:
        return {"unavailable_reason": "control_needs_complete_london_pair_15m_and_execution_clock"}
    end = context["entry_until"]
    if start >= end:
        return {"unavailable_reason": "control_has_no_future_entry_window"}
    anchor = anchors[-1]["id"]
    scenarios = []
    for direction, side, field, target_field, buffer in (
        ("long", "down", "l", "h", -2),
        ("short", "up", "h", "l", 2),
    ):
        levels = {"ref": first["id"], "field": field}
        pair_level = {"ref": other["id"], "field": field}
        scenarios.append(
            {
                "scenario_id": "BASE_" + direction,
                "setup_ref": "PB-REV-AM",
                "direction": direction,
                "thesis": "Mechanical research control. No discretionary HTF/POI selection or calibrated quality claim.",
                "structure_ref": anchor,
                "process": [
                    {
                        "step": step,
                        "status": "pending" if step in ("smt", "displacement_csd") else "met",
                        "refs": []
                        if step in ("smt", "displacement_csd")
                        else [anchor, first["id"]],
                        "rationale": "Mechanical control supplies fixed context rather than professional selection.",
                    }
                    for step in ("htf_dol", "poi", "toi", "smt", "displacement_csd")
                ],
                "arm_start": start,
                "arm_end": end,
                "trigger": {
                    "pred": "all",
                    "children": [
                        {
                            "pred": "excursion_reclaim",
                            "level": levels,
                            "side": side,
                            "max_bars": 6,
                            "bind": "sweep",
                        },
                        {
                            "pred": "pair_not_beyond",
                            "market": paired,
                            "level": pair_level,
                            "side": side,
                            "during": "sweep",
                        },
                        {
                            "pred": "close_beyond_swing",
                            "swing_from": "sweep",
                            "side": "up" if direction == "long" else "down",
                            "within_bars": 12,
                            "bind": "csd",
                        },
                        {
                            "pred": "gap_formed",
                            "during": "csd",
                            "side": "up" if direction == "long" else "down",
                            "bind": "gap",
                        },
                    ],
                },
                "invalidation": [
                    {"pred": "touched", "level": {"ref": first["id"], "field": target_field}}
                ],
                "order": {
                    "entry": {"variable": "gap", "field": "ce"},
                    "stop": {"variable": "sweep", "field": "extreme", "offset_ticks": buffer},
                    "targets": [
                        {"at": {"ref": first["id"], "field": target_field}, "fraction": "1"}
                    ],
                    "valid_bars": 6,
                },
                "grade": "A+",
            }
        )
    raw = {
        "snapshot": frozen["snapshot"],
        "mode": "armed",
        "thesis": "Frozen mechanical control; not a live trading decision.",
        "refs": [anchor, first["id"], other["id"]],
        "expires": end,
        "scenarios": scenarios,
    }
    validate_frozen_script(Script.model_validate(raw), frozen, primary, frozen["asof"])
    return raw


def seeded_selection(case_ids, seed, count):
    ranked = sorted(
        case_ids, key=lambda case_id: hashlib.sha256((seed + ":" + case_id).encode()).digest()
    )
    return set(ranked[:count])


def control_decisions(cases, templates, selected, attempts, *, random_skip=False):
    """Materialize the same frozen control policy for execution and audit."""
    decisions = []
    for case_id, asof, snapshot in cases:
        raw = templates[case_id]
        if "unavailable_reason" in raw:
            raise ValueError("control template is unavailable")
        if random_skip and case_id not in selected:
            raw = {
                "snapshot": snapshot,
                "mode": "no_trade",
                "thesis": "Preregistered seeded random control skip.",
                "refs": [],
                "expires": raw["expires"],
            }
        decisions.append({"asof": asof, "delivered": attempts[case_id]["delivered"], "script": raw})
    return decisions


class Baselines:
    def __init__(self, study):
        if study.replay_split is None:
            raise ValueError("mechanical controls belong only to the isolated historical study")
        self.study = study

    def register(self, case_ids, *, seed=None):
        if not case_ids or len(set(case_ids)) != len(case_ids):
            raise ValueError("baseline universe must be nonempty and unique")
        with closing(self.study.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT body FROM baseline_panel WHERE id=1").fetchone()
            if previous:
                panel = json.loads(previous[0])
                if (
                    panel["case_ids"] != list(case_ids)
                    or panel["policy_sha256"] != digest(POLICY)
                    or (seed is not None and panel["seed"] != seed)
                ):
                    raise ValueError("baseline universe, seed and policy are immutable")
                return {key: value for key, value in panel.items() if key != "seed"}
            registered = [
                row[0]
                for row in db.execute(
                    f"SELECT id FROM cases WHERE {PRIMARY_REPLAY_CASE} ORDER BY asof"
                )
            ]
            if list(case_ids) != registered:
                raise ValueError(
                    "baseline universe must include every currently registered case in order"
                )
            if (
                db.execute("SELECT 1 FROM records WHERE stage='attempt'").fetchone()
                or db.execute("SELECT 1 FROM replay_model_calls").fetchone()
            ):
                raise ValueError("register controls before the first primary judgment")
            seed = seed or secrets.token_hex(32)
            if len(seed.encode()) < 32:
                raise ValueError("control seed needs at least 32 bytes")
            panel = {
                "cohort": self.study.cohort,
                "case_ids": list(case_ids),
                "policy_sha256": digest(POLICY),
                "seed": seed,
                "seed_commitment": hashlib.sha256(seed.encode()).hexdigest(),
            }
            for case_id in case_ids:
                packet = self.study._packet(db, case_id)
                template = mechanical_template(packet)
                db.execute(
                    "INSERT INTO baseline_templates VALUES (?,?)", (case_id, canonical(template))
                )
            db.execute("INSERT INTO baseline_panel VALUES (1,?)", (canonical(panel),))
            return {key: value for key, value in panel.items() if key != "seed"}

    def selection(self, db):
        stored = db.execute("SELECT body FROM baseline_panel WHERE id=1").fetchone()
        if stored is None:
            raise ValueError("baseline universe is not preregistered")
        panel = json.loads(stored[0])
        if panel["policy_sha256"] != digest(POLICY):
            raise ValueError("mechanical control policy differs from its frozen version")
        if [
            row[0]
            for row in db.execute(f"SELECT id FROM cases WHERE {PRIMARY_REPLAY_CASE} ORDER BY asof")
        ] != panel["case_ids"]:
            raise ValueError("the registered research universe changed after baseline registration")
        allowed = 0
        attempts = {}
        for case_id in panel["case_ids"]:
            row = db.execute(
                "SELECT payload FROM records WHERE case_id=? AND stage='attempt'", (case_id,)
            ).fetchone()
            if row is None or not (attempt := json.loads(row[0]))["eligible_for_review"]:
                raise ValueError(
                    "control selection coverage requires every original primary judgment"
                )
            attempts[case_id] = attempt
            allowed += attempt["raw"]["mode"] in ("armed", "approved")
        return panel, seeded_selection(panel["case_ids"], panel["seed"], allowed), attempts

    def run(self, source):
        if source.study.cohort != self.study.cohort:
            raise ValueError("control source belongs to another research cohort")
        cases = [
            (self.study.case_identity(case), case.asof, case.snapshot)
            for case, _, _ in source._briefs()
        ]
        case_ids = [identity for identity, _, _ in cases]
        source.ready_decisions()
        with closing(self.study.connect(readonly=True)) as db:
            panel, selected, attempts = self.selection(db)
            templates = {
                case_id: json.loads(
                    db.execute(
                        "SELECT body FROM baseline_templates WHERE case_id=?", (case_id,)
                    ).fetchone()[0]
                )
                for case_id in case_ids
            }
        unavailable = [case_id for case_id, raw in templates.items() if "unavailable_reason" in raw]
        if unavailable:
            return {
                "state": "control_data_unavailable",
                "case_ids": unavailable,
                "counted_as_zero": False,
            }
        outputs = {}
        for arm in ("mechanical_all", "random_skip"):
            decisions = control_decisions(
                cases, templates, selected, attempts, random_skip=arm == "random_skip"
            )
            from .paper_risk import prior_replay_history

            history = prior_replay_history(self.study, source.episode, arm=arm)
            outputs[arm] = run_episode(
                source.bars,
                source.config | {"risk_history": history},
                decisions,
                counterfactual=True,
            )
        result = {
            "cohort": self.study.cohort,
            "episode": source.episode,
            "policy": POLICY,
            "seed_commitment": panel["seed_commitment"],
            "universe_count": len(panel["case_ids"]),
            "random_selected_count": len(selected),
            "selection_uses_pnl": False,
            "results": outputs,
        }
        body = canonical(result)
        with closing(self.study.connect()) as db, db:
            previous = db.execute(
                "SELECT body FROM baseline_reports WHERE episode=?", (source.episode,)
            ).fetchone()
            if previous is not None and previous[0] != body:
                raise ValueError("control replay report is immutable")
            db.execute(
                "INSERT OR IGNORE INTO baseline_reports VALUES (?,?)", (source.episode, body)
            )
        return result

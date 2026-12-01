"""Post-session diagnostics preserve first answers and never create a trading policy."""

import json
from contextlib import closing
from copy import deepcopy
from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.playbook_market import MINUTE
from pa_agent.ict_bot.playbook.research import Assessment
from tests.unit.test_ict_scenarios import diagnostic_inputs, scenario_inputs


def registered_scenarios(
    tmp_path,
    *,
    complete=True,
    needs_confirmation=False,
    needs_management=False,
    expensive=False,
    invalid_geometry=False,
    compact=False,
):
    study, _, source, primary, _, _, _ = diagnostic_inputs(
        tmp_path, complete_path=complete, confirmation=compact
    )
    packet = study.packet(primary)
    original = scenario_inputs()[3]["script"]
    scene = original["scenarios"][0]
    start = source.cutoffs[0][0] - 45 * MINUTE
    blind = source.config["blind"]
    base = blind["clock_origin"]
    anchor = packet["brief"]["markets"]["CME:NQ"]["frames"]["15"][-1]["id"]

    def price(value, market):
        return str(
            Decimal(value) * Decimal(blind["price_scales"][market])
            + Decimal(blind["price_offsets"][market])
        )

    scene |= {
        "structure_ref": anchor,
        "arm_start": start + scene["arm_start"] - base,
        "arm_end": start + scene["arm_end"] - base,
    }
    for process in scene["process"]:
        if process["refs"]:
            process["refs"] = [anchor]
    scene["trigger"]["children"][0]["level"]["value"] = price(100, "CME:NQ")
    scene["trigger"]["children"][1] |= {
        "market": "CME:ES",
        "level": {"value": price(100, "CME:ES")},
    }
    scene["order"]["targets"][0]["at"]["value"] = price(140, "CME:NQ")
    other = deepcopy(scene)
    other["scenario_id"] = "second_original_scenario"
    other["confirm_by_llm"] = needs_confirmation
    if needs_management:
        other["management"] = [
            {"when": "time", "at": start + 73 * MINUTE - base, "action": "review"}
        ]
    if expensive:
        other["order"]["stop"] = {"value": price(105, "CME:NQ")}
    if invalid_geometry:
        other["order"]["stop"] = {"value": price(107, "CME:NQ")}
    raw = original | {
        "snapshot": packet["brief"]["snapshot"],
        "refs": [anchor],
        "expires": start + original["expires"] - base,
        "scenarios": [scene, other],
    }
    study.record_attempt(primary, delivered=source.cutoffs[0][0] + 1, raw=raw)
    study.review(
        primary,
        Assessment(
            evidence="supported",
            application="sound",
            revision="not_applicable",
            rationale="engineering process assessment before outcomes",
        ),
    )
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    return study, source, primary, manifest


@pytest.mark.parametrize(
    "variant",
    [
        "deterministic",
        "confirmation",
        "management",
        "cost_gate",
        "geometry",
    ],
)
def test_untriggered_scenario_replay_uses_original_rules_and_is_readonly(tmp_path, variant):
    from pa_agent.ict_bot.playbook.postmortem import historical_postmortem

    study, source, primary, manifest = registered_scenarios(
        tmp_path,
        needs_confirmation=variant == "confirmation",
        needs_management=variant == "management",
        expensive=variant == "cost_gate",
        invalid_geometry=variant == "geometry",
    )
    store = tmp_path / "cme.sqlite"
    with pytest.raises(ValueError, match="published"):
        historical_postmortem(study, store, manifest, source.episode)
    original = source.run()
    before = {path: path.read_bytes() for path in (study.path, store)}
    result = historical_postmortem(study, store, manifest, source.episode)
    assert all(path.read_bytes() == contents for path, contents in before.items())
    assert result["primary_report_sha256"]
    assert result["state"] == "complete" and result["decision_authority"] == "hypotheses_only"
    assert len(result["scenarios"]) == 2
    first, second = result["scenarios"]
    assert first["state"] == "already_triggered" and first["counterfactual"] is None
    assert second["actual_triggered"] is False
    replay = second["counterfactual"]
    if variant in ("confirmation", "management"):
        assert replay["state"] == "judgment_required"
        assert replay["closed_diagnostic"] is None
        assert any(row["event"] == variant + "_required" for row in replay["events"])
    elif variant in ("cost_gate", "geometry"):
        assert replay["state"] == "rejected_by_unchanged_gate"
        assert replay["closed_diagnostic"] is None
        reason = "cost_over_0.1R" if variant == "cost_gate" else "bound_order_geometry_or_reference"
        assert any(row.get("reason") == reason for row in replay["events"])
    else:
        assert replay["state"] == "closed_diagnostic"
        assert (
            replay["closed_diagnostic"]["modeled_net_r"]
            == original["result"]["paper"][0]["modeled_net_r"]
        )
        assert replay["activations"][0]["script"]["stop"] == Decimal(89)
    with closing(study.connect(readonly=True)) as db:
        current = study._packet(db, primary)
    assert "counterfactual" not in study.model_packet(current)
    if variant == "deterministic":
        from tests.unit.test_ict_releases import approve, initial

        queue, profile, parent = initial(tmp_path / "release-root")
        evidence = queue.capture_postmortem(study.path, store, manifest, source.episode)
        assert queue.capture_postmortem(study.path, store, manifest, source.episode) == evidence
        hypothesis = queue.enqueue(
            {
                "parent": parent["release_id"],
                "title": "engineering hypothesis",
                "observation": "original competing scenario was not executed",
                "proposed_change": "evaluate this competition in a separate validation cohort",
                "falsifier": "the reserved validation does not support this change",
                "evidence": [evidence],
            }
        )
        candidate = queue.candidate(
            profile | {"teaching": "engineering proposed revision"},
            parent=parent["release_id"],
            hypotheses=[hypothesis],
            evidence=[evidence],
        )
        with pytest.raises(ValueError, match="out-of-sample"):
            queue.publish(approve(candidate))
        assert queue.require(profile).release_id == parent["release_id"]


def test_postmortem_missing_minutes_does_not_manufacture_a_missed_profit(tmp_path):
    from pa_agent.ict_bot.playbook.postmortem import historical_postmortem

    study, source, _, manifest = registered_scenarios(tmp_path, complete=False)
    source.run()
    result = historical_postmortem(study, tmp_path / "cme.sqlite", manifest, source.episode)
    assert result["state"] == "source_incomplete"
    assert result["scenarios"] == []
    assert (
        result["coverage"]["CME:NQ"]["known_by_report"] < result["coverage"]["CME:NQ"]["expected"]
    )


def test_postmortem_rejects_changed_outcome_without_repairing_the_original(tmp_path):
    from pa_agent.ict_bot.playbook.postmortem import historical_postmortem

    study, source, _, manifest = registered_scenarios(tmp_path)
    source.run()
    with closing(study.connect()) as db, db:
        db.execute(
            """UPDATE replay_reports
               SET payload=json_set(payload,'$.result.paper[0].modeled_net_r','999')
               WHERE episode=?""",
            (source.episode,),
        )
    original = study.path.read_bytes()
    with pytest.raises(ValueError, match="does not reproduce"):
        historical_postmortem(study, tmp_path / "cme.sqlite", manifest, source.episode)
    assert study.path.read_bytes() == original

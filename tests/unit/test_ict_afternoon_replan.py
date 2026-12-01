"""An afternoon answer can replace untriggered hypotheses only."""

from dataclasses import replace
from datetime import date

import pytest

from pa_agent.ict_bot.playbook.execution_service import EntryWithdrawalSource
from pa_agent.ict_bot.playbook.host import Host
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, ny_at
from pa_agent.ict_bot.playbook.playbook_paper import Quote
from pa_agent.ict_bot.playbook.runner import brief, episode_identity
from tests.unit.test_ict_scenarios import scenario_inputs


def test_afternoon_policy_uses_verified_local_schedule_and_skips_early_close():
    from pa_agent.ict_bot.playbook.calendar import observed_xyz_calendar
    from pa_agent.ict_bot.playbook.supervisor import session_settings

    settings = {
        "calendar": observed_xyz_calendar(),
        "risk": {"risk_cash": "50", "max_loss_cash": "100"},
        "cost_policy": None,
        "afternoon_replan_policy": "ny_1315_v1",
    }
    for day in (date(2026, 3, 6), date(2026, 3, 9)):
        manifest, _ = session_settings(settings, day.isoformat())
        assert manifest["afternoon_replan"] == ny_at(day, 13, 15)
    half_day, _ = session_settings(settings, "2026-11-27")
    assert "afternoon_replan" not in half_day


def test_observation_without_an_opening_reply_can_still_freeze_afternoon_context(tmp_path):
    afternoon = ny_at(date(2026, 11, 10), 13, 15)
    start = afternoon - 60 * MINUTE
    rows, config, _, _ = scenario_inputs()
    bars = [
        replace(bar, start=start + bar.start, end=start + bar.end, known=start + bar.known)
        for bar in rows
    ]
    host = Host(
        tmp_path / "public.sqlite",
        {
            "markets": list(XYZ),
            "engine": "scenario_v1",
            "sessions": [[start, start + 120 * MINUTE]],
            "flatten": start + 100 * MINUTE,
            "afternoon_replan": afternoon,
            "risk_cash": config["risk_cash"],
            "max_loss_cash": config["max_loss_cash"],
        },
        opening=start + 45 * MINUTE,
        teaching="complete fixture",
        max_tasks=3,
    )
    host.ingest([bar for bar in bars if bar.known <= afternoon], None, now=afternoon)
    host.step(start + 45 * MINUTE)
    host.step(afternoon)
    _, packet = host.claim(now=afternoon + 1)
    assert packet["wake"] == "afternoon_replan"
    assert packet["replan_history"] == []


@pytest.mark.parametrize(
    "mode", ["cancel", "replace", "morning_triggers", "execution_block", "disabled"]
)
def test_afternoon_replan_uses_causal_status_and_leaves_submitted_plans_protected(tmp_path, mode):
    day = date(2026, 11, 10)
    afternoon = ny_at(day, 13, 15)
    start = afternoon - 60 * MINUTE
    opening = start + 45 * MINUTE
    rows, config, _, answer = scenario_inputs()
    bars = [
        replace(bar, start=start + bar.start, end=start + bar.end, known=start + bar.known)
        for bar in rows
    ]
    manifest = {
        "markets": list(XYZ),
        "engine": "scenario_v1",
        "sessions": [[start, start + 120 * MINUTE]],
        "flatten": start + 100 * MINUTE,
        "risk_cash": config["risk_cash"],
        "max_loss_cash": config["max_loss_cash"],
    }
    if mode != "disabled":
        manifest |= {"afternoon_replan": afternoon}
    path = tmp_path / f"session-{day.isoformat()}.sqlite"
    host = Host(path, manifest, opening=opening, teaching="complete fixture", max_tasks=3)
    quote = Quote.model_validate(
        config["quotes"][0] | {"known": opening, "expires": manifest["flatten"]}
    )
    host.ingest([bar for bar in bars if bar.known <= opening], quote, now=opening)
    host.step(opening)
    morning_task, packet = host.claim(now=opening + 1)
    snap = packet["brief"]
    anchor = snap["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    script = answer["script"]
    scenario = script["scenarios"][0]
    scenario.update(
        arm_start=start + scenario["arm_start"],
        arm_end=start + scenario["arm_end"],
        structure_ref=anchor,
    )
    for step in scenario["process"]:
        if step["refs"]:
            step["refs"] = [anchor]
    script.update(snapshot=snap["snapshot"], expires=start + script["expires"], refs=[anchor])
    host.receive(morning_task, delivered=opening + 2, raw=script)
    freeze = afternoon
    if mode == "morning_triggers":
        # The call starts in the 13:15 window before the next trigger is known.
        freeze += 3 * MINUTE + 1_000
    host.ingest([bar for bar in bars if bar.known <= freeze], None, now=freeze)
    assert host.step(freeze)["armed"] == ["AF10_fixture"]
    claim = host.claim(now=freeze + 1)
    if mode == "disabled":
        assert claim is None
        return
    task, packet = claim
    assert packet["wake"] == "afternoon_replan"
    assert packet["brief"]["asof"] == freeze
    assert packet["replan_context"] == {"armed": ["AF10_fixture"], "paper_statuses": []}
    assert packet["replan_history"][0]["decision"]["scenarios"][0]["scenario_id"] == "AF10_fixture"
    assert (
        packet["brief"]["snapshot"]
        == brief(bars, XYZ, freeze, manifest["sessions"], episode_identity(manifest))["snapshot"]
    )
    delivery = freeze + 2
    if mode == "morning_triggers":
        delivery = afternoon + 5 * MINUTE + 1
        host.ingest([bar for bar in bars if bar.known <= delivery], None, now=delivery)
        assert host.step(delivery - 1)["paper"][0]["status"] == "pending"
    raw = {
        "mode": "no_trade",
        "snapshot": packet["brief"]["snapshot"],
        "thesis": "Afternoon evidence invalidates the original hypothesis",
        "expires": delivery + MINUTE,
        "refs": [],
    }
    if mode == "replace":
        anchor = packet["brief"]["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
        scenario.update(
            scenario_id="AF10_reassessed", structure_ref=anchor, arm_start=delivery + MINUTE
        )
        for step in scenario["process"]:
            if step["refs"]:
                step["refs"] = [anchor]
        raw = script | {"snapshot": raw["snapshot"], "refs": [anchor]}
    host.receive(
        task,
        delivered=delivery,
        raw=raw,
        admission_failure="fresh_cost_inputs_unavailable" if mode == "execution_block" else None,
    )
    result = host.step(delivery)
    assert host.claim(now=delivery) is None
    if mode == "cancel":
        assert result["armed"] == []
        assert result["events"][-1]["event"] == "afternoon_replan"
        assert result["events"][-1]["mode"] == "no_trade"
        assert (
            EntryWithdrawalSource(tmp_path, {}).withdrawal(
                morning_task, manifest["flatten"], delivery
            )
            is None
        )
    elif mode == "replace":
        assert result["armed"] == ["AF10_reassessed"]
        assert result["events"][-1]["event"] == "scenario_armed"
    elif mode == "morning_triggers":
        assert result["paper"][0]["status"] == "pending"
        assert result["events"][-1]["reason"] == "afternoon_replan_state_changed"
        from pa_agent.ict_bot.playbook.execution_service import ForwardReceiptSource

        activation = ForwardReceiptSource.conditional_receipt(
            path, morning_task, snap, manifest, delivery
        )
        assert activation is not None and activation[0].mode == "approved"
    else:
        assert result["armed"] == ["AF10_fixture"]


def test_afternoon_history_retains_an_invalid_original_answer_and_its_disposition(
    tmp_path, monkeypatch
):
    import json
    import sqlite3
    from copy import deepcopy

    receive = Host.receive
    first = []

    def invalid_morning(self, task, **kwargs):
        raw = kwargs.get("raw")
        if raw and raw["mode"] == "armed":
            raw = deepcopy(raw) | {"snapshot": "f" * 64}
            first.append(raw)
            kwargs["raw"] = raw
        return receive(self, task, **kwargs)

    monkeypatch.setattr(Host, "receive", invalid_morning)
    with pytest.raises(AssertionError):
        test_afternoon_replan_uses_causal_status_and_leaves_submitted_plans_protected(
            tmp_path, "cancel"
        )
    with sqlite3.connect(tmp_path / "session-2026-11-10.sqlite") as db:
        packet = json.loads(
            db.execute("SELECT packet FROM tasks WHERE wake='afternoon_replan'").fetchone()[0]
        )
    history = packet["replan_history"][0]
    assert history["decision"] == first[0]
    assert history["status"] == "invalid_decision"
    assert history["failure"] == "invalid_decision"

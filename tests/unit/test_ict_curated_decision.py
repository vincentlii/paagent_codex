"""Current teaching decisions bind each argument without programming ICT judgments."""

import copy

import pytest

from tests.unit.test_ict_curated_session import make_gateway
from tests.unit.test_ict_curated_session import (
    teaching as teaching,  # noqa: PLC0414 -- pytest fixture export
)


def prepared(tmp_path, teaching, *, simulation=None, scheduling_context=None, market_context=None):
    from pa_agent.ict_bot.paging import page_value
    from tests.unit.test_ict_snapshot import NOW

    gateway = make_gateway(
        tmp_path,
        teaching,
        context_delivery="scoped_context_v1",
        decision_protocol="ict_decision_draft_v2",
        simulation=simulation,
        scheduling_context=scheduling_context,
        packet_kwargs={
            "entry_hard_expiry_ms": NOW + 3600000,
            **({"market_context": market_context} if market_context is not None else {}),
        },
    )
    for row in gateway.manifest()["resources"]:
        if row["mandatory"]:
            for i in range(row["pages"]):
                gateway.resource_pages(row["id"], i, 1)
    for i in range(page_value(gateway._teaching("unit", "AF01-K01"), 0)["page_count"]):
        gateway.teaching_pages("unit", "AF01-K01", i, 1)
    packet = gateway.job["resources"][0]["content"]
    refs = {
        "fact_ids": [packet["facts"][0]["fact_id"]],
        "knowledge_ids": ["AF01-K01"],
        "experience_ids": [],
        "claim_ids": [],
        "catalog_ids": [],
        "source_case_ids": [],
        "condition_ids": [],
    }
    draft = {
        "schema_version": "ict_decision_draft_v2",
        "job_id": gateway.job["job_id"],
        "packet_digest": gateway.job["packet_digest"],
        "knowledge_manifest_sha256": gateway.job["knowledge_manifest_sha256"],
        "catalog_sha256": gateway.job["catalog_sha256"],
        "action": "wait",
        "analysis": {
            "background": "当前仅有局部观察。",
            "primary_path": "原方向可能延续。",
            "alternative_path": "后续可能反转。",
            "wait_for": "等待较完整背景和位置依据。",
            "invalidation": "当前路径依赖背景,不能仅凭越界命名反转。",
            "context_memo": "本次观点不是下一次事实。",
        },
        "references": refs,
        "handoff": {
            "trading_scale": "局部5m观察,HTF推断不足。",
            "anchors": [
                {
                    "id": "a1",
                    "purpose": "structure",
                    "fact_id": refs["fact_ids"][0],
                    "field": "low",
                    "interpretation": "仅为当前棒低点,未确认结构意义。",
                }
            ],
            "reasoning_points": [
                {
                    "id": "p1",
                    "role": "primary",
                    "statement": "不能把局部越界直接命名为反转。",
                    "references": copy.deepcopy(refs),
                }
            ],
            "unmet_conditions": ["较大周期与位置依据不足。"],
            "missing_information": ["无同步配对依据。"],
            "risk": "当前不提出入场;费用未知。",
            "management_rationale": "空仓无管理动作。",
            "next_observation": "观察新的背景或指定事实。",
            "review_by_ms": packet["cutoff_ms"] + 3600000,
        },
        "entry_plan": None,
        "management": None,
        "watch_plan": [],
    }
    return gateway, draft, packet["frozen_at_ms"] + 1000


def test_argument_links_and_factual_anchors_preserve_model_draft(tmp_path, teaching):
    from pa_agent.ict_bot.curated_decision import validate_curated_decision

    gateway, draft, delivered = prepared(tmp_path, teaching)
    original = copy.deepcopy(draft)
    result = validate_curated_decision(draft, gateway=gateway, delivered_at_ms=delivered)
    value = result.to_dict()
    assert value["schema_version"] == "ict_validated_decision_v2"
    assert value["draft"] == original == draft
    assert (
        value["resolved_anchors"][0]["price"]
        == gateway.job["resources"][0]["content"]["facts"][0]["low"]
    )
    assert value["professional_judgment_verified"] is False
    assert value["source_cutoff_ms"] == gateway.job["resources"][0]["content"]["cutoff_ms"]
    assert result.plan is None and result.command is None


@pytest.mark.parametrize("failure", ["unread", "unlinked", "future_anchor", "expired_review"])
def test_new_handoff_rejects_only_scope_identity_and_time_errors(tmp_path, teaching, failure):
    from pa_agent.ict_bot.curated_decision import validate_curated_decision

    gateway, draft, delivered = prepared(tmp_path, teaching)
    if failure == "unread":
        draft["references"]["knowledge_ids"].append("AF01-K02")
    elif failure == "unlinked":
        draft["handoff"]["reasoning_points"][0]["references"]["knowledge_ids"] = ["AF01-K02"]
    elif failure == "future_anchor":
        draft["handoff"]["anchors"][0]["fact_id"] = "future-fact"
    else:
        draft["handoff"]["review_by_ms"] = delivered
    with pytest.raises(ValueError):
        validate_curated_decision(draft, gateway=gateway, delivered_at_ms=delivered)


def test_new_runner_is_explicit_no_chart_and_preserves_usage_and_single_attempt(tmp_path, teaching):
    import json
    import subprocess
    from pathlib import Path

    from pa_agent.ict_bot import runtime
    from pa_agent.ict_bot.curated_session import CURATED, CuratedGateway
    from pa_agent.ict_bot.paging import page_value

    gateway, draft, delivered = prepared(tmp_path, teaching)
    config = runtime.RunnerConfig(
        tmp_path / "home",
        tmp_path / "runs",
        timeout_seconds=120,
        knowledge_delivery=CURATED,
        evidence_transport="direct_mcp_batches_v1",
    )

    def process(command, **kwargs):
        assert "pa_agent.ict_bot.curated_session" in " ".join(command)
        assert "get_fact_pages" in " ".join(command)
        assert "get_image" not in " ".join(command)
        workspace = Path(kwargs["cwd"])
        actual = CuratedGateway(gateway.job, audit_path=workspace / "audit.json")
        for row in actual.manifest()["resources"]:
            if row["mandatory"]:
                for i in range(row["pages"]):
                    actual.resource_pages(row["id"], i, 1)
        for i in range(page_value(actual._teaching("unit", "AF01-K01"), 0)["page_count"]):
            actual.teaching_pages("unit", "AF01-K01", i, 1)
        (workspace / "output.json").write_text(json.dumps({"result": draft}), encoding="utf8")
        return subprocess.CompletedProcess(
            command,
            0,
            json.dumps(
                {"type": "turn.completed", "usage": {"input_tokens": 100, "output_tokens": 30}}
            ),
            "",
        )

    response = runtime.run_codex(
        gateway.job, config, process_runner=process, now_ms=lambda: delivered
    )
    assert response["status"] == "completed"
    assert response["usage"]["total_tokens"] == 130
    assert response["cost"] is None and response["draft"] == draft
    assert "AF01-K01" in response["read_unit_ids"]
    with pytest.raises(ValueError, match="exists"):
        runtime.run_codex(gateway.job, config, process_runner=process, now_ms=lambda: delivered)


def test_curated_orders_bind_both_frozen_and_current_local_state(tmp_path, teaching):
    from decimal import Decimal

    from pa_agent.ict_bot.curated_decision import validate_curated_decision
    from pa_agent.ict_bot.simulation import Plan, Simulation
    from tests.unit.test_ict_snapshot import NOW

    frozen = Simulation(
        Plan(
            "p1",
            "US100-USDT-SWAP",
            "buy",
            Decimal(100),
            Decimal(95),
            Decimal(110),
            NOW - 60000,
            NOW + 1800000,
        )
    ).to_dict()
    gateway, draft, delivered = prepared(tmp_path, teaching, simulation=frozen)
    draft["action"] = "propose_entry"
    draft["entry_plan"] = {
        "side": "buy",
        "order_type": "limit",
        "entry": "100",
        "stop": "95",
        "target": "110",
        "expires_ms": NOW + 1200000,
        "reason": "结构依据由模型说明。",
    }
    with pytest.raises(ValueError, match="frozen"):
        validate_curated_decision(
            draft, gateway=gateway, delivered_at_ms=delivered, simulation=None
        )
    draft["action"] = "manage"
    draft["entry_plan"] = None
    draft["management"] = {
        "plan_id": "p2",
        "expected_revision": 0,
        "action": "cancel",
        "fraction": None,
        "new_stop": None,
        "reason": "新背景不再支持原计划。",
    }
    current = copy.deepcopy(frozen)
    current["plan"]["id"] = "p2"
    with pytest.raises(ValueError, match="frozen"):
        validate_curated_decision(
            draft, gateway=gateway, delivered_at_ms=delivered, simulation=current
        )
    draft["management"]["plan_id"] = "p1"
    accepted = validate_curated_decision(
        draft, gateway=gateway, delivered_at_ms=delivered, simulation=frozen
    )
    assert accepted.command.plan_id == "p1"
    with pytest.raises(ValueError, match="current"):
        validate_curated_decision(draft, gateway=gateway, delivered_at_ms=delivered)


def test_management_allocation_cannot_be_borrowed_for_entry(tmp_path, teaching):
    from dataclasses import asdict

    from pa_agent.ict_bot.curated_decision import validate_curated_decision
    from pa_agent.ict_bot.managed_wake import ManagedWakePolicy
    from tests.unit.test_ict_snapshot import NOW

    allocation = {
        "protocol": "ict_managed_wake_v1",
        "policy": asdict(ManagedWakePolicy()),
        "budget_kind": "management",
        "entry_allowed": False,
    }
    gateway, draft, delivered = prepared(tmp_path, teaching, scheduling_context=allocation)
    draft["action"] = "propose_entry"
    draft["entry_plan"] = {
        "side": "buy",
        "order_type": "limit",
        "entry": "100",
        "stop": "95",
        "target": "110",
        "expires_ms": NOW + 1200000,
        "reason": "本地结构说明。",
    }
    with pytest.raises(ValueError, match="management allocation"):
        validate_curated_decision(
            draft, gateway=gateway, delivered_at_ms=delivered, simulation=None
        )


@pytest.mark.parametrize("entry,eligible", [("100.0", True), ("100.05", False)])
def test_paper_route_uses_exact_tick_without_editing_model_plan(
    tmp_path, teaching, entry, eligible
):
    from pa_agent.ict_bot.curated_decision import validate_curated_decision
    from tests.unit.test_ict_market_context import context
    from tests.unit.test_ict_snapshot import NOW

    gateway, draft, delivered = prepared(tmp_path, teaching, market_context=context())
    draft["action"] = "propose_entry"
    draft["entry_plan"] = {
        "side": "buy",
        "order_type": "limit",
        "entry": entry,
        "stop": "95",
        "target": "110",
        "expires_ms": NOW + 1200000,
        "reason": "结构与位置由模型选择。",
    }
    original = copy.deepcopy(draft)
    result = validate_curated_decision(
        draft, gateway=gateway, delivered_at_ms=delivered, simulation=None
    )
    assert result.to_dict()["draft"] == original
    disposition = result.to_dict()["execution_disposition"]
    assert disposition["eligible"] is eligible
    assert disposition["route"] == "local_paper_v1" and disposition["net_reward_risk"] is None
    assert (result.plan is not None) is eligible
    if not eligible:
        assert disposition["reason"] == "price_off_frozen_tick_grid"
    from pa_agent.ict_bot.service import Journal

    journal = Journal(tmp_path / "paper-journal.json")
    journal.apply(draft["job_id"], result)
    journal.apply(draft["job_id"], result)
    assert (journal.state() is not None) is eligible
    assert journal.data["applied_jobs"] == [draft["job_id"]]
    assert journal.data["last_decision"]["draft"] == original
    resumed = Journal(tmp_path / "paper-journal.json")
    resumed.apply(draft["job_id"], result)
    assert (resumed.state() is not None) is eligible
    assert len(resumed.data["plans"]) == int(eligible)


def test_refused_paper_amendment_keeps_existing_plan_protection_and_intent(tmp_path, teaching):
    from decimal import Decimal

    from pa_agent.ict_bot.curated_decision import validate_curated_decision
    from pa_agent.ict_bot.simulation import Plan, Simulation
    from tests.unit.test_ict_market_context import context
    from tests.unit.test_ict_snapshot import NOW, candle

    sim = Simulation(
        Plan(
            "prior",
            "US100-USDT-SWAP",
            "buy",
            Decimal(100),
            Decimal(95),
            Decimal(110),
            NOW - 180000,
            NOW + 1800000,
        )
    )
    sim.advance(
        candle(minutes=1, open_ms=NOW - 120000, close_ms=NOW - 60000, known_at_ms=NOW - 60000)
    )
    state = sim.to_dict()
    gateway, draft, delivered = prepared(
        tmp_path, teaching, simulation=state, market_context=context()
    )
    draft["action"] = "manage"
    draft["management"] = {
        "plan_id": "prior",
        "expected_revision": state["revision"],
        "action": "amend_stop",
        "fraction": None,
        "new_stop": "95.05",
        "reason": "模型提出保护更新,原价仍须符合网格。",
    }
    result = validate_curated_decision(
        draft, gateway=gateway, delivered_at_ms=delivered, simulation=state
    )
    assert result.command is None and result.plan is None
    assert result.to_dict()["draft"]["management"]["new_stop"] == "95.05"
    assert result.to_dict()["execution_disposition"]["eligible"] is False
    assert sim.to_dict()["effective_stop"] == "95" and sim.to_dict()["status"] == "open"

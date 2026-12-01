"""Validate ICT draft identity, references and local-simulation mathematics.

Professional explanations remain model opinions. Passing this validator proves
neither source-faithful reasoning nor trading quality. No model or broker is
called here, and returned plans are exclusively for the local simulator.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from pa_agent.ict_bot.simulation import Command, Plan, next_minute
from pa_agent.ict_bot.snapshot import PricePacket
from pa_agent.ict_bot.wake import Watch, _integer

Text = Annotated[str, Field(min_length=1, max_length=8000)]
Identity = Annotated[str, Field(min_length=1, max_length=160)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Number = Annotated[str, Field(pattern=r"^(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$", max_length=48)]
Refs = Annotated[list[Identity], Field(max_length=128)]
Time = Annotated[int, Field(ge=0)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Analysis(Contract):
    background: Text
    primary_path: Text
    alternative_path: Text
    wait_for: Text | None
    invalidation: Text
    context_memo: Text


class References(Contract):
    fact_ids: Refs
    knowledge_ids: Refs
    experience_ids: Refs
    claim_ids: Refs
    catalog_ids: Refs
    source_case_ids: Refs = Field(default_factory=list)


class Entry(Contract):
    side: Literal["buy", "sell"]
    order_type: Literal["limit"]
    entry: Number
    stop: Number
    target: Number
    expires_ms: Time
    reason: Text


class Management(Contract):
    plan_id: Identity
    expected_revision: Annotated[int, Field(ge=0)]
    action: Literal["hold", "cancel", "exit", "reduce", "amend_stop"]
    fraction: Number | None
    new_stop: Number | None
    reason: Text


class ObservationWatch(Contract):
    id: Identity
    kind: Literal["zone_touch", "close_cross_above", "close_cross_below", "time_due"]
    symbol: Literal["US100-USDT-SWAP"]
    expires_ms: Time
    lower: Number | None
    upper: Number | None
    level: Number | None
    due_ms: Time | None
    reason: Text


class DecisionDraft(Contract):
    schema_version: Literal["ict_decision_draft_v1"]
    job_id: Identity
    packet_digest: Digest
    knowledge_manifest_sha256: Digest
    catalog_sha256: Digest
    action: Literal["wait", "propose_entry", "manage", "abstain"]
    analysis: Analysis
    references: References
    entry_plan: Entry | None
    management: Management | None
    watch_plan: Annotated[list[ObservationWatch], Field(max_length=16)]


@dataclass(frozen=True)
class ValidatedDecision:
    canonical_json: str
    watches: tuple[Watch, ...]
    plan: Plan | None
    command: Command | None

    @property
    def digest(self):
        return hashlib.sha256(self.canonical_json.encode()).hexdigest()

    def to_dict(self):
        return json.loads(self.canonical_json)


def _decimal(value):
    return None if value is None else Decimal(value)


def _number(value):
    return format(value.normalize(), "f")


def _check_references(
    draft, packet, knowledge, read_unit_ids, read_claim_ids, read_case_ids, knowledge_delivery
):
    reading = knowledge["knowledge"]
    catalog = knowledge["catalog"]
    from pa_agent.ict_bot.delivery import LAYERED

    if knowledge_delivery == LAYERED:
        bank = knowledge["reference_knowledge"]
        reading = {
            "effective_units": [],
            "full_concepts": bank["full_concepts"],
            "full_experiences": bank["full_experiences"],
            "claim_boundaries": bank["claim_boundaries"],
        }
    allowed = {
        "fact_ids": {r["fact_id"] for r in packet["facts"]},
        "knowledge_ids": {
            r["id"] for key in ("effective_units", "full_concepts") for r in reading[key]
        },
        "experience_ids": {r["id"] for r in reading["full_experiences"]},
        "claim_ids": {r["id"] for r in reading["claim_boundaries"]},
        "catalog_ids": {
            r["id"] for key in ("models", "scenarios", "management_actions") for r in catalog[key]
        },
        "source_case_ids": set(),
    }
    reference_units = {
        row["id"] for row in knowledge.get("reference_knowledge", {}).get("effective_units", [])
    }
    if not set(read_unit_ids) <= reference_units:
        raise ValueError("read receipt contains unknown source references")
    allowed["knowledge_ids"].update(read_unit_ids)
    bank = knowledge.get("reference_knowledge", {})
    for field, supplied, rows in (
        ("claim_ids", read_claim_ids, bank.get("claim_boundaries", [])),
        ("source_case_ids", read_case_ids, bank.get("full_cases", [])),
    ):
        if not set(supplied) <= {row["id"] for row in rows}:
            raise ValueError("read receipt contains unknown source references")
        allowed[field].update(supplied)
    for group, refs in draft.references.model_dump().items():
        if len(refs) != len(set(refs)) or not set(refs) <= allowed[group]:
            raise ValueError(f"unknown or duplicate delivered reference: {group}")
    if draft.action != "abstain" and (
        not draft.references.fact_ids or not draft.references.knowledge_ids
    ):
        raise ValueError("a reasoned decision requires fact and knowledge references")


def validate_decision(
    payload,
    *,
    job_id: str,
    packet: PricePacket,
    knowledge: dict,
    delivered_at_ms: int,
    simulation: dict | None = None,
    read_unit_ids=(),
    read_claim_ids=(),
    read_case_ids=(),
    knowledge_delivery="full_research_v1",
) -> ValidatedDecision:
    """Bind a response to its frozen inputs and actual Host delivery time.

    ``simulation`` is the Host's current local simulator state, never a model
    field. The caller must persist this receipt before installing its watches
    or queuing commands, and recheck state at dispatch. This function does not
    install, persist or execute anything.
    """
    _integer(delivered_at_ms, "delivery time")
    draft = DecisionDraft.model_validate(payload)
    price = packet.to_dict()
    if (
        draft.job_id != job_id
        or draft.packet_digest != packet.digest
        or draft.knowledge_manifest_sha256 != price["knowledge_digest"]
        or draft.knowledge_manifest_sha256 != knowledge["knowledge"]["manifest_sha256"]
        or draft.catalog_sha256 != knowledge["catalog_sha256"]
    ):
        raise ValueError("ICT decision identity differs from the frozen resources")
    if not price["data_ready"]:
        raise ValueError("unavailable price input cannot become a model decision")
    if delivered_at_ms < price["frozen_at_ms"]:
        raise ValueError("response delivery precedes frozen input")
    if delivered_at_ms >= price["expires_ms"]:
        raise ValueError("expired response cannot be rebased to a new cutoff")
    _check_references(
        draft, price, knowledge, read_unit_ids, read_claim_ids, read_case_ids, knowledge_delivery
    )
    return _materialize_decision(draft, price, delivered_at_ms, simulation)


def _materialize_decision(
    draft, price, delivered_at_ms, simulation, *, validated_schema="ict_validated_decision_v1"
):
    """Single local order/watch materializer after the caller validates its protocol."""
    job_id = draft.job_id
    if (draft.entry_plan is not None) != (draft.action == "propose_entry") or (
        (draft.management is not None) != (draft.action == "manage")
    ):
        raise ValueError("action and plan/management payload disagree")
    if draft.action == "wait" and draft.analysis.wait_for is None:
        raise ValueError("wait action requires an explicit wait condition")

    watches = []
    if len({row.id for row in draft.watch_plan}) != len(draft.watch_plan):
        raise ValueError("duplicate watch identity")
    for row in draft.watch_plan:
        watches.append(
            Watch(
                id=f"{job_id}:{row.id}",
                kind=row.kind,
                symbol=row.symbol,
                available_ms=delivered_at_ms,
                expires_ms=row.expires_ms,
                lower=_decimal(row.lower),
                upper=_decimal(row.upper),
                level=_decimal(row.level),
                due_ms=row.due_ms,
            )
        )

    plan, command, math = None, None, None
    if draft.entry_plan is not None:
        if simulation is not None and simulation.get("status") not in (
            "closed",
            "expired",
            "cancelled",
        ):
            raise ValueError("an active or uncertain local plan already exists")
        row = draft.entry_plan
        if (
            price.get("entry_hard_expiry_ms") is None
            or row.expires_ms > price["entry_hard_expiry_ms"]
        ):
            raise ValueError("entry expiry exceeds or lacks the frozen Host hard expiry")
        if row.expires_ms <= next_minute(delivered_at_ms):
            raise ValueError("entry expired before a complete simulation interval")
        plan = Plan(
            f"{job_id}:entry",
            "US100-USDT-SWAP",
            row.side,
            Decimal(row.entry),
            Decimal(row.stop),
            Decimal(row.target),
            delivered_at_ms,
            row.expires_ms,
        )
        risk, reward = abs(plan.entry - plan.stop), abs(plan.target - plan.entry)
        math = {
            "risk_price": _number(risk),
            "reward_price": _number(reward),
            "gross_reward_risk": _number(reward / risk),
            "net_reward_risk": None,
            "cost_coverage": "unknown",
        }
    if draft.management is not None:
        row = draft.management
        if (
            simulation is None
            or simulation.get("schema_version") != "ict_counterfactual_lifecycle_v1"
        ):
            raise ValueError("management requires a Host local simulation state")
        if (
            row.plan_id != simulation["plan"]["id"]
            or row.expected_revision != simulation["revision"]
        ):
            raise ValueError("management plan identity or revision differs")
        status = simulation["status"]
        if (
            status not in ("pending", "open")
            or (row.action == "cancel" and status != "pending")
            or (row.action in ("exit", "reduce", "amend_stop") and status != "open")
        ):
            raise ValueError("management action is incompatible with the local plan state")
        command = Command(
            f"{job_id}:manage",
            row.plan_id,
            row.expected_revision,
            row.action,
            delivered_at_ms,
            _decimal(row.fraction),
            _decimal(row.new_stop),
        )
        if command.new_stop is not None:
            old = Decimal(simulation["effective_stop"])
            buy = simulation["plan"]["side"] == "buy"
            if (buy and command.new_stop < old) or (not buy and command.new_stop > old):
                raise ValueError("management cannot widen or remove the existing protection")

    value = {
        "schema_version": validated_schema,
        "draft": draft.model_dump(exclude_unset=True),
        "delivered_at_ms": delivered_at_ms,
        "order_math": math,
        "professional_judgment_verified": False,
        "runtime_ready": False,
        "exchange_execution_enabled": False,
    }
    return ValidatedDecision(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ),
        tuple(watches),
        plan,
        command,
    )

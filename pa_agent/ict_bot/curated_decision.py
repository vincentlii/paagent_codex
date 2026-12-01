"""Versioned argument-to-evidence handoff for the current curated ICT knowledge."""

from __future__ import annotations

import json
from typing import Annotated, Literal

from pydantic import Field

from .decision import (
    Contract,
    DecisionDraft,
    Identity,
    References,
    Text,
    Time,
    ValidatedDecision,
    _materialize_decision,
)
from .wake import _integer

_CURRENT_STATE_UNAVAILABLE = object()


class CuratedReferences(References):
    condition_ids: Annotated[list[Identity], Field(max_length=32)] = Field(default_factory=list)


class ReasoningPoint(Contract):
    id: Identity
    role: Literal[
        "background", "primary", "alternative", "confirmation", "invalidation", "risk", "management"
    ]
    statement: Text
    references: CuratedReferences


class Anchor(Contract):
    id: Identity
    purpose: Literal["dol", "poi", "structure", "other"]
    fact_id: Identity
    field: Literal["open", "high", "low", "close"]
    interpretation: Text


class Handoff(Contract):
    trading_scale: Text
    anchors: Annotated[list[Anchor], Field(max_length=32)]
    reasoning_points: Annotated[list[ReasoningPoint], Field(min_length=1, max_length=16)]
    unmet_conditions: Annotated[list[Text], Field(max_length=32)]
    missing_information: Annotated[list[Text], Field(max_length=32)]
    risk: Text
    management_rationale: Text
    next_observation: Text
    review_by_ms: Time


class CuratedDecisionDraft(DecisionDraft):
    schema_version: Literal["ict_decision_draft_v2"]
    references: CuratedReferences
    handoff: Handoff


DECISION_CONTRACT = """Return ict_decision_draft_v2 with the original ICT analysis and
an explicit handoff: trading_scale, anchors, reasoning_points, unmet_conditions,
missing_information, risk, management_rationale, next_observation, review_by_ms.
Do not fill every catalog scenario or invent anchors when unsupported. An anchor
names an exact frozen fact_id and OHLC field; for a zone use its boundary anchors
and explain the relation. Its purpose is your interpretation, not a Host label.
Each key argument has its own references, all also in the draft's aggregate
references. Condition IDs require complete condition reads; discovery/support
never grants source citations. At least one central non-abstain argument links
both facts and read teaching. Missing/competing information can have empty links;
explain uncertainty. Legal references do not prove the argument is correct.
review_by_ms is a finite market timestamp after actual delivery, including wait
and abstain; events may wake earlier. Watches only request reanalysis. Do not
transform an unmet professional confirmation into an automatic trade. No PA trace,
probability, indicator scoring, automatic stop selection or exchange authority.
An optional mandatory scheduling_context records the Host allocation. A management
allocation cannot propose any new entry, including re-entry after a terminal plan.
The Host applies the earlier model review deadline or state-specific safety cap;
budget stops never mean HOLD. Protection and reconciliation do not wait for you.
"""


def validate_curated_decision(
    payload, *, gateway, delivered_at_ms, simulation=_CURRENT_STATE_UNAVAILABLE
):
    """Validate only evidence access, identity, timing and local execution safety."""
    _integer(delivered_at_ms, "delivery time")
    gateway.verify_complete()
    draft = CuratedDecisionDraft.model_validate(payload)
    job = gateway.job
    if job.get("decision_protocol") != "ict_decision_draft_v2":
        raise ValueError("curated decision v2 is not frozen in this task")
    price = job["resources"][0]["content"]
    if (
        draft.job_id != job["job_id"]
        or draft.packet_digest != job["packet_digest"]
        or draft.knowledge_manifest_sha256 != job["knowledge_manifest_sha256"]
        or draft.catalog_sha256 != job["catalog_sha256"]
    ):
        raise ValueError("curated decision identity differs from frozen resources")
    if (
        not price["data_ready"]
        or not price["frozen_at_ms"] <= delivered_at_ms < price["expires_ms"]
    ):
        raise ValueError("curated decision input unavailable or delivery outside frozen lifetime")
    if draft.handoff.review_by_ms <= delivered_at_ms:
        raise ValueError("curated handoff review deadline is not in the future")
    if (
        draft.action == "propose_entry"
        and job.get("scheduling_context", {}).get("entry_allowed") is False
    ):
        raise ValueError("management allocation cannot authorize a new entry")
    if draft.action in ("propose_entry", "manage"):
        if simulation is _CURRENT_STATE_UNAVAILABLE:
            raise ValueError("current local execution state is required")
        frozen = next(
            r["content"]["content"] for r in job["resources"] if r["group"] == "local_simulation"
        )
        if (
            draft.action == "propose_entry"
            and frozen is not None
            and frozen.get("status") not in ("closed", "expired", "cancelled")
        ):
            raise ValueError("frozen active or uncertain plan prevents a new entry")
        if draft.management is not None and (
            not isinstance(frozen, dict)
            or frozen.get("schema_version") != "ict_counterfactual_lifecycle_v1"
            or frozen.get("plan", {}).get("id") != draft.management.plan_id
            or frozen.get("revision") != draft.management.expected_revision
        ):
            raise ValueError("management differs from the frozen plan or revision")
    permissions = gateway.permissions()
    application = next(
        r["content"] for r in job["resources"] if r["group"] == "current_application"
    )
    allowed = {
        "fact_ids": {r["fact_id"] for r in price["facts"]},
        "knowledge_ids": set(permissions["read_unit_ids"] + permissions["read_concept_ids"]),
        "experience_ids": set(permissions["read_experience_ids"]),
        "claim_ids": set(permissions["read_claim_ids"]),
        "catalog_ids": {
            r["id"] for key in ("models", "scenarios", "management") for r in application[key]
        },
        "source_case_ids": set(permissions["read_case_ids"]),
        "condition_ids": set(permissions["read_condition_ids"]),
    }
    aggregate = draft.references.model_dump()
    for key, values in aggregate.items():
        if len(values) != len(set(values)) or not set(values) <= allowed[key]:
            raise ValueError("curated decision contains unknown, unread or duplicate references")
    points = draft.handoff.reasoning_points
    if len({p.id for p in points}) != len(points):
        raise ValueError("duplicate curated argument identity")
    for point in points:
        for key, values in point.references.model_dump().items():
            if len(values) != len(set(values)) or not set(values) <= set(aggregate[key]):
                raise ValueError("argument reference is outside the draft aggregate references")
    if draft.action != "abstain" and not any(
        p.references.fact_ids and (p.references.knowledge_ids or p.references.condition_ids)
        for p in points
    ):
        raise ValueError("a reasoned curated decision requires a linked fact and teaching argument")
    if len({a.id for a in draft.handoff.anchors}) != len(draft.handoff.anchors):
        raise ValueError("duplicate curated anchor identity")
    facts = {r["fact_id"]: r for r in price["facts"]}
    anchors = []
    for anchor in draft.handoff.anchors:
        if anchor.fact_id not in aggregate["fact_ids"]:
            raise ValueError("curated anchor is outside declared frozen facts")
        fact = facts[anchor.fact_id]
        anchors.append(
            {
                "anchor_id": anchor.id,
                "fact_id": anchor.fact_id,
                "field": anchor.field,
                "price": fact[anchor.field],
                "known_at_ms": fact["known_at_ms"],
            }
        )
    result = _materialize_decision(
        draft,
        price,
        delivered_at_ms,
        None if simulation is _CURRENT_STATE_UNAVAILABLE else simulation,
        validated_schema="ict_validated_decision_v2",
    )
    value = result.to_dict() | {
        "resolved_anchors": anchors,
        "job_digest": job["job_digest"],
        "source_cutoff_ms": price["cutoff_ms"],
        **(
            {"application_manifest_sha256": job["application_manifest_sha256"]}
            if "application_manifest_sha256" in job else {}
        ),
    }
    plan, command = result.plan, result.command
    if job.get("execution_route") is not None:
        from .paper import qualify_local_paper

        if job["execution_route"] != "local_paper_v1" or price.get("market_context") is None:
            raise ValueError("unsupported curated execution route")
        disposition = qualify_local_paper(draft, price)
        value["execution_disposition"] = disposition
        if not disposition["eligible"]:
            plan, command = None, None
    return ValidatedDecision(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ),
        result.watches,
        plan,
        command,
    )

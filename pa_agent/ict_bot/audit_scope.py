"""Apply explicitly reviewed audit scope, retaining uncertain and lesson boundaries."""

from __future__ import annotations

import copy
import hashlib
import json

from .curated import EDITION_MANIFEST
from .paging import canonical

AUDIT_SCOPE_SHA256 = "2cb900c27ce41e4a8f019c402ab576b2f60985b4155c50a398cb7765cb73c9d6"
GAP_CASES = frozenset({"AF09-C07", "AF09-C08", "AF09-C09", "AF09-C10", "AF10-C05"})


def _sha(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def load_audit_scope(raw, curated_state):
    if hashlib.sha256(raw).hexdigest() != AUDIT_SCOPE_SHA256:
        raise ValueError("audit scope identity differs")
    mapping = json.loads(raw)
    manifest, bank = curated_state["validated"][:2]
    bank_sha = next(r["sha256"] for r in manifest["members"] if r["path"] == "source_bank.json")
    if (
        curated_state["manifest_sha256"] != EDITION_MANIFEST
        or mapping["edition_manifest_sha256"] != EDITION_MANIFEST
        or mapping["source_bank_sha256"] != bank_sha
        or mapping["schema_version"] != "ict_audit_object_scope_v1"
        or mapping["runtime_ready"] is not False
        or mapping["trade_authorization"] is not False
        or mapping["source_status_changes"] != 0
    ):
        raise ValueError("audit scope source identity or authority differs")
    rows = {r["id"]: r for r in mapping["rows"]}
    audits = {r["id"]: r for r in bank["ambiguity_decisions"]}
    if len(rows) != len(mapping["rows"]) or rows.keys() != audits.keys():
        raise ValueError("audit scope coverage differs")
    indexes = {
        "unit_ids": {r["id"] for r in bank["effective_units"]},
        "case_ids": {r["id"] for r in bank["full_cases"]},
        "claim_ids": {r["id"] for r in bank["claim_boundaries"]},
        "reading_update_ids": {r["id"] for r in bank["reading_update_provenance"]},
    }
    for identity, row in rows.items():
        if row["source_audit_sha256"] != _sha(audits[identity]) or row["scope"] not in (
            "lesson",
            "objects",
        ):
            raise ValueError("audit scope record differs")
        for group, allowed in indexes.items():
            if len(set(row[group])) != len(row[group]) or not set(row[group]) <= allowed:
                raise ValueError("audit scope object relation differs")
        if not row["specificity_basis"] or (row["scope"] == "lesson" and not row["lesson_id"]):
            raise ValueError("audit scope rationale or lesson missing")
    for claim in bank["claim_boundaries"]:
        row = rows[claim["id"]]
        if claim["id"] not in row["claim_ids"] or not set(claim["affected_unit_ids"]) <= set(
            row["unit_ids"]
        ):
            raise ValueError("audit scope lost a claim relation")
    for update in bank["reading_update_provenance"]:
        for identity in update["audit_ids"]:
            if (
                update["unit_id"] not in rows[identity]["unit_ids"]
                or update["id"] not in rows[identity]["reading_update_ids"]
            ):
                raise ValueError("audit scope lost a reading correction")
    return mapping


def select_audits(packet, mapping, all_audits):
    """Select on the already complete closure, never on market labels or query roots."""
    units = {r["id"] for r in packet["current_reading_units"]}
    cases = {r["id"] for r in packet["original_source_cases"]}
    claims = {r["id"] for r in packet["claim_boundaries"]}
    lessons = {
        r.get("lesson_id") or r["id"].split("-")[0]
        for group in ("current_reading_units", "original_source_cases")
        for r in packet[group]
    }
    gap_lessons = {identity.split("-")[0] for identity in cases & GAP_CASES}
    required = {
        identity for r in packet["reading_update_provenance"] for identity in r["audit_ids"]
    }
    original = {r["id"]: r for r in packet["current_ambiguity_decisions"]}
    rows = {r["id"]: r for r in mapping["rows"]}
    selected, fallback = {}, []
    for audit in all_audits:
        identity = audit["id"]
        row = rows.get(identity)
        lesson = identity.split("-")[0]
        if row is None or row["source_audit_sha256"] != _sha(audit):
            include = (
                identity in original
                or lesson in lessons
                or bool(set(audit.get("unit_ids", [])) & units)
            )
            if include:
                fallback.append(identity)
        else:
            include = bool(
                set(row["unit_ids"]) & units
                or set(row["case_ids"]) & cases
                or set(row["claim_ids"]) & claims
            ) or (row["scope"] == "lesson" and row["lesson_id"] in lessons)
        if include or identity in required or lesson in gap_lessons:
            selected[identity] = audit
    for identity in original.keys() - rows.keys():
        selected[identity] = original[identity]
        if identity not in fallback:
            fallback.append(identity)
    result = copy.deepcopy(packet)
    result["current_ambiguity_decisions"] = [copy.deepcopy(selected[k]) for k in sorted(selected)]
    result["audit_delivery"] = {
        "policy": "reviewed_object_scope_v1",
        "mapping_sha256": AUDIT_SCOPE_SHA256,
        "original_lesson_audit_count": len(original),
        "delivered_audit_count": len(selected),
        "conservative_fallback_ids": sorted(fallback),
        "source_status_changed": False,
    }
    return result

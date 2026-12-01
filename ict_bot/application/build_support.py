"""Compile reviewed application scope; immutable sources and old jobs stay intact."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from collections import Counter
from pathlib import Path

from pa_agent.ict_bot.curated import EDITION_MANIFEST, PARENT_MANIFEST
from pa_agent.ict_bot.paging import canonical

ACCEPTANCE_MANIFEST = "ce08afff9431f32c9cd02886b78f2e0ab751e7c96d250f996c7df504eed853d9"
CATALOG_SHA256 = "7110a2224a5ab6fccc67ef1585c5e7dd014d8038d3f7c805edb77462b79fc005"
EDITION = "ict_bot/knowledge_base/releases/0.6.1-curated-teaching-research"
ACCEPTANCE = "ict_bot/knowledge_base/work/application_acceptance_20261031"
COMMANDS = {
    "ICT-MGMT-HOLD": "hold",
    "ICT-MGMT-CANCEL": "cancel",
    "ICT-MGMT-EXIT": "exit",
    "ICT-MGMT-REDUCE": "reduce",
    "ICT-MGMT-PROTECT": "amend_stop",
}


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def verified_members(root, expected_manifest):
    """Parse exactly the bytes checked against the approved manifest."""
    root = Path(root).resolve()
    raw = (root / "manifest.json").read_bytes()
    if _sha(raw) != expected_manifest:
        raise ValueError("manifest identity mismatch")
    result = {}
    for member in json.loads(raw)["members"]:
        name = member["path"]
        path = (root / name).resolve()
        if not path.is_relative_to(root) or name in result:
            raise ValueError("invalid manifest member path")
        body = path.read_bytes()
        if _sha(body) != member["sha256"] or len(body) != member["bytes"]:
            raise ValueError("member identity mismatch: " + name)
        result[name] = body
    return result


def build_support(project_root):
    root = Path(project_root)
    evidence = verified_members(root / ACCEPTANCE, ACCEPTANCE_MANIFEST)
    edition = verified_members(root / EDITION, EDITION_MANIFEST)
    catalog_raw = (root / "ict_bot/application/catalog.json").read_bytes()
    if _sha(catalog_raw) != CATALOG_SHA256:
        raise ValueError("source catalog identity mismatch")
    catalog = json.loads(catalog_raw)

    def document(name):
        return json.loads(evidence[name + ".json"])

    units = document("unit_application_inventory")["rows"]
    cases = document("case_application_inventory")["rows"]
    claims = document("claim_application_boundaries")["rows"]
    reviewed = document("model_and_scenario_support")
    condition_rows = json.loads(edition["unified_condition_index.json"])["rows"]
    bank = json.loads(edition["source_bank.json"])
    concepts = [
        {k: r[k] for k in ("id", "title", "requires", "knowledge_ids")}
        for r in bank["full_concepts"]
    ]
    conditions = [
        {
            k: r[k]
            for k in (
                "id",
                "title",
                "source_unit_roots",
                "source_case_ids",
                "source_concept_ids",
                "body_utf8_sha256",
                "reading_policy",
            )
        }
        for r in condition_rows
    ]
    indexes = {
        "units": {r["id"] for r in units},
        "cases": {r["id"] for r in cases},
        "claims": {r["id"] for r in claims},
        "conditions": {r["id"] for r in conditions},
        "concepts": {r["id"] for r in concepts},
    }
    for rows in (units, cases):
        for row in rows:
            if not set(row["required_source_unit_ids"]) <= indexes["units"]:
                raise ValueError("unknown source dependency")
            if not set(row["dependent_unresolved_claim_ids"]) <= indexes["claims"]:
                raise ValueError("unknown unresolved claim")
    for condition in conditions:
        if (
            not set(condition["source_unit_roots"]) <= indexes["units"]
            or not set(condition["source_case_ids"]) <= indexes["cases"]
            or not set(condition["source_concept_ids"]) <= indexes["concepts"]
        ):
            raise ValueError("unknown condition source")
    for concept in concepts:
        if (
            not set(concept["requires"]) <= indexes["concepts"]
            or not set(concept["knowledge_ids"]) <= indexes["units"]
        ):
            raise ValueError("unknown concept prerequisite")

    review_rows = {r["id"]: r for r in reviewed["rows"]}
    review_models = {r["id"]: r for r in reviewed["models"]}

    def linked(source, group):
        review = review_models[source["id"]] if group == "models" else review_rows[source["id"]]
        if (
            not set(source["unit_ids"]) <= indexes["units"]
            or not set(source["case_ids"]) <= indexes["cases"]
        ):
            raise ValueError("unknown application source")
        uk = list(review.get("unified_condition_ids", []))
        if not set(uk) <= indexes["conditions"]:
            raise ValueError("unknown unified condition")
        command = COMMANDS.get(source["id"])
        unsupported = (
            source.get("five_minute_support") == "unsupported" or source["id"] == "ICT-MGMT-ADD"
        )
        dispatch = (
            "new_plan_after_terminal"
            if source["id"] == "ICT-MGMT-REENTRY"
            else (
                "local_management_intent"
                if command
                else "no_dispatch" if group == "management" else "LLM_reasoning_only"
            )
        )
        return {
            "id": source["id"],
            "title": source["title"],
            "source_definition": copy.deepcopy(source),
            "reviewed_application": copy.deepcopy(review),
            "unified_condition_ids": uk,
            "teaching_use": "conditional_source_reasoning_not_automatic_signal",
            "runtime_binding": "pending_new_frozen_job_protocol",
            "current_action_support": (
                "unsupported"
                if unsupported
                else (
                    "local_contract_only_pending_runtime_binding"
                    if command
                    else (
                        "new_plan_revalidation_required"
                        if dispatch == "new_plan_after_terminal"
                        else "interpretation_only_pending_runtime_binding"
                    )
                )
            ),
            "dispatch_kind": dispatch,
            "management_command": command,
            "existing_protection_continues": True,
            "source_links_are_discovery_not_every_trade_requirements": True,
            "code_selects_market_model": False,
            "runtime_ready": False,
            "trade_authorization": False,
        }

    models = [linked(r, "models") for r in catalog["models"]]
    scenarios = [linked(r, "scenarios") for r in catalog["scenarios"]]
    management = [linked(r, "management") for r in catalog["management_actions"]]
    for model in models:
        for group, rows in (("scenario", scenarios), ("management", management)):
            model["linked_" + group + "_ids"] = [
                r["id"] for r in rows if model["id"] in r["source_definition"]["model_ids"]
            ]
        model["discovery_condition_ids"] = sorted(
            {
                uk
                for r in scenarios + management
                if model["id"] in r["source_definition"]["model_ids"]
                for uk in r["unified_condition_ids"]
            }
        )
    result = {
        "schema_version": "ict_application_support_v1",
        "date": "2026-11-01",
        "edition_manifest_sha256": EDITION_MANIFEST,
        "parent_manifest_sha256": PARENT_MANIFEST,
        "application_acceptance_manifest_sha256": ACCEPTANCE_MANIFEST,
        "legacy_catalog_sha256": CATALOG_SHA256,
        "runtime_binding": "pending_new_frozen_job_protocol",
        "runtime_ready": False,
        "trade_authorization": False,
        "reading_policy": (
            "This is navigation and reviewed application scope, not source teaching, "
            "market facts or permission to dispatch. Read full current selected teaching, "
            "recursive prerequisites, corrections, counterevidence and current audits before "
            "reasoning from it. Profile/data links are discovery, not automatic trade gates. "
            "Unknown only restricts the inference requiring it. Existing protection continues."
        ),
        "legacy_status_policy": (
            "source_definition preserves the old 0.5 catalog for provenance. Its 16/162 "
            "distillation counts, visual-validation blocker and runtime flags are historical; "
            "current processing scope is the 0.6.1 reviewed inventories here. Runtime binding, "
            "target-model no-chart quality and forward cost/performance remain unaccepted."
        ),
        "units": units,
        "cases": cases,
        "claims": claims,
        "conditions": conditions,
        "concepts": concepts,
        "responsibility_profiles": document("responsibility_profiles")["profiles"],
        "data_requirements": document("data_requirements_assessment")["rows"],
        "code_capabilities_at_review": document("code_capabilities")["rows"],
        "models": models,
        "scenarios": scenarios,
        "management": management,
        "case_use_counts": dict(Counter(r["knowledge_use"] for r in cases)),
        "actual_local_management_commands": reviewed["actual_management_contract_actions"],
        "scope_limitations": evidence["APPLICATION_NOTES.md"].decode("utf8"),
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = canonical(build_support(args.project_root))
    args.output.write_bytes(raw)
    print(json.dumps({"path": str(args.output), "sha256": _sha(raw), "bytes": len(raw)}))


if __name__ == "__main__":
    main()

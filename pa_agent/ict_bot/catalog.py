"""Validate and read the offline application catalogue without market decisions."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parents[2] / "ict_bot/application"
SOURCE_MANIFEST_SHA256 = "c1b10b8fa76270724c2a08c2d880ebc8c9a2ef2587337793754a6fbd9c82cfa6"
SOURCE_RELEASE_ID = "0.5.0-experience-and-claim-boundaries"
DEFAULT_SOURCE = HERE.parent / "knowledge_base/releases" / SOURCE_RELEASE_ID


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _rows(root, name):
    result = [json.loads(line) for line in (root / name).read_text(encoding="utf-8").splitlines()]
    _check(len(result) == len({row["id"] for row in result}), "duplicate source ID")
    return {row["id"]: row for row in result}


def _source(source_root):
    root = Path(source_root) if source_root is not None else DEFAULT_SOURCE
    _check(_sha(root / "manifest.json") == SOURCE_MANIFEST_SHA256, "source manifest mismatch")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    _check(manifest["release_id"] == SOURCE_RELEASE_ID, "source manifest release mismatch")
    members = {m["path"]: m for m in manifest["members"]}
    names = [
        "source_snapshot/source_archive/courses/knowledge.jsonl",
        "source_snapshot/source_archive/courses/cases.jsonl",
        "source_snapshot/unified/concepts.jsonl",
        "ambiguity/claim_boundaries.jsonl",
        "experience/case_coverage.jsonl",
    ]
    for name in names:
        _check(_sha(root / name) == members[name]["sha256"], "source member mismatch: " + name)
    return tuple(_rows(root, name) for name in names)


def validate_catalog(catalog, *, source_root=None):
    """Raise on identity, reference, coverage or evidence-authority drift."""
    _check(
        catalog.get("schema_version") == "ict_application_catalog_v1", "unknown catalogue schema"
    )
    _check(
        catalog.get("source_manifest_sha256") == SOURCE_MANIFEST_SHA256, "source manifest mismatch"
    )
    _check(
        catalog.get("source_release_id") == SOURCE_RELEASE_ID, "source manifest release mismatch"
    )
    _check(
        catalog.get("runtime_ready") is False and catalog.get("trade_authorization") is False,
        "catalogue runtime authority inflated",
    )
    units, cases, concepts, claims, coverage = _source(source_root)
    models = {m["id"]: m for m in catalog["models"]}
    _check(len(models) == len(catalog["models"]), "duplicate model ID")
    _check(
        len(models) == 2 and all(m["kind"] == "candidate_model_family" for m in models.values()),
        "candidate model family coverage differs",
    )
    for name in ("models", "scenarios", "management_actions"):
        items = catalog[name]
        _check(len(items) == len({x["id"] for x in items}), "duplicate " + name + " ID")
        for item in items:
            _check(item["runtime_ready"] is False, "item runtime authority inflated")
            _check(item["basis"] == "researcher_source_synthesis", "source attribution inflated")
            _check(set(item["unit_ids"]) <= units.keys(), "unknown unit reference")
            _check(
                set(item.get("dependency_unit_ids", [])) <= units.keys(), "unknown unit dependency"
            )
            _check(set(item.get("concept_ids", [])) <= concepts.keys(), "unknown concept reference")
            _check(set(item["case_ids"]) <= cases.keys(), "unknown case reference")
            _check(set(item.get("model_ids", [])) <= models.keys(), "unknown model reference")
    _check(set(catalog["common_unit_ids"]) <= units.keys(), "unknown unit reference")
    _check(set(catalog["common_concept_ids"]) <= concepts.keys(), "unknown concept reference")
    assignments = catalog["case_assignments"]
    _check(
        len(assignments) == len(cases) and {a["id"] for a in assignments} == cases.keys(),
        "case coverage differs",
    )
    for a in assignments:
        source = cases[a["id"]]
        _check(a["source_case_sha256"] == _digest(source), "source case identity mismatch")
        _check(a["unit_ids"] == source["knowledge_ids"], "source case units changed")
        _check(a["source_limits"] == source["limits"], "case limits changed")
        _check(
            a["new_visual_review"] is False and a["new_audio_review"] is False,
            "visual or audio review inflated",
        )
        _check(
            a["prior_distillation_status"] == coverage[a["id"]]["status"]
            and a["experience_ids"] == coverage[a["id"]]["experience_ids"],
            "case distillation inflated",
        )
        _check(set(a["model_ids"]) <= models.keys(), "unknown model reference")
        _check(
            a["historical_replay_ready"] is False and a["empirical_trade_evidence"] is False,
            "case runtime evidence inflated",
        )
    for model in models.values():
        actual_cases = {a["id"] for a in assignments if model["id"] in a["model_ids"]}
        _check(set(model["attributed_case_ids"]) == actual_cases, "case model relation changed")
        _check(set(model["case_ids"]) <= actual_cases, "case model relation omits cited example")
    links = catalog["claim_links"]
    _check(
        len(links) == len(claims) and {a["id"] for a in links} == claims.keys(),
        "claim coverage differs",
    )
    for a in links:
        source = claims[a["id"]]
        _check(a["source_status"] == source["status"], "claim status changed")
        _check(a["source_claim_sha256"] == _digest(source), "source claim identity mismatch")
        _check(a["affected_unit_ids"] == source["affected_unit_ids"], "claim source units changed")
        for field in ("known_claims", "unknown_claims", "excluded_inferences", "evidence_needed"):
            _check(a[field] == source[field], "claim scope changed: " + field)
        _check(
            a["new_evidence_checked"] is False and a["source_status_changed"] is False,
            "claim evidence inflated",
        )
        _check(
            set(a["model_ids"]) <= models.keys() and set(a["case_ids"]) <= cases.keys(),
            "unknown claim application reference",
        )
        expected_models = {
            m["id"]
            for m in models.values()
            if set(a["affected_unit_ids"]) & set(m["dependency_unit_ids"])
        }
        _check(set(a["model_ids"]) == expected_models, "claim model relation changed")
        expected_cases = {
            c["id"] for c in cases.values() if set(a["affected_unit_ids"]) & set(c["knowledge_ids"])
        }
        _check(set(a["case_ids"]) == expected_cases, "claim case relation changed")
    return {
        "valid": True,
        "candidate_model_families": len(models),
        "scenarios": len(catalog["scenarios"]),
        "management_actions": len(catalog["management_actions"]),
        "source_cases": len(cases),
        "claim_links": len(links),
        "runtime_ready": False,
        "new_claims_resolved": 0,
        "new_visual_distillations": 0,
    }


def load_catalog(catalog_path=None, *, source_root=None):
    path = Path(catalog_path) if catalog_path is not None else HERE / "catalog.json"
    catalog = json.loads(path.read_text(encoding="utf-8"))
    validate_catalog(catalog, source_root=source_root)
    return catalog


def reading_plan(catalog, model_ids=None):
    """Return explicit source roots for the existing effective-knowledge reader.

    This does not classify the current market. Conditions, counterexamples and
    unresolved claims remain delivered by the release's dependency-aware reader.
    """
    models = {m["id"]: m for m in catalog["models"]}
    selected = list(models) if model_ids is None else list(dict.fromkeys(model_ids))
    _check(set(selected) <= models.keys(), "unknown model")
    concept_ids = set(catalog["common_concept_ids"])
    unit_ids = set(catalog["common_unit_ids"])
    claim_ids = set()
    for mid in selected:
        concept_ids.update(models[mid]["concept_ids"])
        unit_ids.update(models[mid]["unit_ids"])
        claim_ids.update(models[mid]["claim_ids"])
    return {
        "schema_version": "ict_model_reading_roots_v1",
        "model_ids": selected,
        "concept_ids": sorted(concept_ids),
        "unit_ids": sorted(unit_ids),
        "claim_ids": sorted(claim_ids),
        "model_selection_owner": "llm",
        "source_release_id": catalog["source_release_id"],
        "source_manifest_sha256": catalog["source_manifest_sha256"],
        "runtime_ready": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("validate", "reading-plan"))
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--model", action="append")
    args = parser.parse_args()
    catalog = load_catalog(args.catalog, source_root=args.source)
    result = (
        validate_catalog(catalog, source_root=args.source)
        if args.command == "validate"
        else reading_plan(catalog, args.model)
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()

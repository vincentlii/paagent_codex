"""Compile a lossless, source-pinned editorial working set; never runtime promotion."""

import argparse
import copy
import hashlib
import json
from pathlib import Path


def canonical(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def indexed(rows):
    result = {row["id"]: row for row in rows}
    if len(result) != len(rows):
        raise ValueError("duplicate knowledge identity")
    return result


def compile_knowledge(bank, catalog, coverage):
    if bank["manifest_sha256"] != catalog["source_manifest_sha256"]:
        raise ValueError("working knowledge source identity differs")
    groups = {
        key: indexed(bank[key])
        for key in (
            "effective_units",
            "full_concepts",
            "full_cases",
            "full_experiences",
            "claim_boundaries",
            "ambiguity_decisions",
        )
    }
    units, concepts, cases, experiences, claims, audits = groups.values()
    if any(row.get("research_branch") for row in units.values()) or "ICT-C21" in concepts:
        raise ValueError("research branch entered core working knowledge")
    visiting, completed = set(), set()

    def closure(identities):
        found = set()

        def visit(identity):
            if identity not in units or identity in visiting:
                raise ValueError("missing or cyclic source dependency")
            if identity in found:
                return
            visiting.add(identity)
            for parent in units[identity].get("requires", []):
                visit(parent)
            visiting.remove(identity)
            found.add(identity)

        for identity in identities:
            visit(identity)
        return sorted(found)

    for identity in units:
        # Validate every unit, including those absent from concept indexes.
        if identity not in completed:
            completed.update(closure([identity]))
    for case in cases.values():
        closure(case["knowledge_ids"])
    for claim in claims.values():
        closure(claim["affected_unit_ids"])
    for experience in experiences.values():
        closure(experience["unit_ids"])
        if (
            not set(experience["case_ids"]) <= cases.keys()
            or not set(experience["concept_ids"]) <= concepts.keys()
        ):
            raise ValueError("experience references missing knowledge")
    coverage_index = indexed(coverage)
    if coverage_index.keys() != cases.keys():
        raise ValueError("case coverage is incomplete")
    for row in coverage:
        expected = {e["id"] for e in experiences.values() if row["id"] in e["case_ids"]}
        if set(row.get("experience_ids", [])) != expected:
            raise ValueError("coverage and published experience references differ")

    def concept_closure(identity, active=None):
        active = set() if active is None else active
        if identity not in concepts or identity in active:
            raise ValueError("missing or cyclic concept dependency")
        active.add(identity)
        found = {identity}
        for parent in concepts[identity].get("requires", []):
            found.update(concept_closure(parent, active))
        active.remove(identity)
        return found

    views = []
    for concept in concepts.values():
        related_concepts = concept_closure(concept["id"])
        selected = closure(
            identity
            for related in sorted(related_concepts)
            for identity in concepts[related]["knowledge_ids"]
        )
        views.append(
            {
                "id": concept["id"],
                "title": concept["title"],
                "module_id": concept["module_id"],
                "concept_pointer": {"group": "full_concepts", "id": concept["id"]},
                "prerequisite_concept_ids": sorted(related_concepts - {concept["id"]}),
                "source_unit_ids": selected,
                "experience_ids": sorted(
                    e["id"]
                    for e in experiences.values()
                    if related_concepts & set(e["concept_ids"])
                ),
                "case_ids": sorted(
                    c["id"] for c in cases.values() if set(c["knowledge_ids"]) & set(selected)
                ),
                "claim_ids": sorted(
                    c["id"] for c in claims.values() if set(c["affected_unit_ids"]) & set(selected)
                ),
                "basis": "explicit_source_links_not_market_classification",
                "association_policy": "Discovery only. Missing association is not evidence a condition is unnecessary. Read original case limits and current effective corrections together.",
            }
        )
    scopes = []
    for audit in audits.values():
        claim = claims.get(audit["id"])
        scopes.append(
            {
                "id": audit["id"],
                "lesson_id": audit["id"].split("-", 1)[0],
                "scope": (
                    "explicit_claim_units_with_lesson_fallback" if claim else "lesson_fallback"
                ),
                "explicit_unit_ids": claim["affected_unit_ids"] if claim else [],
                "restriction": "Editorial impact index only; retain lesson-wide audit until object-level completeness is professionally reviewed. No audit may be silently dropped.",
            }
        )
    model_index = [
        {
            "id": m["id"],
            "source_unit_ids": closure(m["dependency_unit_ids"]),
            "meaning": "discovery_not_required_per_trade",
        }
        for m in catalog["models"]
    ]
    case_index = []
    for case in cases.values():
        selected = set(closure(case["knowledge_ids"]))
        lessons = {identity.split("-", 1)[0] for identity in selected}
        lessons.add(case.get("lesson_id", case["id"].split("-", 1)[0]))
        case_index.append(
            {
                "id": case["id"],
                "source_case_pointer": {"group": "full_cases", "id": case["id"]},
                "source_unit_ids": sorted(selected),
                "claim_ids": sorted(
                    c["id"] for c in claims.values() if selected & set(c["affected_unit_ids"])
                ),
                "audit_ids": sorted(
                    a["id"] for a in audits.values() if a["id"].split("-", 1)[0] in lessons
                ),
                "reading_update_ids": sorted(
                    r["id"]
                    for r in bank.get("reading_update_provenance", [])
                    if r["unit_id"] in selected
                ),
                "published_experience_ids": coverage_index[case["id"]].get("experience_ids", []),
                "raw_ohlc_available": case.get("raw_ohlc_available"),
                "decision_cutoff_ms": case.get("decision_cutoff_ms"),
                "annotation_known_at_ms": case.get("annotation_known_at_ms"),
                "new_professional_review": False,
                "reading_policy": "Read the exact case, effective unit bodies/conditions/limits/misuse, all listed audits, claim boundaries and current revisions together. Retrospective sequence is not a causal trading signal. Index construction does not count as new experience refinement.",
            }
        )
    claim_index = [
        {
            "id": claim["id"],
            "claim_pointer": {"group": "claim_boundaries", "id": claim["id"]},
            "explicit_unit_ids": claim["affected_unit_ids"],
            "source_case_ids": [c["id"] for c in case_index if claim["id"] in c["claim_ids"]],
            "scope_completeness": "not_professionally_certified",
            "lesson_fallback_retained": True,
        }
        for claim in claims.values()
    ]
    topic_index = {}
    for unit in units.values():
        for topic in unit.get("topics") or ["unclassified_source_metadata"]:
            topic_index.setdefault(topic, []).append(unit["id"])
    topic_index = {key: sorted(set(ids)) for key, ids in sorted(topic_index.items())}
    concept_units = {identity for row in views for identity in row["source_unit_ids"]}
    return copy.deepcopy(
        {
            "source_bank": bank,
            "application_catalog": catalog,
            "case_coverage": coverage,
            "reasoning_index": views,
            "audit_scope": scopes,
            "model_discovery_index": model_index,
            "case_condition_index": case_index,
            "claim_impact_index": claim_index,
            "source_topic_index": topic_index,
            "quality": {
                "schema_version": "ict_editorial_working_set_v1",
                "source_manifest_sha256": bank["manifest_sha256"],
                "runtime_ready": False,
                "trade_authorization": False,
                "knowledge_complete": False,
                "new_evidence_claims_closed": 0,
                "counts": {k: len(v) for k, v in groups.items()},
                "concept_linked_units": len(concept_units),
                "units_without_explicit_concept_link": sorted(units.keys() - concept_units),
                "topic_index_policy": "Exact existing source topic metadata, covers every core unit; not a market classifier or proof all conceptual links have been professionally reviewed.",
                "note": "Lossless reorganization of existing evidence, not new teaching, visual/audio certification or complete case refinement.",
            },
        }
    )


def write_package(destination, data):
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError("working set exists; use a new version, never overwrite")
    payloads = {key + ".json": canonical(value) for key, value in data.items()}
    manifest = {
        "schema_version": "ict_editorial_working_manifest_v1",
        "runtime_ready": False,
        "members": [
            {"path": name, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
            for name, raw in sorted(payloads.items())
        ],
    }
    destination.mkdir(parents=True, exist_ok=False)
    for name, raw in payloads.items():
        (destination / name).write_bytes(raw)
    raw = canonical(manifest)
    (destination / "manifest.json").write_bytes(raw)
    (destination / "manifest.sha256").write_text(
        hashlib.sha256(raw).hexdigest() + "\n", encoding="ascii"
    )
    return manifest


def validate_package(destination):
    destination = Path(destination).resolve()
    raw = (destination / "manifest.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != (destination / "manifest.sha256").read_text().strip():
        raise ValueError("working manifest hash differs")
    manifest = json.loads(raw)
    if (
        manifest.get("schema_version") != "ict_editorial_working_manifest_v1"
        or manifest.get("runtime_ready") is not False
    ):
        raise ValueError("working manifest identity differs")
    values = {}
    for member in manifest["members"]:
        path = (destination / member["path"]).resolve()
        if path.parent != destination or path.suffix != ".json" or path.stem in values:
            raise ValueError("invalid or duplicate working member")
        data = path.read_bytes()
        if len(data) != member["bytes"] or hashlib.sha256(data).hexdigest() != member["sha256"]:
            raise ValueError("working member hash differs")
        values[path.stem] = json.loads(data)
    expected = compile_knowledge(
        values["source_bank"], values["application_catalog"], values["case_coverage"]
    )
    if expected != values:
        raise ValueError("working derived views differ from exact sources")
    return values["quality"]


def main():
    from pa_agent.ict_bot.study import SOURCE, load_knowledge

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    bundle = load_knowledge(include_reference=True)
    coverage = [
        json.loads(line)
        for line in (SOURCE / "experience/case_coverage.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    data = compile_knowledge(bundle["reference_knowledge"], bundle["catalog"], coverage)
    write_package(args.output, data)
    validate_package(args.output)
    print(json.dumps(data["quality"], ensure_ascii=False))


if __name__ == "__main__":
    main()

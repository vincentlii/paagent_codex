"""Read complete effective source units and original cases from a frozen bank."""

import copy


def read_reference(bank, *, unit_ids=(), case_ids=()):
    """Use current requires closure; cases remain explicitly raw source records."""
    if len(unit_ids) + len(case_ids) > 8 or not (unit_ids or case_ids):
        raise ValueError("source request requires one to eight exact IDs")
    units = {row["id"]: row for row in bank["effective_units"]}
    cases = {row["id"]: row for row in bank["full_cases"]}
    if not set(unit_ids) <= units.keys() or not set(case_ids) <= cases.keys():
        raise ValueError("source reference is outside frozen core knowledge")
    roots = set(unit_ids)
    for identity in case_ids:
        roots.update(cases[identity]["knowledge_ids"])
    selected, visiting = set(), set()

    def include(identity):
        if identity in visiting or identity not in units:
            raise ValueError("invalid source dependency closure")
        if identity in selected:
            return
        row = units[identity]
        if row.get("research_branch"):
            raise ValueError("research-only source branch cannot enter ICT decisions")
        visiting.add(identity)
        for dependency in row.get("requires", []):
            include(dependency)
        visiting.remove(identity)
        selected.add(identity)

    for identity in sorted(roots):
        include(identity)
    lessons = {identity.split("-", 1)[0] for identity in selected}
    lessons.update(
        cases[identity].get("lesson_id", identity.split("-", 1)[0]) for identity in case_ids
    )
    current_audits = [
        row for row in bank["ambiguity_decisions"] if row["id"].split("-", 1)[0] in lessons
    ]
    result = {
        "schema_version": "ict_frozen_source_read_v1",
        "manifest_sha256": bank["manifest_sha256"],
        "effective_units": [units[identity] for identity in sorted(selected)],
        "original_source_cases": [cases[identity] for identity in case_ids],
        "current_ambiguity_decisions": current_audits,
        "claim_boundaries": [
            row for row in bank["claim_boundaries"] if set(row["affected_unit_ids"]) & selected
        ],
        "reading_update_provenance": [
            row for row in bank["reading_update_provenance"] if row["unit_id"] in selected
        ],
        "case_reading_policy": "Cases are unchanged original teaching/audit records, not corrected current rules or causal market replays. Read their accompanying effective units and current audit; superseded raw limitations never override a verified current correction for the same identified object. Unresolved claims remain unresolved.",
        "runtime_ready": False,
    }
    return copy.deepcopy(result)

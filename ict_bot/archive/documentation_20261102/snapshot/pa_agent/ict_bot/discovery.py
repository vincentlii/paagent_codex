"""Bilingual lexical discovery inside one frozen Zeussy core, without trade judgments."""

from __future__ import annotations

import copy
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass

from .curated import EDITION_MANIFEST, _section
from .paging import canonical

SOURCE_SCOPE = "zeussy_core_0.6.1"
TERMS_SHA256 = "ac687db5e201011e6185a0e929a52fc50580443e1c8623f1a456c5a42e01a715"
FIELDS = (
    "title",
    "body",
    "conditions",
    "limits",
    "misuse",
    "topics",
    "tags",
    "sequence",
    "alternative",
    "objects",
    "kind",
    "family",
    "context_and_object_identity",
    "observed_source_sequence",
    "author_interpretation",
    "confirmation_and_alternatives",
    "invalidation_and_management",
    "transferable_conditions",
    "no_chart_fact_requirements",
    "unrecoverable_from_source",
    "researcher_counterexamples",
    "excluded_inferences",
    "knowledge_use",
    "context",
    "relations",
    "decision_sequence",
    "invalidation",
    "transferable_principle",
    "counterexample",
    "unknowns",
    "as_of_information",
    "source_gap",
    "source_visible_teaching",
    "source_relation_note",
    "additional_context_basis",
)


def _sha(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _normal(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _contains(text, term):
    if re.search(r"[a-z0-9]", term) and term.isascii():
        return re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", text) is not None
    return term in text


def build_index(curated_state, terms_raw, *, expected_terms_sha256=TERMS_SHA256):
    """Host-only builder; test hash injection is not a model tool permission."""
    if hashlib.sha256(terms_raw).hexdigest() != expected_terms_sha256:
        raise ValueError("discovery term identity differs")
    terms = json.loads(terms_raw)
    if (
        curated_state["manifest_sha256"] != EDITION_MANIFEST
        or terms["edition_manifest_sha256"] != EDITION_MANIFEST
        or terms["schema_version"] != "ict_discovery_terms_v1"
    ):
        raise ValueError("discovery source identity differs")
    _manifest, bank, candidates, conditions, corrections, text = curated_state["validated"]
    concepts = {r["id"]: r for r in bank["full_concepts"]}
    ids = set()
    for entry in terms["entries"]:
        if entry["id"] in ids or not entry["terms"] or not entry["concept_ids"]:
            raise ValueError("invalid discovery term group")
        ids.add(entry["id"])
        for identity in entry["concept_ids"]:
            if (
                identity not in concepts
                or identity == "ICT-C21"
                or entry["source_concept_sha256"].get(identity) != _sha(concepts[identity])
            ):
                raise ValueError("discovery concept identity differs")
        if any(not isinstance(t, str) or not _normal(t) or len(t) > 80 for t in entry["terms"]):
            raise ValueError("invalid discovery term text")
    documents = []

    def add(kind, row, extra=None):
        if row.get("research_branch") or row["id"] == "ICT-C21":
            raise ValueError("research branch outside discovery scope")
        fields = {
            key: _normal(json.dumps(row[key], ensure_ascii=False)) for key in FIELDS if key in row
        }
        for prefix, value in extra or []:
            fields.update(
                {
                    prefix + "." + key: _normal(json.dumps(value[key], ensure_ascii=False))
                    for key in FIELDS
                    if key in value
                }
            )
        documents.append(
            {
                "kind": kind,
                "id": row["id"],
                "title": row.get("title", ""),
                "fields": fields,
            }
        )

    for original in bank["effective_units"]:
        row = copy.deepcopy(original)
        for edit in corrections:
            if edit["unit_id"] == row["id"]:
                row[edit["field"]] = copy.deepcopy(edit["proposed_value"])
        add("unit", row)
    for row in bank["full_cases"]:
        extra = [("candidate", candidates[row["id"]])] if row["id"] in candidates else []
        extra.extend(
            ("experience:" + e["id"], e)
            for e in bank.get("full_experiences", [])
            if row["id"] in e["case_ids"]
        )
        add("case", row, extra)
    for row in concepts.values():
        add("concept", row)
    for identity, row in conditions.items():
        add("condition", {"id": identity, "title": row["title"], "body": _section(text, identity)})
    value = {
        "schema_version": "ict_lexical_discovery_index_v1",
        "source_scope": SOURCE_SCOPE,
        "edition_manifest_sha256": EDITION_MANIFEST,
        "terms_sha256": expected_terms_sha256,
        "documents": documents,
        "terms": terms["entries"],
    }
    raw = canonical(value)
    return DiscoveryIndex(hashlib.sha256(raw).hexdigest(), raw.decode("utf8"))


@dataclass(frozen=True)
class DiscoveryIndex:
    sha256: str
    _json: str

    def search(self, query, *, limit=20, offset=0, source_scope=SOURCE_SCOPE):
        if source_scope != SOURCE_SCOPE:
            raise ValueError("source scope outside frozen discovery")
        if (
            not isinstance(query, str)
            or not 1 <= len(query) <= 80
            or not _normal(query)
            or type(limit) is not int
            or not 1 <= limit <= 20
            or type(offset) is not int
            or not 0 <= offset <= 10000
        ):
            raise ValueError("discovery requires bounded query and result page")
        data = json.loads(self._json)
        needle = _normal(query)
        associated = [e for e in data["terms"] if needle in {_normal(t) for t in e["terms"]}]
        groups = [[needle]] if associated else [[p] for p in needle.split()]
        for entry in associated:
            groups[0].extend(_normal(t) for t in entry["terms"])
        matches = []
        for row in data["documents"]:
            reasons = []
            score = 0
            if _normal(row["id"]) == needle:
                reasons.append({"kind": "exact_id", "term": query})
                score = 1000
            terms_match = []
            for group in groups:
                fields = {
                    key: sorted({term for term in group if _contains(value, term)})
                    for key, value in row["fields"].items()
                }
                fields = {key: values for key, values in fields.items() if values}
                terms_match.append(fields)
            if all(terms_match):
                for fields in terms_match:
                    for field, found in fields.items():
                        reasons.append(
                            {
                                "kind": "lexical_field",
                                "field": field,
                                "terms": found,
                                "navigation_entry_ids": [e["id"] for e in associated],
                                "not_definition_equivalence": True,
                            }
                        )
                        score += 10 if field == "title" else 1
            elif not score:
                reasons = []
            for entry in associated:
                if row["kind"] == "concept" and row["id"] in entry["concept_ids"]:
                    reasons.append(
                        {
                            "kind": "reviewed_navigation_association",
                            "entry_id": entry["id"],
                            "not_definition_equivalence": True,
                        }
                    )
                    score += 100
            if reasons:
                matches.append(
                    (
                        score,
                        {k: row[k] for k in ("kind", "id", "title")}
                        | {
                            "match_reasons": reasons[:8],
                            "additional_match_reason_count": max(0, len(reasons) - 8),
                        },
                    )
                )
        matches.sort(key=lambda pair: (-pair[0], pair[1]["kind"], pair[1]["id"]))
        selected = [row for _, row in matches[offset : offset + limit]]
        return {
            "schema_version": "ict_lexical_discovery_result_v1",
            "source_scope": SOURCE_SCOPE,
            "index_sha256": self.sha256,
            "matches": selected,
            "total": len(matches),
            "offset": offset,
            "next_offset": offset + limit if offset + limit < len(matches) else None,
            "knowledge_content_loaded": False,
            "policy": "Navigation only. Term groups are related discovery associations, not definition equivalence. No relevance rank is trading quality; read full selected teaching with prerequisites, counterevidence and audit. Empty results never expand author/scope.",
        }

"""Research-only full-teaching projection; original audit records stay readable."""

import copy
import hashlib
import json

LAYERED = "structured_knowledge_research_v1"
CURATED = "curated_knowledge_research_v1"
NO_CHART = ("no_chart_research_v1", LAYERED)
POLICIES = ("full_research_v1", "teaching_view_research_v1", *NO_CHART)
DIRECT_TRANSPORTS = ("direct_mcp_pages_v1", "direct_mcp_batches_v1")
TRANSPORTS = ("code_mode_pages_v1", *DIRECT_TRANSPORTS)


def build_foundation(knowledge):
    """Exact existing conceptual/experience foundation; detailed sources stay available."""
    bank = knowledge.get("reference_knowledge")
    if bank is None:
        raise ValueError("layered delivery requires the complete frozen source bank")
    return {
        "schema_version": "ict_structured_foundation_v1",
        "basis": "existing_researcher_source_synthesis_not_author_software_rules",
        "full_concepts": copy.deepcopy(bank["full_concepts"]),
        "full_experiences": copy.deepcopy(bank["full_experiences"]),
        "claim_boundaries": copy.deepcopy(bank["claim_boundaries"]),
        "catalog": {
            key: copy.deepcopy(value)
            for key, value in knowledge["catalog"].items()
            if key != "case_assignments"
        },
        "source_discovery": {
            "core_unit_count": len(bank["effective_units"]),
            "full_title_index_resource_group": "source_reference_index",
            "search_tool": "get_reference_index",
            "instruction": "Full source titles/dependencies remain optional frozen index. All conceptual and scenario teaching stays mandatory; use literal search or the full index to discover other sources without market-type restrictions.",
        },
        "source_reading_requirement": "Foundation is orientation, not a replacement for detailed teaching. Before applying any source-specific condition, variant, confirmation, invalidation or management claim, read its complete effective source closure, current audit and unresolved boundaries using get_knowledge_page. Never interpret a concept synopsis as overriding source limits. Partial pages do not authorize source citations. Source selection is your judgment; no code selects a setup.",
        "runtime_ready": False,
        "quality_parity_validated": False,
    }


# Closed list of source-locator / original-version audit fields. Any new or
# unknown field automatically stays mandatory. Teaching text is never rewritten.
DEFERRED_UNIT_FIELDS = frozenset(
    {
        "source_record_sha256",
        "effective_content_sha256",
        "source_limits",
        "cue_ids",
        "cue_range",
        "source_locators",
        "source",
        "source_ids",
        "episode",
        "lesson_id",
        "edition",
        "origin_edition",
        "prior_integration_edition",
        "origin_knowledge_ids",
        "origin_requires",
    }
)
DEFERRED_KNOWLEDGE_FIELDS = frozenset(
    {
        "full_cases",
        "public_source_records",
        "supplementary_transcripts",
        "related_case_index",
        "frames",
        "extra_evidence_files",
        "audit_evidence_index",
        "supplementary_transcript_paths",
        "original_unit_index",
        "original_corrections",
        "source_record_path_base",
        "payload_sha256",
    }
)


DEFERRED_AUDIT_FIELDS = frozenset(
    {
        "evidence_urls",
        "evidence_local",
        "evidence_files",
        "original_record_sha256",
        "frames",
        "actual_frames_viewed",
        "cue_range",
        "cue_ranges_reviewed",
        "sampled_cue",
    }
)


def _encoded(value):
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def _claim_index(claims):
    index = {row["id"]: row for row in claims}
    if len(index) != len(claims):
        raise ValueError("duplicate source claim identity")
    return index


def build_claim_projection(catalog, claims):
    """Opt-in lossless editorial projection; existing runtime policies stay unchanged."""
    index = _claim_index(claims)
    rows = []
    for link in catalog["claim_links"]:
        source = index.get(link["id"])
        shared = sorted(
            key
            for key, value in link.items()
            if key != "id"
            and source is not None
            and key in source
            and _encoded(value) == _encoded(source[key])
        )
        rows.append(
            {
                "source_claim_id": link["id"] if shared else None,
                "source_claim_sha256": (
                    hashlib.sha256(_encoded(source)).hexdigest() if shared else None
                ),
                "shared_field_names": shared,
                "retained_fields": {
                    key: copy.deepcopy(value) for key, value in link.items() if key not in shared
                },
            }
        )
    result = {
        "schema_version": "ict_claim_field_projection_v1",
        "catalog_without_claim_links": {
            key: copy.deepcopy(value) for key, value in catalog.items() if key != "claim_links"
        },
        "claim_links": rows,
        "original_catalog_sha256": hashlib.sha256(_encoded(catalog)).hexdigest(),
    }
    if _encoded(restore_claim_projection(result, claims)) != _encoded(catalog):
        raise ValueError("claim projection did not preserve original catalog")
    return result


def restore_claim_projection(projection, claims):
    """Reconstruct all original fields; source drift never silently changes a restriction."""
    if projection["schema_version"] != "ict_claim_field_projection_v1":
        raise ValueError("unknown claim projection")
    index = _claim_index(claims)
    result = copy.deepcopy(projection["catalog_without_claim_links"])
    if "claim_links" in result:
        raise ValueError("claim projection catalog collision")
    links = []
    for row in projection["claim_links"]:
        fields = row["shared_field_names"]
        link = copy.deepcopy(row["retained_fields"])
        if len(fields) != len(set(fields)) or set(fields) & link.keys():
            raise ValueError("claim projection duplicate or colliding field")
        if fields:
            source = index.get(row["source_claim_id"])
            if (
                source is None
                or row["source_claim_id"] != link["id"]
                or hashlib.sha256(_encoded(source)).hexdigest() != row["source_claim_sha256"]
            ):
                raise ValueError("claim projection source differs")
            if not set(fields) <= source.keys() or "id" in fields:
                raise ValueError("claim projection source field missing")
            link.update({key: copy.deepcopy(source[key]) for key in fields})
        elif row["source_claim_id"] is not None or row["source_claim_sha256"] is not None:
            raise ValueError("claim projection empty reference differs")
        links.append(link)
    result["claim_links"] = links
    if hashlib.sha256(_encoded(result)).hexdigest() != projection["original_catalog_sha256"]:
        raise ValueError("claim projection reconstructed catalog differs")
    return result


def build_delivery(knowledge):
    """Keep every effective teaching record; defer provenance without deleting it.

    Current ambiguity decisions and professional restrictions stay mandatory.
    Superseded original corrections remain readable with the complete source.
    This projection is not approved as semantically non-inferior or production.
    """
    original = copy.deepcopy({"knowledge": knowledge["knowledge"], "catalog": knowledge["catalog"]})
    reading = {
        key: copy.deepcopy(value)
        for key, value in knowledge["knowledge"].items()
        if key not in DEFERRED_KNOWLEDGE_FIELDS
    }
    reading["effective_units"] = [
        {key: copy.deepcopy(value) for key, value in row.items() if key not in DEFERRED_UNIT_FIELDS}
        for row in knowledge["knowledge"]["effective_units"]
    ]
    if "ambiguity_decisions" in reading:
        reading["ambiguity_decisions"] = [
            {key: value for key, value in row.items() if key not in DEFERRED_AUDIT_FIELDS}
            for row in reading["ambiguity_decisions"]
        ]
    catalog = {
        key: copy.deepcopy(value)
        for key, value in knowledge["catalog"].items()
        if key != "case_assignments"
    }
    mandatory = {"knowledge": reading, "catalog": catalog}
    return {
        "policy": "teaching_view_research_v1",
        "runtime_ready": False,
        "mandatory": mandatory,
        "optional": original,
        "coverage": {
            key: len(reading.get(key, []))
            for key in ("effective_units", "full_concepts", "full_experiences", "claim_boundaries")
        },
        "original_sha256": hashlib.sha256(_encoded(original)).hexdigest(),
        "mandatory_sha256": hashlib.sha256(_encoded(mandatory)).hexdigest(),
        "bytes": {"original": len(_encoded(original)), "mandatory": len(_encoded(mandatory))},
        "deferred_fields": {
            "units": sorted(DEFERRED_UNIT_FIELDS),
            "ambiguity_audit": sorted(DEFERRED_AUDIT_FIELDS),
            "knowledge": sorted(DEFERRED_KNOWLEDGE_FIELDS),
            "catalog": ["case_assignments"],
        },
        "boundary": "Every retained value is original and exact; all source fields remain readable. Metadata deferral is a research delivery choice, not proven model quality parity.",
        "correction_priority": "For the same identified source object, a verified current ambiguity decision takes priority over its superseded original correction. Preserve all current decisions and application restrictions. Unknown claims/conflicts stay unknown; this is not a rule that newer authors or methods win.",
    }


def pack_complete_sections(resources, *, max_bytes=70_000):
    """Losslessly group adjacent complete sections, reducing tiny tool responses."""
    packed, batch = [], []

    def emit():
        if not batch:
            return
        content = {"complete_sections": list(batch)}
        packed.append(
            {
                "group": "complete_teaching_sections",
                "content": content,
                "sha256": hashlib.sha256(_encoded(content)).hexdigest(),
            }
        )
        batch.clear()

    optional = []
    for row in resources:
        if not row.get("mandatory", True):
            optional.append(row)
            continue
        section = {"group": row["group"], "content": row["content"]}
        if batch and len(_encoded([*batch, section])) > max_bytes:
            emit()
        batch.append(section)
    emit()
    return [{**row, "id": f"r{index:04}"} for index, row in enumerate([*packed, *optional])]

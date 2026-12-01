"""Bilingual discovery is scoped navigation, never substitute teaching or market labels."""

from __future__ import annotations

import hashlib

import pytest

from pa_agent.ict_bot.curated import EDITION_MANIFEST
from pa_agent.ict_bot.paging import canonical


def fixture_index(*, tamper_concept=False):
    from pa_agent.ict_bot.discovery import build_index

    concept = {"id": "ICT-C06", "title": "位置与目标", "body": "POI等待区域", "requires": []}
    bank = {
        "effective_units": [
            {
                "id": "AF01-K01",
                "title": "观察位置",
                "body": "POI等待反应",
                "conditions": ["obsolete condition"],
            },
            {"id": "AF01-K02", "title": "缩写未决", "body": "CB仍未核验"},
        ],
        "full_concepts": [concept],
        "full_cases": [],
        "full_experiences": [],
    }
    terms = {
        "schema_version": "ict_discovery_terms_v1",
        "edition_manifest_sha256": EDITION_MANIFEST,
        "entries": [
            {
                "id": "DISC-POI",
                "terms": ["POI", "Point of Interest", "兴趣区域"],
                "concept_ids": ["ICT-C06"],
                "source_concept_sha256": {
                    "ICT-C06": hashlib.sha256(canonical(concept)).hexdigest()
                },
                "basis": "editorial discovery association, not definition equivalence",
            }
        ],
    }
    raw = canonical(terms)
    if tamper_concept:
        concept["body"] = "unapproved source version"
    state = {
        "manifest_sha256": EDITION_MANIFEST,
        "validated": [
            {},
            bank,
            {},
            {},
            [
                {
                    "unit_id": "AF01-K01",
                    "field": "conditions",
                    "proposed_value": ["current condition"],
                }
            ],
            "",
        ],
    }
    return build_index(state, raw, expected_terms_sha256=hashlib.sha256(raw).hexdigest())


def test_bilingual_terms_find_exact_ids_and_explain_navigation_without_teaching():
    index = fixture_index()
    for query in ("Point of Interest", "兴趣区域", "poi"):
        result = index.search(query)
        assert "ICT-C06" in {r["id"] for r in result["matches"]}
        assert "AF01-K01" in {r["id"] for r in result["matches"]}
        assert result["knowledge_content_loaded"] is False
        assert all(r["match_reasons"] and "body" not in r for r in result["matches"])
    assert index.search("AF01-K01")["matches"][0]["id"] == "AF01-K01"


def test_empty_unknown_scope_and_ambiguous_abbreviation_never_expand_sources():
    index = fixture_index()
    assert index.search("nonexistent-knowledge")["matches"] == []
    with pytest.raises(ValueError, match="scope"):
        index.search("POI", source_scope="Brooks")
    result = index.search("CB")
    assert {r["id"] for r in result["matches"]} == {"AF01-K02"}
    assert index.search("ICT-C21")["matches"] == []


def test_current_fields_override_superseded_search_text_and_results_are_pageable():
    index = fixture_index()
    assert index.search("obsolete condition")["matches"] == []
    assert index.search("current condition")["matches"][0]["id"] == "AF01-K01"
    first = index.search("poi", limit=1)
    assert first["next_offset"] == 1
    second = index.search("poi", limit=1, offset=1)
    assert first["matches"][0]["id"] != second["matches"][0]["id"]
    first["matches"][0]["id"] = "mutated"
    assert index.search("poi", limit=1)["matches"][0]["id"] != "mutated"


def test_term_identity_and_source_record_drift_are_rejected():
    from pa_agent.ict_bot.discovery import build_index

    with pytest.raises(ValueError, match="identity"):
        build_index({}, b"{}")
    with pytest.raises(ValueError, match="concept identity"):
        fixture_index(tamper_concept=True)

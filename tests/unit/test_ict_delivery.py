from pa_agent.ict_bot import delivery
from tests.unit.test_ict_decision import inputs


def test_teaching_projection_preserves_unknown_and_every_professional_field():
    knowledge = inputs()[1]
    source = knowledge["knowledge"]["effective_units"][0]
    source.update(
        body="exact teaching",
        conditions=["condition"],
        misuse=["counterexample"],
        limits=["limit"],
        requires=["other"],
        epistemic_scope="author claim",
        new_professional_field="must remain",
        source_record_sha256="audit-hash",
    )
    projected = delivery.build_delivery(knowledge)
    unit = projected["mandatory"]["knowledge"]["effective_units"][0]
    assert {key: unit[key] for key in source if key != "source_record_sha256"} == {
        key: value for key, value in source.items() if key != "source_record_sha256"
    }
    assert "source_record_sha256" not in unit
    assert projected["optional"]["knowledge"] == knowledge["knowledge"]
    assert projected["runtime_ready"] is False


def test_catalog_models_management_scenarios_and_all_claims_remain_complete():
    knowledge = inputs()[1]
    knowledge["catalog"].update(
        case_assignments=[{"id": "case", "source_limits": ["not replay"]}],
        claim_links=[{"id": "claim", "unknown_claims": ["unknown"]}],
    )
    projected = delivery.build_delivery(knowledge)
    catalog = projected["mandatory"]["catalog"]
    for key in ("models", "scenarios", "management_actions", "claim_links"):
        assert catalog[key] == knowledge["catalog"][key]
    assert (
        projected["optional"]["catalog"]["case_assignments"]
        == knowledge["catalog"]["case_assignments"]
    )


def test_complete_real_knowledge_keeps_every_unit_and_its_semantic_fields():
    from pa_agent.ict_bot.study import load_knowledge

    knowledge = load_knowledge()
    view = delivery.build_delivery(knowledge)
    assert view["coverage"]["effective_units"] == 308
    assert view["coverage"]["full_concepts"] == 20
    assert view["coverage"]["full_experiences"] == 14
    for source, projected in zip(
        knowledge["knowledge"]["effective_units"],
        view["mandatory"]["knowledge"]["effective_units"],
        strict=True,
    ):
        for key in source.keys() - delivery.DEFERRED_UNIT_FIELDS:
            assert projected[key] == source[key]


def test_audit_restrictions_remain_mandatory_even_if_absent_from_the_current_body():
    knowledge = inputs()[1]
    audit = {
        "id": "audit-a",
        "decision": "exact decision",
        "application_restriction": "unique limit",
        "review_scope": "text only",
        "audio_checked": False,
        "evidence_files": ["old/file"],
    }
    knowledge["knowledge"]["ambiguity_decisions"] = [audit]
    view = delivery.build_delivery(knowledge)
    assert view["mandatory"]["knowledge"]["ambiguity_decisions"][0] == {
        key: value for key, value in audit.items() if key != "evidence_files"
    }
    assert view["optional"]["knowledge"]["ambiguity_decisions"] == [audit]


def test_packing_is_lossless_and_preserves_every_professional_section_in_order():
    rows = [
        {
            "group": f"section-{i}",
            "content": {"body": "original", "limit": i},
            "sha256": "old",
            "id": str(i),
        }
        for i in range(5)
    ]
    rows.append({"group": "original", "content": {"raw": True}, "mandatory": False, "id": "old"})
    packed = delivery.pack_complete_sections(rows, max_bytes=150)
    restored = [
        section
        for row in packed
        if row.get("mandatory", True)
        for section in row["content"]["complete_sections"]
    ]
    assert restored == [{"group": row["group"], "content": row["content"]} for row in rows[:-1]]
    assert packed[-1]["content"] == rows[-1]["content"]
    assert packed[-1]["mandatory"] is False

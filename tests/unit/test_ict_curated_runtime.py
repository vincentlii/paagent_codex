import json

import pytest

from tests.unit.test_ict_curated_edition import edition_fixture, sha


def test_concepts_read_recursive_concepts_and_current_source_dependencies(tmp_path):
    from pa_agent.ict_bot.curated import CuratedKnowledge
    from tests.unit.test_ict_curated_edition import seal, write

    root, source = edition_fixture(tmp_path)
    bank = json.loads((root / "source_bank.json").read_text())
    bank["full_concepts"] = [
        {"id": "ICT-C01", "requires": [], "knowledge_ids": ["AF01-K01"], "body": "full first"},
        {
            "id": "ICT-C02",
            "requires": ["ICT-C01"],
            "knowledge_ids": [],
            "public_supplement_ids": ["AF01-K02"],
            "body": "full second",
        },
    ]
    write(root / "source_bank.json", bank)
    identity = json.loads((root / "source_identity.json").read_text())
    identity["source_bank_sha256"] = sha(root / "source_bank.json")
    write(root / "source_identity.json", identity)
    seal(root)
    frozen = CuratedKnowledge.load(
        root,
        source_root=source,
        expected_manifest_sha256=sha(root / "manifest.json"),
        expected_source_manifest_sha256=sha(source / "manifest.json"),
    )
    result = frozen.read(concept_id="ICT-C02")
    assert {c["id"] for c in result["full_concepts"]} == {"ICT-C01", "ICT-C02"}
    assert {u["id"] for u in result["current_reading_units"]} == {"AF01-K01", "AF01-K02"}
    assert result["current_reading_units"][0]["conditions"] == ["bounded correction"]
    assert result["concept_content_loaded"] is True
    with pytest.raises(ValueError, match="concept"):
        frozen.read(concept_id="ICT-C21")


def test_verified_state_can_reopen_without_source_files_and_rejects_drift(tmp_path):
    import hashlib

    from pa_agent.ict_bot.curated import CuratedKnowledge
    from pa_agent.ict_bot.paging import canonical

    root, source = edition_fixture(tmp_path)
    edition_sha, parent_sha = sha(root / "manifest.json"), sha(source / "manifest.json")
    original = CuratedKnowledge.load(
        root,
        source_root=source,
        expected_manifest_sha256=edition_sha,
        expected_source_manifest_sha256=parent_sha,
    )
    state = original.freeze()
    expected = hashlib.sha256(canonical(state)).hexdigest()
    (root / "source_bank.json").unlink()
    restored = CuratedKnowledge.from_frozen(
        state,
        expected_sha256=expected,
        expected_manifest_sha256=edition_sha,
        expected_source_manifest_sha256=parent_sha,
    )
    assert restored.read(case_id="AF01-C01") == original.read(case_id="AF01-C01")
    state["validated"][1]["effective_units"][0]["conditions"] = ["tampered"]
    with pytest.raises(ValueError, match="identity"):
        CuratedKnowledge.from_frozen(
            state,
            expected_sha256=expected,
            expected_manifest_sha256=edition_sha,
            expected_source_manifest_sha256=parent_sha,
        )


def test_curated_runtime_freezes_verified_data_and_never_reloads_changed_files(tmp_path):
    from pa_agent.ict_bot.curated import CuratedKnowledge

    root, source = edition_fixture(tmp_path)
    frozen = CuratedKnowledge.load(
        root,
        source_root=source,
        expected_manifest_sha256=sha(root / "manifest.json"),
        expected_source_manifest_sha256=sha(source / "manifest.json"),
    )
    original = frozen.read(case_id="AF01-C01")
    (root / "source_bank.json").write_text("tampered", encoding="utf8")
    assert frozen.read(case_id="AF01-C01") == original
    original["current_reading_units"][0]["conditions"] = ["mutated by caller"]
    assert frozen.read(case_id="AF01-C01")["current_reading_units"][0]["conditions"] == [
        "bounded correction"
    ]
    with pytest.raises(ValueError):
        CuratedKnowledge.load(
            root,
            source_root=source,
            expected_manifest_sha256=frozen.manifest_sha256,
            expected_source_manifest_sha256=sha(source / "manifest.json"),
        )


def test_curated_runtime_rejects_unapproved_edition_even_when_self_consistent(tmp_path):
    from pa_agent.ict_bot.curated import CuratedKnowledge

    root, source = edition_fixture(tmp_path)
    with pytest.raises(ValueError, match="pinned"):
        CuratedKnowledge.load(root, source_root=source)


def test_load_parses_the_same_member_bytes_that_passed_hash_validation(tmp_path, monkeypatch):
    from pathlib import Path

    from pa_agent.ict_bot.curated import CuratedKnowledge

    root, source = edition_fixture(tmp_path)
    edition_sha, parent_sha = sha(root / "manifest.json"), sha(source / "manifest.json")
    original = Path.read_bytes
    changed = False

    def read_then_change_file(path):
        nonlocal changed
        data = original(path)
        if path == (root / "unified_condition_index.json").resolve() and not changed:
            changed = True
            bank_path = root / "source_bank.json"
            bank = json.loads(original(bank_path))
            bank["effective_units"][0]["body"] = "unverified concurrent write"
            bank_path.write_text(json.dumps(bank), encoding="utf8")
            identity = json.loads((root / "source_identity.json").read_text())
            identity["source_bank_sha256"] = sha(bank_path)
            (root / "source_identity.json").write_text(json.dumps(identity), encoding="utf8")
        return data

    monkeypatch.setattr(Path, "read_bytes", read_then_change_file)
    try:
        frozen = CuratedKnowledge.load(
            root,
            source_root=source,
            expected_manifest_sha256=edition_sha,
            expected_source_manifest_sha256=parent_sha,
        )
    except ValueError:
        return  # A changed still-unread member must also fail closed.
    assert "unverified concurrent write" not in json.dumps(frozen.read(case_id="AF01-C01"))


def test_explicit_curated_command_reports_no_model_or_exchange_authority(tmp_path, capsys):
    from pa_agent.ict_bot import study

    # --edition is explicit; no implicit replacement of the existing observe source.
    study.main(
        [
            "curated",
            "--edition",
            str(study.PROJECT / "ict_bot/knowledge_base/releases/0.6.1-curated-teaching-research"),
            "--condition",
            "UK04",
        ]
    )
    result = json.loads(capsys.readouterr().out)
    assert result["release_id"] == "0.6.1-curated-teaching-research"
    assert result["model_called"] is False and result["exchange_execution_enabled"] is False
    assert result["reading"]["condition_metadata"]["id"] == "UK04"
    assert result["reading"]["editorial_corrections"]
    assert study.SOURCE.name == "0.5.0-experience-and-claim-boundaries"

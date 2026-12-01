"""Documentation generation preserves catalogue data and never revives retired views."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def generator(tmp_path, monkeypatch):
    source = ROOT / "ict_bot/application"
    spec = importlib.util.spec_from_file_location(
        "ict_docs_test_generator", source / "build_catalog.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    for name in ("catalog.json", "support_scope.json"):
        (inputs / name).write_bytes((source / name).read_bytes())
    monkeypatch.setattr(module, "HERE", inputs)
    return module, inputs


def test_generated_views_keep_ids_conditions_and_source_definitions(tmp_path, monkeypatch):
    module, inputs = generator(tmp_path, monkeypatch)
    catalog = json.loads((inputs / "catalog.json").read_bytes())
    support = json.loads((inputs / "support_scope.json").read_bytes())
    output = tmp_path / "views"
    documents = module.write_documents(catalog, output)
    assert set(documents) == {
        "MODEL_CATALOG.md",
        "generated/CASE_COVERAGE.md",
        "generated/CLAIM_LINKS.md",
    }
    assert {p.relative_to(output).as_posix() for p in output.rglob("*.md")} == set(documents)
    model = documents["MODEL_CATALOG.md"]
    for group in ("models", "scenarios", "management_actions"):
        assert all(row["id"] in model for row in catalog[group])
    for row in catalog["models"]:
        for field in (
            "decision_sequence",
            "risk_and_management",
            "invalidation",
            "abstain_conditions",
            "limits",
        ):
            assert all(value in model for value in row[field])
        assert all(identity in model for identity in row["unit_ids"] + row["case_ids"])
    for row in catalog["management_actions"]:
        assert row["principle"] in model
        assert all(value in model for value in row["excluded_inferences"])
    for row in support["cases"]:
        assert row["id"] in documents["generated/CASE_COVERAGE.md"]
        assert row["knowledge_use"] in documents["generated/CASE_COVERAGE.md"]
    assert all(row["id"] in documents["generated/CLAIM_LINKS.md"] for row in catalog["claim_links"])
    assert "固定0.5 catalog" in model and "完整条件" in model


def test_docs_only_never_rebuilds_catalog_or_mutates_its_inputs(tmp_path, monkeypatch):
    module, inputs = generator(tmp_path, monkeypatch)
    before = {p.name: p.read_bytes() for p in inputs.iterdir()}

    def forbidden():
        raise AssertionError("documentation maintenance must not rebuild runtime JSON")

    monkeypatch.setattr(module, "make_catalog", forbidden)
    module.main(["--docs-only", "--output", str(tmp_path / "views")])
    assert before == {p.name: p.read_bytes() for p in inputs.iterdir()}
    assert not any(
        (tmp_path / "views" / name).exists()
        for name in (
            "MODELS.md",
            "SCENARIOS.md",
            "MANAGEMENT.md",
            "CASE_COVERAGE.md",
            "CLAIM_LINKS.md",
        )
    )

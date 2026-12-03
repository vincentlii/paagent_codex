"""Unit tests for ICT documentation, Obsidian vault, and track governance checks."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load_checker():
    module_path = ROOT / "ict_bot/tools/check_documentation.py"
    spec = importlib.util.spec_from_file_location("ict_check_documentation_under_test", module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _build_minimal_repo(tmp_path: Path, checker) -> Path:
    """Create a minimal valid ICT repo layout for isolated checker unit tests."""
    # Obsidian team config
    obs = tmp_path / "ict_bot/.obsidian"
    obs.mkdir(parents=True)
    (obs / "app.json").write_text(
        json.dumps(
            {
                "useMarkdownLinks": True,
                "newLinkFormat": "relative",
                "attachmentFolderPath": "vault/assets",
            }
        ),
        encoding="utf-8",
    )
    (obs / "graph.json").write_text(json.dumps({"colorGroups": []}), encoding="utf-8")

    # 6 required vault cards
    vault = tmp_path / "ict_bot/vault"
    vault.mkdir(parents=True)
    for idx, name in enumerate(checker.VAULT_CARDS):
        (vault / name).write_text(
            f"---\n"
            f"doc_id: ict-card-{idx}\n"
            f"doc_type: card\n"
            f"title: Card {idx}\n"
            f"status: active\n"
            f"owner_scope: ict\n"
            f"owner_track: ict\n"
            f"updated: 2026-12-03\n"
            f"last_verified_at: 2026-12-03\n"
            f"verified_commit: 9670476\n"
            f"---\n\n"
            f"# Card {idx}\n\n"
            f"See [home](00_HOME_MOC.md).\n",
            encoding="utf-8",
        )

    # 4 legacy_readonly contracts
    app_dir = tmp_path / "ict_bot/application"
    app_dir.mkdir(parents=True)
    for rel in checker.LEGACY_READONLY_CONTRACTS:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            "---\n"
            "doc_type: legacy_contract\n"
            "status: legacy_readonly\n"
            "owner_scope: ict\n"
            "updated: 2026-12-03\n"
            "---\n\n# Legacy\n",
            encoding="utf-8",
        )

    # Minimal build_catalog.py + catalog.json + support_scope.json + generated view
    catalog_bytes = b'{"version": "test"}\n'
    (app_dir / "catalog.json").write_bytes(catalog_bytes)
    (app_dir / "support_scope.json").write_text(
        json.dumps({"legacy_catalog_sha256": _sha256(catalog_bytes)}),
        encoding="utf-8",
    )
    (app_dir / "build_catalog.py").write_text(
        'def render_documents(catalog):\n    return {"MODEL_CATALOG.md": "# Catalog\\n"}\n',
        encoding="utf-8",
    )
    (app_dir / "MODEL_CATALOG.md").write_bytes(b"# Catalog\n")

    # Minimal archive + original_audit + protected_original_files
    audit_rel = "ict_bot/work/pre_forward_20261101/pre_forward_requirements_audit.json"
    audit_bytes = json.dumps({"requirements": [{"evidence": []}]}).encode("utf-8")
    (tmp_path / audit_rel).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / audit_rel).write_bytes(audit_bytes)

    arch = tmp_path / "ict_bot/archive/documentation_20261102"
    snap_audit = arch / "snapshot" / audit_rel
    snap_audit.parent.mkdir(parents=True, exist_ok=True)
    snap_audit.write_bytes(audit_bytes)

    manifest = {
        "original_audit": audit_rel,
        "files": [
            {
                "original_path": audit_rel,
                "snapshot_path": f"snapshot/{audit_rel}",
                "sha256": _sha256(audit_bytes),
            }
        ],
        "protected_original_files": {
            "ict_bot/application/catalog.json": _sha256(catalog_bytes),
        },
        "retired_active_paths": {},
    }
    (arch / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return tmp_path


def test_repository_ict_documentation_and_vault_pass():
    checker = _load_checker()
    result = checker.check(root=ROOT)
    assert result["errors"] == []
    assert result["vault_cards_checked"] == 6
    assert result["legacy_contracts_checked"] == 4
    assert result["obsidian_config_ok"] is True
    assert result["wikilink_violations"] == 0
    assert result["track_path_violations"] == 0
    assert result["state_written"] is False


def test_all_six_vault_cards_are_not_gitignored():
    import subprocess

    checker = _load_checker()
    if not (ROOT / ".git").exists():
        pytest.skip("not inside a git checkout")
    cards = [f"ict_bot/vault/{name}" for name in checker.VAULT_CARDS]
    proc = subprocess.run(
        ["git", "-C", str(ROOT), "check-ignore", *cards],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.stdout.strip() == "", f"Vault cards unexpectedly gitignored: {proc.stdout}"


def test_ict_track_path_isolation_rejects_pa_and_shared_files():
    checker = _load_checker()
    paths = [
        "ict_bot/vault/00_HOME_MOC.md",
        "pa_agent/ict_bot/playbook/scenarios.py",
        "tests/unit/test_ict_documentation_and_vault.py",
        "pa_agent/ai/pa_provider_contracts.py",
        "docs/vault/00_HOME_MOC.md",
        "prompt_engineering/brooks/index.md",
        "pyproject.toml",
        "uv.lock",
        "tests/unit/test_pa_vault_governance.py",
    ]
    violations = checker.check_ict_track_paths("ict/phase0-vault-and-governance", paths)
    assert violations == paths[3:]
    assert checker.check_ict_track_paths("main", paths) == []
    assert checker.check_ict_track_paths("pa/v1-forward-dev", paths) == []
    assert checker.check_ict_track_paths("shared/phase0-gitignore", paths) == []


def test_minimal_repo_passes_baseline_and_preservation(tmp_path):
    checker = _load_checker()
    repo = _build_minimal_repo(tmp_path, checker)
    res = checker.check(preservation=True, root=repo, check_git_track=False)
    assert res["errors"] == []
    assert res["protected_originals_checked"] == 1


@pytest.mark.parametrize(
    ("body_snippet", "expected_error"),
    [
        ("See [[Wikilink Target]].\n", "wikilink forbidden"),
        ("See [missing](does_not_exist.md).\n", "broken link"),
        ("token: " + "sk-" + "A" * 24 + "\n", "possible credential"),
        ("-----BEGIN " + "OPENSSH PRIVATE KEY-----\n", "possible credential"),
        ("\n" * 120, "exceeds 120 lines"),
    ],
)
def test_vault_rejects_wikilinks_broken_links_credentials_and_oversized_handoff(
    tmp_path, body_snippet, expected_error
):
    checker = _load_checker()
    repo = _build_minimal_repo(tmp_path, checker)
    handoff = repo / "ict_bot/vault/05_AGENT_HANDOFF.md"
    handoff.write_text(handoff.read_text(encoding="utf-8") + body_snippet, encoding="utf-8")
    res = checker.check(root=repo, check_git_track=False)
    assert any(expected_error in err for err in res["errors"]), res["errors"]


def test_fenced_and_inline_code_examples_do_not_trigger_wikilink_false_positives(tmp_path):
    checker = _load_checker()
    repo = _build_minimal_repo(tmp_path, checker)
    card = repo / "ict_bot/vault/00_HOME_MOC.md"
    card.write_text(
        card.read_text(encoding="utf-8")
        + "\nInline `[[Example]]` is allowed.\n\n```md\n[[FencedExample]]\n[fake](missing.md)\n```\n",
        encoding="utf-8",
    )
    res = checker.check(root=repo, check_git_track=False)
    assert res["errors"] == []


def test_obsidian_app_json_and_legacy_readonly_enforcement(tmp_path):
    checker = _load_checker()
    repo = _build_minimal_repo(tmp_path, checker)
    (repo / "ict_bot/.obsidian/app.json").write_text(
        json.dumps({"useMarkdownLinks": False, "newLinkFormat": "shortest"}),
        encoding="utf-8",
    )
    (repo / "ict_bot/application/PAPER_ROUTE.md").write_text("# No Frontmatter\n", encoding="utf-8")
    res = checker.check(root=repo, check_git_track=False)
    assert res["obsidian_config_ok"] is False
    assert any("useMarkdownLinks" in err for err in res["errors"])
    assert any("newLinkFormat" in err for err in res["errors"])
    assert any("attachmentFolderPath" in err for err in res["errors"])
    assert any("legacy_readonly" in err for err in res["errors"])


def test_preservation_detects_tampering_and_supports_explicit_originals_root(tmp_path):
    checker = _load_checker()
    repo = _build_minimal_repo(tmp_path / "clean_wt", checker)
    orig = tmp_path / "originals_wt"
    extra_rel = "ict_bot/knowledge_base/releases/0.1.0-public-text.zip"
    extra_bytes = b"immutable-historical-archive-bytes"
    (orig / extra_rel).parent.mkdir(parents=True, exist_ok=True)
    (orig / extra_rel).write_bytes(extra_bytes)

    manifest_path = repo / "ict_bot/archive/documentation_20261102/manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["protected_original_files"][extra_rel] = _sha256(extra_bytes)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    # Without --originals-root, missing file MUST fail strictly (never silently skip)
    missing_res = checker.check(preservation=True, root=repo, check_git_track=False)
    assert any(extra_rel in err for err in missing_res["errors"])

    # With --originals-root pointing to exact original bytes, it passes
    ok_res = checker.check(preservation=True, root=repo, originals_root=orig, check_git_track=False)
    assert ok_res["errors"] == []
    assert ok_res["protected_originals_checked"] == 2

    # Tampering even 1 byte in originals_root MUST fail
    (orig / extra_rel).write_bytes(extra_bytes + b"!")
    tampered_res = checker.check(preservation=True, root=repo, originals_root=orig, check_git_track=False)
    assert any(extra_rel in err for err in tampered_res["errors"])

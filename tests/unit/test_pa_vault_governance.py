from pathlib import Path

import pytest

from tools.check_pa_vault import check_track_paths, check_vault, main

ROOT = Path(__file__).resolve().parents[2]


def test_repository_vault_passes_governance_checks():
    assert check_vault(ROOT) == []


def test_pa_track_rejects_ict_and_shared_dependency_changes():
    paths = [
        "ict_bot/README.md", "pa_agent/ict_bot/runtime.py",
        "tests/nested/test_ict_runtime.py", "tests/test_ict_other.py",
        "pyproject.toml", "uv.lock", "docs/vault/00_HOME_MOC.md",
        "tests/unit/test_headless_monitor.py", "tests/unit/test_icts.py",
    ]
    expected = paths[:6]
    assert check_track_paths("pa/v1-forward-dev", paths) == expected
    assert check_track_paths("hotfix/pa-vault", paths) == expected
    assert check_track_paths("ict/v0.8-dev", paths) == []


@pytest.mark.parametrize(
    ("text", "diagnostic"),
    [
        ("[broken](missing.md)", "missing relative target"),
        ("[[Internal link]]", "wikilink"),
        ("api_key = \"arbitrary-real-looking-value\"", "possible credential"),
        ("token: " + "sk-" + "A" * 24, "possible credential"),
        ("-----BEGIN " + "OPENSSH PRIVATE KEY-----", "possible credential"),
        ("---\nstatus: active\n---\n" + "\n" * 121, "120 lines"),
    ],
)
def test_vault_cli_reports_specific_invalid_changes(tmp_path, capsys, text, diagnostic):
    card = tmp_path / "docs/vault/05_AGENT_HANDOFF.md"
    card.parent.mkdir(parents=True)
    card.write_text(text, encoding="utf-8")
    assert main([str(tmp_path)]) == 1
    assert diagnostic in capsys.readouterr().err


def test_fenced_examples_are_excluded_from_navigation_checks(tmp_path):
    card = tmp_path / "docs/vault/05_AGENT_HANDOFF.md"
    card.parent.mkdir(parents=True)
    card.write_text(
        "~~~md\n[[Example]]\n[example](missing.md)\n~~~\n"
        "[working](<with space.md#example>)\n",
        encoding="utf-8",
    )
    card.with_name("with space.md").touch()
    assert not any(
        "missing relative target" in error or "wikilink" in error
        for error in check_vault(tmp_path)
    )


def test_vault_requires_archive_frontmatter_and_relative_obsidian_settings(tmp_path):
    archive = tmp_path / "docs/99_Archive/nested/legacy.md"
    archive.parent.mkdir(parents=True)
    archive.write_text("# Historical entry\n\nstatus: archived\n", encoding="utf-8")
    settings = tmp_path / "docs/.obsidian/app.json"
    settings.parent.mkdir(parents=True)
    settings.write_text('{"useMarkdownLinks": true, "newLinkFormat": "shortest"}', encoding="utf-8")
    errors = check_vault(tmp_path)
    assert any("archive requires status: archived" in error for error in errors)
    assert any("newLinkFormat" in error for error in errors)

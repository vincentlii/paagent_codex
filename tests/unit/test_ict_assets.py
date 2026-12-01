"""Portable, complete ICT assets keep pinned knowledge and historical budget intact."""

import json
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def assets(tmp_path_factory):
    from pa_agent.ict_bot.playbook.resources import build_assets

    root = tmp_path_factory.mktemp("portable") / "assets"
    return root, build_assets(root)


def test_asset_bundle_runs_full_teaching_without_checkout_defaults(assets, monkeypatch):
    from pa_agent.ict_bot.playbook import teaching
    from pa_agent.ict_bot.playbook.resources import load_settings, verify_assets
    from pa_agent.ict_bot.research_budget import HISTORY_SHA256, ResearchHistory

    root, manifest = assets
    assert not any(
        "__pycache__" in row["path"] or row["path"].endswith(".pyc") for row in manifest["members"]
    )
    original = teaching.load_teaching()
    monkeypatch.setattr(teaching, "CATALOG", Path("missing-checkout/catalog.json"))
    monkeypatch.setattr(teaching, "SOURCE", Path("missing-checkout/source"))
    bound = verify_assets(root)
    assert bound["teaching_sha256"] == manifest["teaching_sha256"]
    config = root.parent / "profile.json"
    config.write_text(
        json.dumps({"assets": {"root": "assets", "manifest_sha256": bound["manifest_sha256"]}}),
        encoding="utf8",
    )
    settings = load_settings(config)
    assert settings["teaching"] == original
    assert settings["assets"]["root"] == str(root.resolve())
    assert len(json.loads(settings["teaching"])["application_units"]) == 17
    history = ResearchHistory.from_bytes((root / "application/research_history.json").read_bytes())
    assert history.sha256 == HISTORY_SHA256


def test_assets_reject_modified_member_without_rewriting_original_release(assets):
    from pa_agent.ict_bot.playbook.resources import verify_assets

    root, _manifest = assets
    handbook = root / "application/PLAYBOOK_HANDBOOK.md"
    original = handbook.read_bytes()
    try:
        handbook.write_bytes(original + b"\naltered")
        with pytest.raises(ValueError, match=r"asset.*(hash|identity)"):
            verify_assets(root)
    finally:
        handbook.write_bytes(original)


def test_asset_builder_refuses_overwrite_and_manifest_path_escape(assets):
    from pa_agent.ict_bot.playbook.resources import build_assets, verify_assets

    root, _manifest = assets
    with pytest.raises(ValueError, match="exist"):
        build_assets(root)
    path = root / "manifest.json"
    original = path.read_bytes()
    value = json.loads(original)
    value["members"][0]["path"] = "../outside"
    try:
        path.write_text(json.dumps(value), encoding="utf8")
        with pytest.raises(ValueError, match="path"):
            verify_assets(root)
    finally:
        path.write_bytes(original)

import json
from pathlib import Path

import pytest

from pa_agent.ict_bot.study import inspect_input, load_knowledge

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "ict_bot/knowledge_base/releases/0.5.0-experience-and-claim-boundaries"
CATALOG = ROOT / "ict_bot/application/catalog.json"


def study_input():
    # New York 09:35 ET on a supplied calendar day; constructed engineering data.
    cutoff = 1_793_194_500_000
    return {
        "schema_version": "ict_study_input_v1",
        "cutoff_ms": cutoff,
        "frozen_at_ms": cutoff + 1000,
        "session": {
            "day": "2026-10-28",
            "open_ms": cutoff - 300_000,
            "close_ms": cutoff + 385 * 60_000,
        },
        "required_windows": {"US100-USDT-SWAP": {"5m": 1}},
        "bars": [
            {
                "symbol": "US100-USDT-SWAP",
                "timeframe": "5m",
                "open_ms": cutoff - 300_000,
                "close_ms": cutoff,
                "known_at_ms": cutoff + 500,
                "open": "100",
                "high": "103",
                "low": "99",
                "close": "102",
                "confirmed": True,
            }
        ],
        "profile": {
            "bot_id": "zeussy_ict",
            "model": "gpt-6-luna",
            "effort": "xhigh",
            "mode": "offline_observation",
            "market_applicability_verified": False,
        },
    }


def test_knowledge_keeps_effective_semantics_limits_and_uncertainties():
    result = load_knowledge(CATALOG, SOURCE)
    assert result["runtime_ready"] is False
    assert len(result["catalog"]["models"]) == 2
    assert result["knowledge"]["effective_units"]
    assert result["knowledge"]["claim_boundaries"]
    assert result["knowledge"]["full_experiences"]
    assert "full_units" not in result["knowledge"]
    assert "first_answers" not in json.dumps(result, ensure_ascii=False)


def test_observe_command_can_be_restarted_without_llm_or_orders(tmp_path):
    payload = study_input()
    first = inspect_input(
        payload, state_path=tmp_path / "state.sqlite", catalog_path=CATALOG, source_root=SOURCE
    )
    assert first["wake"]["status"] == "ready"
    assert first["model_called"] is False and first["exchange_execution_enabled"] is False
    assert first["packet"]["data_ready"] is True
    second = inspect_input(
        payload, state_path=tmp_path / "state.sqlite", catalog_path=CATALOG, source_root=SOURCE
    )
    assert second["wake"]["status"] == "duplicate"


def test_incomplete_data_never_creates_a_ready_model_task(tmp_path):
    payload = study_input()
    payload["required_windows"]["US500-USDT-SWAP"] = {"5m": 1}
    result = inspect_input(
        payload, state_path=tmp_path / "state.sqlite", catalog_path=CATALOG, source_root=SOURCE
    )
    assert result["wake"]["status"] == "unavailable_input"
    assert result["packet"]["data_ready"] is False


def test_unknown_input_version_or_mode_cannot_enable_exchange_execution(tmp_path):
    for update in ({"schema_version": "unknown"}, {"execute": True}):
        with pytest.raises(ValueError):
            inspect_input(
                study_input() | update,
                state_path=tmp_path / "state.sqlite",
                catalog_path=CATALOG,
                source_root=SOURCE,
            )


def test_source_manifest_tampering_is_blocked_before_task_creation(tmp_path):
    (tmp_path / "manifest.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="manifest"):
        load_knowledge(CATALOG, tmp_path)


def test_reserved_job_retains_exact_packet_and_catalog_across_restart(tmp_path):
    from pa_agent.ict_bot.wake import WakePolicy, WakeStore

    result = inspect_input(
        study_input(),
        state_path=tmp_path / "state.sqlite",
        catalog_path=CATALOG,
        source_root=SOURCE,
    )
    s = WakeStore(tmp_path / "state.sqlite", result["scope"], WakePolicy())
    job = s.job(result["wake"]["job_id"])
    assert job["frozen_context"]["packet_digest"] == result["packet_digest"]
    assert job["frozen_context"]["packet"] == result["packet"]
    assert job["frozen_context"]["catalog_sha256"] == result["catalog_sha256"]


def test_public_exported_facts_are_accepted_without_losing_identity(tmp_path):
    from decimal import Decimal

    from pa_agent.ict_bot.snapshot import Candle

    payload = study_input()
    row = payload["bars"][0]
    source = Candle(
        **{
            key: Decimal(value) if key in ("open", "high", "low", "close") else value
            for key, value in row.items()
        }
    )
    payload["bars"] = [source.to_dict()]
    result = inspect_input(
        payload, state_path=tmp_path / "state.sqlite", catalog_path=CATALOG, source_root=SOURCE
    )
    assert result["packet"]["data_ready"] is True


def test_explicit_knowledge_paths_work_outside_source_checkout(tmp_path, monkeypatch):
    from pa_agent.ict_bot import study

    monkeypatch.setattr(study, "PROJECT", tmp_path / "no-checkout-here")
    result = study.load_knowledge(CATALOG, SOURCE)
    assert result["catalog"]["source_release_id"].startswith("0.5.0")


def test_nested_source_reader_is_verified_before_any_release_code_runs(tmp_path, monkeypatch):
    from pa_agent.ict_bot import study

    manifest_bytes = (SOURCE / "manifest.json").read_bytes()
    (tmp_path / "manifest.json").write_bytes(manifest_bytes)
    for member in json.loads(manifest_bytes)["members"]:
        if member["path"].endswith(".py"):
            target = tmp_path / member["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((SOURCE / member["path"]).read_bytes())
    (tmp_path / "source_snapshot/library_tool.py").write_text("raise RuntimeError('tampered')")
    called = []
    monkeypatch.setattr(study, "_module", lambda *args: called.append(args))
    monkeypatch.setattr(study.loader, "load_catalog", lambda *args, **kwargs: {})
    with pytest.raises(ValueError, match="reader"):
        study.load_knowledge(CATALOG, tmp_path)
    assert called == []


def test_scope_freezes_runtime_identity_and_does_not_reuse_changed_code(tmp_path, monkeypatch):
    from pa_agent.ict_bot import study

    monkeypatch.setattr(study, "runtime_digest", lambda: "1" * 64, raising=False)
    first = study.inspect_input(study_input(), state_path=tmp_path / "state.sqlite")
    monkeypatch.setattr(study, "runtime_digest", lambda: "2" * 64)
    second = study.inspect_input(study_input(), state_path=tmp_path / "state.sqlite")
    assert first["scope"] != second["scope"]
    assert first["runtime_sha256"] == "1" * 64

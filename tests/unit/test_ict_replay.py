import json

import pytest

from pa_agent.ict_bot.replay import replay
from pa_agent.ict_bot.study import main

BASE = 1_793_194_500_000


def document():
    return {
        "schema_version": "ict_replay_input_v1",
        "basis": "constructed_engineering_fixture",
        "plan": {
            "id": "p1",
            "symbol": "US100-USDT-SWAP",
            "side": "buy",
            "entry": "100",
            "stop": "95",
            "target": "110",
            "available_ms": BASE + 1000,
            "expires_ms": BASE + 600_000,
        },
        "events": [
            {
                "kind": "bar",
                "value": {
                    "symbol": "US100-USDT-SWAP",
                    "timeframe": "1m",
                    "open_ms": BASE + 60_000,
                    "close_ms": BASE + 120_000,
                    "known_at_ms": BASE + 120_000,
                    "open": "100",
                    "high": "111",
                    "low": "99",
                    "close": "110",
                    "confirmed": True,
                },
            }
        ],
    }


def test_replay_labels_engineering_input_and_never_claims_real_profit():
    result = replay(document())
    assert result["input_basis"] == "constructed_engineering_fixture"
    assert result["simulation"]["gross_r"] == "2"
    assert result["simulation"]["net_r"] is None
    assert result["market_evidence"] is False and result["model_called"] is False
    assert result == replay(document())


def test_unknown_schema_basis_and_events_are_rejected():
    for update in (
        {"schema_version": "unknown"},
        {"basis": "real_fills"},
        {"execute": True},
        {"events": [{"kind": "trade", "value": {}}]},
    ):
        with pytest.raises(ValueError):
            replay(document() | update)


def test_cli_runs_replay_without_model_credentials(tmp_path, capsys):
    target = tmp_path / "replay.json"
    target.write_text(json.dumps(document()), encoding="utf-8")
    main(["simulate", "--input", str(target)])
    result = json.loads(capsys.readouterr().out)
    assert result["model_called"] is False

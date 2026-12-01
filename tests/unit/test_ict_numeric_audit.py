"""Audit checks source bytes and independent arithmetic, not just snapshot hashes."""

import hashlib
import json
from datetime import date

import pytest

from ict_bot.tools import audit_playbook_numeric as audit
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, ny_at
from pa_agent.ict_bot.playbook.runner import digest, transport_json


def captured(root):
    root.mkdir()
    start, end = ny_at(date(2026, 11, 3), 0), ny_at(date(2026, 11, 6), 0)
    manifest = {"protocol": audit.PROTOCOL, "source": "engineering_fixture", "responses": []}
    for index, market in enumerate(XYZ):
        payload = [
            {
                "s": market,
                "i": "1m",
                "t": stamp,
                "T": stamp + MINUTE - 1,
                "o": str(101 + [0, 20, 40, 10, 30, 0][((stamp - start) // (15 * MINUTE)) % 6]),
                "h": str(103 + [0, 20, 40, 10, 30, 0][((stamp - start) // (15 * MINUTE)) % 6]),
                "l": str(100 + [0, 20, 40, 10, 30, 0][((stamp - start) // (15 * MINUTE)) % 6]),
                "c": str(102 + [0, 20, 40, 10, 30, 0][((stamp - start) // (15 * MINUTE)) % 6]),
                "v": "2.5",
            }
            for stamp in range(start, end, MINUTE)
        ]
        raw = transport_json(payload).encode()
        name = f"candles-{index}.json"
        (root / name).write_bytes(raw)
        manifest["responses"].append(
            {
                "market": market,
                "file": name,
                "endpoint": audit.ENDPOINT,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "started": end + 1,
                "received": end + 1000 + index,
            }
        )
    (root / "capture.json").write_text(transport_json(manifest), encoding="utf-8")
    return root


def test_fifty_values_trace_to_exact_source_rows_and_actual_tool_delivery(tmp_path):
    root = captured(tmp_path / "capture")
    result = audit.verify(root, tmp_path / "audit")
    assert result["complete"] and result["verified_numbers"] == 74
    assert result["source"] == "engineering_fixture"
    assert len({sample["kind"] for sample in result["samples"]}) >= 7
    assert sum(row.get("category") == "geometry" for row in result["samples"]) == 24
    assert len(result["provenance"]) == 14
    assert all(
        row["known"] <= result["asof"] and row["parents"] for row in result["provenance"].values()
    )
    assert len(json.loads((tmp_path / "audit/tool_audit.json").read_bytes())) == 4
    with pytest.raises(FileExistsError):
        audit.verify(root, tmp_path / "audit")


def test_original_byte_tamper_is_rejected(tmp_path):
    root = captured(tmp_path / "capture")
    with (root / "candles-0.json").open("ab") as stream:
        stream.write(b" ")
    with pytest.raises(ValueError, match="hash"):
        audit.verify(root, tmp_path / "audit")
    assert not (tmp_path / "audit").exists()


def test_consistently_rehashed_wrong_fact_fails_independent_source_math(tmp_path, monkeypatch):
    root = captured(tmp_path / "capture")
    real_brief = audit.brief

    def wrong(*args, **kwargs):
        value = real_brief(*args, **kwargs)
        for row in value["markets"][XYZ[0]]["frames"]["5"]:
            row["c"] = "100"
        value["snapshot"] = digest({key: item for key, item in value.items() if key != "snapshot"})
        return value

    monkeypatch.setattr(audit, "brief", wrong)
    with pytest.raises(ValueError, match="source arithmetic"):
        audit.verify(root, tmp_path / "audit")


def test_wrong_geometry_with_valid_snapshot_hash_is_rejected(tmp_path, monkeypatch):
    from decimal import Decimal

    root = captured(tmp_path / "capture")
    real_brief = audit.brief

    def wrong(*args, **kwargs):
        value = real_brief(*args, **kwargs)
        for row in value["markets"][XYZ[0]]["candidates"]:
            if row["kind"] in ("gap_up", "gap_down", "local_high", "local_low"):
                row["midpoint"] = str(Decimal(row["midpoint"]) + 1)
        value["snapshot"] = digest({key: item for key, item in value.items() if key != "snapshot"})
        return value

    monkeypatch.setattr(audit, "brief", wrong)
    with pytest.raises(ValueError, match="geometry numeric trace"):
        audit.verify(root, tmp_path / "audit")

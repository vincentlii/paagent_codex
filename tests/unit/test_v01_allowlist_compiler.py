import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from pa_agent.execution.demo_contracts import DemoConfig
from tools.compile_v01_capability_allowlist import EVIDENCE, compile_allowlist, main, verify_git_execution_unchanged

ROOT = Path(__file__).resolve().parents[2]
RECEIPTS = ROOT / "docs/quality/evidence"


def test_compiles_exact_field_verified_matrix_and_hashes():
    report = compile_allowlist(RECEIPTS)
    values = report["demo_config"]
    config = DemoConfig.model_validate(values)
    expected = {
        (symbol, mode, binding)
        for symbol in ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "XAU-USDT-SWAP")
        for mode in ("limit", "trigger")
        for binding in ("entry_attached", "independent")
    }
    assert {
        (case.inst_id, case.disposition, case.protection_binding)
        for case in config.mixed_exit_acceptances
    } == expected
    assert set(config.trigger_accepted_symbols) == set(config.independent_accepted_symbols) == {
        "BTC-USDT-SWAP", "ETH-USDT-SWAP", "XAU-USDT-SWAP",
    }
    assert not config.entry_enabled and config.cutover_id == ""
    assert len(report["matrix_evidence"]) == 12
    assert report["lifecycle"]["btc_partial_fill"] == "0.04"
    assert report["evidence_sha256"] == {
        name: hashlib.sha256((RECEIPTS / name).read_bytes()).hexdigest()
        for name in EVIDENCE.values()
    }


@pytest.fixture
def receipts(tmp_path):
    for name in EVIDENCE.values():
        shutil.copyfile(RECEIPTS / name, tmp_path / name)
    return tmp_path


def change(receipts, key, mutate):
    path = receipts / EVIDENCE[key]
    document = json.loads(path.read_bytes())
    mutate(document)
    path.write_text(json.dumps(document), encoding="utf-8")


@pytest.mark.parametrize(
    ("key", "mutation", "marker"),
    [
        ("limit", lambda d: d["ordinary_limits"]["cases"].pop(), "missing matrix combinations"),
        ("trigger_rechecks", lambda d: d["cases"][0].update(protected_contracts="0"), "protected quantity"),
        ("trigger_first", lambda d: d["isolated_okx_demo"]["cases"][2].update(native_protection_id_verified=False),
         "native protection identity"),
        ("partial", lambda d: d["successful_case"].update(protection_reduce_only=False), "partial reduce-only"),
        ("partial", lambda d: d["successful_case"].update(protected="0.06"), "partial quantities"),
        ("market_stop", lambda d: d["initial_round"]["first_stop_case"].update(exit_type="limit"), "market stop"),
        ("limit_tp", lambda d: d["take_profit"].update(flat=False), "limit take-profit"),
    ],
)
def test_compiler_fails_closed_without_confirmation(receipts, key, mutation, marker):
    change(receipts, key, mutation)
    with pytest.raises(ValueError, match=marker):
        compile_allowlist(receipts)


def test_cli_does_not_emit_partial_allowlist_for_missing_receipt(receipts, capsys):
    (receipts / EVIDENCE["partial"]).unlink()
    with pytest.raises(SystemExit) as exc:
        main(["--evidence-dir", str(receipts)])
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out and EVIDENCE["partial"] in captured.err


def test_git_verification_covers_the_execution_tree(tmp_path):
    git = ["git", "-C", str(tmp_path)]
    subprocess.run(git + ["init", "-q"], check=True)
    execution = tmp_path / "pa_agent/execution/worker.py"
    execution.parent.mkdir(parents=True)
    execution.write_text("policy = 1\n", encoding="utf-8")
    subprocess.run(git + ["add", "."], check=True)
    subprocess.run(git + ["-c", "user.name=fixture", "-c", "user.email=fixture@example.test",
                          "commit", "-qm", "baseline"], check=True)
    assert verify_git_execution_unchanged(tmp_path, "HEAD")["tracked_execution_unchanged"] is True
    execution.write_text("policy = 2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="execution tree changed"):
        verify_git_execution_unchanged(tmp_path, "HEAD")


def test_receipt_content_must_match_frozen_baseline_even_if_claims_look_valid(receipts):
    path = receipts / EVIDENCE["limit"]
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="frozen receipt hash"):
        compile_allowlist(receipts)

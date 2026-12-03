"""Compile the existing OKX Demo V01 receipts into an offline capability fragment."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from decimal import Decimal, InvalidOperation
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.execution.demo_contracts import DemoConfig, MixedExitAcceptance  # noqa: E402

EVIDENCE = {
    "limit": "pa_vpa_v1_v01_8fd6136_limit_matrix_and_btc_trigger_recovery.json",
    "trigger_first": "pa_vpa_v1_v01_d5b8826_trigger_candidate.json",
    "trigger_rechecks": "pa_vpa_v1_v01_d5b8826_trigger_rechecks.json",
    "partial": "pa_vpa_v1_v01_73d8bc7_btc_partial_protection.json",
    "market_stop": "pa_vpa_v1_v01_bc9bb2b_manual_sl.json",
    "limit_tp": "pa_vpa_v1_v01_bc9bb2b_tp_and_passive_partial.json",
}
# Git blob bytes at 14d58a7. Allow only the Windows checkout's CRLF conversion.
_FROZEN_EVIDENCE_SHA256 = {
    "limit": "4fb9e07db8819df5dc4eaa9e7835226879449c804677d898bd45991e68d7f710",
    "trigger_first": "0f6f4a734c2ee8142ca3e37a380aec252b78827cfedef2288ed592eea20d157c",
    "trigger_rechecks": "00650a6f2bbfb95e987ecb5783cb6789187cfe9e33d4404828873190e7e64cb3",
    "partial": "ef199f2b53146371bded7c7d04d8474cd7f2bc59e7362348cc225f68ff9baddc",
    "market_stop": "df12f0913245ba7e258e22c106a867d200d77040b33d27d702e5338a5386923d",
    "limit_tp": "9b34f22a9bef3e5a6e59bd7ad33d9ba23fa88cc6abe11e635693103aa03b1492",
}
_LIMIT_COMMIT = "8fd61362f751ff9c29d767907ad909a6a6d6733d"
_TRIGGER_COMMIT = "d5b8826b95a32b5056d6c468933507aaf1fd1a2c"
_PARTIAL_COMMIT = "73d8bc74636268a4781ba9d70450ffd3160b09d9"
_EXIT_COMMIT = "bc9bb2bfd5416e06ebe6c988276fbdb515ed3e59"
_SYMBOLS = ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "XAU-USDT-SWAP")
_BINDINGS = ("entry_attached", "independent")
_COMBINATIONS = set(product(_SYMBOLS, ("limit", "trigger"), _BINDINGS))
_CAPABILITIES = {"mixed_exit_acceptances", "trigger_accepted_symbols", "independent_accepted_symbols"}
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _require(condition, check):
    if not condition:
        raise ValueError(f"V01 evidence failed: {check}")


def _true(row, *keys):
    return all(row[key] is True for key in keys)


def _equal_int(row, value, *keys):
    return all(type(row[key]) is int and row[key] == value for key in keys)


def _clock(value):
    return type(value) is int and value >= 10**12


def _quantity(value):
    _require(type(value) in (str, int), "invalid evidence quantity")
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("V01 evidence failed: invalid evidence quantity") from exc
    _require(result.is_finite() and result >= 0, "invalid evidence quantity")
    return result


def _clean_after_round(row, dimensions_key):
    _require(_equal_int(row, 0, "active_plans", "outside_orders", "positions")
             and _equal_int(row, 7, dimensions_key) and row["entry_enabled"] is False,
             "production readback requires a complete flat disabled ledger")


def _receipt_id(value):
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def _matrix(documents):
    limits = documents["limit"]
    first = documents["trigger_first"]
    rechecks = documents["trigger_rechecks"]
    _require(limits["candidate"] == _LIMIT_COMMIT and limits["scope"] == "isolated_synthetic_okx_demo_execution",
             "limit matrix provenance")
    _require(first["candidate"] == rechecks["candidate"] == _TRIGGER_COMMIT
             and rechecks["environment"] == "okx_demo"
             and first["production_baseline"] == _LIMIT_COMMIT
             and rechecks["scope"] == "authorized_synthetic_rechecks", "trigger matrix provenance")
    _clean_after_round(limits["production_restore"], "reconciled_dimensions")
    _clean_after_round(first["baseline_production_readback"], "reconciled_dimensions")
    _require(_true(first["baseline_production_readback"], "host_paused", "worker_active"),
             "trigger matrix restore")
    ordinary = limits["ordinary_limits"]
    _require(ordinary["disposition"] == "limit" and _true(ordinary, "one_entry_attempt_per_case",
             "real_entry_and_cleanup_fills_observed", "mixed_protection_observed_live_in_each_case",
             "complete_flat_reconciliation_after_each_case"), "limit matrix fill, protection and drain facts")
    matrix = {}

    def add(row, mode, receipt):
        key = row["instrument"], mode, row["binding"]
        _require(key in _COMBINATIONS and key not in matrix and _clock(row["flat_at_ms"]),
                 f"invalid or duplicate matrix combination {key}")
        matrix[key] = {"inst_id": key[0], "disposition": mode, "protection_binding": key[2],
                       "evidence_file": EVIDENCE[receipt], "flat_at_ms": row["flat_at_ms"]}

    for row in ordinary["cases"]:
        _require(_quantity(row["quantity_contracts"]) > 0, "limit matrix fill quantity")
        add(row, "limit", "limit")
    initial = first["isolated_okx_demo"]
    _require(_equal_int(initial, 1, "each_case_entry_attempts") and _true(initial, "each_case_flat_afterward"), "initial trigger drain")
    for row in initial["cases"]:
        entered = _quantity(row["filled_contracts"])
        _require(_receipt_id(row["receipt_sha256"]) and _clock(row["flat_at_ms"]), "initial trigger receipt")
        if entered == 0:
            _require(row["terminal"] == "canceled_untriggered", "zero-fill trigger terminal")
            continue
        _require(row["terminal"] == "filled_protected_and_drained"
                 and _quantity(row["protection_contracts"]) == entered
                 and _true(row, "exchange_child_identity_verified", "distinct_child_client_id"),
                 "initial trigger protected quantity and child identity")
        if row["binding"] == "entry_attached":
            _require(_true(row, "native_protection_id_verified"), "trigger native protection identity")
        add(row, "trigger", "trigger_first")
    _require(_true(rechecks, "all_attempts_single_entry_and_flat_afterward",
                   "all_filled_children_bound_by_exchange_order_id_with_distinct_client_id",
                   "attached_protection_id_matched_both_filled_attached_cases"), "trigger recheck lifecycle")
    filled_count = 0
    for row in rechecks["cases"]:
        entered = _quantity(row["filled_contracts"])
        _require(_receipt_id(row["receipt_sha256"]) and _clock(row["flat_at_ms"]), "trigger recheck receipt")
        _require(_quantity(row["protected_contracts"]) == entered, "trigger recheck protected quantity")
        if entered > 0:
            add(row, "trigger", "trigger_rechecks")
            filled_count += 1
    _require(_equal_int(rechecks, filled_count, "fully_filled_and_drained")
             and _equal_int(rechecks, len(rechecks["cases"]), "rechecks_submitted")
             and _equal_int(rechecks, len(rechecks["cases"]) - filled_count, "confirmed_untriggered_canceled"),
             "trigger recheck counts")
    _require(set(matrix) == _COMBINATIONS,
             f"missing matrix combinations: {sorted(_COMBINATIONS - matrix.keys())}")
    return [matrix[key] for key in sorted(matrix)]


def _lifecycle(documents):
    partial = documents["partial"]
    stop = documents["market_stop"]
    target = documents["limit_tp"]
    _require(partial["candidate"] == _PARTIAL_COMMIT and stop["candidate"] == target["candidate"] == _EXIT_COMMIT
             and partial["environment"] == stop["environment"] == target["environment"] == "okx_demo",
             "lifecycle receipt provenance")
    sl = stop["initial_round"]["first_stop_case"]
    sl_qty = _quantity(sl["entry_filled"])
    _require(sl["instrument"] == _SYMBOLS[0] and sl["exit_type"] == "market"
             and sl["parent_actual_side"] == "sl" and sl_qty > 0
             and sl_qty == _quantity(sl["protected_quantity"]) == _quantity(sl["exit_filled"])
             and _true(sl, "exit_reduce_only", "flat") and _receipt_id(sl["receipt_sha256"])
             and _true(stop, "all_five_entries_fully_filled_and_market_stop_exited"), "market stop")
    cleanup = stop["post_round"]
    _require(_equal_int(cleanup, 0, "positions", "outside_orders", "active_plans")
             and _equal_int(cleanup, 7, "reconciliation_dimensions")
             and _true(cleanup, "demo_worker_restored") and cleanup["demo_entry_enabled"] is False,
             "market stop complete drain")
    tp = target["take_profit"]
    tp_qty = _quantity(tp["filled"])
    _require(target["instrument"] == _SYMBOLS[0] and tp["exit_type"] == "limit"
             and tp["algo_actual_side"] == "tp" and tp["exit_state"] == "filled"
             and tp_qty > 0 and tp_qty == _quantity(tp["protected"]) == _quantity(tp["exit_filled"])
             and _true(tp, "exit_reduce_only", "flat") and _receipt_id(tp["receipt_sha256"])
             and _true(target, "production_demo_worker_restored"), "limit take-profit")
    fill = partial["successful_case"]
    entered = _quantity(fill["entered"])
    _require((fill["instrument"], fill["disposition"], fill["protection_binding"])
             == (_SYMBOLS[0], "limit", "independent") and _equal_int(fill, 1, "entry_requests")
             and fill["state_at_protection_observation"] == "partially_filled"
             and fill["entry_final_state"] == "canceled", "partial entry and cancellation")
    _require(0 < entered < _quantity(fill["requested"]) and all(
        _quantity(fill[k]) == entered for k in ("protected", "entry_final_filled", "cleanup_filled")),
        "partial quantities")
    _require(_true(fill, "protection_reduce_only", "cleanup_reduce_only"), "partial reduce-only")
    _require(_true(fill, "complete_reconciliation", "flat") and _receipt_id(fill["receipt_sha256"]),
             "partial complete drain")
    ids = [fill[k] for k in ("entry_order_id", "protection_algo_id", "cleanup_order_id")]
    _require(all(isinstance(value, str) and value.isascii() and value.isdigit() for value in ids)
             and len(set(ids)) == 3, "partial exchange order identities")
    first, established, canceled, confirmed, exited = (
        fill[key] for key in ("first_fill_at_ms", "protection_created_at_ms", "entry_final_update_exchange_ms",
                              "protection_confirmed_at_ms", "cleanup_filled_at_ms")
    )
    _require(all(map(_clock, (first, established, canceled, confirmed, exited)))
             and first <= established <= min(canceled, confirmed) and max(canceled, confirmed) <= exited,
             "partial lifecycle chronology")
    after = partial["after_round"]
    _require(after["host_state"] == "paused" and after["host_queued_running_unfinished"] == [0, 0, 0]
             and after["demo_entry_enabled"] is False and _true(after, "demo_worker_active")
             and _equal_int(after, 0, "demo_positions", "outside_orders", "active_plans")
             and _equal_int(after, 7, "reconciliation_dimensions_complete")
             and not partial["lifecycle_pending"], "partial production restore")
    return {"market_stop": True, "limit_take_profit": True, "btc_partial_fill": str(entered)}


def compile_allowlist(evidence_dir: Path) -> dict:
    documents, digests, frozen_digests = {}, {}, {}
    for key, filename in EVIDENCE.items():
        try:
            data = (evidence_dir / filename).read_bytes()
            documents[key] = json.loads(data)
        except (OSError, ValueError) as exc:
            raise ValueError(f"V01 evidence unavailable: {filename}") from exc
        digests[filename] = hashlib.sha256(data).hexdigest()
        frozen_digests[filename] = hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()
    try:
        matrix = _matrix(documents)
        lifecycle = _lifecycle(documents)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"V01 evidence malformed or missing required data: {exc}") from exc
    for key, filename in EVIDENCE.items():
        _require(frozen_digests[filename] == _FROZEN_EVIDENCE_SHA256[key], f"frozen receipt hash: {filename}")
    combinations = tuple(MixedExitAcceptance.model_validate(
        {key: row[key] for key in ("inst_id", "disposition", "protection_binding")}, strict=True,
    ) for row in matrix)
    config = DemoConfig.model_validate({
        "execution_target": "okx_demo", "symbols": _SYMBOLS, "mixed_exit_acceptances": combinations,
        "trigger_accepted_symbols": _SYMBOLS, "independent_accepted_symbols": _SYMBOLS,
    }, strict=True)
    return {"protocol": "pa_vpa_v01_capability_allowlist_v1", "scope": "offline_okx_demo_evidence_only",
            "demo_config": config.model_dump(mode="json", include=_CAPABILITIES),
            "matrix_evidence": matrix, "lifecycle": lifecycle, "evidence_sha256": digests,
            "frozen_evidence_lf_sha256": frozen_digests}


def verify_git_execution_unchanged(root: Path, reference: str) -> dict:
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)

    base = git("rev-parse", "--verify", "--end-of-options", reference + "^{commit}")
    if base.returncode:
        raise ValueError("V01 execution reference unavailable")
    commit = base.stdout.strip()
    for bounds in (f"{commit}..HEAD", "HEAD"):
        comparison = git("diff", "--quiet", bounds, "--", "pa_agent/execution/")
        if comparison.returncode == 1:
            raise ValueError("V01 execution tree changed; revisit affected capability evidence")
        if comparison.returncode:
            raise ValueError("V01 execution tree comparison failed")
    return {"reference": commit, "tracked_execution_unchanged": True}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, default=ROOT / "docs/quality/evidence")
    parser.add_argument("--verify-git-execution-unchanged-since", metavar="COMMIT")
    args = parser.parse_args(argv)
    try:
        result = compile_allowlist(args.evidence_dir)
        if args.verify_git_execution_unchanged_since:
            result["execution_source"] = verify_git_execution_unchanged(ROOT, args.verify_git_execution_unchanged_since)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()

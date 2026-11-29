"""固定前向窗口:只用本地合成的真实任务工厂/codec,不连接交易服务。"""

from __future__ import annotations

import copy
import hashlib
import importlib
import json
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from pa_agent.config.settings import Settings
from pa_agent.data.base import IndicatorBundle, KlineBar, KlineFrame
from pa_agent.monitoring.audit import SchedulerAuditStore
from pa_agent.monitoring.frozen_task_codec import encode_task
from pa_agent.monitoring.scheduler import SubmissionResult
from pa_agent.monitoring.task_factory import create_frozen_analysis_task
from pa_agent.operations.analysis_profile import AnalysisProfile
from pa_agent.operations.demo_settings import DemoExecutionPolicy

NOW = 1_800_003_600_000
ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools/register_forward_freeze.py"


def test_forward_freeze_capability_exists():
    assert importlib.util.find_spec("pa_agent.operations.forward_freeze") is not None


@pytest.fixture
def api():
    # An assertion makes the initial RED identify the absent capability explicitly.
    assert (
        importlib.util.find_spec("pa_agent.operations.forward_freeze") is not None
    ), "fixed forward freeze capability is missing"
    return importlib.import_module("pa_agent.operations.forward_freeze")


def profile(**changes):
    return AnalysisProfile(**changes).model_dump(mode="json")


def policy(**changes):
    return DemoExecutionPolicy(
        **(
            {
                "stop_exit_mode": "market",
                "min_net_rr": "1",
                "stop_entry_policy": {
                    "protocol": "stop_limit_entry_v1",
                    "max_bps": "5",
                    "max_risk_fraction": "0.1",
                },
            }
            | changes
        )
    ).model_dump(mode="json")


def task(
    *,
    p=None,
    ep=None,
    fast=False,
    source="binance_usdm",
    venue="BINANCE",
    runtime="b" * 64,
    created_at_ms=NOW,
    close=101,
    symbol=None,
    bar_open=None,
):
    p = p if p is not None else profile()
    ep = ep if ep is not None else policy()
    frame = KlineFrame(
        symbol=symbol or p["symbol"],
        timeframe="1h",
        bars=(
            KlineBar(
                seq=1, ts_open=NOW - 3_600_000 if bar_open is None else bar_open,
                open=100, high=103, low=99, close=close, volume=1000,
            ),
        ),
        indicators=IndicatorBundle(ema20=(100.5,), atr14=(2.0,)),
        snapshot_ts_local_ms=NOW,
        data_metadata={"analysis_as_of_ms": NOW},
    )
    frozen = create_frozen_analysis_task(
        frame,
        {},
        Settings(analysis_pipeline={"pipeline": "pa_vpa_joint"}) if "stage2_session_mode" in p else Settings(),
        source=source,
        venue=venue,
        analysis_fingerprint="a" * 64,
        created_at_ms=created_at_ms,
        analysis_profile=p,
        analysis_backend_mode="codex_only",
        analysis_backend_identity={
            "backend": "codex_agent",
            "provider": "openai_codex_chatgpt",
            "model": p["codex_model"],
            "reasoning_effort": p["codex_reasoning_effort"],
            "runtime_version": "codex-runtime-v1-example",
            "runtime_asset_digest": runtime,
            "codex_binary": "codex",
            "codex_binary_digest": "c" * 64,
            **({"service_tier": "fast"} if fast else {}),
        },
    )
    return replace(
        frozen,
        payload=replace(
            frozen.payload,
            execution_target="okx_demo",
            execution_epoch="test-cutover",
            demo_execution_policy=ep,
        ),
    )


def definition(api, tasks=None, **changes):
    args = {
        "source_commit": "1" * 40,
        "runtime_assets_digest": "d" * 64,
        "profile": profile(),
        "execution_policy": policy(),
        "fast_mode": False,
        "recorded_at_ms": NOW + 1,
    }
    args.update(changes)
    return api.prepare_freeze(tasks if tasks is not None else [task()], **args)


def test_builder_binds_real_cohort_and_payload_without_mutating_task(api):
    t = task()
    before = encode_task(t)
    d = definition(api, [t])
    assert d["status"] == "prepared"
    assert d["first_review_after_days"] == 28
    assert d['protocol']=='forward_freeze_v3'
    assert d['counterfactual_policy']['protocol']=='bounded_entry_ohlc_family_v1'
    assert d['counterfactual_policy']['limit']=='limit_ohlc_ttl_v1'
    assert d['counterfactual_policy']['trigger']=='stop_limit_ohlc_bound_v1'
    assert d['statistics_policy']['protocol']=='overlapping_opportunities_v1'
    assert (d['statistics_policy']['seed'],d['statistics_policy']['samples'],
            d['statistics_policy']['minimum_blocks'])==(0,1000,10)
    a = d["assets"][0]
    assert a["cohort_id"] == t.cohort_id
    assert a["task_id"] == t.task_id and a["snapshot_hash"] == t.snapshot_hash
    assert a["payload_digest"] == before[1]
    assert (a["source"], a["venue"], a["symbol"], a["timeframe"]) == (
        t.source,
        t.venue,
        t.symbol,
        t.timeframe,
    )
    assert d["profile"] == profile() and d["execution_policy"] == policy()
    assert encode_task(t) == before
    assert "payload_json" not in json.dumps(d) and "sample_count" not in d


@pytest.mark.parametrize('protocol',['forward_freeze_v1','forward_freeze_v2'])
def test_legacy_freeze_stays_readable_and_new_statistics_policy_cannot_be_relabelled(api, tmp_path, protocol):
    legacy = definition(api)
    legacy['protocol'] = protocol
    if protocol=='forward_freeze_v1':
        del legacy['statistics_policy']
    del legacy['counterfactual_policy']
    for asset in legacy['assets']:
        asset['configuration_fingerprint'] = api._configuration(legacy,asset)
    legacy['freeze_id'] = api._digest({k:v for k,v in legacy.items() if k!='freeze_id'})
    store = api.ForwardFreezeStore(tmp_path/'old.db')
    store.register(legacy)
    assert store.list_windows()[0]['definition']==legacy
    new = definition(api)
    new['statistics_policy']['seed'] = 17
    with pytest.raises(ValueError,match='invalid_forward_statistics_policy'):
        api.validate_freeze(new)
    new = definition(api)
    new['counterfactual_policy']['trigger']='closed_ohlc_tp1_v1'
    with pytest.raises(ValueError,match='invalid_forward_counterfactual_policy'):
        api.validate_freeze(new)


def test_freeze_registers_fresh_treatment_and_refuses_legacy_profile_relabel(api):
    from pa_agent.operations.forward_candidate import candidate_definition

    selected = candidate_definition()["runtime_control"]["analysis_profile"]
    selected["symbols"] = [selected["symbol"]]
    frozen = task(p=selected)
    d = definition(api, [frozen], profile=selected)
    assert d["profile"]["stage2_session_mode"] == "fresh"
    assert d["profile"]["role_reasoning_effort"] == selected["role_reasoning_effort"]
    assert d["assets"][0]["cohort_id"] == frozen.cohort_id
    legacy = {k: v for k, v in selected.items()
              if k not in {"stage2_session_mode", "role_reasoning_effort", "evidence_transport_policy"}}
    with pytest.raises(ValueError, match="frozen_profile_mismatch"):
        definition(api, [frozen], profile=legacy)


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_commit", "2" * 40),
        ("runtime_assets_digest", "e" * 64),
        ("recorded_at_ms", NOW + 2),
    ],
)
def test_manifest_identity_changes_hash(api, field, value):
    assert definition(api)["freeze_id"] != definition(api, **{field: value})["freeze_id"]


@pytest.mark.parametrize(
    "change", ["profile", "amount", "ttl", "exit", "rr", "trigger", "fast", "runtime", "snapshot"]
)
def test_real_task_configuration_changes_require_new_identity(api, change):
    p, ep, fast, runtime, close = profile(), policy(), False, "b" * 64, 101
    if change == "profile":
        p = profile(codex_reasoning_effort="xhigh")
    elif change == "amount":
        ep = policy(notional_usdt="321")
    elif change == "ttl":
        ep = policy(limit_validity_hours=5)
    elif change == "exit":
        ep = policy(stop_exit_mode="limit")
    elif change == "rr":
        ep = policy(min_net_rr="2")
    elif change == "trigger":
        ep = policy(stop_entry_policy={"max_bps": "4", "max_risk_fraction": "0.1"})
    elif change == "fast":
        fast = True
    elif change == "runtime":
        runtime = "f" * 64
    else:
        close = 102
    t = task(p=p, ep=ep, fast=fast, runtime=runtime, close=close)
    d = definition(api, [t], profile=p, execution_policy=ep, fast_mode=fast)
    assert d["freeze_id"] != definition(api)["freeze_id"]


def test_multiple_assets_have_actual_independent_cohorts_and_stable_order(api):
    p = profile(symbols=["XAUUSDT", "BTCUSDT"])
    first = task(p=p)
    second = task(p=p)
    second = create_frozen_analysis_task(
        replace(second.payload.frame, symbol="BTCUSDT"),
        {},
        Settings(),
        source="binance_usdm",
        venue="BINANCE",
        analysis_fingerprint="e" * 64,
        analysis_profile=p,
        created_at_ms=NOW,
        analysis_backend_mode="codex_only",
        analysis_backend_identity=first.payload.analysis_backend_identity,
    )
    second = replace(
        second,
        payload=replace(
            second.payload,
            execution_target="okx_demo",
            execution_epoch="test-cutover",
            demo_execution_policy=policy(),
        ),
    )
    d = definition(api, [first, second], profile=p)
    assert {a["cohort_id"] for a in d["assets"]} == {first.cohort_id, second.cohort_id}
    assert definition(api, [second, first], profile=p) == d


@pytest.mark.parametrize(
    "change",
    [
        "missing_profile",
        "missing_policy",
        "unknown_venue",
        "fast",
        "profile",
        "policy",
        "missing_runtime",
        "secret_backend",
        "future",
    ],
)
def test_builder_rejects_unknown_or_contradictory_frozen_identity(api, change):
    t = task()
    if change == "missing_profile":
        t = replace(t, payload=replace(t.payload, analysis_profile_identity={}))
    elif change == "missing_policy":
        t = replace(t, payload=replace(t.payload, demo_execution_policy=None))
    elif change == "unknown_venue":
        t = task(venue=None)
    elif change == "fast":
        t = task(fast=True)
    elif change == "profile":
        t = task(p=profile(codex_reasoning_effort="xhigh"))
    elif change == "policy":
        t = task(ep=policy(notional_usdt="321"))
    elif change == "missing_runtime":
        backend = dict(t.payload.analysis_backend_identity)
        backend.pop("runtime_asset_digest")
        t = replace(t, payload=replace(t.payload, analysis_backend_identity=backend))
    elif change == "secret_backend":
        t = replace(
            t,
            payload=replace(
                t.payload,
                analysis_backend_identity={
                    **t.payload.analysis_backend_identity,
                    "api_key": "DO_NOT_ECHO",
                },
            ),
        )
    else:
        t = task(created_at_ms=NOW + 2)
    before = encode_task(t)
    with pytest.raises(ValueError):
        definition(api, [t])
    assert encode_task(t) == before


@pytest.mark.parametrize(
    "kwargs",
    [
        {"source_commit": "main"},
        {"source_commit": "0" * 40},
        {"runtime_assets_digest": "unknown"},
        {"fast_mode": "false"},
        {"recorded_at_ms": True},
        {"profile": {"api_key": "DO_NOT_ECHO"}},
        {"execution_policy": {**policy(), "secret": "DO_NOT_ECHO"}},
    ],
)
def test_reject_invalid_or_secret_inputs(api, kwargs):
    with pytest.raises(ValueError) as exc:
        definition(api, **kwargs)
    assert "DO_NOT_ECHO" not in str(exc.value)


def test_builder_rejects_empty_duplicate_and_incomplete_profile_scope(api):
    for tasks, p in [
        ([], profile()),
        ([task(), task()], profile()),
        ([task()], profile(symbols=["XAUUSDT", "BTCUSDT"])),
    ]:
        with pytest.raises(ValueError):
            definition(api, tasks, profile=p)


def test_store_preflight_read_is_non_creating_and_registration_is_idempotent(api, tmp_path):
    path = tmp_path / "new" / "freeze.sqlite3"
    store = api.ForwardFreezeStore(path)
    assert store.list_windows() == [] and not path.exists()
    d = definition(api)
    assert store.register(d) == store.register(copy.deepcopy(d))
    windows = api.ForwardFreezeStore(path).list_windows()
    assert len(windows) == 1 and windows[0]["status"] == "prepared"
    assert windows[0]["started_at_ms"] is None and windows[0]["ended_at_ms"] is None


def test_explicit_window_lifecycle_and_no_resume_after_end(api, tmp_path):
    store = api.ForwardFreezeStore(tmp_path / "freeze.db")
    d = definition(api)
    store.register(d)
    fid = d["freeze_id"]
    active = store.start(fid, NOW + 10)
    assert active == store.start(fid, NOW + 10)
    assert active["status"] == "active" and active["started_at_ms"] == NOW + 10
    ended = store.end(fid, NOW + 20, "升级版本,结束本窗口")
    assert ended == store.end(fid, NOW + 20, "升级版本,结束本窗口")
    assert ended["status"] == "ended" and ended["end_reason"] == "升级版本,结束本窗口"
    for at in (NOW + 10, NOW + 21):
        with pytest.raises(ValueError):
            store.start(fid, at)
    with pytest.raises(ValueError):
        store.end(fid, NOW + 21, "rewrite")


def test_start_requires_registration_and_cannot_backdate_or_rewrite(api, tmp_path):
    path = tmp_path / "freeze.db"
    store = api.ForwardFreezeStore(path)
    d = definition(api)
    with pytest.raises(ValueError):
        store.start(d["freeze_id"], NOW + 10)
    assert not path.exists()
    store.register(d)
    for at in (NOW, True, -1):
        with pytest.raises(ValueError):
            store.start(d["freeze_id"], at)
    with pytest.raises(ValueError):
        store.end(d["freeze_id"], NOW + 10, "not started")
    store.start(d["freeze_id"], NOW + 10)
    for at, reason in [(NOW + 9, "backdate"), (NOW + 20, ""), (True, "boolean")]:
        with pytest.raises(ValueError):
            store.end(d["freeze_id"], at, reason)
    with pytest.raises(ValueError):
        store.start(d["freeze_id"], NOW + 11)


def test_active_scope_conflicts_even_if_version_or_profile_changes(api, tmp_path):
    store = api.ForwardFreezeStore(tmp_path / "freeze.db")
    old = definition(api)
    p = profile(codex_reasoning_effort="xhigh")
    new = definition(api, [task(p=p, close=102)], profile=p, source_commit="2" * 40)
    store.register(old)
    store.register(new)
    store.start(old["freeze_id"], NOW + 10)
    with pytest.raises(ValueError):
        store.start(new["freeze_id"], NOW + 11)
    store.end(old["freeze_id"], NOW + 20, "new version")
    with pytest.raises(ValueError):
        store.start(new["freeze_id"], NOW + 19)
    assert store.start(new["freeze_id"], NOW + 20)["status"] == "active"


def test_same_task_cannot_claim_different_manifest_or_payload(api, tmp_path):
    store = api.ForwardFreezeStore(tmp_path / "freeze.db")
    store.register(definition(api))
    with pytest.raises(ValueError):
        store.register(definition(api, source_commit="2" * 40))
    # created_at is outside task ID but inside codec digest; cannot replace evidence.
    with pytest.raises(ValueError):
        store.register(definition(api, [task(created_at_ms=NOW - 1)]))


def test_definition_schema_and_digest_reject_tampering(api, tmp_path):
    store = api.ForwardFreezeStore(tmp_path / "freeze.db")
    for change in ("extra", "asset_extra", "hash", "cohort"):
        d = definition(api)
        if change == "extra":
            d["api_key"] = "DO_NOT_ECHO"
        elif change == "asset_extra":
            d["assets"][0]["secret"] = "DO_NOT_ECHO"
        elif change == "hash":
            d["source_commit"] = "9" * 40
        else:
            d["assets"][0]["cohort_id"] = "template-cohort"
        with pytest.raises(ValueError) as exc:
            store.register(d)
        assert "DO_NOT_ECHO" not in str(exc.value)
    assert not store.path.exists()


def test_registry_tables_are_append_only_and_do_not_touch_existing_tables(api, tmp_path):
    path = tmp_path / "freeze.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE unrelated (value TEXT)")
        db.execute("INSERT INTO unrelated VALUES ('untouched')")
    store = api.ForwardFreezeStore(path)
    d = definition(api)
    store.register(d)
    store.start(d["freeze_id"], NOW + 10)
    store.end(d["freeze_id"], NOW + 20, "finished")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT value FROM unrelated").fetchone() == ("untouched",)
        for table in ("forward_freeze_definitions_v1", "forward_freeze_events_v1"):
            for statement in (f"DELETE FROM {table}", f"UPDATE {table} SET freeze_id='x'"):
                with pytest.raises(sqlite3.IntegrityError):
                    db.execute(statement)


def cli_inputs(tmp_path, *, secret=False):
    t = task()
    raw, digest = encode_task(t)
    if secret:
        value = json.loads(raw)
        value["secret"] = "DO_NOT_ECHO"
        raw = json.dumps(value)
        digest = hashlib.sha256(raw.encode()).hexdigest()
    exports = tmp_path / "tasks.json"
    exports.write_text(
        json.dumps([{"payload_json": raw, "payload_digest": digest}]), encoding="utf-8"
    )
    pp, ep = tmp_path / "profile.json", tmp_path / "policy.json"
    pp.write_text(json.dumps(profile()), encoding="utf-8")
    ep.write_text(json.dumps(policy()), encoding="utf-8")
    path = tmp_path / "registry.db"
    return path, [
        "--frozen-task-file",
        str(exports),
        "--source-commit",
        "1" * 40,
        "--runtime-assets-digest",
        "d" * 64,
        "--profile-file",
        str(pp),
        "--execution-policy-file",
        str(ep),
        "--registry-db",
        str(path),
        "--recorded-at-ms",
        str(NOW + 1),
    ]


def run_cli(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=ROOT, capture_output=True, text=True, check=False
    )


def test_cli_preflight_register_start_end_are_separate_explicit_actions(api, tmp_path):
    path, args = cli_inputs(tmp_path)
    preflight = run_cli(*args)
    assert preflight.returncode == 0, preflight.stderr
    d = json.loads(preflight.stdout)
    assert d["status"] == "prepared" and not path.exists()
    registered = run_cli(*args, "--register")
    assert registered.returncode == 0, registered.stderr
    assert api.ForwardFreezeStore(path).list_windows()[0]["status"] == "prepared"
    fid = d["freeze_id"]
    for action in (
        ["--start", fid, "--recorded-at-ms", str(NOW + 10)],
        ["--end", fid, "--recorded-at-ms", str(NOW + 20), "--reason", "version change"],
    ):
        result = run_cli("--registry-db", str(path), *action)
        assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["status"] == "ended"


def test_cli_uses_original_audit_anchors_for_all_candidate_assets(api, tmp_path):
    from pa_agent.operations.forward_candidate import candidate_definition

    p = candidate_definition()["runtime_control"]["analysis_profile"]
    tasks = [task(p=p, symbol=symbol) for symbol in p["symbols"]]
    ledger = tmp_path / "monitoring # snapshot.sqlite3"
    store = SchedulerAuditStore(ledger, require_frozen_payload=True)
    for t in tasks:
        assert store.record_submission(t, SubmissionResult("accepted", t.task_id, t.asset_key))
    before = ledger.read_bytes()
    registry, args = cli_inputs(tmp_path)
    Path(args[args.index("--profile-file") + 1]).write_text(json.dumps(p), encoding="utf-8")
    db_args = ["--monitoring-db", str(ledger)]
    for t in reversed(tasks):
        db_args += ["--task-id", t.task_id]
    checked = run_cli(*db_args, *args[2:])
    assert checked.returncode == 0, checked.stderr
    expected = definition(api, tasks, profile=p)
    assert json.loads(checked.stdout) == expected
    assert not registry.exists()
    registered = run_cli(*db_args, *args[2:], "--register")
    assert registered.returncode == 0, registered.stderr
    assert api.ForwardFreezeStore(registry).list_windows()[0]["definition"] == expected
    assert ledger.read_bytes() == before


@pytest.mark.parametrize("change", ["missing_db", "missing_id", "duplicate", "digest", "cohort", "policy", "alias"])
def test_cli_refuses_invalid_audit_anchor_without_writing(change, tmp_path):
    registry, args = cli_inputs(tmp_path)
    ledger = tmp_path / "monitoring.sqlite3"
    t = task()
    selected_id = "f" * 64 if change == "missing_id" else t.task_id
    if change != "missing_db":
        store = SchedulerAuditStore(ledger, require_frozen_payload=True)
        assert store.record_submission(t, SubmissionResult("accepted", t.task_id, t.asset_key))
        if change in {"digest", "cohort"}:
            with sqlite3.connect(ledger) as connection:
                if change == "digest":
                    connection.execute("UPDATE monitoring_frozen_tasks SET payload_digest = 'example'")
                else:
                    connection.execute("UPDATE monitoring_jobs SET cohort_id = 'example'")
    if change == "policy":
        Path(args[args.index("--execution-policy-file") + 1]).write_text(
            json.dumps(policy(notional_usdt="321")), encoding="utf-8"
        )
    if change == "alias":
        args[args.index("--registry-db") + 1] = str(ledger)
    before = ledger.read_bytes() if ledger.exists() else None
    db_args = ["--monitoring-db", str(ledger), "--task-id", selected_id]
    if change == "duplicate":
        db_args += ["--task-id", selected_id]
    result = run_cli(*db_args, *args[2:], "--register")
    assert result.returncode == 2 and not result.stdout
    assert not registry.exists()
    assert (ledger.read_bytes() if ledger.exists() else None) == before


def test_cli_rejects_extras_and_never_echoes_input_or_creates_db(api, tmp_path):
    path, args = cli_inputs(tmp_path, secret=True)
    result = run_cli(*args, "--register")
    assert result.returncode != 0
    assert "DO_NOT_ECHO" not in result.stderr + result.stdout
    assert not path.exists()


@pytest.mark.parametrize(
    "change", ["metadata_secret", "nested_extra", "duplicate", "whitespace", "digest"]
)
def test_cli_rejects_noncanonical_or_secret_task_export(api, tmp_path, change):
    path, args = cli_inputs(tmp_path)
    exports = tmp_path / "tasks.json"
    rows = json.loads(exports.read_text(encoding="utf-8"))
    value = json.loads(rows[0]["payload_json"])
    if change == "metadata_secret":
        value["payload"]["frame"]["data_metadata"]["api_key"] = "DO_NOT_ECHO"
    elif change == "nested_extra":
        value["payload"]["htf_context"]["secret"] = "DO_NOT_ECHO"
    raw = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    if change == "duplicate":
        raw = raw.replace('"version":1', '"version":1,"version":1')
    elif change == "whitespace":
        raw = " " + raw
    rows[0] = {"payload_json": raw, "payload_digest": hashlib.sha256(raw.encode()).hexdigest()}
    if change == "digest":
        rows[0]["payload_digest"] = "f" * 64
    exports.write_text(json.dumps(rows), encoding="utf-8")
    result = run_cli(*args, "--register")
    assert result.returncode != 0
    assert "DO_NOT_ECHO" not in result.stdout + result.stderr
    assert not path.exists()


def test_builder_rejects_secret_keys_anywhere_without_exposing_values(api):
    t = task()
    # htf_context is open-ended in the legacy codec; do not leak or silently accept secrets.
    t = replace(t, payload=replace(t.payload, htf_context={"secret": "DO_NOT_ECHO"}))
    with pytest.raises(ValueError) as exc:
        definition(api, [t])
    assert "DO_NOT_ECHO" not in str(exc.value)


def test_disjoint_assets_can_run_but_overlapping_concurrent_starts_cannot(api, tmp_path):
    path = tmp_path / "freeze.db"
    store = api.ForwardFreezeStore(path)
    p = profile(symbol="BTCUSDT")
    one, two = definition(api), definition(api, [task(p=p)], profile=p)
    store.register(one)
    store.register(two)
    store.start(one["freeze_id"], NOW + 10)
    assert store.start(two["freeze_id"], NOW + 10)["status"] == "active"
    store.end(one["freeze_id"], NOW + 20, "finished")
    competitors = [definition(api, [task(close=102)], recorded_at_ms=NOW + i) for i in (2, 3)]
    for d in competitors:
        store.register(d)

    def start(d):
        try:
            api.ForwardFreezeStore(path).start(d["freeze_id"], NOW + 21)
            return "active"
        except ValueError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(start, competitors)) == ["active", "conflict"]


def test_listing_and_idempotent_registration_preserve_database_bytes(api, tmp_path):
    path = tmp_path / "freeze.db"
    store = api.ForwardFreezeStore(path)
    d = definition(api)
    store.register(d)
    before = path.read_bytes()
    assert api.ForwardFreezeStore(path).list_windows()[0]["status"] == "prepared"
    assert path.read_bytes() == before
    store.register(d)
    assert path.read_bytes() == before


def test_legacy_policy_is_preserved_but_missing_frozen_profile_is_not_upgraded(api):
    legacy = DemoExecutionPolicy().model_dump(mode="json")
    t = task(ep=legacy)
    before = encode_task(t)
    d = definition(api, [t], execution_policy=legacy)
    assert set(d["execution_policy"]) == {
        "schema_version",
        "notional_usdt",
        "limit_validity_hours",
        "generation",
    }
    assert encode_task(t) == before
    old = replace(
        t, payload=replace(t.payload, analysis_profile_identity={}, analysis_profile_fingerprint="")
    )
    old_bytes = encode_task(old)
    with pytest.raises(ValueError):
        definition(api, [old], execution_policy=legacy)
    assert encode_task(old) == old_bytes

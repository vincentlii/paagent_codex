"""Synthetic monitoring ledgers only: no market, model or execution access."""

import json
import sqlite3

import pytest

from pa_agent.operations.forward_coverage import read_forward_coverage

HOUR = 3_600_000
BASE = (1_800_000_000_000 // HOUR) * HOUR
ASSET = "binance|BTC|1h"


def store_at(path, hour=0, *, cohort="a", asset=ASSET, **identity):
    from pa_agent.monitoring.forward_slots import ForwardSlotStore

    store = ForwardSlotStore(path)
    store.set_active(
        asset_key=asset,
        cohort_id=cohort,
        source="binance",
        venue="BINANCE",
        symbol="BTC",
        timeframe="1h",
        at_ms=int(BASE + hour * HOUR),
        **identity,
    )
    return store


def jobs_db(path, *, optional=True, frozen=True):
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE monitoring_jobs (task_id TEXT PRIMARY KEY, asset_key TEXT, "
            "source TEXT, venue TEXT, symbol TEXT, timeframe TEXT, cohort_id TEXT, "
            "snapshot_hash TEXT, submission_status TEXT, completion_status TEXT, "
            "analysis_success INT, task_created_at_ms INT"
            + (
                ", analysis_status TEXT, error_type TEXT, error_message TEXT, queue_latency_ms REAL"
                if optional
                else ""
            )
            + ")"
        )
        if frozen:
            db.execute(
                "CREATE TABLE monitoring_frozen_tasks (task_id TEXT PRIMARY KEY, payload_json TEXT)"
            )


def job(
    path,
    key,
    hour,
    *,
    success=1,
    cohort="a",
    asset=ASSET,
    source="binance",
    timeframe="1h",
    raw_payload=None,
    **extra,
):
    values = {
        "task_id": key,
        "asset_key": asset,
        "source": source,
        "venue": "BINANCE",
        "symbol": "BTC",
        "timeframe": timeframe,
        "cohort_id": cohort,
        "snapshot_hash": key,
        "submission_status": "accepted",
        "completion_status": "completed",
        "analysis_success": success,
        "task_created_at_ms": BASE + (hour or 0) * HOUR + 10,
    }
    values.update(extra)
    with sqlite3.connect(path) as db:
        columns = ",".join(values)
        db.execute(
            f"INSERT INTO monitoring_jobs ({columns}) VALUES ({','.join('?' for _ in values)})",
            list(values.values()),
        )
        if raw_payload is not None or hour is not None:
            payload = (
                raw_payload
                if raw_payload is not None
                else json.dumps(
                    {"payload": {"frame": {"bars": [{"ts_open": BASE + (hour - 1) * HOUR}]}}}
                )
            )
            db.execute("INSERT INTO monitoring_frozen_tasks VALUES (?,?)", (key, payload))


def report(path, hour=4, **kwargs):
    return read_forward_coverage(path, now_ms=int(BASE + hour * HOUR), **kwargs)


def group(path, hour=4, **kwargs):
    return report(path, hour, **kwargs)["groups"][0]


def test_first_start_only_counts_next_close_and_never_invents_observations(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    store_at(path, 0.5)
    row = group(path, 3.5)
    assert row["expected_source_closes"] == 3
    assert row["scheduled_successful_closes"] == 0
    assert row["scheduled_success_coverage"] == 0
    assert row["unregistered_source_closes"] == 3
    assert row["observed_source_closes"] == 0
    assert row["success_coverage"] is None
    assert group(path, 0.75)["expected_source_closes"] == 0
    assert group(path, 0.75)["scheduled_success_coverage"] is None


def test_exact_start_excluded_pause_close_included_and_resume_has_no_backfill(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    store = store_at(path)
    assert store.close_active(asset_key=ASSET, at_ms=BASE + 2 * HOUR, reason="paused") == 1
    store_at(path, 4)
    assert group(path, 5)["expected_source_closes"] == 3  # 1,2,5; not 0,3,4
    with sqlite3.connect(path) as db:
        assert db.execute(
            "SELECT close_reason FROM forward_slot_windows WHERE closed_at_ms IS NOT NULL"
        ).fetchone() == ("paused",)


def test_cross_day_rolling_window_and_cohort_asset_deduplication(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    store_at(path)
    row = group(path, 49.5)
    assert row["expected_source_closes"] == 24  # closes 26..49
    assert group(path, 49.5, lookback_hours=3)["expected_source_closes"] == 3


def test_missing_hours_are_in_new_denominator_and_revisions_only_succeed_once(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path)
    store_at(path)
    job(path, "first", 1)
    job(path, "revision", 1)
    job(path, "failure", 3, success=0, analysis_status="decision_expired")
    row = group(path)
    assert row["task_count"] == 3
    assert row["success_coverage"] == 0.5
    assert row["snapshot_revisions"] == 1
    assert row["expected_source_closes"] == 4
    assert row["scheduled_successful_closes"] == 1
    assert row["scheduled_success_coverage"] == 0.25
    assert row["unregistered_source_closes"] == 2
    assert row["latest_task_outcomes"]["expired"] == 1


def test_cohort_switch_closes_old_window_without_boundary_double_count(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    store_at(path)
    store_at(path, 2, cohort="b")
    store_at(path, 3, cohort="b")
    a, b = report(path)["groups"]
    assert (a["cohort_id"], a["expected_source_closes"]) == ("a", 2)
    assert (b["cohort_id"], b["expected_source_closes"]) == ("b", 2)
    store_at(path, 4, cohort="a")
    a, b = report(path, 5)["groups"]
    assert (a["expected_source_closes"], b["expected_source_closes"]) == (3, 2)


def test_restart_preserves_original_open_window_and_downtime(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    store_at(path, 0.5)
    store_at(path, 3.5)
    assert group(path)["expected_source_closes"] == 4
    with sqlite3.connect(path) as db:
        assert db.execute(
            "SELECT COUNT(*), MIN(started_at_ms) FROM forward_slot_windows"
        ).fetchone() == (1, BASE + HOUR // 2)


def test_close_one_and_all_and_atomic_rollback(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    store = store_at(path)
    store_at(path, 2, asset="second")
    with pytest.raises(ValueError):
        store.close_active(at_ms=BASE + HOUR, reason="disabled")
    assert [r["expected_source_closes"] for r in report(path)["groups"]] == [4, 2]
    assert store.close_active(asset_key=ASSET, at_ms=BASE + 3 * HOUR, reason="disabled") == 1
    assert store.close_active(at_ms=BASE + 4 * HOUR, reason="graceful_stop") == 1
    assert store.close_active(at_ms=BASE + 5 * HOUR, reason="graceful_stop") == 0


@pytest.mark.parametrize(
    "change",
    [
        {"at_ms": BASE - 1},
        {"at_ms": True},
        {"at_ms": 1.5},
        {"at_ms": -1},
        {"cohort_id": None},
        {"cohort_id": ""},
        {"cohort_id": "unknown"},
        {"timeframe": "4h"},
        {"source": ""},
        {"symbol": ""},
    ],
)
def test_invalid_registration_is_rejected_without_changing_windows(tmp_path, change):
    path = tmp_path / "monitor.sqlite3"
    store = store_at(path)
    args = {
        "asset_key": ASSET,
        "cohort_id": "a",
        "source": "binance",
        "venue": "BINANCE",
        "symbol": "BTC",
        "timeframe": "1h",
        "at_ms": BASE + HOUR,
    }
    args.update(change)
    with pytest.raises(ValueError):
        store.set_active(**args)
    assert group(path)["expected_source_closes"] == 4


def test_time_cannot_regress_even_after_pause_or_repeated_activation(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    store = store_at(path)
    store_at(path, 3)
    with pytest.raises(ValueError):
        store.close_active(at_ms=BASE + 2 * HOUR, reason="paused")
    store.close_active(at_ms=BASE + 4 * HOUR, reason="paused")
    with pytest.raises(ValueError):
        store_at(path, 3)
    with pytest.raises(ValueError):
        store.close_active(at_ms=BASE + 5 * HOUR, reason="")


def test_same_cohort_cannot_silently_change_market_identity(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    store = store_at(path)
    with pytest.raises(ValueError):
        store.set_active(
            asset_key=ASSET,
            cohort_id="a",
            source="other",
            venue="BINANCE",
            symbol="BTC",
            timeframe="1h",
            at_ms=BASE + HOUR,
        )


def test_legacy_db_without_windows_stays_read_only_and_unknown(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path, optional=False)
    job(path, "old", 1)
    before = path.read_bytes()
    row = group(path)
    assert row["success_coverage"] == 1
    for name in (
        "expected_source_closes",
        "scheduled_successful_closes",
        "scheduled_success_coverage",
        "unregistered_source_closes",
    ):
        assert row[name] is None
    assert row["scheduled_coverage_status"] == "unknown"
    assert row["queue_latency_p50_ms"] is None
    assert path.read_bytes() == before
    missing = tmp_path / "missing.sqlite3"
    assert report(missing)["status"] == "unavailable"
    assert not missing.exists()


def test_store_only_adds_its_own_table_and_does_not_rewrite_jobs(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path)
    job(path, "old", 1)
    with sqlite3.connect(path) as db:
        before = db.execute("SELECT * FROM monitoring_jobs").fetchall()
    store_at(path)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT * FROM monitoring_jobs").fetchall() == before
        assert {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")} == {
            "monitoring_jobs",
            "monitoring_frozen_tasks",
            "forward_slot_windows",
        }


def test_failure_classification_and_known_queue_percentiles_are_recent_and_sanitized(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path)
    store_at(path)
    for key, hour, details in [
        ("rate", 1, {"error_type": "rate_limited", "queue_latency_ms": 10}),
        ("circuit", 2, {"analysis_status": "circuit_open", "queue_latency_ms": 30}),
        ("budget", 3, {"error_message": "budget_exceeded secret-token", "queue_latency_ms": 50}),
        ("other", 4, {"error_type": "SchemaError", "queue_latency_ms": -1}),
        ("old", -25, {"error_type": "rate_limited", "queue_latency_ms": 999}),
    ]:
        job(path, key, hour, success=0, **details)
    job(path, "ok", 4, queue_latency_ms=70, error_message="old rate_limited secret-token")
    row = group(path)
    assert row["failure_classes"] == {"rate_limited": 1, "circuit_open": 1, "budget": 1, "other": 1}
    assert row["queue_latency_p50_ms"] == 40
    assert row["queue_latency_p90_ms"] == 64
    assert "secret-token" not in json.dumps(row)


def test_source_time_missing_invalid_or_future_never_counts_as_scheduled_success(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path)
    store_at(path)
    job(path, "missing", None)
    job(path, "broken", None, raw_payload="{broken")
    job(path, "valid", 2)
    job(path, "future", 6)
    job(
        path,
        "unaligned",
        None,
        raw_payload=json.dumps({"payload": {"frame": {"bars": [{"ts_open": BASE + 1}]}}}),
    )
    row = group(path)
    assert row["unknown_source_close_tasks"] == 2
    assert row["scheduled_successful_closes"] == 1
    assert row["unregistered_source_closes"] == 3


def test_direct_source_open_and_seconds_frozen_fallback_without_optional_columns(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path, optional=False)
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE monitoring_jobs ADD COLUMN source_open_ms INT")
    store_at(path)
    job(path, "direct", None, source_open_ms=BASE)
    job(
        path,
        "seconds",
        None,
        raw_payload=json.dumps(
            {"payload": {"frame": {"bars": [{"ts_open": (BASE + HOUR) // 1000}]}}}
        ),
    )
    assert group(path)["scheduled_successful_closes"] == 2


def test_source_identity_mismatch_does_not_match_expected_slot(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path)
    store_at(path)
    job(path, "other-market", 1, source="other")
    row = group(path)
    assert row["scheduled_successful_closes"] == 0
    assert row["unregistered_source_closes"] == 4


def test_non_hourly_jobs_have_no_inferred_expected_coverage(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path)
    job(path, "4h", 4, timeframe="4h")
    row = group(path)
    assert row["expected_source_closes"] is None
    assert row["elapsed_grid_gap_count"] is None


def test_reader_does_not_write_and_explicitly_describes_two_scopes(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path)
    store_at(path)
    job(path, "one", 1)
    before = path.read_bytes()
    data = report(path)
    assert data["scope"] == "registered_tasks_only"
    assert data["scheduled_scope"] == "eligible_runtime_windows_1h_utc"
    assert data["coverage_window"] == {
        "start_exclusive_ms": BASE - 20 * HOUR,
        "end_inclusive_ms": BASE + 4 * HOUR,
    }
    assert path.read_bytes() == before


def test_limit_truncation_does_not_publish_false_scheduled_coverage(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path)
    store_at(path)
    job(path, "one", 1)
    job(path, "two", 2)
    data = report(path, limit=1)
    assert data["truncated"] is True
    row = data["groups"][0]
    assert row["expected_source_closes"] == 4
    assert row["scheduled_success_coverage"] is None
    assert row["unregistered_source_closes"] is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"now_ms": -1},
        {"now_ms": True},
        {"lookback_hours": 0},
        {"lookback_hours": 1.5},
        {"limit": 0},
    ],
)
def test_reader_rejects_invalid_clock_or_bounds(tmp_path, kwargs):
    with pytest.raises(ValueError):
        read_forward_coverage(tmp_path / "missing", **kwargs)


def test_expected_open_keys_and_window_basis_for_missing_itt_episodes(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    store = store_at(path, 0.5)
    store.close_active(asset_key=ASSET, at_ms=BASE + 2 * HOUR, reason="paused")
    store_at(path, 4)
    row = group(path, 5)
    assert row["expected_source_open_ms"] == [BASE, BASE + HOUR, BASE + 4 * HOUR]
    assert len(row["expected_source_open_ms"]) == row["expected_source_closes"]
    first, second = row["eligibility_windows"]
    assert first["started_at_ms"] == BASE + HOUR // 2
    assert first["closed_at_ms"] == BASE + 2 * HOUR
    assert first["close_reason"] == "paused"
    assert first["effective_start_exclusive_ms"] == BASE + HOUR // 2
    assert first["effective_end_inclusive_ms"] == BASE + 2 * HOUR
    assert second["closed_at_ms"] is None
    assert second["effective_end_inclusive_ms"] == BASE + 5 * HOUR
    assert row["denominator_basis"]["market_observation"] is False
    assert row["denominator_basis"]["unit"] == "unique_source_close"


def test_expected_keys_are_rolling_deduplicated_and_unknown_without_windows(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path)
    job(path, "registered-only", 1)
    row = group(path)
    assert row["expected_source_open_ms"] is None
    assert row["eligibility_windows"] is None
    assert row["denominator_basis"] is None
    store = store_at(path)
    store.close_active(at_ms=BASE + 20 * HOUR, reason="paused")
    store_at(path, 20)
    row = group(path, 49.5)
    assert row["expected_source_open_ms"] == [BASE + n * HOUR for n in range(25, 49)]
    assert len(row["expected_source_open_ms"]) == 24
    assert row["eligibility_windows"][0]["effective_start_exclusive_ms"] == BASE + int(25.5 * HOUR)


def test_reader_clock_regression_is_unknown_instead_of_reconstructing_past_success(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    store_at(path)
    store_at(path, 3)
    row = group(path, 2)
    assert row["expected_source_closes"] is None
    assert row["scheduled_success_coverage"] is None
    assert row["expected_source_open_ms"] is None
    assert row["scheduled_coverage_status"] == "clock_regressed"


def test_legacy_registered_denominator_keeps_known_off_grid_source_times(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path)
    store_at(path)
    job(
        path,
        "known-but-off-grid",
        None,
        raw_payload=json.dumps({"payload": {"frame": {"bars": [{"ts_open": BASE + 1}]}}}),
    )
    row = group(path)
    assert row["observed_source_closes"] == 1
    assert row["success_coverage"] == 1  # legacy registered-only denominator unchanged
    assert row["scheduled_successful_closes"] == 0
    assert row["unregistered_source_closes"] == 4


def test_pause_for_whole_lookback_is_known_empty_instead_of_unknown(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    store = store_at(path)
    store.close_active(at_ms=BASE + HOUR, reason="paused")
    row = group(path, 49)
    assert row["expected_source_open_ms"] == []
    assert row["expected_source_closes"] == 0
    assert row["scheduled_coverage_status"] == "known"
    assert row["scheduled_success_coverage"] is None
    assert row["eligibility_windows"][0]["close_reason"] == "paused"
    assert row["eligibility_windows"][0]["effective_start_exclusive_ms"] is None
    assert row["eligibility_windows"][0]["effective_end_inclusive_ms"] is None


@pytest.mark.parametrize("raw", [True, False, -1, 1.5, "unknown"])
def test_invalid_frozen_source_times_are_unknown_per_task(tmp_path, raw):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path)
    job(
        path,
        "invalid",
        None,
        raw_payload=json.dumps({"payload": {"frame": {"bars": [{"ts_open": raw}]}}}),
    )
    row = group(path)
    assert row["unknown_source_close_tasks"] == 1
    assert row["observed_source_closes"] == 0


def test_window_keys_remain_known_when_task_history_truncated(tmp_path):
    path = tmp_path / "monitor.sqlite3"
    jobs_db(path)
    store_at(path)
    job(path, "one", 1)
    job(path, "two", 2)
    row = group(path, limit=1)
    assert row["expected_source_open_ms"] == [BASE + n * HOUR for n in range(4)]
    assert row["scheduled_successful_closes"] is None

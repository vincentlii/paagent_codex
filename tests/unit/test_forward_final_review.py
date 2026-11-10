"""Independent C2-C5 review regressions; only synthetic ledgers and transports."""

import json
import sqlite3
from types import SimpleNamespace

import pytest

from pa_agent.operations.forward_ledger import counterfactual_groups
from tests.unit.test_forward_slots import BASE, HOUR, group, job, jobs_db, store_at
from tests.unit.test_independent_demo import runtime as runtime


def test_coverage_preserves_first_accepted_failure(tmp_path):
    path = tmp_path / "monitor.db"
    jobs_db(path)
    store_at(path)
    job(path, "first", 1, success=0, analysis_status="provider_failed")
    job(path, "revision", 1, success=1, task_created_at_ms=BASE + HOUR + 20)
    result = group(path, hour=1.5)
    assert result["observed_source_closes"] == result["expected_source_closes"] == 1
    assert result["successful_source_closes"] == 0
    assert result["scheduled_successful_closes"] == 0


def test_freeze_completion_preserves_first_accepted_failure(tmp_path):
    import pa_agent.operations.forward_freeze as api
    from pa_agent.operations.forward_review_projection import freeze_windows
    from tests.unit.test_forward_freeze import NOW, definition, task

    frozen = task()
    d = definition(api, [frozen])
    path = tmp_path / "freeze.db"
    registry = api.ForwardFreezeStore(path)
    registry.register(d)
    registry.start(d["freeze_id"], at_ms=NOW + 2)
    first = dict(task_id="first", asset_key=frozen.asset_key, cohort_id=frozen.cohort_id,
                 source_open=NOW, submission_status="accepted", analysis_success=0,
                 task_created_at_ms=NOW + HOUR + 10)
    later = dict(first, task_id="revision", analysis_success=1,
                 task_created_at_ms=NOW + HOUR + 20)
    result = freeze_windows(path, [first, later], {}, now_ms=NOW + HOUR + 100,
                            truncated=False)[0]
    assert result["sample_count"] == 1
    assert result["known_completed_count"] == 0


def _cf_task(key, close, *, accepted=True, success=1, created=0):
    return dict(task_id=key, asset_key="BINANCE|BTC|1h", cohort_id="cohort",
                symbol="BTCUSDT", source_open=BASE + close * HOUR,
                submission_status="accepted" if accepted else "queue_full",
                analysis_success=success, task_created_at_ms=created)


def _cf_db():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE counterfactual_outcomes (run_id TEXT, arm TEXT, "
               "assumption_version TEXT, status TEXT, entry_status TEXT, outcome TEXT)")
    db.execute("INSERT INTO counterfactual_outcomes VALUES "
               "('good', 'official', 'limit_ohlc_ttl_v1', 'entry_not_triggered', "
               "'expired', 'not_applicable')")
    return db


def test_counterfactual_missing_task_withholds_itt():
    tasks = [_cf_task("good", 0), _cf_task("failed", 1, success=0)]
    analyses = {"good": dict(run_id="good", order_type="限价单")}
    with _cf_db() as db:
        result = counterfactual_groups(db, tasks, analyses, bootstrap_samples=10)[0]
    assert result["summary"]["itt_net_r_mean"] is None


def test_counterfactual_admission_rejection_does_not_hide_first_accepted_task():
    tasks = [_cf_task("blocked", 0, accepted=False, success=0, created=1),
             _cf_task("good", 0, created=2)]
    analyses = {"good": dict(run_id="good", order_type="限价单")}
    with _cf_db() as db:
        result = counterfactual_groups(db, tasks, analyses, bootstrap_samples=10)
    assert len(result) == 1
    assert result[0]["summary"]["episode_count"] == 1


def test_counterfactual_result_cannot_be_known_before_its_observation_time():
    tasks=[_cf_task('good',0)]
    analyses={'good':dict(run_id='good',order_type='限价单')}
    with _cf_db() as db:
        db.execute('ALTER TABLE counterfactual_outcomes ADD COLUMN updated_at_ms INTEGER')
        db.execute('UPDATE counterfactual_outcomes SET updated_at_ms=?',(BASE+2*HOUR,))
        early=counterfactual_groups(db,tasks,analyses,now_ms=BASE+HOUR)[0]
        late=counterfactual_groups(db,tasks,analyses,now_ms=BASE+3*HOUR)[0]
    assert early['summary']['known_count']==0
    assert late['summary']['known_count']==1


def test_versioned_stop_limit_unfilled_and_late_delivery_are_explicit_zero_outcomes():
    tasks=[_cf_task('good',0)]
    analyses={'good':dict(run_id='good',order_type='突破单')}
    for status in ('entry_not_filled','entry_expired_before_available'):
        with _cf_db() as db:
            db.execute('UPDATE counterfactual_outcomes SET status=?',(status,))
            result=counterfactual_groups(db,tasks,analyses)[0]
        assert result['summary']['known_count']==1
        assert result['summary']['known_net_r_mean']==0


@pytest.mark.parametrize('exit_offset,known_offset,version,expected', [
    (2,3,'limit_ohlc_ttl_v1',1),
    (1,3,'limit_ohlc_ttl_v1',0),
    (2,2,'limit_ohlc_ttl_v1',0),
    (2,3,'unknown_protocol',0),
    (2,3,'stop_limit_ohlc_bound_v1',0),
])
def test_counterfactual_probability_requires_supported_chronological_tp_path(exit_offset, known_offset, version, expected):
    tasks = [_cf_task('good',0)]
    analyses = {'good':dict(run_id='good',order_type='限价单',estimated_win_rate=60)}
    with _cf_db() as db:
        for key in ('entry_bar_ts','exit_bar_ts','evaluated_through_ts','updated_at_ms'):
            db.execute(f'ALTER TABLE counterfactual_outcomes ADD COLUMN {key} INTEGER')
        db.execute("UPDATE counterfactual_outcomes SET assumption_version=?,status='completed',entry_status='filled',"
            "outcome='win',entry_bar_ts=?,exit_bar_ts=?,evaluated_through_ts=?,updated_at_ms=?",
            (version,BASE+HOUR,BASE+exit_offset*HOUR,BASE+2*HOUR,BASE+known_offset*HOUR))
        result = counterfactual_groups(db,tasks,analyses,now_ms=BASE+4*HOUR)[0]
    assert result['probability']['sample_count']==expected


def _close_plan(runtime, *, fee='-.1'):
    from tests.unit.test_independent_demo import plan

    worker, exchange, store, spool = runtime
    p = plan()
    spool.publish(p)
    worker.tick()
    exchange.fill(store, p)
    worker.tick()
    entry = next(l for l in store.legs(p.content_digest) if l["leg"] == "entry")
    oco = next(l for l in store.legs(p.content_digest) if l["leg"] == "oco")
    exchange.algos[oco["client_id"]]["actualSide"] = "tp"
    exchange.trigger(store, p)
    fills = [dict(instId=p.inst_id, ordId=json.loads(entry["response"])["ordId"],
                  tradeId="1", side="buy", fillSz="1", fillPx="50000", fee=fee,
                  feeCcy="USDT", fillTime=str(exchange.now + 1)),
             dict(instId=p.inst_id, ordId="exit-" + oco["client_id"], tradeId="2",
                  side="sell", fillSz="1", fillPx="52000", fee=fee, feeCcy="USDT",
                  fillTime=str(exchange.now + 2))]
    snapshot = exchange.snapshot
    exchange.snapshot = lambda **kw: snapshot(**kw).model_copy(update={"fills": tuple(fills)})
    worker.tick()
    exchange.now += 3
    worker.tick()
    assert store.row(p.content_digest)["trade_state"] == "closed"
    return p


def test_report_cannot_publish_future_known_outcome_as_current(runtime, tmp_path):
    from pa_agent.operations.forward_report import read_forward_report
    from tests.unit.test_forward_report import indices

    p = _close_plan(runtime)
    worker, _, _, _ = runtime
    analysis, monitor = indices(tmp_path, p)
    report = read_forward_report(worker.paths.state_db, analysis, monitor, now_ms=p.generated_at_ms)
    actual = report["actual_groups"][0]["plans"][0]
    assert actual["outcome_known_at_ms"] > p.generated_at_ms
    assert actual["net_r"] is None
    assert actual["tp_first_label"] is None


def test_tp_first_label_requires_exit_classification_known_by_report_clock(runtime, tmp_path):
    from pa_agent.operations.forward_report import read_forward_report
    from tests.unit.test_forward_report import indices

    p = _close_plan(runtime)
    worker,exchange,store,_ = runtime
    analysis,monitor = indices(tmp_path,p)

    def label():
        return read_forward_report(worker.paths.state_db,analysis,monitor,
            now_ms=exchange.now)['actual_groups'][0]['plans'][0]['tp_first_label']

    assert label()==1
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM events WHERE kind='exit_trigger_classification_v1'").fetchone()[0]==1
        db.execute("UPDATE events SET at_ms=? WHERE kind='exit_trigger_classification_v1'", (exchange.now+1,))
    assert label() is None
    exchange.now+=1
    assert label()==1
    with store.connect() as db:
        db.execute("DELETE FROM events WHERE kind='exit_trigger_classification_v1'")
    assert label() is None


def test_confirmed_tp_event_is_visible_while_commission_is_unknown(runtime, tmp_path):
    from pa_agent.operations.forward_report import read_forward_report
    from tests.unit.test_forward_report import indices

    p = _close_plan(runtime, fee=None)
    worker,exchange,_,_ = runtime
    analysis,monitor = indices(tmp_path,p)
    report = read_forward_report(worker.paths.state_db,analysis,monitor,now_ms=exchange.now)
    actual = report['actual_groups'][0]['plans'][0]
    assert actual['net_r'] is None and actual['fees'] is None
    assert actual['tp_first_label']==1
    assert report['actual_groups'][0]['probability']['sample_count']==1
    assert report['formal_groups'][0]['probability']['sample_count']==1


def test_exit_classification_write_failure_keeps_owned_trade_management(runtime, tmp_path, monkeypatch):
    from pa_agent.operations.forward_report import read_forward_report
    from tests.unit.test_forward_report import indices

    worker,exchange,store,_ = runtime
    write = store.record_observation

    def failure(intent_id,kind,payload,*,observed_at_ms,once=False):
        if kind=='exit_trigger_classification_v1':
            raise sqlite3.OperationalError('injected classification audit failure')
        return write(intent_id,kind,payload,observed_at_ms=observed_at_ms,once=once)

    monkeypatch.setattr(store,'record_observation',failure)
    p = _close_plan(runtime)
    analysis,monitor = indices(tmp_path,p)
    report = read_forward_report(worker.paths.state_db,analysis,monitor,now_ms=exchange.now)
    actual = report['actual_groups'][0]['plans'][0]
    assert actual['net_r']=='1.98' and actual['tp_first_label'] is None
    assert actual['tp_first_label_reason']=='exit_classification_missing_or_conflicting_at_report_time'


def test_bad_classification_receipt_does_not_hide_net_outcome(runtime,tmp_path):
    from pa_agent.operations.forward_report import read_forward_report
    from tests.unit.test_forward_report import indices

    p = _close_plan(runtime)
    worker,exchange,store,_ = runtime
    analysis,monitor = indices(tmp_path,p)
    with store.connect() as db:
        db.execute("UPDATE events SET payload='[]' WHERE kind='exit_trigger_classification_v1'")
    actual = read_forward_report(worker.paths.state_db,analysis,monitor,
        now_ms=exchange.now)['actual_groups'][0]['plans'][0]
    assert actual['net_r']=='1.98' and actual['tp_first_label'] is None
    assert actual['tp_first_label_reason']=='invalid_exit_classification_receipt'


def test_optional_review_storage_failure_does_not_break_host_publication(tmp_path, monkeypatch):
    from pa_agent.operations.demo_settings import DemoExecutionPolicy
    from pa_agent.operations.forward_observations import ForwardObservationStore
    from tests.unit.test_headless_monitor import _monitor

    paper = SimpleNamespace(demo_selected=True, enabled=False,
                            spool=SimpleNamespace(paths=SimpleNamespace(state_db=tmp_path / "exec.db")))
    monitor, _, _, _, clock = _monitor(tmp_path, paper_execution=paper)
    monitor._applied_demo_execution_policy = DemoExecutionPolicy(min_net_rr="1")
    monitor._forward_projection = dict(status="available", reviews=[dict(task_id="test")])
    monitor._forward_projection_at_ms = clock.wall_ms - 300_001
    monkeypatch.setattr("pa_agent.operations.forward_report.read_forward_report",
                        lambda *args, **kwargs: dict(status="available", reviews=[dict(task_id="test")]))
    monkeypatch.setattr(ForwardObservationStore, "append_review",
                        lambda *args, **kwargs: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    try:
        monitor._publish_runtime_status(paused=False)
        assert monitor._status_store.read()["forward_observation"]["status"] == "available"
    finally:
        # Avoid repeating the injected observation failure during fixture cleanup.
        monitor._paper_execution = None
        monitor.shutdown()


def test_complete_public_projection_survives_host_and_dashboard_passes():
    from pa_agent.operations.forward_report import public_forward_summary

    raw = dict(status="available", reviews=[dict(task_id="t", account_key="PRIVATE",
               request={"clOrdId": "PRIVATE"},
               canonical_review=dict(decision_review={"reasoning": "canonical"}),
               review=dict(metrics_status="unknown", mae_r=None, mfe_r=None,
                           reasons=["path_missing"], private="PRIVATE"))],
               formal_groups=[dict(cohort_id="c", summary=dict(itt_net_r_mean=None,
                                   missing_count=1), episodes=[dict(private="PRIVATE")])],
               freeze_windows=[dict(freeze_id="f", status="prepared", sample_count=None,
                                    private="PRIVATE")])
    first = public_forward_summary(raw)
    assert public_forward_summary(first) == first
    assert "PRIVATE" not in json.dumps(first)


def test_report_does_not_create_optional_observation_or_freeze_stores(tmp_path):
    from pa_agent.operations.forward_report import read_forward_report
    from tests.unit.test_forward_report import indices
    from tests.unit.test_independent_demo import plan

    analysis, monitor = indices(tmp_path, plan())
    with sqlite3.connect(analysis) as db:
        db.execute("UPDATE analysis_runs SET order_type='不下单'")
    original = {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    report = read_forward_report(tmp_path / "absent-execution.db", analysis, monitor,
                                 observations_db=tmp_path / "absent-observations.db",
                                 freeze_db=tmp_path / "absent-freeze.db")
    assert report["formal_groups"][0]["model_wait_count"] == 1
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()} == original

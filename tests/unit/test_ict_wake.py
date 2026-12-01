from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from decimal import Decimal

import pytest

from pa_agent.ict_bot.wake import Observation, Session, WakePolicy, WakeStore, Watch


def ms(value):
    return int(datetime.fromisoformat(value).timestamp() * 1000)


OPEN = ms("2026-10-28T13:30:00+00:00")
SESSION = Session("2026-10-28", OPEN, OPEN + 390 * 60_000)


def observation(minutes=5, low="100", high="102", close="101"):
    cutoff = OPEN + minutes * 60_000
    return Observation(
        "US100-USDT-SWAP", cutoff, cutoff + 1000, Decimal(low), Decimal(high), Decimal(close)
    )


def store(tmp_path, **kwargs):
    return WakeStore(tmp_path / "wake.sqlite", "ict-study-a", WakePolicy(**kwargs))


def finish(s, request, **kwargs):
    finished_at = kwargs.pop("finished_at_ms", s.job(request.job_id)["observed_at_ms"] + 1000)
    s.finish(request.job_id, "completed", finished_at_ms=finished_at, **kwargs)


def test_new_bars_are_not_llm_requests(tmp_path):
    s = store(tmp_path)
    first = s.observe(SESSION, observation())
    assert first.status == "ready" and first.reasons == ("initial_review",)
    finish(s, first)
    for minute in range(10, 35, 5):
        assert s.observe(SESSION, observation(minute)).status == "idle"
    review = s.observe(SESSION, observation(35))
    assert review.reasons == ("panoramic_review",)


def test_watch_touch_is_one_wakeup_not_a_trade_or_repeated_call(tmp_path):
    s = store(tmp_path)
    first = s.observe(SESSION, observation())
    watch = Watch(
        "zone",
        "zone_touch",
        "US100-USDT-SWAP",
        OPEN + 6 * 60_000,
        OPEN + 60 * 60_000,
        lower=Decimal(105),
        upper=Decimal(110),
    )
    finish(s, first, watches=(watch,))
    hit = s.observe(SESSION, observation(10, "101", "106", "106"))
    assert hit.reasons == ("watch:zone:zone_touch",)
    s.finish(hit.job_id, "failed", finished_at_ms=OPEN + 10 * 60_000 + 2000)
    assert s.observe(SESSION, observation(15, "101", "106", "103")).status == "idle"


def test_event_merge_and_single_flight_preserve_frozen_job(tmp_path):
    s = store(tmp_path)
    first = s.observe(SESSION, observation())
    waiting = s.observe(SESSION, observation(10))
    assert waiting.status == "busy"
    assert s.job(first.job_id)["cutoff_ms"] == observation().cutoff_ms
    finish(s, first)
    assert s.observe(SESSION, observation(15)).status == "idle"


def test_time_and_price_events_merge_in_one_request(tmp_path):
    s = store(tmp_path)
    first = s.observe(SESSION, observation())
    watches = (
        Watch(
            "price",
            "zone_touch",
            "US100-USDT-SWAP",
            OPEN + 6 * 60_000,
            OPEN + 60 * 60_000,
            lower=Decimal(100),
            upper=Decimal(103),
        ),
        Watch(
            "time",
            "time_due",
            "US100-USDT-SWAP",
            OPEN + 6 * 60_000,
            OPEN + 60 * 60_000,
            due_ms=OPEN + 10 * 60_000,
        ),
    )
    finish(s, first, watches=watches)
    triggered = s.observe(SESSION, observation(10))
    assert triggered.reasons == ("watch:price:zone_touch", "watch:time:time_due")


def test_restart_does_not_repeat_frozen_or_failed_job(tmp_path):
    s = store(tmp_path)
    first = s.observe(SESSION, observation())
    restarted = store(tmp_path)
    assert restarted.observe(SESSION, observation()).status == "duplicate"
    assert restarted.observe(SESSION, observation(10)).status == "busy"
    restarted.finish(first.job_id, "failed", finished_at_ms=OPEN + 10 * 60_000 + 2000)
    assert restarted.observe(SESSION, observation(15)).status == "idle"
    assert restarted.job(first.job_id)["outcome"] == "failed"


def test_budget_includes_failures_and_survives_restart(tmp_path):
    s = store(tmp_path, max_daily_jobs=1)
    first = s.observe(SESSION, observation())
    s.finish(first.job_id, "failed", finished_at_ms=OPEN + 5 * 60_000 + 2000)
    s = store(tmp_path, max_daily_jobs=1)
    assert s.observe(SESSION, observation(35)).status == "budget_exhausted"


def test_watch_expiry_does_not_disable_panoramic_review(tmp_path):
    s = store(tmp_path)
    first = s.observe(SESSION, observation())
    finish(
        s,
        first,
        watches=(
            Watch(
                "expired",
                "time_due",
                "US100-USDT-SWAP",
                OPEN + 6 * 60_000,
                OPEN + 9 * 60_000,
                due_ms=OPEN + 8 * 60_000,
            ),
        ),
    )
    request = s.observe(SESSION, observation(10))
    assert request.reasons == ("watch:expired:expired",)
    finish(s, request)
    assert s.observe(SESSION, observation(40)).reasons == ("panoramic_review",)


def test_watch_cannot_use_intrabar_history_before_it_was_available(tmp_path):
    s = store(tmp_path)
    first = s.observe(SESSION, observation())
    # Only close 101 is knowable here; the high 110 occurred at an unknown time.
    watch = Watch(
        "late",
        "zone_touch",
        "US100-USDT-SWAP",
        OPEN + 8 * 60_000,
        OPEN + 60 * 60_000,
        lower=Decimal(109),
        upper=Decimal(111),
    )
    finish(s, first, watches=(watch,))
    assert s.observe(SESSION, observation(10, "100", "110", "101")).status == "idle"
    assert s.observe(SESSION, observation(15, "100", "110", "101")).status == "ready"


def test_previous_bar_close_crossing_is_factual_and_one_shot(tmp_path):
    s = store(tmp_path)
    first = s.observe(SESSION, observation())
    finish(
        s,
        first,
        watches=(
            Watch(
                "cross",
                "close_cross_above",
                "US100-USDT-SWAP",
                OPEN + 6 * 60_000,
                OPEN + 60 * 60_000,
                level=Decimal(105),
            ),
        ),
    )
    assert s.observe(SESSION, observation(10, "101", "104", "103")).status == "idle"
    assert s.observe(SESSION, observation(15, "103", "107", "106")).status == "ready"


def test_future_stale_conflicting_and_backwards_observations_rejected(tmp_path):
    s = store(tmp_path)
    o = observation()
    with pytest.raises(ValueError):
        replace(o, observed_at_ms=o.cutoff_ms - 1)
    with pytest.raises(ValueError):
        replace(o, low=Decimal("NaN"))
    assert s.observe(SESSION, replace(o, observed_at_ms=o.cutoff_ms + 300_000)).status == "stale"
    first = s.observe(SESSION, o)
    with pytest.raises(ValueError, match="conflict"):
        s.observe(SESSION, replace(o, high=Decimal(103)))
    finish(s, first)
    s.observe(SESSION, observation(15))
    with pytest.raises(ValueError, match="backward"):
        s.observe(SESSION, observation(10))


def test_calendar_and_early_close_are_explicit(tmp_path):
    s = store(tmp_path)
    early = Session("2026-10-28", OPEN, OPEN + 210 * 60_000)
    assert s.observe(early, observation(215)).status == "outside_session"
    assert s.observe(None, observation()).status == "outside_session"
    with pytest.raises(ValueError):
        Session("2026-10-28", OPEN + 3600_000, SESSION.close_ms)
    winter_open = ms("2026-11-02T14:30:00+00:00")
    assert Session("2026-11-02", winter_open, winter_open + 390 * 60_000).open_ms == winter_open


def test_two_process_like_stores_cannot_reserve_same_snapshot(tmp_path):
    a, b = store(tmp_path), store(tmp_path)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda s: s.observe(SESSION, observation()), (a, b)))
    assert sorted(r.status for r in results) == ["duplicate", "ready"]


def test_profile_drift_and_unknown_finish_are_not_silently_accepted(tmp_path):
    s = store(tmp_path)
    with pytest.raises(ValueError, match="policy"):
        store(tmp_path, full_review_interval_ms=900_000)
    with pytest.raises(ValueError, match="unknown"):
        s.finish("missing", "completed", finished_at_ms=OPEN + 5 * 60_000 + 2000)
    request = s.observe(SESSION, observation())
    finish(s, request)
    finish(s, request)  # idempotent identical receipt
    with pytest.raises(ValueError, match="receipt"):
        s.finish(request.job_id, "failed", finished_at_ms=OPEN + 5 * 60_000 + 2000)


def test_watch_scope_and_knowledge_free_rules(tmp_path):
    s = store(tmp_path)
    first = s.observe(SESSION, observation())
    with pytest.raises(ValueError, match="symbol"):
        finish(
            s,
            first,
            watches=(
                Watch(
                    "other",
                    "time_due",
                    "BTC-USDT-SWAP",
                    OPEN + 6 * 60_000,
                    OPEN + 60 * 60_000,
                    due_ms=OPEN + 10 * 60_000,
                ),
            ),
        )
    with pytest.raises(ValueError):
        Watch("invented", "valid_csd", "US100-USDT-SWAP", OPEN, OPEN + 60 * 60_000)


def test_watches_are_cleared_when_new_decision_has_none(tmp_path):
    s = store(tmp_path)
    first = s.observe(SESSION, observation())
    watch = Watch(
        "later",
        "time_due",
        "US100-USDT-SWAP",
        OPEN + 6 * 60_000,
        OPEN + 60 * 60_000,
        due_ms=OPEN + 40 * 60_000,
    )
    finish(s, first, watches=(watch,))
    full = s.observe(SESSION, observation(35))
    finish(s, full)
    assert s.observe(SESSION, observation(40)).status == "idle"


def test_late_completion_cannot_install_backdated_watches(tmp_path):
    s = store(tmp_path)
    first = s.observe(SESSION, observation())
    watch = Watch(
        "late",
        "zone_touch",
        "US100-USDT-SWAP",
        OPEN + 6 * 60_000,
        OPEN + 60 * 60_000,
        lower=Decimal(105),
        upper=Decimal(110),
    )
    with pytest.raises(ValueError, match="expired"):
        finish(s, first, finished_at_ms=OPEN + 11 * 60_000, watches=(watch,))
    assert s.job(first.job_id)["outcome"] is None
    with pytest.raises(ValueError, match="delivery"):
        finish(s, first, finished_at_ms=OPEN + 7 * 60_000, watches=(watch,))
    s.finish(first.job_id, "expired", finished_at_ms=OPEN + 11 * 60_000)
    assert s.job(first.job_id)["receipt"]["finished_at_ms"] == OPEN + 11 * 60_000


def test_delivery_time_is_required_and_cannot_precede_frozen_input(tmp_path):
    s = store(tmp_path)
    first = s.observe(SESSION, observation())
    with pytest.raises(TypeError):
        s.finish(first.job_id, "completed")
    with pytest.raises(ValueError, match="delivery"):
        finish(s, first, finished_at_ms=OPEN + 5 * 60_000)


def test_close_of_session_bar_is_not_stale_due_to_its_fetch_delay(tmp_path):
    s = store(tmp_path)
    assert s.observe(SESSION, observation(390)).status == "ready"


def test_complete_frozen_context_is_durable_and_not_replaced_on_duplicate(tmp_path):
    s = store(tmp_path)
    request = s.observe(
        SESSION, observation(), frozen_context={"packet_digest": "old", "facts": [1]}
    )
    restarted = store(tmp_path)
    duplicate = restarted.observe(
        SESSION, observation(), frozen_context={"packet_digest": "revised", "facts": [2]}
    )
    assert duplicate.job_id == request.job_id
    assert restarted.job(request.job_id)["frozen_context"] == {"packet_digest": "old", "facts": [1]}


def test_diagnostic_total_budget_does_not_reset_on_a_new_day(tmp_path):
    s = store(tmp_path, max_total_jobs=1)
    first = s.observe(SESSION, observation())
    finish(s, first)
    tomorrow = Session("2026-10-29", SESSION.open_ms + 86_400_000, SESSION.close_ms + 86_400_000)
    newer = replace(
        observation(),
        cutoff_ms=observation().cutoff_ms + 86_400_000,
        observed_at_ms=observation().observed_at_ms + 86_400_000,
    )
    assert s.observe(tomorrow, newer).status == "budget_exhausted"


def test_terminal_result_and_watch_replacement_are_atomic_and_immutable(tmp_path):
    s = store(tmp_path)
    job = s.observe(SESSION, observation())
    delivery = OPEN + 6 * 60_000
    watch = Watch(
        "bound",
        "time_due",
        "US100-USDT-SWAP",
        delivery,
        OPEN + 60 * 60_000,
        due_ms=OPEN + 10 * 60_000,
    )
    result = {"schema_version": "constructed_receipt", "draft": {"action": "wait"}}
    s.finish(job.job_id, "completed", finished_at_ms=delivery, watches=(watch,), result=result)
    restarted = store(tmp_path)
    assert restarted.job(job.job_id)["receipt"]["result"] == result
    restarted.finish(
        job.job_id, "completed", finished_at_ms=delivery, watches=(watch,), result=result
    )
    with pytest.raises(ValueError, match="conflicting"):
        restarted.finish(job.job_id, "completed", finished_at_ms=delivery, result={"changed": True})
    assert restarted.observe(SESSION, observation(10)).reasons == ("watch:bound:time_due",)


def test_non_json_result_cannot_partially_complete_a_job(tmp_path):
    s = store(tmp_path)
    job = s.observe(SESSION, observation())
    with pytest.raises((ValueError, TypeError)):
        s.finish(
            job.job_id, "completed", finished_at_ms=OPEN + 6 * 60_000, result={"bad": float("nan")}
        )
    assert s.job(job.job_id)["outcome"] is None

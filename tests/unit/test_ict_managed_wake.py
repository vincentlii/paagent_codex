"""Versioned low-frequency factual scheduling; no model or profit backtest."""

from dataclasses import replace
from decimal import Decimal

from tests.unit.test_ict_wake import OPEN, SESSION, finish, observation


def managed(tmp_path, scope="new", **kwargs):
    from pa_agent.ict_bot.managed_wake import ManagedWakePolicy, ManagedWakeStore

    return ManagedWakeStore(tmp_path / "wake.sqlite", scope, ManagedWakePolicy(**kwargs))


def zone(identity, minute, lower="105", upper="110"):
    from pa_agent.ict_bot.wake import Watch

    return Watch(
        identity,
        "zone_touch",
        "US100-USDT-SWAP",
        OPEN + minute * 60000 + 2000,
        OPEN + 120 * 60000,
        lower=Decimal(lower),
        upper=Decimal(upper),
    )


def test_zone_replacement_decimal_spelling_restart_and_reentry(tmp_path):
    s = managed(tmp_path)
    first = s.observe(SESSION, observation())
    finish(s, first, watches=(zone("job1:a", 5),))
    hit = s.observe(SESSION, observation(10, "104", "108", "106"))
    assert hit.status == "ready"
    finish(s, hit, watches=(zone("job2:b", 10, "105.00", "110.0"),))
    s = managed(tmp_path)
    assert s.observe(SESSION, observation(15, "104", "108", "106")).status == "idle"
    assert s.observe(SESSION, observation(20, "101", "104", "103")).status == "idle"
    reentry = s.observe(SESSION, observation(25, "103", "108", "106"))
    assert reentry.status == "ready"
    assert any("zone_touch" in r for r in reentry.reasons)


def test_already_satisfied_new_watch_and_cross_scope_do_not_make_new_price_events(tmp_path):
    s = managed(tmp_path)
    first = s.observe(SESSION, observation(5, "104", "108", "106"))
    finish(s, first, watches=(zone("old:a", 5),))
    assert s.observe(SESSION, observation(10, "104", "109", "107")).status == "idle"
    newer = managed(tmp_path, scope="changed-runtime")
    initial = newer.observe(SESSION, observation(15, "104", "109", "107"))
    assert initial.reasons == ("initial_review",)
    finish(newer, initial, watches=(zone("new:b", 15),))
    assert newer.observe(SESSION, observation(20, "104", "109", "107")).status == "idle"


def test_model_review_deadline_is_earlier_than_host_bound_and_no_deadline_can_be_infinite(tmp_path):
    s = managed(tmp_path)
    first = s.observe(SESSION, observation())
    finish(
        s, first, result={"validated": {"draft": {"handoff": {"review_by_ms": OPEN + 15 * 60000}}}}
    )
    assert s.observe(SESSION, observation(10)).status == "idle"
    due = s.observe(SESSION, observation(15))
    assert "review_due" in due.reasons
    finish(
        s, due, result={"validated": {"draft": {"handoff": {"review_by_ms": OPEN + 999 * 60000}}}}
    )
    assert s.observe(SESSION, observation(70)).status == "idle"
    assert "review_due" in s.observe(SESSION, observation(75)).reasons


def test_management_reserve_global_budget_and_lifecycle_dedup(tmp_path):
    s = managed(tmp_path, max_daily_jobs=2, management_reserve=1)
    first = s.observe(SESSION, observation())
    s.finish(first.job_id, "failed", finished_at_ms=OPEN + 5 * 60000 + 2000)
    other = managed(tmp_path, scope="new-code", max_daily_jobs=2, management_reserve=1)
    assert other.observe(SESSION, observation(10)).status == "entry_budget_exhausted"
    event = {"plan_id": "p1", "kind": "entry", "market_at_ms": OPEN + 10 * 60000}
    assert other.notify_lifecycle("p1:entry", event, observed_at_ms=OPEN + 10 * 60000 + 500)
    assert not other.notify_lifecycle("p1:entry", event, observed_at_ms=OPEN + 11 * 60000)
    request = other.observe(
        SESSION, observation(15), frozen_context={"execution_state_status": "open"}
    )
    assert request.status == "ready"
    assert other.job(request.job_id)["scheduling_context"]["entry_allowed"] is False
    other.finish(request.job_id, "failed", finished_at_ms=OPEN + 15 * 60000 + 2000)
    assert (
        other.observe(
            SESSION, observation(75), frozen_context={"execution_state_status": "open"}
        ).status
        == "management_budget_exhausted"
    )


def test_legacy_twenty_limit_is_not_reset_by_new_scope_or_day(tmp_path):
    from pa_agent.ict_bot.wake import WakePolicy, WakeStore

    old = WakeStore(tmp_path / "wake.sqlite", "legacy", WakePolicy(full_review_interval_ms=600000))
    for i in range(20):
        minute = 5 + i * 10
        request = old.observe(SESSION, observation(minute))
        old.finish(request.job_id, "failed", finished_at_ms=OPEN + minute * 60000 + 2000)
    new = managed(tmp_path)
    assert new.observe(SESSION, observation(205)).status == "budget_exhausted"


def test_new_scopes_share_single_flight_and_partial_bars_do_not_backfill_touch(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    a, b = managed(tmp_path), managed(tmp_path, scope="another")
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda s: s.observe(SESSION, observation()), (a, b)))
    assert sorted(r.status for r in results) == ["busy", "ready"]
    chosen = a if results[0].status == "ready" else b
    request = next(r for r in results if r.status == "ready")
    watch = replace(zone("late", 5), available_ms=OPEN + 8 * 60000)
    finish(chosen, request, watches=(watch,))
    assert chosen.observe(SESSION, observation(10, "100", "108", "101")).status == "idle"


def test_batch_management_reserve_survives_the_next_day(tmp_path):
    from pa_agent.ict_bot.wake import Session

    for i in range(12):
        s = managed(tmp_path, scope=f"version-{i}")
        request = s.observe(SESSION, observation(5 + i * 5))
        s.finish(request.job_id, "failed", finished_at_ms=OPEN + (5 + i * 5) * 60000 + 2000)
    tomorrow = Session("2026-10-29", OPEN + 86400000, SESSION.close_ms + 86400000)
    item = replace(
        observation(),
        cutoff_ms=observation().cutoff_ms + 86400000,
        observed_at_ms=observation().observed_at_ms + 86400000,
    )
    s = managed(tmp_path, scope="tomorrow")
    assert s.observe(tomorrow, item).status == "entry_budget_exhausted"
    later = replace(
        item, cutoff_ms=item.cutoff_ms + 300000, observed_at_ms=item.observed_at_ms + 300000
    )
    assert (
        s.observe(tomorrow, later, frozen_context={"execution_state_status": "open"}).status
        == "ready"
    )

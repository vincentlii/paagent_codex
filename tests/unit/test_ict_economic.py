"""Calendar provenance, causal updates, and fail-closed admission (no network)."""

import json
from datetime import date
from threading import Event

import pytest

from pa_agent.ict_bot.playbook.economic import (
    MAX_AGE,
    REQUIRED,
    URLS,
    EconomicFeed,
    EconomicStore,
    calendar_at,
    entry_block,
    fed_events,
    ics_events,
    local_stamp,
    month_span,
)
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, ny_at


def ics(source):
    titles = {
        "bls": ("Consumer Price Index", "Producer Price Index", "Employment Situation"),
        "bea": ("Gross Domestic Product, Third Estimate", "Personal Income and Outlays"),
    }
    return "\r\n".join(
        ["BEGIN:VCALENDAR", "X-WR-TIMEZONE:America/New_York"]
        + [
            f"BEGIN:VEVENT\r\nUID:{source}-{i}\r\nSEQUENCE:0\r\n"
            f"SUMMARY:{title}\r\nDTSTART;TZID=America/New_York:202611{10 + i:02}T083000\r\nEND:VEVENT"
            for i, title in enumerate(titles[source])
        ]
        + ["END:VCALENDAR"]
    )


FED = """<title>Calendar: November 2026</title><div id="cal-nojs">
<div class="panel-body"><div class="col-xs-2">2:00 p.m.</div>
<div class="col-xs-7">FOMC Minutes</div><div class="col-xs-3">18</div></div></div>"""


def source_events(source):
    return (
        fed_events(FED, 2026, 11) if source == "fed" else ics_events(ics(source), source, 2026, 11)
    )


def populate(store, at):
    for source in REQUIRED:
        url = URLS.get(source, "https://www.federalreserve.gov/newsevents/2026-november.htm")
        store.record(
            source, 2026, 11, source_events(source), known=at, url=url, raw_sha256="a" * 64
        )


def test_official_parsers_require_explicit_times_latest_sequences_and_complete_families():
    events = ics_events(ics("bls"), "bls", 2026, 11)
    assert {row["kind"] for row in events} == {"CPI", "PPI", "NFP"}
    assert events[0]["scheduled"] == local_stamp(2026, 11, 10, 8, 30)
    amended = ics("bls").replace(
        "END:VCALENDAR",
        "BEGIN:VEVENT\r\nUID:bls-0\r\nSEQUENCE:1\r\nSUMMARY:Consumer Price Index\r\n"
        "DTSTART:20261112T143000Z\r\nEND:VEVENT\r\nEND:VCALENDAR",
    )
    assert next(row for row in ics_events(amended, "bls", 2026, 11) if row["kind"] == "CPI")[
        "scheduled"
    ] == local_stamp(2026, 11, 12, 9, 30)
    with pytest.raises(ValueError, match="conflicting"):
        ics_events(amended.replace("SEQUENCE:1", "SEQUENCE:0"), "bls", 2026, 11)
    with pytest.raises(ValueError, match="incomplete"):
        ics_events(amended.replace("20261112T143000Z", "20261212T143000Z"), "bls", 2026, 11)
    with pytest.raises(ValueError, match="recurring"):
        ics_events(
            ics("bls").replace("UID:bls-0", "UID:bls-0\r\nRRULE:FREQ=MONTHLY"), "bls", 2026, 11
        )
    assert fed_events(FED, 2026, 11)[0]["scheduled"] == local_stamp(2026, 11, 18, 14, 0)
    with pytest.raises(ValueError, match="explicit"):
        fed_events(FED.replace("2:00 p.m.", "TBD"), 2026, 11)
    for args in ((2026, 3, 8, 2, 30), (2026, 11, 1, 1, 30)):
        with pytest.raises(ValueError, match="ambiguous or nonexistent"):
            local_stamp(*args)


def test_schedule_revisions_never_rewrite_past_and_expiry_does_not_mean_no_events(tmp_path):
    store = EconomicStore(tmp_path / "economic.sqlite")
    day = date(2026, 11, 5)
    at = ny_at(day, 7)
    assert store.snapshot(day, asof=at)["missing_sources"] == ["bls", "bea", "fed"]
    populate(store, at)
    original = store.snapshot(day, asof=at)
    assert original["ready"] and len(original["events"]) == 6
    events = source_events("bls")
    events[0] = events[0] | {"scheduled": local_stamp(2026, 11, 10, 10, 0)}
    store.record("bls", 2026, 11, events, known=at + MINUTE, url=URLS["bls"], raw_sha256="b" * 64)
    assert store.snapshot(day, asof=at) == original
    changed = store.snapshot(day, asof=at + MINUTE)
    assert next(row for row in changed["events"] if row["kind"] == "CPI")["known"] == at + MINUTE
    assert next(row for row in changed["events"] if row["kind"] == "NFP")["known"] == at
    events[0] = events[0] | {"cancelled": True}
    store.record(
        "bls", 2026, 11, events, known=at + 2 * MINUTE, url=URLS["bls"], raw_sha256="c" * 64
    )
    assert not any(
        row["kind"] == "CPI" for row in store.snapshot(day, asof=at + 2 * MINUTE)["events"]
    )
    assert store.snapshot(day, asof=at) == original
    expired = store.snapshot(day, asof=at + MAX_AGE)
    assert not expired["ready"] and expired["events"]  # Retain known facts, reject entry.
    assert (
        entry_block(expired, at + MAX_AGE, at + MAX_AGE + MINUTE) == "economic_calendar_unavailable"
    )
    assert not store.snapshot(date(2026, 12, 1), asof=at)["ready"]
    with pytest.raises(ValueError, match="rewritten"):
        store.record("bls", 2026, 11, events, known=at, url=URLS["bls"], raw_sha256="c" * 64)


def test_reviewed_fact_capture_does_not_fabricate_raw_bytes_or_renew_its_age(tmp_path):
    at = local_stamp(2026, 11, 5, 7, 0)
    path = tmp_path / "reviewed.json"
    path.write_text(
        json.dumps(
            {
                "source": "bls",
                "year": 2026,
                "month": 11,
                "observed_at": at,
                "url": "https://www.bls.gov/schedule/2026/11_sched_list.htm",
                "events": source_events("bls"),
                "evidence_note": "Engineering capture, not downloaded HTML.",
            }
        ),
        encoding="utf-8",
    )
    store = EconomicStore(tmp_path / "economic.sqlite")
    store.import_reviewed(path, now=lambda: at)
    store.import_reviewed(path, now=lambda: at + MAX_AGE)
    value = store.snapshot(date(2026, 11, 5), asof=at + MAX_AGE)
    assert value["expires"] == at + MAX_AGE
    assert "bls" in value["missing_sources"]
    assert value["sources"][0]["method"] == "reviewed_fact_capture"
    assert value["events"][0]["known"] == at
    with pytest.raises(ValueError, match="original observation"):
        store.import_reviewed(path, now=lambda: at - 1)


def test_economic_fetch_is_nonblocking_and_never_turns_failure_into_empty_success(tmp_path):
    at = local_stamp(2026, 11, 5, 7, 0)
    gate, started = Event(), Event()

    def get(url):
        started.set()
        assert gate.wait(5)
        if "bls.gov" in url:
            raise OSError("engineering source outage")
        return FED if "federalreserve.gov" in url else ics("bea")

    feed = EconomicFeed(tmp_path / "economic.sqlite", now=lambda: at, get=get)
    try:
        assert not feed.poll()["ready"]
        assert started.wait(5) and not feed.pending.done()
        gate.set()
        assert feed.pending.result(timeout=5)["bls"] == "source_unavailable"
        result = feed.poll()
        assert not result["ready"] and result["missing_sources"] == ["bls"]
        assert {row["kind"] for row in result["events"]} == {"GDP", "PCE", "FOMC_MINUTES"}
    finally:
        gate.set()
        feed.close()


def test_admission_checks_delivery_and_next_activation_and_calendar_arrival():
    at = local_stamp(2026, 11, 5, 9, 0)
    start, end = month_span(2026, 11)
    snapshot = {
        "ready": True,
        "start": start,
        "end": end,
        "expires": at + MAX_AGE,
        "events": [{"kind": "CPI", "known": at, "scheduled": at + 3 * MINUTE}],
    }
    assert entry_block(snapshot, at, at + MINUTE) == "scheduled_release_entry_window"
    assert entry_block(snapshot, at - 1, at) is None
    assert entry_block(snapshot, at + 6 * MINUTE, at + 7 * MINUTE) is None
    assert calendar_at([{"known": at, "value": snapshot}], at - 1) is None
    assert entry_block(snapshot, at + MAX_AGE - 1, at + MAX_AGE) == "economic_calendar_unavailable"


def test_calendar_worker_recovers_after_transient_database_failure(tmp_path):
    import sqlite3

    at = [local_stamp(2026, 11, 5, 7, 0)]
    feed = EconomicFeed(
        tmp_path / "economic.sqlite",
        now=lambda: at[0],
        get=lambda url: (
            FED if "federalreserve.gov" in url else ics("bls" if "bls.gov" in url else "bea")
        ),
    )
    refresh = feed.store.refresh
    attempts = []

    def transient(*args, **kwargs):
        attempts.append(True)
        if len(attempts) == 1:
            raise sqlite3.OperationalError("engineering database unavailable")
        return refresh(*args, **kwargs)

    feed.store.refresh = transient
    try:
        assert not feed.poll()["ready"]
        with pytest.raises(sqlite3.OperationalError):
            feed.pending.result(timeout=5)
        with pytest.raises(sqlite3.OperationalError):
            feed.poll()
        assert feed.pending is None
        at[0] += MINUTE
        feed.poll()
        feed.pending.result(timeout=5)
        assert feed.poll()["ready"]
        assert len(attempts) == 2
    finally:
        feed.close()

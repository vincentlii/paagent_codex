"""A named official relay retains its provenance, clock and frozen source policy."""

from dataclasses import replace
from datetime import date

import httpx
import pytest

from pa_agent.ict_bot.playbook.economic import MAX_AGE, URLS, EconomicStore, local_stamp
from tests.unit.test_ict_economic import FED, ics

NYFED = """<div>all Eastern Time</div><table><tr>
<td class="ts-data-table-head">November 2026</td></tr></table>
<table class="research-table-1col greyborder"><tr>
<td class="somatdR">06<br/><span><a href="https://www.bls.gov/news.release/empsit.toc.htm">Employment Situation</a><br/>(08:30)</span></td>
<td class="somatdR">10<br/><a href="https://www.bls.gov/news.release/cpi.toc.htm">Consumer Price Index</a><br/>(08:30)</td>
<td class="somatdR">13<br/><a href="https://www.bls.gov/pPI/">Producer Price Index (PPI)</a><br/>(08:30)</td>
</tr></table>"""


def test_relay_parser_requires_exact_month_clocks_and_bls_origin_links():
    from pa_agent.ict_bot.playbook.nyfed_calendar import nyfed_events

    events = nyfed_events(NYFED, 2026, 11)
    assert {row["kind"]: row["scheduled"] for row in events} == {
        kind: local_stamp(2026, 11, day, 8, 30)
        for kind, day in (("NFP", 6), ("CPI", 10), ("PPI", 13))
    }
    for altered in (
        NYFED.replace("November 2026", "October 2026"),
        NYFED.replace("all Eastern Time", "all Central Time"),
        NYFED.replace("(08:30)", "(TBD)", 1),
        NYFED.replace("(08:30)", "(08:30) Cancelled", 1),
        NYFED.replace("(08:30)", "(08:30) (09:00)", 1),
        NYFED.replace(
            "Consumer Price Index</a><br/>(08:30)",
            "Consumer Price Index</a><br/>TBD Previous Consumer Price Index (09:45)",
        ),
        NYFED.replace("www.bls.gov", "www.bls.gov.example"),
        NYFED.replace("Producer Price Index (PPI)", "Other event"),
    ):
        with pytest.raises(ValueError):
            nyfed_events(altered, 2026, 11)


def test_relay_is_explicit_retains_http_failure_and_cannot_enter_issuer_only_snapshot(tmp_path):
    from pa_agent.ict_bot.playbook.economic import RELAY_POLICY
    from pa_agent.ict_bot.playbook.nyfed_calendar import nyfed_url

    store = EconomicStore(tmp_path / "economic.sqlite")
    at = local_stamp(2026, 11, 9, 8, 0)
    calls = []

    def get(url):
        calls.append(url)
        if url == URLS["bls"]:
            raise httpx.HTTPStatusError(
                "unavailable", request=httpx.Request("GET", url), response=httpx.Response(403)
            )
        if url == nyfed_url(2026, 11):
            return NYFED
        return FED if "federalreserve.gov" in url else ics("bea")

    result = store.refresh(2026, 11, get=get, now=lambda: at, policy=RELAY_POLICY)
    assert result["bls"] == "updated_official_relay"
    assert calls[:2] == [URLS["bls"], nyfed_url(2026, 11)]
    snapshot = store.snapshot(date(2026, 11, 9), asof=at, policy=RELAY_POLICY)
    assert snapshot["ready"] and snapshot["expires"] == at + MAX_AGE
    bls = next(row for row in snapshot["sources"] if row["source"] == "bls")
    assert bls["method"] == "official_relay_download" and bls["url"] == nyfed_url(2026, 11)
    assert bls["provider"] == "nyfed"
    from copy import deepcopy

    from pa_agent.ict_bot.playbook.economic import validate_observations

    forged = deepcopy(snapshot)
    forged.pop("policy")
    forged["sources"][0]["method"] = "official_download"
    with pytest.raises(ValueError, match="source"):
        validate_observations([{"known": at, "value": forged}])
    for changes in ({"provider": "bls"}, {"url": nyfed_url(2026, 10)}, {"method": "unrecognized"}):
        altered = deepcopy(snapshot)
        altered["sources"][0].update(changes)
        with pytest.raises(ValueError, match="source"):
            validate_observations([{"known": at, "value": altered}], policy=RELAY_POLICY)
    assert not store.snapshot(date(2026, 11, 9), asof=at)["ready"]
    assert not store.snapshot(date(2026, 11, 9), asof=at + MAX_AGE, policy=RELAY_POLICY)["ready"]

    calls.clear()
    result = store.refresh(2026, 11, get=get, now=lambda: at + MAX_AGE + 1)
    assert result["bls"] == "http_403" and nyfed_url(2026, 11) not in calls

    from pa_agent.ict_bot.playbook.host import Host
    from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ
    from pa_agent.ict_bot.playbook.runner import run_episode
    from tests.unit.test_ict_time_map import bar

    manifest = {
        "engine": "scenario_v1",
        "markets": list(XYZ),
        "sessions": [[at - 30 * MINUTE, at + 120 * MINUTE]],
        "flatten": at + 90 * MINUTE,
        "risk_cash": "100",
        "max_loss_cash": "200",
        "brief_profile": "market_header_v1",
        "economic_policy": RELAY_POLICY,
        "economic_required": True,
    }
    path = tmp_path / "host.sqlite"
    host = Host(path, manifest, opening=at, teaching="fixture", max_tasks=1)
    host.observe_calendar(snapshot, now=at)
    rows = [
        replace(bar(t), market=market, contract=market)
        for market in XYZ
        for t in range(at - 15 * MINUTE, at, MINUTE)
    ]
    host.ingest(rows, None, now=at)
    host.step(at)
    task, packet = host.claim(now=at + 1)
    assert packet["brief"]["header"]["economic_basis"] == "observed_official_relay"
    reply = {
        "snapshot": packet["brief"]["snapshot"],
        "mode": "no_trade",
        "thesis": "fixture",
        "refs": [],
        "expires": at + MINUTE,
    }
    host.receive(task, delivered=at + 3, raw=reply)
    report = host.step(at + 3)
    assert Host(path, manifest, opening=at, teaching="fixture", max_tasks=1).step(at + 3) == report
    replay = run_episode(
        rows,
        manifest
        | {
            "quotes": [],
            "until": at + 3,
            "economic_snapshots": [{"known": at, "value": snapshot}],
        },
        [{"asof": at, "delivered": at + 3, "script": reply}],
    )
    assert report["economic_calendar"]["entry_block"] is None
    assert {key: value for key, value in report.items() if key != "economic_calendar"} == replay
    strict = Host(
        tmp_path / "strict.sqlite",
        {key: value for key, value in manifest.items() if key != "economic_policy"},
        opening=at,
        teaching="fixture",
        max_tasks=1,
    )
    with pytest.raises(ValueError, match="economic calendar"):
        strict.observe_calendar(snapshot, now=at)
    from pa_agent.ict_bot.playbook.economic import EconomicFeed

    feed = EconomicFeed(tmp_path / "worker.sqlite", now=lambda: at, get=get, policy=RELAY_POLICY)
    try:
        feed.poll()
        feed.pending.result(timeout=5)
        current = feed.poll()
        assert current["ready"] and current["policy"] == RELAY_POLICY
    finally:
        feed.close()


def test_malformed_issuer_response_does_not_switch_source(tmp_path):
    from pa_agent.ict_bot.playbook.economic import RELAY_POLICY
    from pa_agent.ict_bot.playbook.nyfed_calendar import nyfed_url

    calls = []

    def get(url):
        calls.append(url)
        return (
            "wrong envelope"
            if url == URLS["bls"]
            else FED
            if "federalreserve.gov" in url
            else ics("bea")
        )

    result = EconomicStore(tmp_path / "economic.sqlite").refresh(
        2026, 11, get=get, now=lambda: local_stamp(2026, 11, 9, 8, 0), policy=RELAY_POLICY
    )
    assert result["bls"] == "source_unavailable" and nyfed_url(2026, 11) not in calls


def test_provider_switch_preserves_first_known_but_reschedule_cancel_and_restore_do_not(tmp_path):
    from pa_agent.ict_bot.playbook.economic import RELAY_POLICY
    from pa_agent.ict_bot.playbook.nyfed_calendar import nyfed_events, nyfed_url

    store = EconomicStore(tmp_path / "economic.sqlite")
    at = local_stamp(2026, 11, 9, 8, 0)
    events = nyfed_events(NYFED, 2026, 11)
    store.record(
        "bls",
        2026,
        11,
        events,
        known=at,
        url=nyfed_url(2026, 11),
        raw_sha256="a" * 64,
        method="official_relay_download",
    )
    issuer = [event | {"uid": "issuer-" + event["kind"], "cancelled": False} for event in events]
    store.record("bls", 2026, 11, issuer, known=at + 1000, url=URLS["bls"], raw_sha256="b" * 64)

    def clocks(stamp):
        return {
            event["kind"]: event["known"]
            for event in store.snapshot(date(2026, 11, 9), asof=stamp, policy=RELAY_POLICY)[
                "events"
            ]
        }

    assert set(clocks(at + 1000).values()) == {at}
    shifted = [
        event | {"scheduled": event["scheduled"] + 300000} if event["kind"] == "CPI" else event
        for event in issuer
    ]
    store.record("bls", 2026, 11, shifted, known=at + 2000, url=URLS["bls"], raw_sha256="c" * 64)
    assert clocks(at + 2000)["CPI"] == at + 2000 and clocks(at + 2000)["NFP"] == at
    cancelled = [
        event | {"cancelled": True} if event["kind"] == "CPI" else event for event in shifted
    ]
    store.record("bls", 2026, 11, cancelled, known=at + 3000, url=URLS["bls"], raw_sha256="d" * 64)
    assert "CPI" not in clocks(at + 3000)
    store.record("bls", 2026, 11, shifted, known=at + 4000, url=URLS["bls"], raw_sha256="e" * 64)
    assert clocks(at + 4000)["CPI"] == at + 4000 and clocks(at + 4000)["NFP"] == at
    assert set(clocks(at + 1000).values()) == {at}

"""Public collection preserves causal closed candles even without a trading session."""

import json
from datetime import datetime

import pytest

from pa_agent.ict_bot.playbook.playbook_market import MINUTE, NY, XYZ, Bar


def test_observation_without_verified_session_archives_both_markets(tmp_path, monkeypatch, capsys):
    from pa_agent.ict_bot.playbook import status, supervisor
    from pa_agent.ict_bot.playbook.runner import recent_archive

    now = int(datetime(2026, 11, 8, 14, 0, tzinfo=NY).timestamp() * 1000)
    rows = [
        Bar(market, now - MINUTE, now, now, "100", "101", "99", "100", market, "1")
        for market in XYZ
    ]
    requested = []

    def collect(start, *, accept):
        requested.append(start)
        return accept(rows)

    monkeypatch.setattr(supervisor, "clock", lambda: now)
    monkeypatch.setattr(supervisor, "collect_xyz", collect)
    monkeypatch.setattr(status, "publish_forward", lambda *_args, **_kwargs: None)
    settings = {
        "engine": "script_v1",
        "calendar": {"source": "fixture", "verified_at": "2026-11-08", "days": {}},
    }
    supervisor.run_public(tmp_path, settings, None, once=True)
    assert requested == [None]
    assert set(recent_archive(tmp_path / "market-archive.sqlite", now)) == set(rows)
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "no_verified_session" and report["captured_candles"] == 2
    assert not list(tmp_path.glob("session-*.sqlite"))


def test_stream_new_minute_only_wakes_http_and_never_grants_a_candle():
    from pa_agent.ict_bot.playbook.public_stream import MinuteWake

    clock = [5 * MINUTE]
    stream = MinuteWake(now=lambda: clock[0])

    def event(start, market=XYZ[0], interval="1m"):
        return json.dumps(
            {
                "channel": "candle",
                "data": {
                    "t": start,
                    "T": start + MINUTE - 1,
                    "s": market,
                    "i": interval,
                    "o": "never used",
                },
            }
        )

    assert not stream.message(event(4 * MINUTE))
    assert not stream.message(event(4 * MINUTE))
    assert not stream.message(event(6 * MINUTE))
    assert not stream.message(event(5 * MINUTE, market="unsubscribed"))
    assert not stream.message(event(5 * MINUTE, interval="5m"))
    assert stream.message(event(5 * MINUTE))
    assert stream.wait(0)
    assert not stream.wait(0)
    assert not stream.message(event(4 * MINUTE))


def test_capture_coverage_separates_backfill_missing_and_unknown_calendar(tmp_path):
    from pa_agent.ict_bot.playbook.capture_coverage import coverage
    from pa_agent.ict_bot.playbook.runner import save_bars

    start = int(datetime(2026, 11, 8, 23, 58, tzinfo=NY).timestamp() * 1000)
    end = start + 3 * MINUTE
    calendar = {
        "source": "fixture",
        "verified_at": "2026-11-08",
        "days": {"2026-11-08": {"sessions": [[start, start + 2 * MINUTE]]}},
    }
    archive = tmp_path / "market.sqlite"
    save_bars(
        archive,
        [
            Bar(
                XYZ[0], start, start + MINUTE, start + MINUTE + 2, "100", "101", "99", "100", XYZ[0]
            ),
            Bar(
                XYZ[0],
                start + MINUTE,
                start + 2 * MINUTE,
                end + 5 * MINUTE,
                "100",
                "101",
                "99",
                "100",
                XYZ[0],
            ),
        ],
    )
    before = archive.read_bytes()
    report = coverage(archive, calendar, start, end, checked=end + 5 * MINUTE, max_delay_ms=MINUTE)
    assert report["totals"][XYZ[0]] == {
        "external:on_time": 1,
        "external:late": 1,
        "unknown_calendar:missing": 1,
    }
    assert report["totals"][XYZ[1]] == {"external:missing": 2, "unknown_calendar:missing": 1}
    assert archive.read_bytes() == before


def test_public_poll_retries_skipped_minutes_and_keeps_first_receipt_on_partial_http_failure(
    tmp_path, monkeypatch
):
    from pa_agent.ict_bot.playbook import runner

    archive = tmp_path / "market.sqlite"
    now = [3 * MINUTE + 25]
    round_number = [0]
    requested = []

    def info(message):
        req = message["req"]
        requested.append(req)
        if req["coin"] == XYZ[1] and round_number[0] == 0:
            raise OSError("second public market failed")
        minutes = (0, 2) if round_number[0] == 0 else (0, 1, 2)
        return [
            {
                "s": req["coin"],
                "i": "1m",
                "t": index * MINUTE,
                "T": (index + 1) * MINUTE - 1,
                "o": "100",
                "h": "101",
                "l": "99",
                "c": "100",
                "v": "1",
            }
            for index in minutes
            if req["startTime"] <= index * MINUTE
        ]

    monkeypatch.setattr(runner, "clock", lambda: now[0])
    monkeypatch.setattr(runner, "public_info", info)

    def archive_market(rows):
        return runner.save_bars(archive, rows)

    with pytest.raises(OSError):
        runner.collect_xyz(accept=archive_market)
    early = runner.recent_archive(archive, now[0])
    assert {row.start for row in early} == {0, 2 * MINUTE}
    assert all(row.market == XYZ[0] and row.known == 3 * MINUTE + 25 for row in early)

    round_number[0] = 1
    now[0] += MINUTE
    recovered = runner.collect_xyz(2 * MINUTE, accept=archive_market)
    assert requested[-1]["startTime"] <= MINUTE
    first = {row.start: row.known for row in recovered if row.market == XYZ[0]}
    assert first == {0: 3 * MINUTE + 25, MINUTE: now[0], 2 * MINUTE: 3 * MINUTE + 25}

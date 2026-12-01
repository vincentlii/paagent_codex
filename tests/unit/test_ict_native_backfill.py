"""Public native history keeps independent receipt and close-time identities."""

import json
from datetime import date
from itertools import count
from threading import Event

from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, NATIVE, XYZ, Bar, ny_at
from pa_agent.ict_bot.playbook.runner import brief, canonical


def test_native_history_bootstraps_independent_scopes_and_lists_by_source_close(
    tmp_path, monkeypatch
):
    from pa_agent.ict_bot.playbook import runner
    from pa_agent.ict_bot.playbook.native_backfill import NativeBackfill

    now = [ny_at(date(2026, 11, 9), 8)]
    hold = Event()
    started = Event()
    widths = {"15m": 15 * MINUTE, "1h": 60 * MINUTE}
    requests = []

    def info(payload):
        req = payload["req"]
        requests.append(req)
        interval, market = req["interval"], req["coin"]
        width = widths[interval]
        if len(requests) == 1:
            started.set()
            assert hold.wait(2)
        if market == XYZ[1] and interval == "1h":
            raise OSError("second venue interval unavailable")
        return [
            {
                "s": market,
                "i": interval,
                "t": req["endTime"] - lag,
                "T": req["endTime"] - lag + width - 1,
                "o": "100",
                "h": "101",
                "l": "99",
                "c": "100",
            }
            for lag in (width * 42, 0)
        ]

    monkeypatch.setattr(runner, "clock", lambda: now[0])
    monkeypatch.setattr(runner, "public_info", info)
    path = tmp_path / "archive.sqlite"
    worker = NativeBackfill(path, lambda: now[0])
    try:
        rows, state = worker.poll()
        assert not rows and state["pending"] == 4
        assert started.wait(2)
        assert not worker.poll()[0]
        hold.set()
        worker.wait()
        rows, state = worker.poll(schedule=False)
        assert state["complete"] == 3 and state["failed"] == 1
        assert len(rows) == 3 and all(row.end <= row.known == now[0] for row in rows)
        assert all(
            req["endTime"] - req["startTime"] == 5000 * widths[req["interval"]] for req in requests
        )
        warm = runner.recent_archive(path, now[0], brief_profile="native_backfill_v1")
        assert set(warm) == set(rows)
        assert all(row.market == XYZ[0] for row in warm if row.end - row.start == widths["1h"])
        frozen = brief(
            warm,
            XYZ,
            now[0],
            [[now[0] - MINUTE, now[0] + MINUTE]],
            "fixture",
            brief_profile="native_backfill_v1",
        )
        assert not frozen["markets"][XYZ[0]]["frames"]["15"]
        catalogue = FrozenCatalogue(frozen)
        view = catalogue.brief()
        assert view["markets"][XYZ[0]]["native_history"]
        old = next(
            row for row in warm if row.market == XYZ[0] and row.end - row.start == widths["1h"]
        )
        found = json.loads(
            catalogue.call(
                "list_facts",
                canonical(
                    {
                        "snapshot": frozen["snapshot"],
                        "market": XYZ[0],
                        "kind": "*",
                        "frame": "venue_1h",
                        "start": old.end,
                        "end": old.end,
                    }
                ),
            )
        )
        assert len(found["rows"]) == 1
        assert found["rows"][0].split("\t")[0] == catalogue.aliases[f"venue_native_1h:{old.id}"]
    finally:
        hold.set()
        worker.close()


def test_public_startup_advances_minute_while_backfill_waits_and_recovers_archive(
    tmp_path, monkeypatch, capsys
):
    import sqlite3
    from contextlib import closing

    from pa_agent.ict_bot.playbook import runner, status, supervisor

    day = date(2026, 11, 9)
    at = ny_at(day, 8)
    ticks = count(at + 37)

    def now():
        return next(ticks)

    started, release = Event(), Event()

    def info(payload):
        req = payload["req"]
        frame = req["interval"]
        width = NATIVE[frame]
        started.set()
        assert release.wait(2)
        assert req["startTime"] % width == 0
        start = at - 42 * width
        return [
            {
                "s": req["coin"],
                "i": frame,
                "t": start,
                "T": start + width - 1,
                "o": "100",
                "h": "101",
                "l": "99",
                "c": "100",
            }
        ]

    minute_calls = []

    def collect(start, *, accept):
        assert started.wait(2)
        minute_calls.append(start)
        release.set()
        return accept(
            [Bar(market, at - MINUTE, at, at + 1, 100, 101, 99, 100, market) for market in XYZ]
        )

    monkeypatch.setattr(runner, "clock", now)
    monkeypatch.setattr(runner, "public_info", info)
    monkeypatch.setattr(supervisor, "clock", now)
    monkeypatch.setattr(supervisor, "collect_xyz", collect)
    monkeypatch.setattr(supervisor, "collect_xyz_background", list)
    monkeypatch.setattr(status, "publish_forward", lambda *_args, **_kwargs: None)
    settings = {
        "engine": "script_v1",
        "brief_profile": "native_backfill_v1",
        "teaching": "fixture",
        "cost_policy": None,
        "risk": {"risk_cash": "100", "max_loss_cash": "200"},
        "calendar": {
            "source": "fixture",
            "verified_at": day.isoformat(),
            "days": {
                day.isoformat(): {
                    "opening": at,
                    "flatten": at + 30 * MINUTE,
                    "sessions": [[at - 15 * MINUTE, at + 60 * MINUTE]],
                }
            },
        },
    }
    archive = tmp_path / "market-archive.sqlite"
    session = tmp_path / f"session-{day.isoformat()}.sqlite"
    supervisor.run_public(tmp_path, settings, None, once=True)
    first_report = json.loads(capsys.readouterr().out)
    assert minute_calls and first_report["native_backfill"]["complete"] == 4
    first = runner.recent_archive(
        archive, now(), brief_profile="native_backfill_v1", native_only=True
    )
    assert len(first) == 4
    with closing(sqlite3.connect(session)) as db:
        assert db.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 6
        last_clock = db.execute("SELECT clock FROM host_state WHERE id=1").fetchone()[0]
    older = at - 2000 * NATIVE["1h"]
    missed = Bar(XYZ[0], older, older + NATIVE["1h"], at + 1, 100, 101, 99, 100, XYZ[0])
    runner.save_bars(archive, [missed])
    supervisor.run_public(tmp_path, settings, None, once=True)
    with closing(sqlite3.connect(session)) as db:
        recovered = json.loads(
            db.execute("SELECT body FROM observations WHERE id=?", (missed.id,)).fetchone()[0]
        )
    assert recovered["known"] > last_clock
    warm = runner.recent_archive(
        archive, now(), brief_profile="native_backfill_v1", native_only=True
    )
    assert set(warm) == {*first, missed}

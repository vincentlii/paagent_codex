"""Calendar lookup optimization must preserve exact interval and causal boundaries."""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, NY, XYZ, Bar, ny_at
from pa_agent.ict_bot.playbook.runner import (
    blind_brief,
    brief,
    canonical,
    episode_brief,
    recent_archive,
    save_bars,
)


def candle(start, *, known=None):
    return Bar(
        XYZ[0],
        start,
        start + MINUTE,
        start + MINUTE if known is None else known,
        "100",
        "101",
        "99",
        "100",
        XYZ[0],
        "1",
    )


def test_half_open_sessions_and_gap_are_partitioned_without_boundary_guessing():
    rows = [candle(index * MINUTE) for index in range(5)]
    data = brief(
        rows, XYZ, 5 * MINUTE, [[MINUTE, 2 * MINUTE], [3 * MINUTE, 4 * MINUTE]], "engineering"
    )["markets"][XYZ[0]]
    assert [row["start"] for row in data["frames"]["1"]] == [MINUTE, 3 * MINUTE]
    assert [row["start"] for row in data["internal_path"]] == [0, 2 * MINUTE, 4 * MINUTE]


def test_calendar_lookup_does_not_admit_late_or_future_observations():
    cutoff = 6 * MINUTE
    rows = [candle(index * MINUTE) for index in range(5)]
    expected = brief(rows, XYZ, cutoff, [[0, 10 * MINUTE]], "engineering")
    assert (
        brief(
            [*rows, candle(5 * MINUTE, known=cutoff + 1), candle(7 * MINUTE)],
            XYZ,
            cutoff,
            [[0, 10 * MINUTE]],
            "engineering",
        )
        == expected
    )


def test_full_year_calendar_preserves_current_facts_and_original_calendar():
    from datetime import datetime

    origin = int(datetime(2026, 11, 6, 9, 30, tzinfo=NY).timestamp() * 1000)
    rows = [candle(origin + index * MINUTE) for index in range(15)]
    relevant = [[origin, origin + 60 * MINUTE]]
    full = [
        [
            origin - int(timedelta(days=day).total_seconds() * 1000),
            origin - int(timedelta(days=day).total_seconds() * 1000) + 60 * MINUTE,
        ]
        for day in reversed(range(1, 280))
    ] + relevant
    original = [list(span) for span in full]
    full_brief = brief(rows, XYZ, origin + 15 * MINUTE, full, "engineering")
    # Captured before optimization: complete JSON identity, including missing
    # historical coverage. This is an equivalence baseline, not a truth oracle.
    assert (
        full_brief["snapshot"] == "56924196cf392190e9ff61f22764085cbf0113e69ae754534b2e3167c5b85e4a"
    )
    assert full == original and full_brief["venue_sessions"] == original


@pytest.mark.parametrize("received,expected", [(MINUTE, 2 * MINUTE), (3 * MINUTE, 3 * MINUTE)])
def test_closed_calendar_tail_is_known_only_when_whole_window_has_closed(received, expected):
    from pa_agent.ict_bot.playbook.playbook_market import external_window

    rows = [candle(0, known=received)]
    sessions = [[0, MINUTE]]
    result = external_window(rows, 0, 2 * MINUTE, max(2 * MINUTE, received), sessions)
    assert result.known == expected and result.end == 2 * MINUTE
    assert (result.o, result.h, result.l, result.c, result.volume) == (100, 101, 99, 100, 1)
    assert external_window(rows, 0, 2 * MINUTE, 2 * MINUTE - 1, sessions) is None
    assert external_window(rows, 0, 3 * MINUTE, 4 * MINUTE, [[0, 2 * MINUTE]]) is None


def test_volatility_compact_view_preserves_exact_inputs_and_blinding(tmp_path):
    end_day = date(2026, 11, 9)
    days = [end_day - timedelta(days=offset) for offset in reversed(range(22))]
    sessions = [[ny_at(day, 8), ny_at(day, 9)] for day in days]
    rows = [
        Bar(XYZ[0], t, t + MINUTE, t + MINUTE, 100, 100 + width, 100, 100, XYZ[0])
        for width, (start, end) in enumerate(sessions, start=1)
        for t in range(start, end, MINUTE)
    ]
    cutoff = ny_at(end_day, 8, 30)
    manifest = {"markets": XYZ, "sessions": sessions, "brief_profile": "volatility_v1"}
    frozen = episode_brief(rows, manifest, cutoff)
    sentinel = Bar(
        XYZ[0], cutoff - MINUTE, cutoff, cutoff + 1, 100, 9999, 1, 100, "future_observation"
    )
    assert episode_brief([*rows, sentinel], manifest, cutoff) == frozen
    archive = tmp_path / "archive.sqlite"
    known_rows = [row for row in rows if row.known <= cutoff]
    save_bars(archive, known_rows)
    assert set(recent_archive(archive, cutoff, brief_profile="volatility_v1")) == set(known_rows)
    assert len(recent_archive(archive, cutoff)) < len(known_rows)
    data = frozen["markets"][XYZ[0]]
    stats = data["volatility"]
    daily = stats[0]
    assert daily["mean_range_points"] == "11.5" and daily["range_points"] == "22"
    assert daily["range_used"] == "44/23" and daily["sample_count"] == 20
    assert [row["frame"] for row in stats[1:]] == ["5", "15", "60", "ny_4h", "ny_globex_day"]
    assert all(row["range_percentile"] == "1" for row in stats[1:])
    catalog = FrozenCatalogue(frozen)
    view = catalog.brief()["markets"][XYZ[0]]
    compact = view["volatility"]
    map_rows = [row.split("\t") for row in view["level_map"]]
    assert len(map_rows) == len(data["reference_comparisons"]) > 0
    assert [Decimal(row[3]) for row in map_rows] == sorted(Decimal(row[3]) for row in map_rows)
    assert view["level_map_current"] == catalog.aliases[data["frames"]["1"][-1]["id"]]
    aliases = [row.split("\t")[0] for row in compact]
    detail = json.loads(
        catalog.call(
            "read_facts",
            canonical({"snapshot": frozen["snapshot"], "market": XYZ[0], "ids": aliases}),
        )
    )["facts"][0]
    assert detail["mean_range_points"] == "11.5"
    assert all(alias in catalog.identities for alias in [detail["reference"], *detail["bars"]])
    assert all(
        catalog.facts[catalog.identities[alias]]["known"] <= cutoff for alias in detail["bars"]
    )
    policy = {
        "clock_origin": cutoff,
        "secret": "engineering",
        "price_scales": dict.fromkeys(XYZ, "1.10"),
        "price_offsets": dict.fromkeys(XYZ, "11"),
        "price_ticks": dict.fromkeys(XYZ, "1"),
    }
    masked, _ = blind_brief(frozen, policy)
    blind = masked["markets"][XYZ[0]]["volatility"][0]
    assert Decimal(blind["mean_range_points"]) == Decimal("12.65")
    assert blind["range_used"] == daily["range_used"]
    assert blind["known"] == 0 and blind["reference"] != daily["reference"]
    assert FrozenCatalogue(masked).brief()["markets"][XYZ[0]]["volatility"]


def test_volatility_reports_incomplete_baseline_and_missing_current_minute():
    day = date(2026, 11, 9)
    start = ny_at(day, 8)
    cutoff = start + 5 * MINUTE
    rows = [candle(start + offset * MINUTE) for offset in (0, 1, 3, 4)]
    manifest = {
        "markets": XYZ,
        "sessions": [[start, start + 60 * MINUTE]],
        "brief_profile": "volatility_v1",
    }
    stats = episode_brief(rows, manifest, cutoff)["markets"][XYZ[0]]["volatility"]
    assert stats[0]["sample_count"] == 0
    assert stats[0]["mean_range_points"] is None and stats[0]["range_used"] is None
    assert stats[0]["range_points"] is None
    assert all(row["range_percentile"] is None for row in stats[1:])

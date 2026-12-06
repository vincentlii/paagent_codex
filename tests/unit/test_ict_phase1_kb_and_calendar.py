"""Phase 1 boundary unit tests: 0.8.0 KB, runtime teaching budget, 2026-2027 calendar,
NWOG/NDOG with 50% CE, internal fake candidate stripping, and VenueSpec fee sentinel."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
import tiktoken

from pa_agent.ict_bot import calendar as nyse_calendar
from pa_agent.ict_bot.application_knowledge import (
    CONTENT_FIELDS,
    CONTENT_SHA256_V08,
    MANIFEST_SHA256,
    MANIFEST_SHA256_V08,
    RELEASE,
    RELEASE_V08,
    SOURCE_SCOPE_V08,
    ApplicationKnowledge,
)
from pa_agent.ict_bot.curated import CuratedKnowledge
from pa_agent.ict_bot.playbook import operator
from pa_agent.ict_bot.playbook.calendar import (
    CALENDAR_EXPIRY_WARNING_DAYS,
    VERIFIED_YEARS,
    calendar_coverage_status,
    load_verified_xyz_calendar,
    observed_xyz_calendar,
    observed_xyz_calendar_range,
)
from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
from pa_agent.ict_bot.playbook.cost import (
    CostGateError,
    CostPolicy,
    from_public,
    market_observation,
)
from pa_agent.ict_bot.playbook.measurements import (
    PRICING_SESSION_PROFILE,
    PRICING_SESSION_V2_PROFILE,
)
from pa_agent.ict_bot.playbook.playbook_market import (
    CME_MNQ_SPEC,
    HYPERLIQUID_XYZ100_SPEC,
    MINUTE,
    NY,
    XYZ,
    Bar,
    CMEFuturesVenueAdapter,
    VenueSpec,
    check_fee_drift,
    ny_at,
    select_execution_market,
)
from pa_agent.ict_bot.playbook.resources import build_assets, load_settings, verify_assets
from pa_agent.ict_bot.playbook.runner import blind_brief, episode_brief
from pa_agent.ict_bot.playbook.supervisor import session_settings
from pa_agent.ict_bot.playbook.teaching import (
    RUNTIME_TEACHING_MAX_TOKENS,
    RUNTIME_TEACHING_PROTOCOL,
    UNITS_V08,
    load_runtime_teaching,
    load_teaching,
)
from pa_agent.ict_bot.playbook.time_map import extract_opening_gaps

ROOT = Path(__file__).resolve().parents[2]
RELEASES = ROOT / "ict_bot/knowledge_base/releases"


def _bar(
    at: int,
    *,
    market: str = XYZ[0],
    opening: str = "100",
    high: str = "101",
    low: str = "99",
    close: str = "100",
    known: int | None = None,
    contract: str | None = None,
) -> Bar:
    return Bar(
        market,
        at,
        at + MINUTE,
        at + MINUTE if known is None else known,
        opening,
        high,
        low,
        close,
        contract or market,
    )


# ---------------------------------------------------------------------------
# 1. 0.8.0-applied-knowledge release integrity & zero mutation of 0.5-0.7
# ---------------------------------------------------------------------------


def test_v08_applied_knowledge_release_integrity_and_supersedes_070():
    curated = CuratedKnowledge.load(
        RELEASES / "0.6.1-curated-teaching-research",
        source_root=RELEASES / "0.5.0-experience-and-claim-boundaries",
    )
    state = curated.freeze()
    v07 = ApplicationKnowledge.load(RELEASES / RELEASE, curated_state=state)
    v08 = ApplicationKnowledge.load(RELEASES / RELEASE_V08, curated_state=state)

    assert v07.manifest_sha256 == MANIFEST_SHA256
    assert len(v07.freeze()["knowledge"]["units"]) == 17

    assert v08.release_id == RELEASE_V08
    assert v08.source_scope == SOURCE_SCOPE_V08
    assert v08.manifest_sha256 == MANIFEST_SHA256_V08
    data = v08.freeze()["knowledge"]
    assert data["supersedes"] == RELEASE
    assert data["supersedes_manifest_sha256"] == MANIFEST_SHA256
    assert len(data["units"]) == 20
    assert tuple(u["id"] for u in data["units"]) == UNITS_V08
    assert len(data["claim_dispositions"]) == 62
    assert all(row["source_evidence_closed"] is False for row in data["claim_dispositions"])
    assert len(data["gap_dispositions"]) == 5

    # Verify new AK18/AK19/AK20 units and Frank369 public sources
    source_ids = {s["id"] for s in data["sources"]}
    assert {
        "FRANK369-PUBLIC-THREADS-20261207",
        "FRANK369-PUBLIC-MENTORSHIP-20261207",
        "FRANK369-TRADE-MGMT-20261207",
        "CME-NYSE-CALENDAR-2026-2027-20261207",
    } <= source_ids

    for ak_id in ("AK18", "AK19", "AK20"):
        reading = v08.read(ak_id)
        loaded_ids = {u["id"] for u in reading["application_units"]}
        assert ak_id in loaded_ids
        assert all(u["author_original_rule"] is False for u in reading["application_units"])

    # Frozen roundtrip and tamper rejection
    reloaded = ApplicationKnowledge.from_frozen(v08.freeze(), curated_state=state)
    assert reloaded.manifest_sha256 == MANIFEST_SHA256_V08
    tampered = v08.freeze()
    tampered["knowledge"]["units"][-1]["definition"] = "tampered"
    with pytest.raises(ValueError, match="identity"):
        ApplicationKnowledge.from_frozen(tampered, curated_state=state)

    # Verify manifest canonical content sha matches pinned constant
    manifest = json.loads((RELEASES / RELEASE_V08 / "manifest.json").read_bytes())
    assert manifest["canonical_content_sha256"] == CONTENT_SHA256_V08


# ---------------------------------------------------------------------------
# 2. load_runtime_teaching token budget (<= 18k) & portable assets
# ---------------------------------------------------------------------------


def test_load_runtime_teaching_strips_provenance_noise_and_meets_18k_token_budget(tmp_path):
    first = load_runtime_teaching()
    second = load_runtime_teaching()
    assert first == second  # deterministic fixed byte order

    parsed = json.loads(first)
    assert parsed["protocol"] == RUNTIME_TEACHING_PROTOCOL
    assert parsed["release_id"] == RELEASE_V08
    assert parsed["knowledge_manifest_sha256"] == MANIFEST_SHA256_V08
    assert "claim_dispositions" not in parsed
    assert "sources" not in parsed
    assert "gap_dispositions" not in parsed
    assert [u["id"] for u in parsed["application_units"]] == list(UNITS_V08)
    expected_keys = {"id", "title", "requires", *CONTENT_FIELDS}
    for unit in parsed["application_units"]:
        assert set(unit) == expected_keys
        assert "source_refs" not in unit
        assert "source_navigation" not in unit
    assert "PB-CONT-AM" in parsed["handbook"]
    assert "CISD" in parsed["handbook"] and "IFVG" in parsed["handbook"]

    enc = tiktoken.get_encoding("o200k_base")
    runtime_tokens = len(enc.encode(first))
    legacy_tokens = len(enc.encode(load_teaching()))
    assert runtime_tokens <= RUNTIME_TEACHING_MAX_TOKENS
    assert runtime_tokens < legacy_tokens // 2

    # Portable asset bundle packages and verifies 0.8.0 runtime teaching cleanly
    assets_root = tmp_path / "assets"
    manifest = build_assets(assets_root)
    verified = verify_assets(assets_root, expected=manifest["manifest_sha256"])
    assert verified["runtime_knowledge_manifest_sha256"] == MANIFEST_SHA256_V08
    assert load_runtime_teaching(assets_root) == first

    cfg = tmp_path / "profile.json"
    cfg.write_text(
        json.dumps(
            {
                "teaching_protocol": RUNTIME_TEACHING_PROTOCOL,
                "assets": {"root": "assets", "manifest_sha256": verified["manifest_sha256"]},
            }
        ),
        encoding="utf-8",
    )
    loaded = load_settings(cfg)
    assert loaded["teaching"] == first


# ---------------------------------------------------------------------------
# 3. 2026-2027 verified calendars, early closes & 14-day expiry warning
# ---------------------------------------------------------------------------


def test_nyse_research_calendar_covers_2026_and_2027_holidays_and_early_closes():
    assert nyse_calendar.VERIFIED_YEARS == (2026, 2027)
    for holiday in (
        "2027-01-01",
        "2027-01-18",
        "2027-02-15",
        "2027-03-26",
        "2027-05-31",
        "2027-06-18",
        "2027-07-05",
        "2027-09-06",
        "2027-11-25",
        "2027-12-24",
    ):
        assert nyse_calendar.session_for(holiday) is None, f"expected closed: {holiday}"

    # 2027-11-26 (Black Friday) closes at 13:00 ET
    early = nyse_calendar.session_for("2027-11-26")
    assert early is not None
    assert datetime.fromtimestamp(early.close_ms / 1000, NY).strftime("%H:%M") == "13:00"

    # Regular days including Fri 2027-07-02 (July 4 is Sun -> observed Mon 07-05) & 2027-12-31
    for regular in ("2027-01-04", "2027-07-02", "2027-12-31"):
        session = nyse_calendar.session_for(regular)
        assert session is not None
        assert datetime.fromtimestamp(session.open_ms / 1000, NY).strftime("%H:%M") == "09:30"
        assert datetime.fromtimestamp(session.close_ms / 1000, NY).strftime("%H:%M") == "16:00"

    # Unverified years stay rejected
    for bad_year in ("2025-12-31", "2028-01-03"):
        with pytest.raises(ValueError, match="verified year"):
            nyse_calendar.session_for(bad_year)


def test_xyz_calendar_2027_and_multi_year_early_closes_and_14_day_expiry_warning(tmp_path, monkeypatch):
    assert VERIFIED_YEARS == (2026, 2027)
    cal27 = observed_xyz_calendar(2027)
    assert cal27["year"] == 2027
    # Full closures in 2027 (New Year, non-NFP Good Friday 03-26, observed Christmas 12-24)
    for closed_day in ("2027-01-01", "2027-03-26", "2027-12-24"):
        assert cal27["days"][closed_day] is None

    # 13:00 ET holiday halts -> flatten at 12:50 ET, early_close=True
    for halt_day in (
        "2027-01-18",
        "2027-02-15",
        "2027-05-31",
        "2027-06-18",
        "2027-07-05",
        "2027-09-06",
        "2027-11-25",
    ):
        entry = cal27["days"][halt_day]
        assert entry is not None and entry["early_close"] is True
        assert entry["flatten"] == ny_at(date.fromisoformat(halt_day), 12, 50)

    # Black Friday 2027-11-26 closes at 13:15 ET -> flatten at 13:05 ET
    bf = cal27["days"]["2027-11-26"]
    assert bf["early_close"] is True
    assert bf["flatten"] == ny_at(date(2027, 11, 26), 13, 5)

    # Multi-year 2026-2027 calendar passes load_verified_xyz_calendar roundtrip
    multi = observed_xyz_calendar_range((2026, 2027))
    assert "2026-12-31" in multi["days"] and "2027-01-04" in multi["days"]
    cal_file = tmp_path / "cal_2026_2027.json"
    cal_file.write_text(json.dumps(multi), encoding="utf-8")
    loaded = load_verified_xyz_calendar(cal_file, date(2027, 1, 4))
    assert loaded["years"] == [2026, 2027]

    with pytest.raises(ValueError, match="no observed"):
        observed_xyz_calendar(2028)

    # 14-day expiry warning boundaries
    status_15 = calendar_coverage_status(multi, date(2027, 12, 16))
    assert status_15["days_remaining"] == 15 and status_15["warning"] is None
    status_14 = calendar_coverage_status(multi, date(2027, 12, 17))
    assert status_14["days_remaining"] == CALENDAR_EXPIRY_WARNING_DAYS
    assert status_14["expiring_soon"] is True
    assert status_14["warning"] == "calendar_coverage_expiring_within_14_days"
    status_expired = calendar_coverage_status(multi, date(2028, 1, 1))
    assert status_expired["expired"] is True
    assert status_expired["warning"] == "calendar_coverage_expired"

    # operator.initialize on early Jan 2027 uses continuous 2026-2027 calendar and doctor surfaces 14d warning
    assets_root = tmp_path / "assets"
    build_assets(assets_root)
    budget = tmp_path / "budget"
    monkeypatch.setattr(operator, "original_budget_root", lambda: budget)
    op_dir = tmp_path / "op_2027"
    operator.initialize(op_dir, assets_root, equity="10000", day="2027-01-04")
    profile = json.loads((op_dir / "profile.json").read_bytes())
    assert "2026-12-31" in profile["calendar"]["days"]
    assert "2027-01-04" in profile["calendar"]["days"]

    warn_now = ny_at(date(2027, 12, 20), 9, 0)
    report = operator.inspect(op_dir, now=warn_now, environ={})
    assert "calendar_coverage_expiring_within_14_days" in report["warnings"]
    assert report["calendar_coverage"]["days_remaining"] == 11


# ---------------------------------------------------------------------------
# 4. Stripping weekend & maintenance fake candidates (+ v2 holiday stripping)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("brief_profile", [PRICING_SESSION_PROFILE, PRICING_SESSION_V2_PROFILE])
def test_weekend_and_maintenance_windows_strip_fake_internal_candidates(brief_profile):
    calendar = observed_xyz_calendar(2026)
    day = date(2026, 11, 9)  # Monday
    cutoff = ny_at(day, 9, 0)
    manifest, _ = session_settings(
        {
            "calendar": calendar,
            "brief_profile": brief_profile,
            "risk": {"risk_cash": "1", "max_loss_cash": "2"},
            "cost_policy": {},
        },
        day.isoformat(),
    )
    # Construct Saturday internal_weekend bars with an artificial 3-bar gap_up and swing
    sat_start = ny_at(date(2026, 11, 7), 10, 0)
    weekend_bars = []
    for idx in range(30):
        t = sat_start + idx * MINUTE
        if idx >= 10:
            weekend_bars.append(_bar(t, opening="200", high="205", low="199", close="204"))
        else:
            weekend_bars.append(_bar(t, opening="100", high="101", low="99", close="100"))
    # Construct prior Thu 17:00-18:00 internal_maintenance bars with a gap
    maint_start = ny_at(date(2026, 11, 5), 17, 0)
    maint_bars = [
        _bar(
            maint_start + idx * MINUTE,
            opening="150" if idx >= 10 else "100",
            high="152" if idx >= 10 else "101",
            low="149" if idx >= 10 else "99",
            close="151" if idx >= 10 else "100",
        )
        for idx in range(30)
    ]
    # Add valid Monday external bars
    ext_start = ny_at(day, 8, 30)
    ext_bars = [_bar(ext_start + idx * MINUTE) for idx in range(30)]

    frozen = episode_brief(weekend_bars + maint_bars + ext_bars, manifest, cutoff, identity="strip")
    market = frozen["markets"][XYZ[0]]
    assert market["internal_candidates"] == []
    assert market["internal_path"]  # minimal continuity state preserved
    assert all(row["candidates"] == 0 for row in market["internal_catalog"])
    modes_in_catalog = {row["mode"] for row in market["internal_catalog"]}
    assert {"internal_weekend", "internal_maintenance"} <= modes_in_catalog


def test_pricing_sessions_v2_also_strips_holiday_internal_candidates():
    day = date(2026, 4, 3)  # Good Friday (closes 09:15 ET)
    closed = ny_at(day, 9, 15)
    cutoff = ny_at(day, 10, 0)
    calendar = observed_xyz_calendar(2026)
    manifest, _ = session_settings(
        {
            "calendar": calendar,
            "brief_profile": PRICING_SESSION_V2_PROFILE,
            "risk": {"risk_cash": "1", "max_loss_cash": "2"},
            "cost_policy": {},
        },
        day.isoformat(),
    )
    rows = [_bar(t) for t in range(closed - 30 * MINUTE, closed, MINUTE)] + [
        _bar(t, opening="200", high="201", low="199", close="200")
        if t >= closed + 10 * MINUTE
        else _bar(t)
        for t in range(closed, cutoff, MINUTE)
    ]
    frozen = episode_brief(rows, manifest, cutoff, identity="v2-holiday")
    market = frozen["markets"][XYZ[0]]
    assert market["internal_candidates"] == []
    assert any(
        row["mode"] == "internal_holiday" and row["candidates"] == 0
        for row in market["internal_catalog"]
    )


# ---------------------------------------------------------------------------
# 5. NWOG & NDOG extraction with exact 50% CE, causality & blinding
# ---------------------------------------------------------------------------


def test_nwog_and_ndog_extraction_exact_ce_causality_and_blinding():
    # Friday 2026-10-30 16:59 close -> Sunday 2026-11-01 18:00 open (DST change!)
    # Plus Monday 2026-11-02 16:59 close -> Monday 18:00 open (NDOG for Tuesday 2026-11-03)
    fri_close = ny_at(date(2026, 10, 30), 16, 59)
    sun_open = ny_at(date(2026, 11, 1), 18, 0)
    mon_close = ny_at(date(2026, 11, 2), 16, 59)
    mon_reopen = ny_at(date(2026, 11, 2), 18, 0)
    tue_asof = ny_at(date(2026, 11, 3), 9, 0)

    rows = [
        _bar(fri_close, opening="100", high="101", low="99", close="100"),
        _bar(sun_open, opening="111", high="112", low="110", close="111"),
        _bar(mon_close, opening="120", high="121", low="119", close="120"),
        _bar(mon_reopen, opening="115", high="116", low="114", close="115"),
        _bar(tue_asof - MINUTE, opening="116", high="117", low="115", close="116"),
    ]
    sessions = [
        [fri_close, fri_close + MINUTE],
        [sun_open, mon_close + MINUTE],
        [mon_reopen, tue_asof],
    ]
    frozen = episode_brief(
        rows,
        {"markets": XYZ, "sessions": sessions, "brief_profile": "time_map_v1"},
        tue_asof,
        identity="nwog-ndog",
    )
    data = frozen["markets"][XYZ[0]]
    by_type = {row["gap_type"]: row for row in data["opening_gaps"]}
    assert set(by_type) == {"nwog", "ndog"}

    nwog = by_type["nwog"]
    assert nwog["low"] == "100" and nwog["high"] == "111"
    assert nwog["ce"] == "105.5" and nwog["midpoint"] == "105.5"
    assert nwog["signed_move_points"] == "11"

    ndog = by_type["ndog"]
    assert ndog["low"] == "115" and ndog["high"] == "120"
    assert ndog["ce"] == "117.5" and ndog["midpoint"] == "117.5"
    assert ndog["signed_move_points"] == "-5"

    # Compact view exposes opening_gaps and grants aliases
    catalogue = FrozenCatalogue(frozen)
    view = catalogue.brief()["markets"][XYZ[0]]
    assert len(view["opening_gaps"]) == 2
    assert any("\tnwog\t100\t111\t105.5\t" in line for line in view["opening_gaps"])
    assert any("\tndog\t115\t120\t117.5\t" in line for line in view["opening_gaps"])

    # Blinding transforms ce and midpoint identically with exact scaling + offset
    masked, _ = blind_brief(
        frozen,
        {
            "secret": "phase1-gap-test",
            "clock_origin": mon_reopen,
            "price_scales": dict.fromkeys(XYZ, "1.10"),
            "price_offsets": dict.fromkeys(XYZ, "11"),
            "price_ticks": dict.fromkeys(XYZ, "1"),
        },
    )
    masked_by_type = {row["gap_type"]: row for row in masked["markets"][XYZ[0]]["opening_gaps"]}
    assert Decimal(masked_by_type["nwog"]["ce"]) == Decimal("105.5") * Decimal("1.10") + Decimal(11)
    assert Decimal(masked_by_type["ndog"]["ce"]) == Decimal("117.5") * Decimal("1.10") + Decimal(11)


def test_ndog_uses_early_close_boundary_on_holiday_and_skips_sunday_on_monday_morning():
    # Monday morning: NDOG must not fabricate a Sunday 17:00 bar
    mon_asof = ny_at(date(2026, 11, 2), 8, 45)
    gaps_mon, statuses_mon, _ = extract_opening_gaps([], mon_asof, XYZ[0])
    assert gaps_mon == []
    ndog_status = next(s for s in statuses_mon if s["name"] == "ndog")
    assert ndog_status["status"] == "unavailable"
    assert ndog_status["reason"] == "weekend_boundary_uses_nwog"

    # Thanksgiving Thursday 2026-11-26 halts at 13:00 ET and reopens 18:00 ET
    thu = date(2026, 11, 26)
    thu_early_close = ny_at(thu, 12, 59)
    thu_reopen = ny_at(thu, 18, 0)
    fri_asof = ny_at(date(2026, 11, 27), 8, 45)
    sessions = [
        [ny_at(thu, 0, 0), ny_at(thu, 13, 0)],
        [thu_reopen, ny_at(date(2026, 11, 27), 13, 15)],
    ]
    rows = [
        _bar(thu_early_close, opening="200", high="202", low="199", close="201"),
        _bar(thu_reopen, opening="205", high="206", low="204", close="205"),
    ]
    gaps_fri, _, _ = extract_opening_gaps(rows, fri_asof, XYZ[0], sessions=sessions)
    ndog = next(g for g in gaps_fri if g["gap_type"] == "ndog")
    assert ndog["prior_close_price"] == "201"
    assert ndog["reopen_price"] == "205"
    assert ndog["ce"] == "203"

    # Contract roll across boundary refuses NDOG
    rolled_rows = [
        _bar(thu_early_close, opening="200", high="202", low="199", close="201", contract="NQZ6"),
        _bar(thu_reopen, opening="205", high="206", low="204", close="205", contract="NQH7"),
    ]
    gaps_roll, statuses_roll, _ = extract_opening_gaps(
        rolled_rows, fri_asof, XYZ[0], sessions=sessions
    )
    assert not any(g["gap_type"] == "ndog" for g in gaps_roll)
    assert next(s for s in statuses_roll if s["name"] == "ndog")["reason"] == "contract_roll"


# ---------------------------------------------------------------------------
# 6. VenueSpec, HIP-3 fee-drift sentinel, selection mode & CME adapter
# ---------------------------------------------------------------------------


def test_venue_spec_fee_drift_sentinel_blocks_growth_mode_end_and_fee_jump(tmp_path, monkeypatch):
    # Normal HIP-3 Growth Mode passes with zero warnings
    ok = check_fee_drift(
        HYPERLIQUID_XYZ100_SPEC,
        observed_maker="0.000016",
        observed_taker="0.000045",
        observed_growth_mode="enabled",
        observed_deployer_fee_scale="1",
    )
    assert not ok.blocked and not ok.reasons and not ok.warnings

    # Slight drift above expected but under ceiling warns without blocking
    warn = check_fee_drift(
        HYPERLIQUID_XYZ100_SPEC,
        observed_maker="0.000025",
        observed_taker="0.000080",
        observed_growth_mode="enabled",
        observed_deployer_fee_scale="1",
    )
    assert not warn.blocked
    assert "maker_fee_drifted_above_expected" in warn.warnings
    assert "taker_fee_drifted_above_expected" in warn.warnings

    # Growth Mode ends + fee jumps above ceiling -> hard block
    blocked = check_fee_drift(
        HYPERLIQUID_XYZ100_SPEC,
        observed_maker="0.00016",
        observed_taker="0.00045",
        observed_growth_mode="disabled",
        observed_deployer_fee_scale="2",
    )
    assert blocked.blocked
    assert {
        "growth_mode_changed",
        "deployer_fee_scale_changed",
        "maker_fee_exceeds_ceiling",
        "taker_fee_exceeds_ceiling",
    } <= set(blocked.reasons)

    # Wire into cost.from_public: blocks new entry when fee jumps, but management quote stays alive
    policy = CostPolicy(
        valid_until=10_000,
        growth_mode="enabled",
        deployer_fee_scale="1",
        maker="0.000016",
        taker="0.000045",
        max_maker_fee="0.00005",
        max_taker_fee="0.00015",
        min_notional="10",
        multiplier="1",
        max_spread="2",
        slippage_points="2",
        funding_rate_stress="0.0001",
        funding_periods=2,
        price_tick="0.1",
        max_age_ms=3000,
        max_mark_oracle_bps="50",
    )
    book = {
        "coin": XYZ[0],
        "time": 1000,
        "levels": [[{"px": "199", "sz": "3"}], [{"px": "200", "sz": "4"}]],
    }
    meta = [
        {
            "universe": [
                {"name": XYZ[0], "growthMode": "enabled", "deployerFeeScale": "1", "szDecimals": 4}
            ]
        },
        [{"funding": "0", "markPx": "200", "oraclePx": "200"}],
    ]
    assert from_public(policy, book, meta, 1200, observed_maker="0.000016", observed_taker="0.000045")
    with pytest.raises(CostGateError, match="venue fee sentinel") as exc_info:
        from_public(policy, book, meta, 1200, observed_maker="0.0002", observed_taker="0.00045")
    assert exc_info.value.reason == "fee_terms_changed"
    # Existing position management observation is unaffected by entry fee drift
    assert market_observation(policy, book, meta, 1200, management=True)[0].bid == Decimal(199)

    # Operator doctor surfaces fee sentinel block clearly
    assets_root = tmp_path / "assets"
    build_assets(assets_root)
    budget = tmp_path / "budget"
    monkeypatch.setattr(operator, "original_budget_root", lambda: budget)
    op_dir = tmp_path / "op_fee"
    operator.initialize(op_dir, assets_root, equity="10000", day="2026-11-09")
    profile_path = op_dir / "profile.json"
    prof = json.loads(profile_path.read_bytes())
    prof["cost_policy"] = policy.model_dump(mode="json") | {
        "valid_until": ny_at(date(2026, 11, 9), 16, 0)
    }
    profile_path.write_text(json.dumps(prof), encoding="utf-8")
    now = ny_at(date(2026, 11, 9), 8, 45)
    rep = operator.inspect(
        op_dir,
        now=now,
        environ={},
        fee_observation={"maker": "0.0002", "taker": "0.0005", "growth_mode": "disabled"},
    )
    assert "fee_terms_changed" in rep["blockers"]
    assert rep["fee_sentinel"]["blocked"] is True


def test_primary_selection_mode_and_cme_futures_venue_adapter():
    # Rejects float inputs in VenueSpec
    with pytest.raises(TypeError, match="exact decimal"):
        VenueSpec(
            venue_id="bad",
            primary_market="xyz:XYZ100",
            paired_market="xyz:SP500",
            price_tick=0.1,  # type: ignore[arg-type]
            lot_size=Decimal("0.0001"),
            multiplier=Decimal(1),
            min_notional=Decimal(10),
            expected_maker_fee=Decimal("0.000016"),
            expected_taker_fee=Decimal("0.000045"),
            max_maker_fee=Decimal("0.00005"),
            max_taker_fee=Decimal("0.00015"),
        )

    # fixed_xyz100 always returns primary
    assert (
        select_execution_market(
            HYPERLIQUID_XYZ100_SPEC, direction="long", primary_swept=True, paired_swept=False
        )
        == "xyz:XYZ100"
    )

    # smt_relative_strength selects resilient leg for long and lagging leg for short
    smt_spec = VenueSpec(
        venue_id="hyperliquid_hip3_xyz",
        primary_market="xyz:XYZ100",
        paired_market="xyz:SP500",
        price_tick=Decimal("0.1"),
        lot_size=Decimal("0.0001"),
        multiplier=Decimal(1),
        min_notional=Decimal(10),
        expected_maker_fee=Decimal("0.000016"),
        expected_taker_fee=Decimal("0.000045"),
        max_maker_fee=Decimal("0.00005"),
        max_taker_fee=Decimal("0.00015"),
        primary_selection_mode="smt_relative_strength",
    )
    assert (
        select_execution_market(smt_spec, direction="long", primary_swept=True, paired_swept=False)
        == "xyz:SP500"
    )
    assert (
        select_execution_market(smt_spec, direction="long", primary_swept=False, paired_swept=True)
        == "xyz:XYZ100"
    )
    assert (
        select_execution_market(smt_spec, direction="short", primary_swept=True, paired_swept=False)
        == "xyz:SP500"
    )
    assert (
        select_execution_market(smt_spec, direction="long", primary_swept=True, paired_swept=True)
        == "xyz:XYZ100"
    )

    # CME quarterly futures adapter carries zero hourly funding
    adapter = CMEFuturesVenueAdapter(CME_MNQ_SPEC, contract_code="MNQH7")
    assert adapter.hourly_funding_per_unit() == Decimal(0)
    assert adapter.metadata()["has_hourly_funding"] is False
    assert adapter.metadata()["contract_code"] == "MNQH7"
    assert not adapter.check_fees(observed_maker="0.00005", observed_taker="0.00008").blocked
    assert adapter.check_fees(observed_maker="0.001", observed_taker="0.00008").blocked

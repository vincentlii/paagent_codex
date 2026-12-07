"""Phase 2 quantitative benchmark & regression tests:
Cache-First 3-block prefix ordering, zero MCP double-escaping, single active-candidate table,
4-decimal ratio stratification with 100% lossless prices, SP500 focused first view,
and dual-backend (codex_cli_v1 MCP & responses_api Function Calling) list_facts/read_facts parity.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import tiktoken

from pa_agent.ict_bot.playbook.calendar import observed_xyz_calendar
from pa_agent.ict_bot.playbook.cli_transport import (
    Gateway,
    cli_dialogue,
    context_payload,
    create_server,
    prepare_command,
    verify_audit,
)
from pa_agent.ict_bot.playbook.compact import (
    CACHE_FIRST_PROTOCOL,
    ON_DEMAND_CANDIDATE_KINDS,
    PROTOCOL,
    FrozenCatalogue,
)
from pa_agent.ict_bot.playbook.measurements import (
    CACHE_FIRST_BRIEF_PROFILE,
    PRICING_SESSION_PROFILE,
    RATIO_FIELDS,
    RATIO_QUANTUM,
    quantize_ratio,
)
from pa_agent.ict_bot.playbook.model import Batch, request_for, tool_dialogue
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, NATIVE, XYZ, Bar, ny_at
from pa_agent.ict_bot.playbook.playbook_paper import Script
from pa_agent.ict_bot.playbook.runner import (
    MODEL_CONTRACT,
    canonical,
    digest,
    episode_brief,
    ordered_transport_json,
    validate_frozen_script,
)
from pa_agent.ict_bot.playbook.supervisor import session_settings
from pa_agent.ict_bot.playbook.teaching import load_runtime_teaching, load_teaching
from tests.unit.test_ict_reasoning import batch_values

ENC = tiktoken.get_encoding("o200k_base")


def _tok(obj) -> int:
    text = obj if isinstance(obj, str) else ordered_transport_json(obj)
    return len(ENC.encode_ordinary(text))


def _common_prefix_len(a: str, b: str) -> int:
    limit = min(len(a), len(b))
    idx = 0
    while idx < limit and a[idx] == b[idx]:
        idx += 1
    return idx


def _build_full_ny_morning_bars(cal, day: date, asof: int, *, seed: int = 20261110):
    """Synthesize a realistic 28-day multi-timeframe dual-market NY morning snapshot
    with exact fractional Decimal prices, swings, gaps, mitigated/unmitigated structures,
    O(N^2) candidate combinations, and native 15m/1h/4h/1d backfill bars.
    """
    manifest, _ = session_settings(
        {
            "calendar": cal,
            "brief_profile": CACHE_FIRST_BRIEF_PROFILE,
            "risk": {"risk_cash": "50", "max_loss_cash": "100"},
            "cost_policy": {},
        },
        day.isoformat(),
    )
    rng = random.Random(seed)
    bars: list[Bar] = []
    start_day = day - timedelta(days=28)
    start_floor = ny_at(start_day, 0, 0)
    for m_idx, market in enumerate(XYZ):
        price = Decimal("25123.75") if m_idx == 0 else Decimal("6012.375")
        step_scale = Decimal("2.5") if m_idx == 0 else Decimal("0.6")
        for s_start, s_end in manifest["sessions"]:
            if s_end < start_floor or s_start >= asof:
                continue
            t = max(s_start, start_floor)
            t_end = min(s_end, asof)
            step = 0
            while t < t_end:
                # Inject occasional sharp impulses to ensure rich FVGs, overlaps & pivot combos
                impulse = Decimal(4) if step % 37 == 0 else Decimal(1)
                raw_move = Decimal(str(round(rng.uniform(-1.0, 1.0), 1)))
                delta = raw_move * step_scale * impulse
                o = price
                c = price + delta
                wick_up = Decimal(str(round(rng.uniform(0.1, 1.3), 1))) * step_scale
                wick_dn = Decimal(str(round(rng.uniform(0.1, 1.3), 1))) * step_scale
                h = max(o, c) + wick_up
                low = min(o, c) - wick_dn
                bars.append(
                    Bar(market, t, t + MINUTE, t + MINUTE + 500, o, h, low, c, market, "12.5")
                )
                price = c
                t += MINUTE
                step += 1
        for interval, count in (("15m", 48), ("1h", 96), ("4h", 32), ("1d", 20)):
            width = NATIVE[interval]
            end_aligned = (asof // width) * width
            for idx in range(count):
                s = end_aligned - (count - idx) * width
                bars.append(
                    Bar(
                        market,
                        s,
                        s + width,
                        s + width + 500,
                        price,
                        price + step_scale,
                        price - step_scale,
                        price,
                        market,
                        "100",
                    )
                )
    return bars, manifest


def _cli_transport_dict(tmp_path: Path) -> dict:
    binary = tmp_path / "codex.exe"
    if not binary.exists():
        binary.write_bytes(b"offline-phase2-cli-fixture")
    home = tmp_path / "isolated-cli-home"
    home.mkdir(exist_ok=True)
    auth = home / "auth.json"
    if not auth.exists():
        auth.write_text("offline placeholder", encoding="utf-8")
    return {
        "kind": "codex_cli_v1",
        "binary": str(binary),
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "codex_home": str(home),
        "output_limit": "reported_only",
        "login_method": "chatgpt",
    }


def _make_batch(protocol: str, *, transport: dict | None = None) -> Batch:
    values = batch_values() | {
        "protocol": protocol,
        "max_input_bytes": 1_000_000,
        "max_reported_tokens": 200_000,
        "reasoning_effort": "xhigh",
    }
    if transport is not None:
        values["transport"] = transport
    return Batch.model_validate(values)


def _check_ratio_precision(value: str | None) -> None:
    if value is None:
        return
    assert "/" not in value, f"unquantized fraction ratio found: {value}"
    d = Decimal(value)
    assert d == d.quantize(RATIO_QUANTUM), f"ratio exceeds 4 decimal places: {value}"
    if "." in value:
        assert len(value.split(".", 1)[1]) <= 4, f"ratio string has >4 decimals: {value}"


# ---------------------------------------------------------------------------
# 1. Quantitative token budget (<= 60,000 tokens, target 45k-60k) & breakdown
# ---------------------------------------------------------------------------


def test_full_size_ny_morning_budget_and_breakdown_under_60k(tmp_path, capsys):
    cal = observed_xyz_calendar(2026)
    day = date(2026, 11, 10)
    asof = ny_at(day, 8, 45)
    bars, manifest_v3 = _build_full_ny_morning_bars(cal, day, asof, seed=20261110)
    manifest_v1 = manifest_v3 | {"brief_profile": PRICING_SESSION_PROFILE}

    frozen_v1 = episode_brief(bars, manifest_v1, asof, identity="budget-before")
    frozen_v3 = episode_brief(bars, manifest_v3, asof, identity="budget-after")

    batch_v2 = _make_batch(PROTOCOL)
    batch_v3 = _make_batch(CACHE_FIRST_PROTOCOL)

    req_before = request_for(
        batch_v2,
        {
            "brief": frozen_v1,
            "teaching": load_teaching(),
            "wake": "opening",
            "deadline": asof + 120_000,
            "contract": MODEL_CONTRACT,
        },
    )
    req_after = request_for(
        batch_v3,
        {
            "brief": frozen_v3,
            "teaching": load_runtime_teaching(),
            "wake": "opening_0845",
            "deadline": asof + 120_000,
            "contract": MODEL_CONTRACT,
        },
    )

    bind_before = {
        "request": req_before,
        "request_sha256": digest(req_before),
        "brief": frozen_v1,
    }
    bind_after = {
        "request": req_after,
        "request_sha256": digest(req_after),
        "brief": frozen_v3,
    }
    srv_before, _ = create_server(bind_before, tmp_path / "audit_before.json")
    srv_after, _ = create_server(bind_after, tmp_path / "audit_after.json")

    mcp_before = asyncio.run(
        srv_before.call_tool("get_context", {"request_sha256": bind_before["request_sha256"]})
    ).content[0].text
    mcp_after = asyncio.run(
        srv_after.call_tool("get_context", {"request_sha256": bind_after["request_sha256"]})
    ).content[0].text

    before_api_total = (
        _tok(req_before["instructions"])
        + _tok(req_before["tools"])
        + _tok(req_before["text"])
        + _tok(req_before["input"])
    )
    after_api_total = (
        _tok(req_after["instructions"])
        + _tok(req_after["tools"])
        + _tok(req_after["text"])
        + _tok(req_after["input"])
    )
    before_mcp_total = _tok(mcp_before)
    after_mcp_total = _tok(mcp_after)

    parsed_after = json.loads(req_after["input"])
    static_tok = _tok(parsed_after["static"])
    session_tok = _tok(parsed_after["session"])
    dynamic_tok = _tok(parsed_after["dynamic"])
    xyz_dyn_tok = _tok(parsed_after["dynamic"]["brief"]["markets"][XYZ[0]])
    sp_dyn_tok = _tok(parsed_after["dynamic"]["brief"]["markets"][XYZ[1]])
    digest_tok = _tok(parsed_after["dynamic"]["brief"]["paired_extremes_digest"])

    reduction_pct = (1.0 - after_mcp_total / before_mcp_total) * 100.0
    print(
        f"\n[Phase 2 Benchmark 2026-11-10 08:45 ET]\n"
        f"  BEFORE (v2 + 0.7.0 + pricing_sessions_v1): "
        f"API_full={before_api_total:,} tok | MCP_get_context={before_mcp_total:,} tok | "
        f'MCP_escaped_quotes={mcp_before.count(chr(92) + chr(34)):,}\n'
        f"  AFTER  (v3 + 0.8.0 + cache_first_v3):      "
        f"API_full={after_api_total:,} tok | MCP_get_context={after_mcp_total:,} tok | "
        f'MCP_escaped_quotes={mcp_after.count(chr(92) + chr(34)):,} | '
        f"reduction={reduction_pct:.1f}%\n"
        f"  BREAKDOWN: static={static_tok:,} | session={session_tok:,} | dynamic={dynamic_tok:,} "
        f"(XYZ100={xyz_dyn_tok:,}, SP500={sp_dyn_tok:,}, paired_digest={digest_tok:,})"
    )

    assert before_mcp_total > 180_000
    assert after_api_total <= 60_000
    assert after_mcp_total <= 60_000
    assert 40_000 <= after_mcp_total <= 60_000
    assert after_mcp_total < before_mcp_total * 0.30
    assert sp_dyn_tok < xyz_dyn_tok // 3


# ---------------------------------------------------------------------------
# 2. Cross-day static prefix SHA-256 identity & same-day prefix hit >= 50%
# ---------------------------------------------------------------------------


def test_cross_day_static_prefix_sha256_and_same_day_prefix_cache_hit_ge_50pct(tmp_path):
    cal = observed_xyz_calendar(2026)
    day1, day2 = date(2026, 11, 10), date(2026, 11, 12)
    asof_0845 = ny_at(day1, 8, 45)
    asof_0935 = ny_at(day1, 9, 35)
    asof_day2 = ny_at(day2, 8, 45)

    bars_0935, manifest_d1 = _build_full_ny_morning_bars(cal, day1, asof_0935, seed=20261110)
    bars_0845 = [b for b in bars_0935 if b.known <= asof_0845]
    bars_day2, manifest_d2 = _build_full_ny_morning_bars(cal, day2, asof_day2, seed=20261112)

    frozen_0845 = episode_brief(bars_0845, manifest_d1, asof_0845, identity="cache-day1")
    frozen_0935 = episode_brief(bars_0935, manifest_d1, asof_0935, identity="cache-day1")
    frozen_day2 = episode_brief(bars_day2, manifest_d2, asof_day2, identity="cache-day2")

    transport = _cli_transport_dict(tmp_path)
    batch = _make_batch(CACHE_FIRST_PROTOCOL, transport=transport)
    teaching = load_runtime_teaching()

    req_0845 = request_for(
        batch,
        {
            "brief": frozen_0845,
            "teaching": teaching,
            "wake": "opening_0845",
            "deadline": asof_0845 + 120_000,
            "contract": MODEL_CONTRACT,
        },
    )
    req_0935 = request_for(
        batch,
        {
            "brief": frozen_0935,
            "teaching": teaching,
            "wake": "cash_open_0935",
            "deadline": asof_0935 + 120_000,
            "contract": MODEL_CONTRACT,
        },
    )
    req_day2 = request_for(
        batch,
        {
            "brief": frozen_day2,
            "teaching": teaching,
            "wake": "opening_0845",
            "deadline": asof_day2 + 120_000,
            "contract": MODEL_CONTRACT,
        },
    )

    # Top-level key order in input MUST be static -> session -> dynamic (never sort_keys=True)
    for req in (req_0845, req_0935, req_day2):
        assert list(json.loads(req["input"]).keys()) == ["static", "session", "dynamic"]
        assert req["input"].startswith('{"static":')

    # JSON key scrambling determinism
    scrambled = json.loads(canonical(frozen_0845))
    req_scrambled = request_for(
        batch,
        {
            "brief": scrambled,
            "teaching": teaching,
            "wake": "opening_0845",
            "deadline": asof_0845 + 120_000,
            "contract": MODEL_CONTRACT,
        },
    )
    assert req_scrambled["input"] == req_0845["input"]

    # CLI prompt must keep static prefix identical and inject request_sha256 only at the tail
    b1 = {"request": req_0845, "request_sha256": digest(req_0845), "brief": frozen_0845}
    b2 = {"request": req_0935, "request_sha256": digest(req_0935), "brief": frozen_0935}
    bd2 = {"request": req_day2, "request_sha256": digest(req_day2), "brief": frozen_day2}

    cmd1, _ = prepare_command(batch, b1, tmp_path / "w1")
    cmd2, _ = prepare_command(batch, b2, tmp_path / "w2")
    prompt1 = cmd1[cmd1.index("exec") + 1]
    prompt2 = cmd2[cmd2.index("exec") + 1]
    assert prompt1.endswith(b1["request_sha256"])
    assert prompt1.count(b1["request_sha256"]) == 1
    assert prompt1[: -len(b1["request_sha256"])] == prompt2[: -len(b2["request_sha256"])]

    # MCP get_context texts for all three snapshots
    s1, _ = create_server(b1, tmp_path / "m1.json")
    s2, _ = create_server(b2, tmp_path / "m2.json")
    sd2, _ = create_server(bd2, tmp_path / "md2.json")
    mcp1 = asyncio.run(
        s1.call_tool("get_context", {"request_sha256": b1["request_sha256"]})
    ).content[0].text
    mcp2 = asyncio.run(
        s2.call_tool("get_context", {"request_sha256": b2["request_sha256"]})
    ).content[0].text
    mcp_d2 = asyncio.run(
        sd2.call_tool("get_context", {"request_sha256": bd2["request_sha256"]})
    ).content[0].text

    # Cross-day static prefix SHA-256 100% identical (both Responses API & MCP)
    api_static_d1 = (
        req_0845["instructions"]
        + ordered_transport_json(req_0845["tools"])
        + ordered_transport_json(req_0845["text"])
        + req_0845["input"][: req_0845["input"].index('"session":')]
    )
    api_static_d2 = (
        req_day2["instructions"]
        + ordered_transport_json(req_day2["tools"])
        + ordered_transport_json(req_day2["text"])
        + req_day2["input"][: req_day2["input"].index('"session":')]
    )
    assert (
        hashlib.sha256(api_static_d1.encode("utf-8")).hexdigest()
        == hashlib.sha256(api_static_d2.encode("utf-8")).hexdigest()
    )

    mcp_static_d1 = mcp1[: mcp1.index('"session":')]
    mcp_static_d2 = mcp_d2[: mcp_d2.index('"session":')]
    assert (
        hashlib.sha256(mcp_static_d1.encode("utf-8")).hexdigest()
        == hashlib.sha256(mcp_static_d2.encode("utf-8")).hexdigest()
    )

    # Same-day 08:45 vs 09:35: ENTIRE static + session block matches byte-for-byte (>= 50% hit!)
    api_shared_len = _common_prefix_len(req_0845["input"], req_0935["input"])
    mcp_shared_len = _common_prefix_len(mcp1, mcp2)
    api_hit_ratio = _tok(req_0845["input"][:api_shared_len]) / _tok(req_0845["input"])
    mcp_hit_ratio = _tok(mcp1[:mcp_shared_len]) / _tok(mcp1)

    assert api_shared_len >= req_0845["input"].index('"dynamic":')
    assert mcp_shared_len >= mcp1.index('"dynamic":')
    assert api_hit_ratio >= 0.50, f"expected >= 50% API prefix hit, got {api_hit_ratio:.1%}"
    assert mcp_hit_ratio >= 0.50, f"expected >= 50% MCP prefix hit, got {mcp_hit_ratio:.1%}"

    # request_sha256 appears at the very end of dynamic block in MCP payload
    parsed_mcp1 = json.loads(mcp1)
    assert list(parsed_mcp1.keys()) == ["instructions", "text", "static", "session", "dynamic"]
    assert list(parsed_mcp1["dynamic"].keys())[-1] == "request_sha256"
    assert parsed_mcp1["dynamic"]["request_sha256"] == b1["request_sha256"]


# ---------------------------------------------------------------------------
# 3. Zero MCP double JSON escaping (SDK + real stdio child process)
# ---------------------------------------------------------------------------


def test_mcp_get_context_eliminates_double_json_escaping_over_sdk_and_stdio(tmp_path):
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    cal = observed_xyz_calendar(2026)
    day = date(2026, 11, 10)
    asof = ny_at(day, 8, 45)
    # Compact 3-day slice keeps real stdio spawn fast while testing full structure
    manifest, _ = session_settings(
        {
            "calendar": cal,
            "brief_profile": CACHE_FIRST_BRIEF_PROFILE,
            "risk": {"risk_cash": "50", "max_loss_cash": "100"},
            "cost_policy": {},
        },
        day.isoformat(),
    )
    start = ny_at(day - timedelta(days=2), 18, 0)
    bars = [
        Bar(m, t, t + MINUTE, t + MINUTE + 500, "25000.5", "25002.25", "24999.75", "25001.5", m)
        for m in XYZ
        for s_a, s_b in manifest["sessions"]
        for t in range(max(s_a, start), min(s_b, asof), MINUTE)
        if s_b > start and s_a < asof
    ]
    frozen = episode_brief(bars, manifest, asof, identity="stdio-no-escape")
    batch = _make_batch(CACHE_FIRST_PROTOCOL, transport=_cli_transport_dict(tmp_path))
    req = request_for(
        batch,
        {
            "brief": frozen,
            "teaching": load_runtime_teaching(),
            "wake": "opening_0845",
            "deadline": asof + 120_000,
            "contract": MODEL_CONTRACT,
        },
    )
    binding = {"request": req, "request_sha256": digest(req), "brief": frozen}
    input_path = tmp_path / "input.json"
    input_path.write_text(ordered_transport_json(binding), encoding="utf-8")
    audit_path = tmp_path / "child-audit.json"

    async def check_stdio(devnull):
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-B",
                "-m",
                "pa_agent.ict_bot.playbook.cli_transport",
                "--input",
                str(input_path),
                "--audit",
                str(audit_path),
            ],
            cwd=str(Path(__file__).resolve().parents[2]),
            env={"PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"},
        )
        async with (
            asyncio.timeout(25),
            stdio_client(params, errlog=devnull) as streams,
            ClientSession(*streams, read_timeout_seconds=10) as session,
        ):
            await session.initialize()
            result = await session.call_tool(
                "get_context", {"request_sha256": binding["request_sha256"]}
            )
            text = result.content[0].text
            assert '\\"' not in text
            assert "\n  " not in text
            decoded = json.loads(text)
            assert decoded == context_payload(binding)
            assert result.structured_content == decoded
            assert list(decoded.keys()) == [
                "instructions",
                "text",
                "static",
                "session",
                "dynamic",
            ]

    import os

    with Path(os.devnull).open("w", encoding="utf-8") as devnull:
        asyncio.run(check_stdio(devnull))
    audit = json.loads(audit_path.read_bytes())
    assert audit["context_reads"] == 1 and audit["errors"] == []


# ---------------------------------------------------------------------------
# 4. Lossless real prices / OHLC / CE & 4-decimal dimensionless ratio cap
# ---------------------------------------------------------------------------


def test_lossless_price_ohlc_ce_and_4dp_dimensionless_ratio_stratification():
    # Direct unit checks on quantize_ratio
    assert quantize_ratio(Decimal("0.5714285714285714285714285714")) == "0.5714"
    assert quantize_ratio(Decimal("0.00000")) == "0"
    assert quantize_ratio(Decimal("-0.00001")) == "0"
    assert quantize_ratio(Decimal("1.0000")) == "1"
    assert quantize_ratio("44/23") == "1.913"
    assert quantize_ratio(None) is None
    assert "proportion_of_reference" in RATIO_FIELDS

    cal = observed_xyz_calendar(2026)
    day = date(2026, 11, 10)
    asof = ny_at(day, 8, 45)
    bars, manifest = _build_full_ny_morning_bars(cal, day, asof, seed=20261110)
    frozen = episode_brief(bars, manifest, asof, identity="precision-check")

    # Verify raw frozen ratios under cache_first_v3 are all <= 4 decimal places
    for market in XYZ:
        data = frozen["markets"][market]
        for group_key in (
            "candidates",
            "measurements",
            "coordinates",
            "reference_comparisons",
            "structure_comparisons",
            "volatility",
        ):
            for row in data.get(group_key, ()):
                for field in RATIO_FIELDS:
                    if field in row:
                        _check_ratio_precision(row[field])

    cat = FrozenCatalogue(frozen, cache_first=True)
    view = cat.brief()
    session_m = view["session"]["markets"]
    dyn_m = view["dynamic"]["markets"]

    # 1. Primary market single merged active_candidates table (no duplicate candidates/candidate_details)
    primary_dyn = dyn_m[XYZ[0]]
    assert "active_candidates" in primary_dyn
    assert "candidates" not in primary_dyn
    assert "candidate_details" not in primary_dyn

    # Verify zero O(N^2) combinatorial kinds on first screen
    inv_kinds = {code: name for name, code in cat.kind_codes.items()}
    for fk, table in primary_dyn["active_candidates"].items():
        _, kind_code = fk.split(":", 1)
        assert inv_kinds[kind_code] not in ON_DEMAND_CANDIDATE_KINDS
        cols = table["columns"]
        for line in table["rows"]:
            parts = line.split("\t")
            row_map = dict(table["defaults"]) | dict(zip(cols, parts, strict=True))
            orig = cat.facts[cat.identities[row_map["ref"]]]
            # Exact Decimal prices 100% lossless
            assert row_map["low"] == orig["low"]
            if "high" in row_map:
                assert row_map["high"] == orig["high"]
            if "midpoint" in row_map and row_map["midpoint"] != "?":
                assert row_map["midpoint"] == orig["midpoint"]
            # Dimensionless ratios strictly <= 4 decimal places
            for rfield in ("max_penetration_from_above", "max_penetration_from_below"):
                if rfield in row_map and row_map[rfield] not in (None, "?"):
                    _check_ratio_precision(row_map[rfield])

    # 2. Paired market (SP500) focused first view without candidate dumps
    paired_dyn = dyn_m[XYZ[1]]
    assert "bars" in paired_dyn and "levels" in paired_dyn and "opens" in paired_dyn
    assert "structure_context" in paired_dyn
    assert set(paired_dyn["structure_context"]) == {
        "range_context",
        "latest_displacement",
        "volatility",
    }
    assert "candidates" not in paired_dyn
    assert "candidate_details" not in paired_dyn
    assert "active_candidates" not in paired_dyn
    assert view["dynamic"]["paired_extremes_digest"]

    # 3. 100% lossless OHLC & NWOG/NDOG CE verification across ALL first-screen bars & gaps
    for market in XYZ:
        all_bar_lines = [
            *session_m[market]["htf_bars"]["ny_day"],
            *session_m[market]["htf_bars"]["ny_4h"],
            *session_m[market]["htf_bars"]["1h"],
            *(line for group in dyn_m[market]["bars"].values() for line in group),
        ]
        assert all_bar_lines
        for line in all_bar_lines:
            cols = line.split("\t")
            alias, o_s, h_s, l_s, c_s = cols[0], cols[3], cols[4], cols[5], cols[6]
            orig = cat.facts[cat.identities[alias]]
            assert (o_s, h_s, l_s, c_s) == (
                str(orig["o"]),
                str(orig["h"]),
                str(orig["l"]),
                str(orig["c"]),
            )
        for line in session_m[market]["opening_gaps"]:
            cols = line.split("\t")
            orig = cat.facts[cat.identities[cols[0]]]
            assert cols[2] == orig["low"]
            assert cols[3] == orig["high"]
            assert cols[4] == orig["ce"]


# ---------------------------------------------------------------------------
# 5. Dual-backend (responses_api & codex_cli_v1) list_facts/read_facts parity
# ---------------------------------------------------------------------------


def test_dual_backend_on_demand_list_and_read_facts_and_citation_authorization(tmp_path):
    cal = observed_xyz_calendar(2026)
    day = date(2026, 11, 10)
    asof = ny_at(day, 8, 45)
    bars, manifest = _build_full_ny_morning_bars(cal, day, asof, seed=20261110)
    frozen = episode_brief(bars, manifest, asof, identity="dual-backend-parity")

    # Identify an off-screen SP500 candidate AND an off-screen O(N^2) XYZ100 candidate
    probe_cat = FrozenCatalogue(frozen, cache_first=True)
    probe_cat.brief()
    sp500_offscreen = next(
        row
        for row in frozen["markets"][XYZ[1]]["candidates"]
        if row["id"] not in probe_cat.allowed and row["frame"] in ("5", "15")
    )
    xyz_on_demand = next(
        row
        for row in frozen["markets"][XYZ[0]]["candidates"]
        if row["id"] not in probe_cat.allowed and row["kind"] in ON_DEMAND_CANDIDATE_KINDS
    )
    sp_alias = probe_cat.aliases[sp500_offscreen["id"]]
    xyz_alias = probe_cat.aliases[xyz_on_demand["id"]]

    packet = {
        "brief": frozen,
        "teaching": load_runtime_teaching(),
        "wake": "opening_0845",
        "deadline": asof + 120_000,
        "contract": MODEL_CONTRACT,
    }
    transport = _cli_transport_dict(tmp_path)
    batch_api = _make_batch(CACHE_FIRST_PROTOCOL)
    batch_cli = _make_batch(CACHE_FIRST_PROTOCOL, transport=transport)
    req_api = request_for(batch_api, packet)
    req_cli = request_for(batch_cli, packet)

    # --- A. Citing unread off-screen aliases MUST be rejected on BOTH backends ---
    unread_decision = {
        "snapshot": frozen["snapshot"],
        "mode": "no_trade",
        "thesis": "Attempt to cite unread off-screen facts.",
        "refs": [sp_alias, xyz_alias],
        "expires": asof + MINUTE,
    }

    def send_unread(_req, _timeout, _key):
        return {
            "status": "completed",
            "usage": {"input_tokens": 500, "output_tokens": 50, "total_tokens": 550},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(unread_decision)}],
                }
            ],
        }

    api_rejected = tool_dialogue(
        batch_api,
        packet,
        req_api,
        deadline=packet["deadline"],
        api_key="fixture-key",
        now=lambda: asof + 1000,
        send=send_unread,
    )
    assert api_rejected.raw is None and api_rejected.failure == "invalid_decision_or_unread_reference"

    # --- B. Query via list_facts + read_facts on responses_api (Function Calling) ---
    list_sp_args = {
        "snapshot": frozen["snapshot"],
        "market": XYZ[1],
        "kind": sp500_offscreen["kind"],
        "frame": sp500_offscreen["frame"],
        "start": sp500_offscreen["known"],
        "end": sp500_offscreen["known"],
    }
    read_xyz_args = {
        "snapshot": frozen["snapshot"],
        "market": XYZ[0],
        "ids": [xyz_alias],
    }
    read_sp_args = {
        "snapshot": frozen["snapshot"],
        "market": XYZ[1],
        "ids": [sp_alias],
    }
    api_round = {"n": 0}

    def send_with_tools(outgoing, _timeout, _key):
        api_round["n"] += 1
        if api_round["n"] == 1:
            return {
                "status": "completed",
                "usage": {
                    "input_tokens": 45000,
                    "output_tokens": 80,
                    "total_tokens": 45080,
                    "input_tokens_details": {"cached_tokens": 25000},
                },
                "output": [
                    {
                        "type": "function_call",
                        "call_id": "call_list_sp",
                        "name": "list_facts",
                        "arguments": json.dumps(list_sp_args),
                    },
                    {
                        "type": "function_call",
                        "call_id": "call_read_sp",
                        "name": "read_facts",
                        "arguments": json.dumps(read_sp_args),
                    },
                    {
                        "type": "function_call",
                        "call_id": "call_read_xyz",
                        "name": "read_facts",
                        "arguments": json.dumps(read_xyz_args),
                    },
                ],
            }
        # Verify tool outputs were delivered into history
        outputs = [item["output"] for item in outgoing["input"] if item.get("type") == "function_call_output"]
        assert len(outputs) == 3
        assert sp_alias in outputs[0] and sp_alias in outputs[1] and xyz_alias in outputs[2]
        return {
            "status": "completed",
            "usage": {
                "input_tokens": 46000,
                "output_tokens": 60,
                "total_tokens": 46060,
                "input_tokens_details": {"cached_tokens": 44000},
            },
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(unread_decision)}],
                }
            ],
        }

    api_ok = tool_dialogue(
        batch_api,
        packet,
        req_api,
        deadline=packet["deadline"],
        api_key="fixture-key",
        now=lambda: asof + 1000,
        send=send_with_tools,
    )
    assert api_ok.failure is None and api_ok.raw is not None
    assert api_ok.raw["refs"] == [sp500_offscreen["id"], xyz_on_demand["id"]]
    validate_frozen_script(Script.model_validate(api_ok.raw), frozen, XYZ[0], asof + 1000)

    # --- C. Exact parity on codex_cli_v1 (MCP) via cli_dialogue + Gateway + verify_audit ---
    def fake_cli_process(command, **kwargs):
        job = Path(kwargs["cwd"])
        binding = json.loads((job / "input.json").read_bytes())
        gw = Gateway(binding, job / "audit.json")
        ctx = gw.context(binding["request_sha256"])
        ctx_text = ordered_transport_json(ctx)
        assert '\\"' not in ctx_text
        r_list_sp = gw.facts("list_facts", list_sp_args)
        r_read_sp = gw.facts("read_facts", read_sp_args)
        r_read_xyz = gw.facts("read_facts", read_xyz_args)
        assert sp_alias in r_list_sp and sp_alias in r_read_sp and xyz_alias in r_read_xyz
        (job / "output.json").write_text(json.dumps(unread_decision), encoding="utf-8")
        events = [
            {
                "type": "item.completed",
                "item": {
                    "id": "t0",
                    "type": "mcp_tool_call",
                    "server": "ict_playbook",
                    "tool": "get_context",
                    "arguments": {"request_sha256": binding["request_sha256"]},
                    "status": "completed",
                    "error": None,
                    "result": {
                        "content": [{"type": "text", "text": ctx_text}],
                        "structured_content": ctx,
                    },
                },
            },
            {
                "type": "item.completed",
                "item": {
                    "id": "t1",
                    "type": "mcp_tool_call",
                    "server": "ict_playbook",
                    "tool": "list_facts",
                    "arguments": list_sp_args,
                    "status": "completed",
                    "error": None,
                    "result": {"content": [{"type": "text", "text": r_list_sp}]},
                },
            },
            {
                "type": "item.completed",
                "item": {
                    "id": "t2",
                    "type": "mcp_tool_call",
                    "server": "ict_playbook",
                    "tool": "read_facts",
                    "arguments": read_sp_args,
                    "status": "completed",
                    "error": None,
                    "result": {"content": [{"type": "text", "text": r_read_sp}]},
                },
            },
            {
                "type": "item.completed",
                "item": {
                    "id": "t3",
                    "type": "mcp_tool_call",
                    "server": "ict_playbook",
                    "tool": "read_facts",
                    "arguments": read_xyz_args,
                    "status": "completed",
                    "error": None,
                    "result": {"content": [{"type": "text", "text": r_read_xyz}]},
                },
            },
            {
                "type": "turn.completed",
                "usage": {"input_tokens": 46000, "cached_input_tokens": 30000, "output_tokens": 60},
            },
        ]
        stdout = "\n".join(json.dumps(e) for e in events) + "\n"
        return subprocess.CompletedProcess(command, 0, stdout, "")

    cli_ok = cli_dialogue(
        batch_cli,
        packet,
        req_cli,
        workspace=tmp_path / "cli-ok",
        deadline=packet["deadline"],
        now=lambda: asof + 1000,
        process_runner=fake_cli_process,
    )
    assert cli_ok.failure is None and cli_ok.raw is not None
    assert cli_ok.raw["refs"] == api_ok.raw["refs"] == [sp500_offscreen["id"], xyz_on_demand["id"]]
    validate_frozen_script(Script.model_validate(cli_ok.raw), frozen, XYZ[0], asof + 1000)

    # Also verify CLI rejects unread citation when facts were NOT queried
    def fake_cli_unread(command, **kwargs):
        job = Path(kwargs["cwd"])
        binding = json.loads((job / "input.json").read_bytes())
        gw = Gateway(binding, job / "audit.json")
        ctx = gw.context(binding["request_sha256"])
        (job / "output.json").write_text(json.dumps(unread_decision), encoding="utf-8")
        events = [
            {
                "type": "item.completed",
                "item": {
                    "id": "t0",
                    "type": "mcp_tool_call",
                    "server": "ict_playbook",
                    "tool": "get_context",
                    "arguments": {"request_sha256": binding["request_sha256"]},
                    "status": "completed",
                    "error": None,
                    "result": {
                        "content": [{"type": "text", "text": ordered_transport_json(ctx)}],
                        "structured_content": ctx,
                    },
                },
            },
            {
                "type": "turn.completed",
                "usage": {"input_tokens": 46000, "cached_input_tokens": 30000, "output_tokens": 60},
            },
        ]
        return subprocess.CompletedProcess(
            command, 0, "\n".join(json.dumps(e) for e in events) + "\n", ""
        )

    cli_rejected = cli_dialogue(
        batch_cli,
        packet,
        req_cli,
        workspace=tmp_path / "cli-unread",
        deadline=packet["deadline"],
        now=lambda: asof + 1000,
        process_runner=fake_cli_unread,
    )
    assert cli_rejected.raw is None and cli_rejected.failure == "cli_evidence_incomplete"

    # Direct verify_audit check on CLI workspace
    saved_binding = json.loads((tmp_path / "cli-ok" / "input.json").read_bytes())
    rebuilt_cat, verified = verify_audit(
        saved_binding,
        tmp_path / "cli-ok" / "audit.json",
        client_calls=cli_ok.audit["client_receipts"],
    )
    assert verified["context_reads"] == 1 and len(verified["calls"]) == 4
    assert {sp500_offscreen["id"], xyz_on_demand["id"]} <= rebuilt_cat.allowed

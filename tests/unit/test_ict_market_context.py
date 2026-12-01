"""Public market observations preserve source, time, exact decimals and unknown fees."""

import pytest

from tests.unit.test_ict_snapshot import NOW, packet


def context():
    return {
        "schema_version": "ict_market_context_v1",
        "price_basis": "unadjusted_default_parameter_omitted",
        "observations": [
            {
                "endpoint": "instruments",
                "symbol": "US100-USDT-SWAP",
                "observed_at_ms": NOW + 1000,
                "data": [
                    {
                        "instId": "US100-USDT-SWAP",
                        "state": "live",
                        "ctType": "linear",
                        "settleCcy": "USDT",
                        "ctVal": "1",
                        "ctMult": "1",
                        "ctValCcy": "US100",
                        "tickSz": "0.1",
                        "lotSz": "0.0001",
                        "minSz": "0.0001",
                    }
                ],
            },
            {
                "endpoint": "ticker",
                "symbol": "US100-USDT-SWAP",
                "observed_at_ms": NOW + 1000,
                "data": [
                    {
                        "instId": "US100-USDT-SWAP",
                        "ts": str(NOW + 500),
                        "bidPx": "100.0",
                        "askPx": "100.2",
                    }
                ],
            },
        ],
        "commission_status": "unknown_no_authenticated_account_read",
        "slippage_status": "unknown",
        "pair_applicability": "unverified",
        "exchange_execution_enabled": False,
    }


def test_market_context_is_causal_exact_and_part_of_packet_identity():
    from pa_agent.ict_bot.market_context import validate_context

    value = context()
    validated = validate_context(value, frozen_at_ms=NOW + 2000)
    assert validated == value
    enriched = packet(market_context=value)
    assert enriched.to_dict()["market_context"] == value
    assert enriched.digest != packet().digest
    assert enriched.to_dict()["market_context"]["observations"][0]["data"][0]["tickSz"] == "0.1"
    value["observations"][0]["observed_at_ms"] = NOW + 3000
    with pytest.raises(ValueError, match="future"):
        validate_context(value, frozen_at_ms=NOW + 2000)


def test_reference_coverage_does_not_call_utc_day_new_york_day_or_invent_missing_inputs():
    from pa_agent.ict_bot.market_context import reference_coverage

    result = reference_coverage(packet().to_dict())
    assert result["pair_applicability"] == "unverified"
    assert result["seconds_or_intrabar_path"] == "unavailable"
    refs = result["references"]
    assert any(r["id"].endswith("ny_midnight_open") for r in refs)
    assert all(r["status"] == "unavailable" for r in refs)
    assert all(r["source_timeframe"] != "1d" for r in refs if "ny_" in r["id"])


def test_public_profile_collects_original_constraints_and_never_uses_adjusted_prices():
    from pa_agent.ict_bot.market import OkxStudySource
    from tests.unit.test_ict_market import CUTOFF, Http, Response

    class PublicHttp(Http):
        def get(self, url, *, params=None, timeout=None):
            if url.endswith("/instruments") and params.get("instId"):
                raw = super().get(url, params=params, timeout=timeout).data
                chosen = next(r for r in raw if r["instId"] == params["instId"])
                chosen["ctValCcy"] = "US100" if params["instId"].startswith("US100") else "US500"
                return Response([chosen])
            if url.endswith(("/ticker", "/funding-rate")):
                return Response([{"instId": params["instId"], "ts": str(CUTOFF + 500)}])
            return super().get(url, params=params, timeout=timeout)

    http = PublicHttp()
    result = OkxStudySource(http=http, clock_ms=lambda: CUTOFF + 2000).collect(
        {"US100-USDT-SWAP": {"5m": 1}}, include_market_context=True
    )
    context = result["market_context"]
    assert context["commission_status"] == "unknown_no_authenticated_account_read"
    spec = next(r for r in context["observations"] if r["endpoint"] == "instruments")
    assert spec["data"][0]["lotSz"] == "0.001"
    assert all("adjust" not in (params or {}) for _, params in http.calls)


def test_reference_ranges_use_explicit_dst_boundaries_and_preserve_both_market_coverage():
    from datetime import datetime
    from decimal import Decimal

    from pa_agent.ict_bot.market_context import reference_coverage
    from pa_agent.ict_bot.snapshot import Candle, build_packet

    cutoff = int(datetime.fromisoformat("2026-11-02T10:00:00-05:00").timestamp() * 1000)
    start = int(datetime.fromisoformat("2026-10-26T00:00:00-04:00").timestamp() * 1000)
    bars = [
        Candle(
            "US100-USDT-SWAP",
            "1h",
            t,
            t + 3600000,
            cutoff + 1000,
            Decimal(100),
            Decimal(105),
            Decimal(95),
            Decimal(102),
            True,
        )
        for t in range(start, cutoff // 3600000 * 3600000, 3600000)
    ]
    bars.append(
        Candle(
            "US100-USDT-SWAP",
            "5m",
            cutoff - 300000,
            cutoff,
            cutoff + 1000,
            Decimal(100),
            Decimal(105),
            Decimal(95),
            Decimal(102),
            True,
        )
    )
    p = build_packet(
        cutoff_ms=cutoff,
        frozen_at_ms=cutoff + 2000,
        bars=bars,
        required_windows={"US100-USDT-SWAP": {"1h": len(bars) - 1, "5m": 1}},
        knowledge_digest="a" * 64,
        profile_digest="b" * 64,
    )
    coverage = reference_coverage(p.to_dict())
    prior = next(
        r for r in coverage["references"] if r["id"] == "US100-USDT-SWAP:previous_ny_civil_week"
    )
    assert prior["end_ms"] - prior["start_ms"] == 169 * 3600000
    assert prior["status"] == "available" and len(prior["fact_ids"]) == 169
    paired = next(
        r for r in coverage["references"] if r["id"] == "US500-USDT-SWAP:previous_ny_civil_week"
    )
    assert paired["status"] == "unavailable"


@pytest.mark.parametrize("missing", [None, {"observations": []}])
def test_new_profile_cannot_silently_drop_public_context(tmp_path, missing):
    from pa_agent.ict_bot.delivery import CURATED
    from pa_agent.ict_bot.market_context import DATA_PROFILE, PROFILE_WINDOWS
    from pa_agent.ict_bot.study import inspect_input
    from tests.unit.test_ict_study import study_input

    payload = study_input() | {
        "schema_version": "ict_study_input_v2",
        "data_profile": DATA_PROFILE,
        "required_windows": PROFILE_WINDOWS,
        "market_context": missing,
    }
    with pytest.raises(ValueError):
        inspect_input(
            payload,
            state_path=tmp_path / "state.sqlite",
            knowledge_delivery=CURATED,
            evidence_transport="direct_mcp_batches_v1",
        )


def test_live_input_preserves_explicit_profile_and_original_context_without_silently_upgrading_old_inputs():
    from pa_agent.ict_bot.market_context import DATA_PROFILE, PROFILE_WINDOWS
    from pa_agent.ict_bot.service import live_input
    from tests.unit.test_ict_study import study_input

    class Source:
        def collect(self, windows, **kwargs):
            assert windows == PROFILE_WINDOWS and kwargs == {"include_market_context": True}
            p = study_input()
            return {
                "cutoff_ms": p["cutoff_ms"],
                "frozen_at_ms": p["frozen_at_ms"],
                "bars": p["bars"],
                "market_context": context(),
            }

    result = live_input(Source(), PROFILE_WINDOWS, data_profile=DATA_PROFILE)
    assert result["schema_version"] == "ict_study_input_v2"
    assert result["market_context"] == context() and result["data_profile"] == DATA_PROFILE

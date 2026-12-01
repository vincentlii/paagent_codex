import json

import pytest

from pa_agent.ict_bot.market import OkxStudySource

CUTOFF = 1_793_194_500_000


class Response:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def json(self):
        return {"code": "0", "data": self.data}


class Http:
    def __init__(self):
        self.calls = []
        self.duplicate_only = False

    def get(self, url, *, params=None, timeout=None):
        self.calls.append((url, params))
        if url.endswith("/time"):
            return Response([{"ts": str(CUTOFF + 1000)}])
        if url.endswith("/instruments"):
            return Response(
                [
                    {
                        "instId": symbol,
                        "state": "live",
                        "ctType": "linear",
                        "settleCcy": "USDT",
                        "ctVal": "1",
                        "ctMult": "1",
                        "tickSz": "1",
                        "lotSz": "0.001",
                        "minSz": "0.001",
                        "maxLmtSz": "10000",
                        "listTime": "1789031700000",
                    }
                    for symbol in ("US100-USDT-SWAP", "US500-USDT-SWAP")
                ]
            )
        assert url.endswith("/history-candles")
        end = int(params.get("after", CUTOFF))
        return Response(
            [
                [str(end - 300_000 * i), "100.0000", "103", "99", "102.0000", "1", "1", "102", "1"]
                for i in range(1, min(int(params["limit"]), 2) + 1)
            ]
        )


def test_public_collector_preserves_decimal_strings_and_server_cutoff():
    http = Http()
    feed = OkxStudySource(http=http, clock_ms=lambda: CUTOFF + 2000)
    collected = feed.collect({"US100-USDT-SWAP": {"5m": 3}, "US500-USDT-SWAP": {"5m": 3}})
    assert collected["cutoff_ms"] == CUTOFF
    assert len(collected["bars"]) == 6
    assert collected["bars"][0]["open"] == "100.0000"
    assert collected["specs"]["US100-USDT-SWAP"]["tick_size"] == 1.0
    assert collected["historical_known_at_policy"] == "first_observed_now_not_original_publication"
    assert all("history-candles" in url or "/public/" in url for url, _ in http.calls)
    assert "api_key" not in json.dumps(collected)


def test_no_guess_when_contract_or_required_history_is_missing():
    http = Http()
    feed = OkxStudySource(http=http, clock_ms=lambda: CUTOFF + 2000)
    with pytest.raises(ValueError):
        feed.collect({"NQ": {"5m": 3}})


def test_collector_does_not_refresh_cutoff_while_paginating():
    http = Http()
    feed = OkxStudySource(http=http, clock_ms=lambda: CUTOFF + 2000)
    result = feed.collect({"US100-USDT-SWAP": {"5m": 4}})
    assert sum(url.endswith("/time") for url, _ in http.calls) == 1
    assert all(row["close_ms"] <= result["cutoff_ms"] for row in result["bars"])


def test_deadline_is_not_extended_after_slow_collection():
    feed = OkxStudySource(http=Http(), clock_ms=lambda: CUTOFF + 300_000)
    with pytest.raises(ValueError, match="expired"):
        feed.collect({"US100-USDT-SWAP": {"5m": 1}})


def test_pagination_continues_past_a_page_of_only_forming_bars():
    class FormingPage(Http):
        def __init__(self):
            super().__init__()
            self.hour_requests = 0

        def get(self, url, *, params=None, timeout=None):
            if params and params.get("bar") == "1H":
                self.hour_requests += 1
                opened = CUTOFF // 3_600_000 * 3_600_000
                if self.hour_requests == 1:
                    return Response(
                        [[str(opened), "100", "103", "99", "102", "1", "1", "102", "0"]]
                    )
                return Response(
                    [[str(opened - 3_600_000), "100", "103", "99", "102", "1", "1", "102", "1"]]
                )
            return super().get(url, params=params, timeout=timeout)

    http = FormingPage()
    result = OkxStudySource(http=http, clock_ms=lambda: CUTOFF + 2000).collect(
        {"US100-USDT-SWAP": {"5m": 1, "1h": 1}}
    )
    assert result["coverage"]["US100-USDT-SWAP:1h"]["received"] == 1
    assert http.hour_requests == 2

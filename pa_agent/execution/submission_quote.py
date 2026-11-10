"""Read-only facts at the entry client-call boundary; never execution evidence."""

from decimal import Decimal
import json

from pa_agent.execution.demo_contracts import digest


EVENT = "entry_submission_quote_v1"
RECEIVE_CLOCK = "host_after_public_ticker_response"


def _timestamp(value):
    try:
        result = int(value)
        return result if result > 0 and str(result) == str(value) else None
    except (ValueError, TypeError, OverflowError):
        return None


def _price(value):
    try:
        number = Decimal(value)
        return str(value) if number.is_finite() and number > 0 else None
    except (ValueError, TypeError, ArithmeticError):
        return None


def submission_quote(intent, request, quote, *, submission_at_ms):
    """Freeze an already fetched ticker; no query, execution gate or price repair."""
    exchange = _timestamp(quote.get("ts"))
    receive = (_timestamp(quote.get("received_at_ms"))
               if quote.get("receive_clock_source") == RECEIVE_CLOCK else None)
    bid, ask, last = (_price(quote.get(k)) for k in ("bidPx", "askPx", "last"))
    reasons = []
    if bid is None or ask is None or last is None:
        reasons.append("quote_price_missing_or_invalid")
    if bid is not None and ask is not None and Decimal(bid) > Decimal(ask):
        reasons.append("quote_book_crossed")
    age = submission_at_ms - exchange if exchange is not None else None
    if age is None:
        reasons.append("quote_exchange_time_unknown")
    elif age < 0:
        reasons.append("quote_exchange_time_future")
    elif age > 5000:
        reasons.append("quote_exchange_time_stale")
    if receive is None:
        reasons.append("quote_receive_time_unknown")
    elif receive > submission_at_ms:
        reasons.append("quote_receive_time_future")
    elif submission_at_ms - receive > 5000:
        reasons.append("quote_receive_time_stale")
    return dict(protocol=EVENT, intent_digest=intent.content_digest, task_id=intent.task_id,
        run_id=intent.run_id, request_digest=digest(request.model_dump(mode="json")),
        client_id=request.client_id, entry_kind=intent.disposition,
        execution_venue="OKX_DEMO", inst_id=request.inst_id,
        submission_at_ms=submission_at_ms, submission_clock_source="host_before_client_place_call",
        scope="client_submission_attempt_not_exchange_receipt_or_fill",
        quote_source="execution_snapshot_public_ticker", price_types=["bid", "ask", "last"],
        bid=bid, ask=ask, last=last, quote_exchange_at_ms=exchange,
        quote_received_at_ms=receive, quote_receive_clock_source=RECEIVE_CLOCK if receive else "unknown",
        quote_exchange_age_ms=age, freshness_limit_ms=5000,
        quote_status="fresh" if not reasons else "stale" if any("stale" in r for r in reasons) else "unknown",
        reasons=reasons)


def read_submission_quote(db, intent, request_json, *, now_ms):
    """Only a matching, actually recorded attempt can anchor submission reporting."""
    from pa_agent.execution.demo_contracts import DemoOrderRequest

    if not request_json:
        return None
    rows = db.execute("SELECT payload,at_ms FROM events WHERE intent_id=? AND kind=? ORDER BY id DESC LIMIT 2",
                      (intent.content_digest, EVENT)).fetchall()
    if len(rows) != 1:
        return None
    try:
        request = DemoOrderRequest.model_validate_json(request_json)
        value = json.loads(rows[0][0])
        if not isinstance(value, dict):
            return None
        submitted, recorded = value.get("submission_at_ms"), rows[0][1]
        if (type(submitted) is not int or type(recorded) is not int
                or not intent.generated_at_ms <= submitted <= recorded <= now_ms):
            return None
        expected = submission_quote(intent, request, {
            "ts": value.get("quote_exchange_at_ms"), "received_at_ms": value.get("quote_received_at_ms"),
            "receive_clock_source": value.get("quote_receive_clock_source"),
            "bidPx": value.get("bid"), "askPx": value.get("ask"), "last": value.get("last"),
        }, submission_at_ms=submitted)
        if value != expected:
            return None
        leg = db.execute("SELECT 1 FROM legs WHERE intent_id=? AND client_id=? AND leg='entry'",
                         (intent.content_digest, request.client_id)).fetchone()
        return dict(expected, recorded_at_ms=recorded) if leg else None
    except (ValueError, TypeError):
        return None


def public_submission_quote(value):
    """The event's private plan/request/client bindings never cross the public boundary."""
    if not isinstance(value, dict):
        return None
    fields = ("protocol", "entry_kind", "execution_venue", "inst_id", "submission_at_ms",
        "submission_clock_source", "scope", "quote_source", "bid", "ask", "last",
        "quote_exchange_at_ms", "quote_received_at_ms", "quote_receive_clock_source",
        "quote_exchange_age_ms", "freshness_limit_ms", "quote_status", "recorded_at_ms")
    result = {k: value[k] for k in fields if k in value
              and (value[k] is None or type(value[k]) in (str, int))}
    for key in ("price_types", "reasons"):
        if isinstance(value.get(key), list):
            result[key] = [v for v in value[key][:10] if isinstance(v, str)]
    return result

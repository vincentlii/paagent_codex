"""Asynchronous close-to-book comparison; never mislabeled as synchronous basis."""
from decimal import Decimal
import math
from collections.abc import Mapping


def _book(raw, *, identity_key, identity, time_key, bid_key, ask_key):
    if not isinstance(raw, Mapping):
        raise ValueError('invalid_quote_or_clock')
    if raw.get(identity_key) != identity:
        raise ValueError('instrument_mismatch')
    stamp = raw.get(time_key)
    if isinstance(stamp, str) and stamp.isascii() and stamp.isdigit():
        stamp = int(stamp)
    if type(stamp) is not int or stamp <= 0:
        raise ValueError('quote_time_missing')
    bid, ask = Decimal(str(raw.get(bid_key))), Decimal(str(raw.get(ask_key)))
    if not (bid.is_finite() and ask.is_finite() and 0 < bid <= ask):
        raise ValueError('invalid_quote_prices')
    return stamp, bid, ask


def compare_quote_pair(source, target, *, source_symbol, target_inst_id, observed_at_ms,
                       max_skew_ms=1000, max_age_ms=5000,
                       source_received_at_ms=None, target_received_at_ms=None):
    """Time-comparable public books, not a fill benchmark or executable arbitrage."""
    from pa_agent.execution.demo_contracts import MAPPINGS
    result=dict(protocol='dual_book_comparison_v1',source_symbol=source_symbol,target_inst_id=target_inst_id,
        source_venue='BINANCE_USDM',target_venue='OKX_DEMO_MARKET_API',observed_at_ms=observed_at_ms,
        max_skew_ms=max_skew_ms,max_age_ms=max_age_ms,comparable=False,synchronous_basis_bps=None)
    receipts = (source_received_at_ms, target_received_at_ms)
    has_receipts = any(receipt is not None for receipt in receipts)
    if has_receipts:
        result.update(protocol='dual_book_comparison_v2', source_received_at_ms=source_received_at_ms,
                      target_received_at_ms=target_received_at_ms)
    if any(type(v) is not int or v<0 for v in (observed_at_ms,max_skew_ms,max_age_ms)):
        return result|dict(reason='invalid_quote_or_clock')
    if source_symbol not in MAPPINGS or MAPPINGS[source_symbol]!=target_inst_id:
        return result|dict(reason='instrument_mismatch')
    books = []
    facts = {}
    issues = []
    for side, raw, keys, identity in (
        ('source', source, ('symbol','time','bidPrice','askPrice'), source_symbol),
        ('target', target, ('instId','ts','bidPx','askPx'), target_inst_id),
    ):
        try:
            if raw is None and has_receipts:
                raise ValueError(f'{side}_public_quote_unavailable')
            identity_key,time_key,bid_key,ask_key = keys
            stamp,bid,ask = _book(raw, identity_key=identity_key, identity=identity,
                                  time_key=time_key, bid_key=bid_key, ask_key=ask_key)
            books.append((stamp,bid,ask))
            facts.update({f'{side}_price_time_ms':stamp, f'{side}_bid':str(bid), f'{side}_ask':str(ask)})
        except (ValueError, ArithmeticError) as exc:
            issues.append(str(exc) if isinstance(exc, ValueError) else 'invalid_quote')
    if has_receipts:
        result.update(facts)
    if issues:
        return result|dict(reason=issues[0])
    (source_at,sb,sa),(target_at,tb,ta) = books
    timestamps = (source_at,target_at)
    try:
        if has_receipts:
            if any(type(receipt) is not int or not 0 <= receipt <= observed_at_ms for receipt in receipts):
                raise ValueError('quote_receive_time_missing_or_invalid')
            if any(not 0 <= receipt-stamp <= max_age_ms for receipt,stamp in zip(receipts,timestamps)):
                raise ValueError('future_or_stale_quote')
        if any(not 0<=observed_at_ms-t<=max_age_ms for t in timestamps):
            raise ValueError('future_or_stale_quote')
        skew=abs(timestamps[0]-timestamps[1])
        if skew>max_skew_ms:
            raise ValueError('quote_time_skew')
        if any(not math.isfinite(float(v)) for v in (((tb+ta)/(sb+sa)-1)*10000,
                (tb/sa-1)*10000,(ta/sb-1)*10000)):
            raise ValueError('nonfinite_quote_comparison')
        return result|facts|dict(comparable=True,reason=None,quote_skew_ms=skew,
            synchronous_basis_bps=str(((tb+ta)/(sb+sa)-1)*10000),
            cross_spread_lower_bps=str((tb/sa-1)*10000),cross_spread_upper_bps=str((ta/sb-1)*10000),
            limitation='bounded_time_skew_public_quotes_not_actual_fill_slippage')
    except (TypeError,ValueError,ArithmeticError) as exc:
        reason=str(exc) if isinstance(exc,ValueError) else 'invalid_quote'
        return result|dict(reason=reason)


def compare_level_paths(levels,source_bars,target_bars,*,available_at_ms,expires_at_ms,observed_at_ms):
    """Count paired full hourly ranges; partial boundaries and absent paths are unknown."""
    hour=3_600_000
    result=dict(scope='closed_ohlc_level_range_contains_not_order_execution',paired_hours=0,
        unknown_hours=None,partial_boundary_hours=None,levels={})
    if any(type(v) is not int or v<0 for v in (available_at_ms,expires_at_ms,observed_at_ms)):
        return result
    if expires_at_ms<=available_at_ms or expires_at_ms-available_at_ms>24*hour:
        return result
    first=(available_at_ms+hour-1)//hour*hour
    end=min(expires_at_ms,observed_at_ms)//hour*hour
    slots=list(range(first,end,hour))
    def index(rows):
        seen,conflicts={},set()
        for row in rows:
            try:
                stamp=row['ts_open']
                if (type(stamp) is not int or stamp not in slots or row.get('closed') is not True
                        or row.get('duration_ms')!=hour or not stamp+hour<=row['observed_at_ms']<=observed_at_ms):
                    continue
                high,low=(Decimal(str(row[k])) for k in ('high','low'))
                if not (high.is_finite() and low.is_finite() and 0<low<=high):
                    conflicts.add(stamp)
                elif stamp in seen and seen[stamp]!=(high,low):
                    conflicts.add(stamp)
                else:
                    seen[stamp]=(high,low)
            except (KeyError,TypeError,ValueError,ArithmeticError):
                continue
        return {k:v for k,v in seen.items() if k not in conflicts}
    source,target=index(source_bars),index(target_bars)
    paired=source.keys()&target.keys()
    boundaries={stamp//hour for stamp in (available_at_ms,expires_at_ms) if stamp%hour}
    result.update(paired_hours=len(paired),unknown_hours=len(slots)-len(paired),
        partial_boundary_hours=len(boundaries),
        pending_hours=max(0,(expires_at_ms//hour-max(first,end)//hour)))
    for key,value in levels.items():
        try:
            price=Decimal(str(value))
            if not price.is_finite() or price<=0:
                continue
        except (ValueError,ArithmeticError):
            continue
        counts=dict(both=0,source_only=0,target_only=0,neither=0)
        for stamp in paired:
            sh,sl=source[stamp]
            th,tl=target[stamp]
            s,t=sl<=price<=sh,tl<=price<=th
            counts['both' if s and t else 'source_only' if s else 'target_only' if t else 'neither']+=1
        result['levels'][key]=counts|dict(source_only_rate=counts['source_only']/len(paired) if paired else None,
            target_only_rate=counts['target_only']/len(paired) if paired else None)
    return result


def compare_execution_reference(reference, quote, *, observed_at_ms):
    bid, ask = Decimal(quote['bidPx']), Decimal(quote['askPx'])
    timestamp = int(quote['ts'])
    if not bid.is_finite() or not ask.is_finite() or not 0 < bid <= ask:
        raise ValueError('invalid_comparison_quote')
    mid = (bid+ask)/2
    return dict(protocol='source_close_target_book_v1', source_price=str(reference.price),
        source_price_time_ms=reference.price_time_ms, source_observed_at_ms=reference.observed_at_ms,
        source_price_time_kind='bar_interval_end', target_observed_at_ms=observed_at_ms,
        target_bid=str(bid), target_ask=str(ask), target_price_time_ms=timestamp,
        time_gap_ms=timestamp-reference.price_time_ms,
        reference_deviation_bps=str((mid/reference.price-1)*10000),
        synchronous_basis_bps=None, comparable=False,
        limitation='closed_bar_price_and_later_book_mid_are_different_observations')

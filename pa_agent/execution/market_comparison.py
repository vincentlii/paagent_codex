"""Asynchronous close-to-book comparison; never mislabeled as synchronous basis."""
from decimal import Decimal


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

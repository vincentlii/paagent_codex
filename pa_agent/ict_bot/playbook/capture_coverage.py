"""Audit actual first-observation clocks in the public archive."""

import hashlib
import json
import sqlite3
from bisect import bisect_right
from contextlib import closing
from datetime import datetime
from itertools import pairwise
from pathlib import Path

from .playbook_market import MINUTE, NY, XYZ, Bar
from .pricing_session import calendar_day_modes, nonexternal_xyz_mode
from .runner import canonical, digest


def coverage(archive, calendar, start, end, *, checked, max_delay_ms):
    if (
        any(type(value) is not int for value in (start, end, checked, max_delay_ms))
        or start % MINUTE
        or end % MINUTE
        or not 0 <= start < end <= min(checked, start + 31 * 1440 * MINUTE)
        or not 0 < max_delay_ms <= 10 * MINUTE
    ):
        raise ValueError(
            "coverage needs a closed, minute-aligned interval of at most 31 days and an explicit delay limit"
        )
    if not calendar["source"].strip() or not calendar["verified_at"].strip():
        raise ValueError("verified calendar identity is required")
    days = calendar["days"]
    day_modes = calendar_day_modes(calendar) if "holiday_dates" in calendar else None
    spans = sorted(span for day in days.values() if day is not None for span in day["sessions"])
    if any(type(a) is not int or type(b) is not int or a >= b for a, b in spans) or any(
        a[1] > b[0] for a, b in pairwise(spans)
    ):
        raise ValueError("coverage calendar intervals overlap or are invalid")
    starts = [span[0] for span in spans]
    observed = {}
    source = hashlib.sha256()
    archive = Path(archive).resolve()
    with closing(sqlite3.connect(archive.as_uri() + "?mode=ro", uri=True)) as db:
        for identity, payload in db.execute(
            "SELECT id,payload FROM bars WHERE json_extract(payload,'$.start') >= ? "
            "AND json_extract(payload,'$.end') <= ? "
            "AND json_extract(payload,'$.end')-json_extract(payload,'$.start') = ? ORDER BY id",
            (start, end, MINUTE),
        ):
            bar = Bar(**json.loads(payload))
            key = bar.market, bar.start
            if (
                identity != bar.id
                or bar.market not in XYZ
                or bar.contract != bar.market
                or key in observed
                or bar.known > checked
            ):
                raise ValueError("archive contains conflicting public source, identity or clocks")
            observed[key] = bar.known
            source.update(canonical([identity, payload]).encode() + b"\n")
    windows = []
    totals = {}
    for market in XYZ:
        counts = {}
        for stamp in range(start, end, MINUTE):
            day = datetime.fromtimestamp(stamp / 1000, NY).date().isoformat()
            i = bisect_right(starts, stamp) - 1
            if day not in days:
                basis = "unknown_calendar" if day_modes is None else "calendar_unverified"
            elif i >= 0 and stamp + MINUTE <= spans[i][1]:
                basis = "external"
            elif day_modes is not None:
                basis = nonexternal_xyz_mode(stamp, day_modes)
            else:
                basis = "outside_external"
            known = observed.get((market, stamp))
            if known is None:
                state = "missing"
            elif known - stamp - MINUTE > max_delay_ms:
                state = "late"
            else:
                state = "on_time"
            key = basis + ":" + state
            counts[key] = counts.get(key, 0) + 1
            if windows and (
                windows[-1]["market"],
                windows[-1]["basis"],
                windows[-1]["state"],
                windows[-1]["end"],
            ) == (market, basis, state, stamp):
                windows[-1]["end"] = stamp + MINUTE
            else:
                windows.append(
                    {
                        "market": market,
                        "basis": basis,
                        "state": state,
                        "start": stamp,
                        "end": stamp + MINUTE,
                    }
                )
        totals[market] = counts
    return {
        "protocol": "ict_public_archive_coverage_v1"
        if day_modes is None
        else "ict_public_archive_coverage_v2",
        "calendar_sha256": digest(calendar),
        "observed_rows_sha256": source.hexdigest(),
        "start": start,
        "end": end,
        "checked": checked,
        "max_delay_ms": max_delay_ms,
        "totals": totals,
        "windows": windows,
    }

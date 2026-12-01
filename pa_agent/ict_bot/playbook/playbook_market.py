"""Causal input and neutral market facts for the independent ICT playbook."""

from bisect import bisect_left
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from itertools import pairwise
from zoneinfo import ZoneInfo

MINUTE = 60_000
NATIVE = {
    "1m": MINUTE,
    "15m": 15 * MINUTE,
    "1h": 60 * MINUTE,
    "4h": 240 * MINUTE,
    "1d": 1440 * MINUTE,
}
NATIVE_BACKFILL_INTERVALS = ("15m", "1h")
PUBLIC_CANDLE_LIMIT = 5000
NY = ZoneInfo("America/New_York")
XYZ = ("xyz:XYZ100", "xyz:SP500")


@dataclass(frozen=True)
class Bar:
    market: str
    start: int
    end: int
    known: int
    o: Decimal
    h: Decimal
    l: Decimal  # noqa: E741 -- OHLC field name
    c: Decimal
    contract: str
    volume: Decimal | None = None

    def __post_init__(self):
        if (
            any(type(t) is not int for t in (self.start, self.end, self.known))
            or not 0 <= self.start < self.end <= self.known
            or self.start % MINUTE
            or self.end % MINUTE
            or not self.market
            or not self.contract
        ):
            raise ValueError("invalid bar identity or clock")
        for name in ("o", "h", "l", "c"):
            value = getattr(self, name)
            if isinstance(value, (float, bool)):
                raise TypeError("prices require decimal strings or exact integers")
            price = Decimal(value)
            if not price.is_finite() or price <= 0:
                raise ValueError("invalid price")
            object.__setattr__(self, name, price)
        if not self.l <= min(self.o, self.c) <= max(self.o, self.c) <= self.h:
            raise ValueError("invalid OHLC")
        if self.volume is not None:
            if isinstance(self.volume, (float, bool)):
                raise TypeError("volume requires an exact decimal")
            volume = Decimal(self.volume)
            if not volume.is_finite() or volume < 0:
                raise ValueError("invalid volume")
            object.__setattr__(self, "volume", volume)

    @property
    def id(self):
        return f"{self.market}/{self.contract}/{self.start}/{self.end}"

    def to_record(self):
        """Project the immutable scalar fields used in market evidence."""
        return {
            "market": self.market,
            "start": self.start,
            "end": self.end,
            "known": self.known,
            "o": self.o,
            "h": self.h,
            "l": self.l,
            "c": self.c,
            "contract": self.contract,
            "volume": self.volume,
        }


def complete_window(bars, start, end, asof):
    """Strictly contiguous 1m window. Calendar closures must be separate windows."""
    rows = sorted(
        (b for b in bars if start <= b.start < end and b.known <= asof),
        key=lambda b: b.start,
    )
    if (
        end <= start
        or end > asof
        or (end - start) % MINUTE
        or len(rows) != (end - start) // MINUTE
        or len({(b.market, b.contract) for b in rows}) != 1
        or any(
            b.start != start + i * MINUTE or b.end != b.start + MINUTE for i, b in enumerate(rows)
        )
    ):
        return None
    first, last = rows[0], rows[-1]
    return Bar(
        first.market,
        start,
        end,
        max(b.known for b in rows),
        first.o,
        max(b.h for b in rows),
        min(b.l for b in rows),
        last.c,
        first.contract,
        sum((row.volume for row in rows), Decimal(0))
        if all(row.volume is not None for row in rows)
        else None,
    )


def aggregate(bars, minutes, asof):
    if minutes not in (5, 15, 30, 60):
        raise ValueError("unsupported fixed aggregation")
    size = minutes * MINUTE
    groups = {}
    for b in bars:
        key = b.start // size * size
        groups.setdefault(key, []).append(b)
    return tuple(
        row
        for start, group in sorted(groups.items())
        if (row := complete_window(group, start, start + size, asof)) is not None
    )


def ny_at(day, hour, minute=0):
    local = datetime.combine(day, time(hour, minute), NY)
    if local.astimezone(UTC).astimezone(NY).replace(tzinfo=None) != local.replace(tzinfo=None):
        return None
    return int(local.timestamp() * 1000)


def calendar_known(start, end, days):
    """A missing local date cannot stand in for a verified market closure."""
    if days is None or start >= end:
        return True
    first = datetime.fromtimestamp(start / 1000, NY).date()
    last = datetime.fromtimestamp((end - 1) / 1000, NY).date()
    return all(
        (first + timedelta(days=offset)).isoformat() in days
        for offset in range((last - first).days + 1)
    )


def external_window(bars, start, end, asof, sessions, *, calendar_days=None):
    """Aggregate only declared external minutes, requiring every included segment."""
    if (
        start is None
        or end is None
        or not start < end <= asof
        or not calendar_known(start, end, calendar_days)
    ):
        return None
    segments = [(max(start, a), min(end, b)) for a, b in sessions if a < end and b > start]
    if not segments:
        return None
    parts = [complete_window(bars, a, b, asof) for a, b in segments]
    if any(part is None for part in parts) or len({part.contract for part in parts}) != 1:
        return None
    first, last = parts[0], parts[-1]
    return Bar(
        first.market,
        start,
        end,
        # A declared interval cannot be known complete before its own end,
        # even when its last external trading minute precedes a closure tail.
        max(end, max(part.known for part in parts)),
        first.o,
        max(part.h for part in parts),
        min(part.l for part in parts),
        last.c,
        first.contract,
        sum((part.volume for part in parts), Decimal(0))
        if all(part.volume is not None for part in parts)
        else None,
    )


def ny_four_hour_windows(day):
    previous = day - timedelta(days=1)
    boundaries = [
        ny_at(previous, 18),
        ny_at(previous, 22),
        *(ny_at(day, hour) for hour in (2, 6, 10, 14, 17)),
    ]
    return tuple(pairwise(boundaries))


def ny_background(
    bars,
    asof,
    sessions,
    *,
    daily_limit=20,
    include_evening=False,
    four_hour_limit=32,
    calendar_days=None,
):
    """NY 18:00 anchored 4h and civil/Globex days on external-only source minutes."""
    day = datetime.fromtimestamp(asof / 1000, NY).date()
    result = {"4h": [], "civil_day": [], "globex_day": []}
    ordered = sorted(bars, key=lambda bar: bar.start)
    starts = [bar.start for bar in ordered]
    first = datetime.fromtimestamp((starts[0] if starts else asof) / 1000, NY).date()
    first = max(first - timedelta(days=1), day - timedelta(days=35))
    for offset in range((day - first).days + 1 + int(include_evening)):
        date = first + timedelta(days=offset)
        previous = date - timedelta(days=1)
        windows = {
            "4h": ny_four_hour_windows(date),
            "civil_day": [(ny_at(date, 0), ny_at(date + timedelta(days=1), 0))],
            "globex_day": [(ny_at(previous, 18), ny_at(date, 17))],
        }
        for kind, spans in windows.items():
            for start, end in spans:
                if start is None or end is None or end > asof:
                    continue
                window = ordered[bisect_left(starts, start) : bisect_left(starts, end)]
                row = external_window(
                    window, start, end, asof, sessions, calendar_days=calendar_days
                )
                if row is not None:
                    result[kind].append(row)
    return {
        kind: tuple(rows[-(four_hour_limit if kind == "4h" else daily_limit) :])
        for kind, rows in result.items()
    }


def window_coverage(bars, start, end, asof, sessions, *, calendar_days=None):
    finish = min(end, asof // MINUTE * MINUTE)
    expected = sum(
        max(0, min(finish, b) - max(start, a)) // MINUTE
        for a, b in sessions
        if a < finish and b > start
    )
    selected = [b for b in bars if start <= b.start and b.end <= finish]
    count = len({b.start for b in selected})
    status = "complete" if expected and count == expected else "missing"
    if end > asof:
        status = "in_progress" if count else "not_observed"
    if count != len(selected) or len({b.contract for b in selected}) > 1:
        status = "conflicting_or_roll"
    if not calendar_known(start, finish, calendar_days):
        status = "calendar_unverified"
        expected = None
    return {
        "status": status,
        "expected_external_minutes": expected,
        "observed_minutes": count,
        "missing_minutes": max(0, expected - count) if expected is not None else None,
        "contracts": len({b.contract for b in selected}),
    }


def ny_windows(day):
    """Teaching clock only. Venue calendar is supplied independently."""
    previous = day - timedelta(days=1)

    at = ny_at

    asia = (at(previous, 18), at(day, 2, 30))
    periods = {
        "asia": asia,
        "london": (asia[1], at(day, 7)),
        "am": (at(day, 7), at(day, 11, 30)),
        "pm": (at(day, 11, 30), at(day, 16)),
        "prior_civil_day": (at(previous, 0), at(day, 0)),
        "prior_globex_day": (at(previous - timedelta(days=1), 18), at(previous, 17)),
    }
    for name in ("london", "am", "pm"):
        start, _ = periods[name]
        if start is None:
            continue
        for i in range(3):
            offset = start + i * 90 * MINUTE
            periods[f"{name}{i + 1}"] = (offset, offset + 90 * MINUTE)
            for j in range(3):
                sub = offset + j * 30 * MINUTE
                periods[f"{name}{i + 1}.{j + 1}"] = (sub, sub + 30 * MINUTE)
    macros = (
        ("macro_london1", 2, 45, 3, 15),
        ("macro_london2", 3, 45, 4, 15),
        ("macro_am1", 9, 45, 10, 15),
        ("macro_am2_a", 10, 15, 10, 45),
        ("macro_am2_b", 10, 45, 11, 15),
        ("macro_pm1", 13, 45, 14, 15),
        ("macro_pm2", 14, 45, 15, 15),
    )
    for name, hour, minute, end_hour, end_minute in macros:
        periods[name] = (at(day, hour, minute), at(day, end_hour, end_minute))
    monday = day - timedelta(days=day.weekday())
    periods["prior_week"] = (at(monday - timedelta(days=8), 18), at(monday - timedelta(days=3), 17))
    return {
        key: (start, end)
        for key, (start, end) in periods.items()
        if start is not None and end is not None
    }


def geometry(bars, asof, k=2, *, scheduled_adjacent=None):
    """Three-bar gaps and confirmed local extrema with explicit dependencies."""
    rows = sorted((b for b in bars if b.known <= asof), key=lambda b: b.start)
    if type(k) is not int or not 1 <= k <= 5:
        raise ValueError("pivot confirmation parameter is outside its supported range")

    def adjacent(left, right):
        if scheduled_adjacent is not None:
            return scheduled_adjacent(left, right)
        return left.end == right.start

    seeds = []
    for i in range(2, len(rows)):
        a, _, c = rows[i - 2 : i + 1]
        if a.h < c.l:
            seeds.append(("gap_up", a.h, c.l, i, rows[i - 2 : i + 1], c.end, 0))
        if c.h < a.l:
            seeds.append(("gap_down", c.h, a.l, i, rows[i - 2 : i + 1], c.end, 0))
    for i in range(k, len(rows) - k):
        center = rows[i]
        left, right = rows[i - k : i], rows[i + 1 : i + k + 1]
        if all(center.h > row.h for row in left) and all(center.h >= row.h for row in right):
            seeds.append(
                ("local_high", center.h, center.h, i + k, rows[i - k : i + k + 1], center.end, k)
            )
        if all(center.l < row.l for row in left) and all(center.l <= row.l for row in right):
            seeds.append(
                ("local_low", center.l, center.l, i + k, rows[i - k : i + k + 1], center.end, k)
            )
    for kind, low, high, index, source, formed, parameter in sorted(
        seeds, key=lambda seed: (seed[3], seed[0])
    ):
        last = rows[index]
        if (
            len({(row.market, row.contract) for row in source}) != 1
            or (scheduled_adjacent is None and len({row.end - row.start for row in source}) != 1)
            or any(not adjacent(a, b) for a, b in pairwise(source))
        ):
            continue
        following = []
        previous = last
        for later in rows[index + 1 :]:
            if (
                not adjacent(previous, later)
                or later.contract != last.contract
                or later.market != last.market
            ):
                break
            following.append(later)
            previous = later
        upward = kind in ("gap_up", "local_low")
        touch = next((r for r in following if r.l <= high and r.h >= low), None)
        breached = next((r for r in following if (r.l < low if upward else r.h > high)), None)
        closed = next((r for r in following if (r.c < low if upward else r.c > high)), None)
        midpoint = (low + high) / 2
        middle = next((r for r in following if r.l <= midpoint <= r.h), None)
        dominance = {}
        if parameter:
            center_index = index - parameter
            center = rows[center_index]
            field = "h" if kind == "local_high" else "l"
            sign = 1 if field == "h" else -1
            for side, neighbors in (
                ("left", reversed(rows[:center_index])),
                ("right", iter(rows[center_index + 1 :])),
            ):
                previous_bar = center
                count = 0
                for neighbor in neighbors:
                    contiguous = (
                        adjacent(neighbor, previous_bar)
                        if side == "left"
                        else adjacent(previous_bar, neighbor)
                    )
                    difference = sign * (getattr(center, field) - getattr(neighbor, field))
                    if (
                        not contiguous
                        or neighbor.contract != center.contract
                        or difference < 0
                        or (side == "left" and difference == 0)
                    ):
                        break
                    count += 1
                    previous_bar = neighbor
                dominance["dominated_" + side] = count
        yield {
            "id": f"{'scheduled:' if scheduled_adjacent is not None else ''}{kind}:k{parameter}:{last.id}",
            "kind": kind,
            "k": parameter,
            "low": str(low),
            "high": str(high),
            "midpoint": str(midpoint),
            "formed": formed,
            "confirmed": last.end,
            "known": max(r.known for r in source),
            "bars": [r.id for r in source],
            "first_overlap": touch.id if touch else None,
            "first_midpoint": middle.id if middle else None,
            "first_beyond": breached.id if breached else None,
            "first_close_beyond": closed.id if closed else None,
            "through": previous.end,
            "observed_at": max(r.known for r in (*source, *following)),
            **dominance,
        }


def candle_snapshot(payload, market, requested_at, received_at, interval="1m"):
    """Keep only intervals already ended when this particular request began."""
    if market not in XYZ or received_at < requested_at:
        raise ValueError("invalid XYZ response identity")
    rows = []
    for row in payload:
        start, end = row["t"], row["T"] + 1
        if row["s"] != market or row["i"] != interval or end - start != NATIVE[interval]:
            raise ValueError("unexpected XYZ candle response")
        if end <= requested_at:
            rows.append(
                Bar(
                    market,
                    start,
                    end,
                    received_at,
                    row["o"],
                    row["h"],
                    row["l"],
                    row["c"],
                    market,
                    row.get("v"),
                )
            )
    return rows

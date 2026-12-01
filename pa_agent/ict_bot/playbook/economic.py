"""Official economic schedules with observed-time revisions and explicit coverage."""

import argparse
import hashlib
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from pathlib import Path

import httpx

from .playbook_market import MINUTE, NY, ny_at
from .runner import canonical, clock, digest

MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
URLS = {
    "bls": "https://www.bls.gov/schedule/news_release/bls.ics",
    "bea": "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics",
}
REQUIRED = {
    "bls": {"CPI", "PPI", "NFP"},
    "bea": {"GDP", "PCE"},
    "fed": {"FOMC", "FOMC_MINUTES", "FOMC_PRESS_CONFERENCE"},
}
MAX_AGE = 2 * 60 * MINUTE
ISSUER_POLICY = "issuer_only_v1"
RELAY_POLICY = "issuer_or_nyfed_v1"


def source_policy(value):
    if value is None:
        return ISSUER_POLICY
    if value not in (ISSUER_POLICY, RELAY_POLICY):
        raise ValueError("unknown economic source policy")
    return value


def month_span(year, month):
    first = date(year, month, 1)
    following = date(year + int(month == 12), month % 12 + 1, 1)
    return ny_at(first, 0), ny_at(following, 0)


def local_stamp(year, month, day, hour, minute):
    instant = datetime(year, month, day, hour, minute, tzinfo=NY)
    wall = instant.replace(tzinfo=None)
    if (
        instant.astimezone(UTC).astimezone(NY).replace(tzinfo=None) != wall
        or instant.utcoffset() != wall.replace(tzinfo=NY, fold=1).utcoffset()
    ):
        raise ValueError("economic event has an ambiguous or nonexistent New York clock")
    return int(instant.timestamp() * 1000)


def event_kind(source, title):
    text = " ".join(title.casefold().split())
    if source == "bls":
        for name, kind in (
            ("consumer price index", "CPI"),
            ("producer price index", "PPI"),
            ("employment situation", "NFP"),
        ):
            if text.startswith(name):
                return kind
    if source == "bea":
        if text.startswith("personal income and outlays"):
            return "PCE"
        if text.startswith(("gross domestic product", "gdp (")) and not any(
            part in text for part in ("by county", "by industry")
        ):
            return "GDP"
    return None


def ics_events(raw, source, year, month):
    if source not in URLS or "BEGIN:VCALENDAR" not in raw or "END:VCALENDAR" not in raw:
        raise ValueError("official calendar envelope is missing")
    lines = []
    for line in raw.splitlines():
        if line.startswith((" ", "\t")) and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    current = None
    timezone = None
    candidates = {}
    start, end = month_span(year, month)
    for line in lines:
        if line.startswith("X-WR-TIMEZONE:"):
            timezone = line.split(":", 1)[1]
        if line == "BEGIN:VEVENT":
            if current is not None:
                raise ValueError("nested calendar events")
            current = {}
        elif line == "END:VEVENT":
            if current is None:
                raise ValueError("calendar event has no opening marker")
            title = current.get("SUMMARY", ("", ""))[1].replace("\\,", ",").replace("\\n", " ")
            kind = event_kind(source, title)
            if kind is not None:
                if "RRULE" in current or "RDATE" in current or "RECURRENCE-ID" in current:
                    raise ValueError("recurring economic events require explicit dated occurrences")
                params, value = current["DTSTART"]
                if value.endswith("Z"):
                    stamp = int(
                        datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC).timestamp()
                        * 1000
                    )
                else:
                    tz = re.search(r"(?:^|;)TZID=([^;]+)", params)
                    if (tz.group(1) if tz else timezone) not in ("America/New_York", "US/Eastern"):
                        raise ValueError("economic calendar omits its local timezone")
                    parsed = datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=NY)
                    stamp = local_stamp(
                        parsed.year, parsed.month, parsed.day, parsed.hour, parsed.minute
                    )
                uid = current["UID"][1]
                sequence = int(current.get("SEQUENCE", ("", "0"))[1])
                node = {
                    "uid": uid,
                    "kind": kind,
                    "scheduled": stamp,
                    "cancelled": current.get("STATUS", ("", ""))[1] == "CANCELLED",
                }
                previous = candidates.get(uid)
                if previous is not None and previous[0] == sequence and previous[1] != node:
                    raise ValueError("conflicting calendar events share one sequence")
                if previous is None or sequence > previous[0]:
                    candidates[uid] = (sequence, node)
            current = None
        elif current is not None and ":" in line:
            name, value = line.split(":", 1)
            key = name.split(";", 1)[0]
            if key in current:
                raise ValueError("duplicate calendar property")
            current[key] = (name, value)
    nodes = [node for _, node in candidates.values() if start <= node["scheduled"] < end]
    present = {node["kind"] for node in nodes}
    if current is not None or not REQUIRED[source] <= present:
        raise ValueError("economic month coverage is incomplete")
    return nodes


class FedPanels(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.panel = None
        self.column = None
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if tag != "div":
            return
        self.depth += 1
        classes = dict(attrs).get("class", "").split()
        if "panel-body" in classes:
            self.panel = (self.depth, {})
        elif self.panel and any(name in classes for name in ("col-xs-2", "col-xs-7", "col-xs-3")):
            name = next(name for name in ("col-xs-2", "col-xs-7", "col-xs-3") if name in classes)
            self.column = (self.depth, name)
            self.panel[1][name] = []

    def handle_endtag(self, tag):
        if tag != "div":
            return
        if self.column and self.column[0] == self.depth:
            self.column = None
        if self.panel and self.panel[0] == self.depth:
            self.rows.append(
                {name: " ".join(" ".join(values).split()) for name, values in self.panel[1].items()}
            )
            self.panel = None
        self.depth -= 1

    def handle_data(self, text):
        if self.panel and self.column:
            self.panel[1][self.column[1]].append(text)


def fed_events(raw, year, month):
    if f"Calendar: {MONTHS[month - 1]} {year}" not in raw or "cal-nojs" not in raw:
        raise ValueError("Fed monthly calendar identity is missing")
    parser = FedPanels()
    parser.feed(raw)
    events = []
    for row in parser.rows:
        title = row.get("col-xs-7", "")
        match = re.match(r"^FOMC (Minutes|Press Conference|Meeting)\b", title)
        if match is None:
            if title.startswith("FOMC "):
                raise ValueError("unrecognized FOMC calendar item requires source review")
            continue
        kind = {
            "Minutes": "FOMC_MINUTES",
            "Press Conference": "FOMC_PRESS_CONFERENCE",
            "Meeting": "FOMC",
        }[match[1]]
        when = re.fullmatch(r"(\d{1,2}):(\d{2})\s*([ap])\.m\.", row.get("col-xs-2", ""))
        day = row.get("col-xs-3", "")
        if when is None or not day.isdigit():
            raise ValueError("Fed event lacks an explicit single-day release clock")
        hour = int(when[1]) % 12 + 12 * (when[3] == "p")
        stamp = local_stamp(year, month, int(day), hour, int(when[2]))
        events.append({"uid": f"{kind}:{year}-{month}-{day}", "kind": kind, "scheduled": stamp})
    if not events:
        raise ValueError("Fed calendar did not establish FOMC coverage")
    return events


def fetch(url):
    with (
        httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client,
        client.stream("GET", url) as response,
    ):
        response.raise_for_status()
        raw = bytearray()
        for chunk in response.iter_bytes():
            raw.extend(chunk)
            if len(raw) > 2_000_000:
                raise ValueError("official economic schedule is too large")
    return bytes(raw).decode("utf-8-sig")


class EconomicStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS observations(source TEXT NOT NULL,month TEXT NOT NULL,known INTEGER NOT NULL,body TEXT NOT NULL,PRIMARY KEY(source,month,known))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS failures(source TEXT NOT NULL,known INTEGER NOT NULL,reason TEXT NOT NULL)"
            )

    def record(
        self,
        source,
        year,
        month,
        events,
        *,
        known,
        url,
        raw_sha256,
        method="official_download",
        review_note=None,
    ):
        if (
            source not in REQUIRED
            or type(known) is not int
            or known < 0
            or method
            not in ("official_download", "official_relay_download", "reviewed_fact_capture")
            or (
                method in ("official_download", "official_relay_download")
                and not re.fullmatch(r"[0-9a-f]{64}", raw_sha256 or "")
            )
            or (method == "reviewed_fact_capture" and raw_sha256 is not None)
            or (
                method == "reviewed_fact_capture"
                and (not isinstance(review_note, str) or not review_note.strip())
            )
        ):
            raise ValueError("invalid economic source observation")
        official = (
            f"https://www.federalreserve.gov/newsevents/{year}-{MONTHS[month - 1].lower()}.htm"
            if source == "fed"
            else URLS[source]
        )
        if method == "official_relay_download":
            from .nyfed_calendar import nyfed_url

            if source != "bls" or url != nyfed_url(year, month):
                raise ValueError("economic relay URL differs from its dated official source")
            official = url
        if url not in (
            official,
            f"https://www.bls.gov/schedule/{year}/{month:02}_sched_list.htm"
            if source == "bls"
            else official,
        ):
            raise ValueError("economic source URL is not an approved official endpoint")
        start, end = month_span(year, month)
        seen = {}
        for event in events:
            if (
                set(event) - {"uid", "kind", "scheduled", "cancelled"}
                or not isinstance(event["uid"], str)
                or not event["uid"].strip()
                or ("cancelled" in event and type(event["cancelled"]) is not bool)
                or event["kind"] not in REQUIRED[source]
                or type(event["scheduled"]) is not int
                or not start <= event["scheduled"] < end
            ):
                raise ValueError("economic event exceeds declared coverage")
            if event["uid"] in seen and seen[event["uid"]] != event:
                raise ValueError("economic event UID is ambiguous")
            seen[event["uid"]] = event
        if not seen or (
            source in URLS and not REQUIRED[source] <= {row["kind"] for row in seen.values()}
        ):
            raise ValueError("economic source has not established family coverage")
        label = f"{year:04}-{month:02}"
        body = {
            "events": sorted(seen.values(), key=lambda row: (row["scheduled"], row["uid"])),
            "start": start,
            "end": end,
            "known": known,
            "expires": known + MAX_AGE,
            "url": url,
            "source_text_sha256": raw_sha256,
            "facts_sha256": digest(events),
            "method": method,
            "review_note": review_note,
        }
        encoded = canonical(body)
        with closing(sqlite3.connect(self.path)) as db, db:
            previous = db.execute(
                "SELECT body FROM observations WHERE source=? AND month=? AND known=?",
                (source, label, known),
            ).fetchone()
            if previous and previous[0] != encoded:
                raise ValueError("economic observation cannot be rewritten")
            db.execute(
                "INSERT OR IGNORE INTO observations VALUES (?,?,?,?)",
                (source, label, known, encoded),
            )

    def refresh(self, year, month, *, get=fetch, now=clock, policy=None):
        policy = source_policy(policy)
        result = {}
        for source in REQUIRED:
            url = URLS.get(
                source,
                f"https://www.federalreserve.gov/newsevents/{year}-{MONTHS[month - 1].lower()}.htm",
            )
            try:
                method = "official_download"
                try:
                    raw = get(url)
                except (OSError, httpx.HTTPError) as exc:
                    if source != "bls" or policy != RELAY_POLICY:
                        raise
                    from .nyfed_calendar import nyfed_events, nyfed_url

                    reason = (
                        f"http_{exc.response.status_code}"
                        if isinstance(exc, httpx.HTTPStatusError)
                        else "source_unavailable"
                    )
                    with closing(sqlite3.connect(self.path)) as db, db:
                        db.execute("INSERT INTO failures VALUES (?,?,?)", (source, now(), reason))
                    url = nyfed_url(year, month)
                    raw = get(url)
                    method = "official_relay_download"
                events = (
                    nyfed_events(raw, year, month)
                    if method == "official_relay_download"
                    else fed_events(raw, year, month)
                    if source == "fed"
                    else ics_events(raw, source, year, month)
                )
                self.record(
                    source,
                    year,
                    month,
                    events,
                    known=now(),
                    url=url,
                    raw_sha256=hashlib.sha256(raw.encode()).hexdigest(),
                    method=method,
                )
                result[source] = (
                    "updated_official_relay" if method == "official_relay_download" else "updated"
                )
            except (OSError, httpx.HTTPError, ValueError, KeyError) as exc:
                reason = (
                    f"http_{exc.response.status_code}"
                    if isinstance(exc, httpx.HTTPStatusError)
                    else "source_unavailable"
                )
                result[source] = reason
                with closing(sqlite3.connect(self.path)) as db, db:
                    db.execute("INSERT INTO failures VALUES (?,?,?)", (source, now(), reason))
        return result

    def import_reviewed(self, path, *, now=clock):
        """A reviewed capture keeps its original observation age on every import."""
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        if (
            set(value)
            != {"source", "year", "month", "observed_at", "url", "events", "evidence_note"}
            or type(value["observed_at"]) is not int
            or not 0 <= value["observed_at"] <= now()
            or not isinstance(value["evidence_note"], str)
            or not value["evidence_note"].strip()
        ):
            raise ValueError("reviewed calendar capture has no valid original observation")
        self.record(
            value["source"],
            value["year"],
            value["month"],
            value["events"],
            known=value["observed_at"],
            url=value["url"],
            raw_sha256=None,
            method="reviewed_fact_capture",
            review_note=value["evidence_note"],
        )

    def snapshot(self, day, *, asof, policy=None):
        chosen_policy = source_policy(policy)
        label = f"{day.year:04}-{day.month:02}"
        events = []
        observations = []
        missing = []
        expires = 0
        with closing(sqlite3.connect(self.path)) as db:
            for source in REQUIRED:
                row = db.execute(
                    "SELECT body FROM observations WHERE source=? AND month=? AND known<=? ORDER BY known DESC LIMIT 1",
                    (source, label, asof),
                ).fetchone()
                if row is None:
                    missing.append(source)
                    continue
                value = json.loads(row[0])
                observed = {
                    "source": source,
                    "sha256": digest(value),
                    "known": value["known"],
                    "method": value["method"],
                }
                if value["method"] == "official_relay_download":
                    observed.update(provider="nyfed", url=value["url"])
                    if chosen_policy != RELAY_POLICY:
                        missing.append(source)
                elif chosen_policy == RELAY_POLICY:
                    observed.update(provider=source, url=value["url"])
                observations.append(observed)
                expires = min(expires, value["expires"]) if expires else value["expires"]
                if asof >= value["expires"] and source not in missing:
                    missing.append(source)
                prior = [
                    (known, json.loads(body))
                    for known, body in db.execute(
                        "SELECT known,body FROM observations WHERE source=? AND month=? AND known<=? ORDER BY known",
                        (source, label, asof),
                    )
                ]
                active_history = (
                    [
                        (
                            known,
                            {
                                (event["kind"], event["scheduled"])
                                for event in body["events"]
                                if not event.get("cancelled")
                            },
                        )
                        for known, body in prior
                    ]
                    if chosen_policy == RELAY_POLICY
                    else None
                )
                for event in value["events"]:
                    if event.get("cancelled"):
                        continue
                    if active_history is None:
                        first = next(known for known, body in prior if event in body["events"])
                    else:
                        first = value["known"]
                        for known, announced in reversed(active_history):
                            if (event["kind"], event["scheduled"]) not in announced:
                                break
                            first = known
                    events.append(
                        {"kind": event["kind"], "scheduled": event["scheduled"], "known": first}
                    )
        return {
            "events": sorted(events, key=lambda row: (row["scheduled"], row["kind"])),
            "ready": not missing,
            "missing_sources": missing,
            "expires": expires,
            "sources": observations,
            "month": label,
            "start": month_span(day.year, day.month)[0],
            "end": month_span(day.year, day.month)[1],
        } | ({"policy": chosen_policy} if policy is not None else {})


def calendar_at(observations, at):
    return next((row["value"] for row in reversed(observations) if row["known"] <= at), None)


def entry_block(snapshot, at, active_from):
    """Only admission depends on freshness; existing protection has no calendar gate."""
    if (
        snapshot is None
        or not snapshot["ready"]
        or not snapshot["start"] <= at <= active_from < snapshot["end"]
        or active_from >= snapshot["expires"]
    ):
        return "economic_calendar_unavailable"
    if any(
        event["known"] <= at
        and min(abs(at - event["scheduled"]), abs(active_from - event["scheduled"])) <= 2 * MINUTE
        for event in snapshot["events"]
    ):
        return "scheduled_release_entry_window"
    return None


def validate_observations(rows, *, policy=None):
    chosen_policy = source_policy(policy)
    previous = -1
    for row in rows:
        known, value = row["known"], row["value"]
        if (
            type(known) is not int
            or known < 0
            or known <= previous
            or type(value["ready"]) is not bool
            or source_policy(value.get("policy")) != chosen_policy
            or any(type(value[key]) is not int for key in ("start", "end", "expires"))
            or not value["start"] < value["end"]
            or any(
                type(event["known"]) is not int
                or not 0 <= event["known"] <= known
                or type(event["scheduled"]) is not int
                or not value["start"] <= event["scheduled"] < value["end"]
                or event["kind"] not in set().union(*REQUIRED.values())
                for event in value["events"]
            )
            or any(
                type(source["known"]) is not int
                or not 0 <= source["known"] <= known
                or source["source"] not in REQUIRED
                for source in value["sources"]
            )
            or len({source["source"] for source in value["sources"]}) != len(value["sources"])
            or (
                value["ready"]
                and (
                    value["missing_sources"]
                    or {source["source"] for source in value["sources"]} != set(REQUIRED)
                    or value["expires"]
                    > min(source["known"] + MAX_AGE for source in value["sources"])
                    or (
                        chosen_policy != RELAY_POLICY
                        and any(
                            source.get("method") == "official_relay_download"
                            for source in value["sources"]
                        )
                    )
                )
            )
        ):
            raise ValueError("invalid observed economic calendar timeline")
        month = datetime.fromtimestamp(value["start"] / 1000, NY).date()
        for source in value["sources"]:
            validate_source_metadata(source, month.year, month.month, chosen_policy)
        previous = known


def validate_source_metadata(source, year, month, policy):
    method, provider, url = source.get("method"), source.get("provider"), source.get("url")
    if method is None and provider is None and url is None and policy == ISSUER_POLICY:
        return
    if method == "official_relay_download":
        from .nyfed_calendar import nyfed_url

        if (
            policy != RELAY_POLICY
            or source["source"] != "bls"
            or provider != "nyfed"
            or url != nyfed_url(year, month)
        ):
            raise ValueError("economic relay source metadata contradicts its policy")
        return
    if method not in ("official_download", "reviewed_fact_capture") or provider not in (
        None,
        source["source"],
    ):
        raise ValueError("economic source method and provider disagree")
    official = URLS.get(
        source["source"],
        f"https://www.federalreserve.gov/newsevents/{year}-{MONTHS[month - 1].lower()}.htm",
    )
    allowed = {official}
    if source["source"] == "bls":
        allowed.add(f"https://www.bls.gov/schedule/{year}/{month:02}_sched_list.htm")
    if (url is not None and url not in allowed) or (
        policy == RELAY_POLICY and (provider is None or url is None)
    ):
        raise ValueError("economic source URL is missing or contradicts its policy")


class EconomicFeed:
    """Public fetches run outside the position-management polling thread."""

    def __init__(self, path, *, now=clock, get=fetch, policy=None):
        source_policy(policy)
        self.policy = policy
        self.store, self.now, self.get = EconomicStore(path), now, get
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.next_refresh = 0
        self.month = None

    def poll(self):
        at = self.now()
        day = datetime.fromtimestamp(at / 1000, NY).date()
        if self.pending is not None and self.pending.done():
            completed = self.pending
            self.pending = None
            try:
                completed.result()
            except (OSError, sqlite3.Error, ValueError, KeyError):
                self.next_refresh = min(self.next_refresh, at + MINUTE)
                raise
        month = (day.year, day.month)
        if self.pending is None and (at >= self.next_refresh or month != self.month):
            self.month = month
            self.next_refresh = at + 15 * MINUTE
            self.pending = self.pool.submit(
                self.store.refresh, *month, get=self.get, now=self.now, policy=self.policy
            )
        return self.store.snapshot(day, asof=self.now(), policy=self.policy)

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--source-policy", choices=(ISSUER_POLICY, RELAY_POLICY))
    parser.add_argument(
        "--import-reviewed",
        type=Path,
        help="import an observed official-page fact capture without renewing its age",
    )
    args = parser.parse_args()
    store = EconomicStore(args.database)
    if args.import_reviewed:
        store.import_reviewed(args.import_reviewed)
    if args.refresh:
        print(canonical(store.refresh(args.day.year, args.day.month, policy=args.source_policy)))
    print(canonical(store.snapshot(args.day, asof=clock(), policy=args.source_policy)))


if __name__ == "__main__":
    main()

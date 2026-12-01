"""Build a local replay store from a frozen Databento volume-front export."""

import csv
import hashlib
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import asdict
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .playbook_market import MINUTE, Bar
from .playbook_paper import Contract
from .replay_source import CME, read_replay_store
from .runner import canonical

PROTOCOL = "ict_databento_volume_front_v1"
VERIFIED_PROTOCOL = "ict_databento_verified_front_v2"
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
OHLC = ("open", "high", "low", "close")
CSV_FIELDS = {"ts_event", "rtype", "publisher_id", "instrument_id", "volume", *OHLC}


class InputFile(Contract):
    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class CsvFile(InputFile):
    continuous_mapping: InputFile | None = None


class ContractWindow(Contract):
    d0: date
    d1: date
    s: str


class MarketExport(Contract):
    files: tuple[CsvFile, ...] = Field(min_length=1)
    contracts: dict[str, tuple[ContractWindow, ...]] | None = None
    raw_mapping: InputFile | None = None


class ExportPlan(Contract):
    protocol: Literal[PROTOCOL, VERIFIED_PROTOCOL]
    dataset: Literal["GLBX.MDP3"]
    data_schema: Literal["ohlcv-1m"] = Field(alias="schema")
    delay_ms: int = Field(strict=True, ge=0)
    timestamps: Literal["unix_ns", "iso8601"]
    prices: Literal["fixed_1e9", "decimal"]
    markets: dict[str, MarketExport]

    @model_validator(mode="after")
    def require_matching_evidence(self):
        for leg in self.markets.values():
            if self.protocol == VERIFIED_PROTOCOL:
                if (
                    leg.contracts is not None
                    or leg.raw_mapping is None
                    or any(source.continuous_mapping is None for source in leg.files)
                ):
                    raise ValueError("verified front needs both provider mappings for every file")
            elif (
                leg.contracts is None
                or leg.raw_mapping is not None
                or any(source.continuous_mapping is not None for source in leg.files)
            ):
                raise ValueError("original front protocol requires its explicit contract windows")
        return self


class ProviderMapping(BaseModel):
    stype_in: str
    stype_out: str
    status: int = Field(strict=True, ge=0, le=1)
    result: dict[str, tuple[ContractWindow, ...]]


def unsigned(raw):
    if not re.fullmatch(r"[0-9]+", raw or ""):
        raise ValueError("expected an unsigned integer")
    return int(raw)


def start_ms(raw, timestamps):
    if timestamps == "unix_ns":
        minutes, remainder = divmod(unsigned(raw), MINUTE * 1_000_000)
        if remainder:
            raise ValueError("timestamp is not at a minute boundary")
        return minutes * MINUTE
    if not re.fullmatch(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:00(?:\.0{1,9})?(?:Z|[+-]\d\d:\d\d)", raw):
        raise ValueError("timestamp must be an offset-qualified minute boundary")
    offset = datetime.fromisoformat(raw) - EPOCH
    return (offset.days * 86_400 + offset.seconds) * 1000


def validate_windows(values, *, valid_symbol):
    windows = sorted(values, key=lambda window: window.d0)
    if (
        not windows
        or any(window.d0 >= window.d1 or not valid_symbol(window.s) for window in windows)
        or any(a.d1 > b.d0 for a, b in pairwise(windows))
    ):
        raise ValueError("invalid or overlapping contract windows")
    return windows


def contract_windows(contracts, root):
    index = {}
    for raw_id, values in contracts.items():
        instrument = unsigned(raw_id)
        if instrument == 0 or instrument in index:
            raise ValueError("invalid or duplicate raw contract instrument")
        index[instrument] = validate_windows(
            values, valid_symbol=lambda symbol: re.fullmatch(root + r"[HMUZ][0-9]{1,4}", symbol)
        )
    return index


def member_path(base, source, suffix):
    path = (base / source.path).resolve()
    if not path.is_relative_to(base) or path.suffix.lower() != suffix:
        raise ValueError(f"source must be an uncompressed {suffix} inside its plan directory")
    return path


def load_mapping(base, source, stype_in, stype_out):
    path = member_path(base, source, ".json")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != source.sha256:
        raise ValueError(f"mapping file SHA256 differs: {path.name}")
    mapping = ProviderMapping.model_validate_json(raw)
    if (mapping.stype_in, mapping.stype_out) != (stype_in, stype_out):
        raise ValueError(f"wrong contract symbology direction: {path.name}")
    return mapping.result


def on_date(windows, day):
    return next((window.s for window in windows if window.d0 <= day < window.d1), None)


def rows(base, source, market, index, plan):
    path = member_path(base, source, ".csv")
    alias = market.removeprefix("CME:") + ".v.0"
    front = None
    if source.continuous_mapping is not None:
        mapping = load_mapping(base, source.continuous_mapping, "continuous", "instrument_id")
        front = validate_windows(mapping.get(alias, ()), valid_symbol=lambda raw: unsigned(raw) > 0)
    sha = hashlib.sha256()
    with path.open("rb") as stream:

        def text_lines():
            for number, raw in enumerate(stream):
                sha.update(raw)
                yield raw.decode("utf-8" if number else "utf-8-sig")

        reader = csv.DictReader(text_lines())
        fields = reader.fieldnames or []
        required = CSV_FIELDS if front is not None else CSV_FIELDS | {"symbol"}
        if not required.issubset(fields) or len(fields) != len(set(fields)):
            raise ValueError(f"incorrect Databento CSV header: {path.name}")
        for row in reader:
            try:
                if None in row or row["rtype"] != "33" or row["publisher_id"] != "1":
                    raise ValueError("expected CME Globex OHLCV-1m")
                start = start_ms(row["ts_event"], plan.timestamps)
                day = datetime.fromtimestamp(start // 1000, UTC).date()
                instrument = unsigned(row["instrument_id"])
                if front is not None:
                    selected = on_date(front, day)
                    if selected is None or unsigned(selected) != instrument:
                        raise ValueError("provider front mapping disagrees with the CSV instrument")
                contract = on_date(index.get(instrument, ()), day)
                if contract is None or row.get("symbol", contract) not in (contract, alias):
                    raise ValueError("raw contract is not mapped for this UTC date")
                prices = [row[key] for key in OHLC]
                if plan.prices == "fixed_1e9":
                    prices = [Decimal(unsigned(raw)).scaleb(-9).normalize() for raw in prices]
                end = start + MINUTE
                bar = Bar(
                    market,
                    start,
                    end,
                    end + plan.delay_ms,
                    *prices,
                    contract,
                    unsigned(row["volume"]),
                )
            except (ValueError, ArithmeticError, TypeError) as exc:
                raise ValueError(f"{path.name}:{reader.line_num}: {exc}") from exc
            yield bar.id, canonical(asdict(bar))
    if sha.hexdigest() != source.sha256:
        raise ValueError(f"source file SHA256 differs: {path.name}")


def summarize(db, market):
    bars = """SELECT json_extract(payload,'$.start') AS start,
                     json_extract(payload,'$.contract') AS contract FROM bars
              WHERE json_extract(payload,'$.market')=?"""
    count, first, last = db.execute(
        f"SELECT COUNT(*), MIN(start), MAX(start) FROM ({bars})", (market,)
    ).fetchone()
    if not count:
        raise ValueError(f"historical leg has no bars: {market}")
    contracts = [
        row[0]
        for row in db.execute(
            f"SELECT DISTINCT contract FROM ({bars}) ORDER BY contract", (market,)
        )
    ]
    shifts = db.execute(
        f"""WITH adjacent AS (SELECT start, contract, LAG(contract) OVER(ORDER BY start) AS before FROM ({bars}))
            SELECT start,before,contract FROM adjacent WHERE before<>contract ORDER BY start""",
        (market,),
    )
    return {
        "records": count,
        "first_start": first,
        "last_end": last + MINUTE,
        "contracts": contracts,
        "rolls": [
            {"start": start, "previous": before, "contract": contract}
            for start, before, contract in shifts
        ],
    }


def import_databento(destination, plan_path):
    destination, plan_path = destination.parent.resolve() / destination.name, plan_path.resolve()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    raw = plan_path.read_bytes()
    plan = ExportPlan.model_validate_json(raw)
    if set(plan.markets) != set(CME):
        raise ValueError("the export requires both CME NQ and ES legs")
    with tempfile.NamedTemporaryFile(
        prefix=".ict-cme-", suffix=".sqlite", dir=destination.parent, delete=False
    ) as handle:
        temp = Path(handle.name)
    try:
        with closing(sqlite3.connect(temp)) as db, db:
            db.execute("CREATE TABLE bars(id TEXT PRIMARY KEY,payload TEXT NOT NULL)")
            db.execute(
                "CREATE UNIQUE INDEX cme_minute ON bars(json_extract(payload,'$.market'),json_extract(payload,'$.start'))"
            )
            for market in CME:
                export = plan.markets[market]
                contracts = (
                    load_mapping(
                        plan_path.parent, export.raw_mapping, "instrument_id", "raw_symbol"
                    )
                    if export.raw_mapping is not None
                    else export.contracts
                )
                index = contract_windows(contracts, market.removeprefix("CME:"))
                for source in export.files:
                    try:
                        db.executemany(
                            "INSERT INTO bars VALUES (?,?)",
                            rows(plan_path.parent, source, market, index, plan),
                        )
                    except sqlite3.IntegrityError as exc:
                        raise ValueError(f"duplicate market minute in {source.path}") from exc
            summary = {market: summarize(db, market) for market in CME}
            paired = db.execute(
                "SELECT COUNT(*) FROM (SELECT 1 FROM bars GROUP BY json_extract(payload,'$.start') HAVING COUNT(*)=2)"
            ).fetchone()[0]
            if not paired:
                raise ValueError("the exported legs have no paired minute")
        digest, _ = read_replay_store(temp)
        result = {
            "protocol": plan.protocol,
            "plan_sha256": hashlib.sha256(raw).hexdigest(),
            "data_sha256": digest,
            "delay_ms": plan.delay_ms,
            "paired_minutes": paired,
            "unpaired_minutes": {
                market: details["records"] - paired for market, details in summary.items()
            },
            "markets": summary,
        }
        with closing(sqlite3.connect(temp)) as db, db:
            db.execute("CREATE TABLE cme_import_receipt (body TEXT NOT NULL)")
            db.execute("INSERT INTO cme_import_receipt VALUES (?)", (canonical(result),))
        if os.name == "nt":
            temp.rename(destination)
        else:
            os.link(temp, destination)
        return result
    finally:
        temp.unlink(missing_ok=True)

"""Capture public candles or independently trace fifty frozen OHLCV numbers.

No model, account, budget, risk state, order or deployment access.
"""

import argparse
import hashlib
import json
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from random import Random
from urllib.request import Request, urlopen

from pa_agent.ict_bot.playbook.calendar import observed_xyz_calendar
from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, NY, XYZ, candle_snapshot
from pa_agent.ict_bot.playbook.runner import brief, clock, digest, transport_json

PROTOCOL = "ict_public_numeric_capture_v1"
ENDPOINT = "https://api.hyperliquid.xyz/info"


def write_new(path, value):
    with path.open("x", encoding="utf-8") as stream:
        stream.write(transport_json(value) + "\n")


def capture(root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=False)
    manifest = {"protocol": PROTOCOL, "source": "hyperliquid_public_observation", "responses": []}
    try:
        for index, market in enumerate(XYZ):
            started = clock()
            request = {
                "type": "candleSnapshot",
                "req": {
                    "coin": market,
                    "interval": "1m",
                    "startTime": started - 5000 * MINUTE,
                    "endTime": started,
                },
            }
            with urlopen(
                Request(
                    ENDPOINT, transport_json(request).encode(), {"Content-Type": "application/json"}
                ),
                timeout=15,
            ) as response:
                raw = response.read(5_000_001)
            received = clock()
            if len(raw) > 5_000_000:
                raise ValueError("public candle response exceeded the audit size bound")
            name = f"candles-{index}.json"
            with (root / name).open("xb") as stream:
                stream.write(raw)
            manifest["responses"].append(
                {
                    "market": market,
                    "file": name,
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "started": started,
                    "received": received,
                    "endpoint": ENDPOINT,
                    "request": request,
                }
            )
    except (OSError, ValueError) as exc:
        write_new(root / "failed_capture.json", manifest | {"failure": type(exc).__name__})
        raise
    write_new(root / "capture.json", manifest)
    return manifest


def geometry_samples(catalogue, data, market, bars, original, source_rows, sampler, strata):
    """Independently reconstruct primitive 15m geometry from original 1m bytes."""
    selected, missing, samples, provenance = [], [], [], {}
    for family, kinds in (("gap", {"gap_up", "gap_down"}), ("pivot", {"local_high", "local_low"})):
        options = [
            row for row in data["candidates"] if row["frame"] == "15" and row["kind"] in kinds
        ]
        if not options:
            missing.append(market + ":geometry_" + family)
            continue
        index = sampler.randrange(len(options))
        selected.append(options[index])
        strata.append(
            {
                "market": market,
                "kind": "geometry_" + family,
                "population": len(options),
                "index": index,
            }
        )
    if not selected:
        return samples, provenance, missing
    reply = json.loads(
        catalogue.call(
            "read_facts",
            transport_json(
                {
                    "snapshot": catalogue.frozen["snapshot"],
                    "market": market,
                    "ids": [catalogue.aliases[row["id"]] for row in selected],
                }
            ),
        )
    )
    delivered = {row["id"]: row for row in reply.get("facts", [])}
    for candidate in selected:
        kind, alias = candidate["kind"], catalogue.aliases[candidate["id"]]
        dependencies, closure = [], []
        for identity in candidate["bars"]:
            support = catalogue.facts[identity]
            parents = sorted(
                (
                    bar
                    for bar in bars
                    if bar.market == market and support["start"] <= bar.start < support["end"]
                ),
                key=lambda bar: bar.start,
            )
            if [bar.start for bar in parents] != list(
                range(support["start"], support["end"], MINUTE)
            ) or support["end"] - support["start"] != 15 * MINUTE:
                raise ValueError("geometry source closure is not a complete 15m interval")
            source = [source_rows[bar.id] for bar in parents]
            dependencies.append(
                {
                    "h": max(Decimal(row["h"]) for row in source),
                    "l": min(Decimal(row["l"]) for row in source),
                    "start": parents[0].start,
                    "end": parents[-1].end,
                    "known": max(bar.known for bar in parents),
                }
            )
            closure.extend(original[bar.id] | {"id": bar.id} for bar in parents)
        if any(a["end"] != b["start"] for a, b in pairwise(dependencies)):
            raise ValueError("geometry crosses a missing or closed source interval")
        if kind.startswith("gap"):
            if len(dependencies) != 3:
                raise ValueError("gap source must contain its three forming bars")
            low, high = (
                (dependencies[0]["h"], dependencies[2]["l"])
                if kind == "gap_up"
                else (dependencies[2]["h"], dependencies[0]["l"])
            )
            if not low < high:
                raise ValueError("declared geometry does not exist in original source prices")
            formed = dependencies[2]["end"]
        else:
            if candidate["k"] != 2 or len(dependencies) != 5:
                raise ValueError("pivot audit requires the frozen k=2 confirmation closure")
            field = "h" if kind == "local_high" else "l"
            sign = 1 if field == "h" else -1
            low = high = dependencies[2][field]
            if any(sign * (low - row[field]) <= 0 for row in dependencies[:2]) or any(
                sign * (low - row[field]) < 0 for row in dependencies[3:]
            ):
                raise ValueError("declared pivot does not satisfy its source-only geometry")
            formed = dependencies[2]["end"]
        expected = {
            "low": low,
            "high": high,
            "midpoint": (low + high) / 2,
            "formed": formed,
            "confirmed": dependencies[-1]["end"],
            "known": max(row["known"] for row in dependencies),
        }
        row = delivered.get(alias, {})
        key = alias + ":" + market
        provenance[key] = {
            "id": candidate["id"],
            "kind": kind,
            "known": expected["known"],
            "start": dependencies[0]["start"],
            "end": dependencies[-1]["end"],
            "supporting_facts": candidate["bars"],
            "parents": closure,
        }
        for field, value in expected.items():
            actual = row.get(field)
            if actual is None or Decimal(str(actual)) != value:
                raise ValueError(
                    "geometry numeric trace differs from its original source arithmetic"
                )
            samples.append(
                {
                    "category": "geometry",
                    "market": market,
                    "kind": kind,
                    "alias": alias,
                    "fact_id": candidate["id"],
                    "field": field,
                    "delivered": str(actual),
                    "independent": str(value),
                    "source_closure": key,
                }
            )
    return samples, provenance, missing


def verify(root, output, *, seed=20261107):
    from datetime import datetime

    root, output = Path(root).resolve(), Path(output).resolve()
    manifest = json.loads((root / "capture.json").read_bytes())
    if (
        manifest["protocol"] != PROTOCOL
        or manifest["source"] not in ("hyperliquid_public_observation", "engineering_fixture")
        or [row["market"] for row in manifest["responses"]] != list(XYZ)
    ):
        raise ValueError("numeric audit requires exactly the bound paired candle observations")
    bars, original, source_rows = [], {}, {}
    for index, row in enumerate(manifest["responses"]):
        if row["file"] != f"candles-{index}.json" or row["endpoint"] != ENDPOINT:
            raise ValueError("unexpected candle file or source endpoint")
        raw = (root / row["file"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != row["sha256"]:
            raise ValueError("original candle response hash changed")
        payload = json.loads(raw, parse_float=Decimal)
        known = candle_snapshot(payload, row["market"], row["started"], row["received"])
        if len({bar.start for bar in known}) != len(known):
            raise ValueError("duplicate candle source minute")
        positions = {value["t"]: position for position, value in enumerate(payload)}
        for bar in known:
            source_rows[bar.id] = payload[positions[bar.start]]
            original[bar.id] = {
                "file": row["file"],
                "row": positions[bar.start],
                "response_sha256": row["sha256"],
                "received": row["received"],
            }
        bars.extend(known)
    asof = max(row["received"] for row in manifest["responses"])
    day = datetime.fromtimestamp(asof / 1000, NY).date()
    calendar = observed_xyz_calendar(day.year)
    sessions = [
        span
        for date, value in sorted(calendar["days"].items())
        if date <= day.isoformat() and value is not None
        for span in value["sessions"]
    ]
    frozen = brief(bars, XYZ, asof, sessions, digest(manifest))
    catalogue = FrozenCatalogue(frozen)
    compact_view = catalogue.brief()
    samples, provenance, missing = [], {}, []
    sampler, strata = Random(seed), []
    for market in XYZ:
        data = frozen["markets"][market]
        selections = [(frame + "m", data["frames"][frame]) for frame in ("5", "15", "60")]
        selections += [
            ("ny_" + frame, data["calendar_background"][frame]) for frame in ("4h", "globex_day")
        ]
        chosen = []
        for kind, values in selections:
            if not values:
                missing.append(market + ":" + kind)
            else:
                selected = sampler.randrange(len(values))
                chosen.append((kind, values[selected]))
                strata.append(
                    {"market": market, "kind": kind, "population": len(values), "index": selected}
                )
        if not chosen:
            continue
        reply = json.loads(
            catalogue.call(
                "read_facts",
                transport_json(
                    {
                        "snapshot": frozen["snapshot"],
                        "market": market,
                        "ids": [catalogue.aliases[fact["id"]] for _, fact in chosen],
                    }
                ),
            )
        )
        received_facts = {row["id"]: row for row in reply.get("facts", [])}
        for kind, fact in chosen:
            alias = catalogue.aliases[fact["id"]]
            delivered = received_facts.get(alias)
            if delivered is None:
                raise ValueError("frozen fact failed its actual bounded read tool delivery")
            slots = {
                t
                for start, end in sessions
                for t in range(max(start, fact["start"]), min(end, fact["end"]), MINUTE)
            }
            parents = sorted(
                (bar for bar in bars if bar.market == market and bar.start in slots),
                key=lambda bar: bar.start,
            )
            if (
                not parents
                or {bar.start for bar in parents} != slots
                or any(bar.known > asof for bar in parents)
                or delivered["known"] != max(bar.known for bar in parents)
            ):
                raise ValueError("source closure or causal fact delivery is incomplete")
            # Independent arithmetic: deliberately do not call the production aggregator.
            originals = [source_rows[bar.id] for bar in parents]
            expected = {
                "o": Decimal(originals[0]["o"]),
                "h": max(Decimal(row["h"]) for row in originals),
                "l": min(Decimal(row["l"]) for row in originals),
                "c": Decimal(originals[-1]["c"]),
                "volume": sum((Decimal(row["v"]) for row in originals), Decimal(0))
                if all(row.get("v") is not None for row in originals)
                else None,
            }
            provenance[alias + ":" + market] = {
                "id": fact["id"],
                "kind": kind,
                "start": fact["start"],
                "end": fact["end"],
                "known": delivered["known"],
                "parents": [original[bar.id] | {"id": bar.id} for bar in parents],
            }
            for field, value in expected.items():
                actual = delivered.get(field)
                if value is None:
                    missing.append(market + ":" + kind + ":" + field)
                    continue
                if actual is None or Decimal(str(actual)) != value:
                    raise ValueError("numeric trace differs from its original source arithmetic")
                samples.append(
                    {
                        "market": market,
                        "kind": kind,
                        "alias": alias,
                        "fact_id": fact["id"],
                        "field": field,
                        "delivered": str(actual),
                        "independent": str(value),
                        "source_closure": alias + ":" + market,
                    }
                )
        extra, closures, absent = geometry_samples(
            catalogue, data, market, bars, original, source_rows, sampler, strata
        )
        samples.extend(extra)
        provenance.update(closures)
        missing.extend(absent)
    result = {
        "protocol": "ict_numeric_trace_v3",
        "source": manifest["source"],
        "capture_sha256": digest(manifest),
        "snapshot": frozen["snapshot"],
        "asof": asof,
        "calendar_source": calendar["source"],
        "calendar_verified_at": calendar["verified_at"],
        "required_minimum": 50,
        "target_numbers": 74,
        "sampling": {
            "method": "five uniformly sampled OHLCV facts and two primitive geometry facts per market; fixed fields, no outcome selection",
            "seed": seed,
            "strata": strata,
        },
        "audit_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "verified_numbers": len(samples),
        "missing": missing,
        "complete": len(samples) == 74 and not missing,
        "samples": samples,
        "provenance": provenance,
        "model_calls": 0,
        "account_queries": 0,
        "orders": 0,
    }
    output.mkdir(parents=True, exist_ok=False)
    for name, value in (
        ("verification.json", result),
        ("frozen_brief.json", frozen),
        ("compact_view.json", compact_view),
        ("tool_audit.json", catalogue.audit),
    ):
        write_new(output / name, value)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    take = commands.add_parser("capture")
    take.add_argument("root", type=Path)
    check = commands.add_parser("verify")
    check.add_argument("root", type=Path)
    check.add_argument("output", type=Path)
    check.add_argument("--seed", type=int, default=20261107)
    args = parser.parse_args()
    if args.command == "capture":
        result = capture(args.root)
        print(transport_json({"responses": len(result["responses"]), "model_calls": 0}))
    else:
        result = verify(args.root, args.output, seed=args.seed)
        print(
            transport_json(
                {
                    key: result[key]
                    for key in ("complete", "verified_numbers", "target_numbers", "missing")
                }
            )
        )
        if not result["complete"]:
            raise SystemExit(2)


if __name__ == "__main__":
    main()

"""Measure current facts from an archived public session; never run its host or model."""

import argparse
import cProfile
import hashlib
import io
import json
import pstats
import random
import sqlite3
import tracemalloc
from collections import Counter
from contextlib import closing
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from pa_agent.ict_bot.playbook.compact import FrozenCatalogue
from pa_agent.ict_bot.playbook.host import Host
from pa_agent.ict_bot.playbook.model import runtime_identity
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar
from pa_agent.ict_bot.playbook.runner import digest, episode_brief, transport_json


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        profile = json.loads(db.execute("SELECT body FROM host_profile WHERE id=1").fetchone()[0])
        manifest = json.loads(db.execute("SELECT body FROM host_manifest WHERE id=1").fetchone()[0])
        bars = [
            Bar(**json.loads(row[0]))
            for row in db.execute("SELECT body FROM observations ORDER BY id")
        ]
        manifest |= {
            "quotes": [
                json.loads(row[0]) for row in db.execute("SELECT body FROM quotes ORDER BY known")
            ],
            "economic_snapshots": Host.economic_inputs(db),
            "entry_controls": Host.entry_inputs(db),
        }
    return bars, manifest, profile["identity"]


def measure(bars, manifest, cutoff, identity):
    start = perf_counter_ns()
    frozen = episode_brief(bars, manifest, cutoff, identity=identity)
    facts_end = perf_counter_ns()
    catalogue = FrozenCatalogue(frozen)
    catalogue_end = perf_counter_ns()
    view = catalogue.brief()
    view_end = perf_counter_ns()
    encoded = transport_json(view).encode("utf-8")
    serialization_end = perf_counter_ns()
    return {
        "facts_ms": (facts_end - start) / 1_000_000,
        "catalogue_ms": (catalogue_end - facts_end) / 1_000_000,
        "view_ms": (view_end - catalogue_end) / 1_000_000,
        "serialization_ms": (serialization_end - view_end) / 1_000_000,
        "pipeline_ms": (serialization_end - start) / 1_000_000,
        "facts_sha256": digest(frozen),
        "compact_sha256": hashlib.sha256(encoded).hexdigest(),
        "compact_bytes": len(encoded),
        "snapshot": frozen["snapshot"],
    }


def lookback_fixture(observed, cutoff):
    """Replace only minute inputs with a reproducible, complete engineering path."""
    rng = random.Random(558813)
    end = cutoff // MINUTE * MINUTE
    rows = [bar for bar in observed if bar.end - bar.start != MINUTE]
    for index, market in enumerate(XYZ):
        price = 50_000 + 10_000 * index
        for start in range(end - 35 * 1440 * MINUTE, end, MINUTE):
            close = price + rng.randint(-12, 12)
            rows.append(
                Bar(
                    market,
                    start,
                    start + MINUTE,
                    start + MINUTE,
                    price,
                    max(price, close) + rng.randint(0, 6),
                    min(price, close) - rng.randint(0, 6),
                    close,
                    market,
                    1,
                )
            )
            price = close
    return rows


def profile_facts(bars, manifest, cutoff, identity, path):
    profiler = cProfile.Profile()
    profiler.runcall(episode_brief, bars, manifest, cutoff, identity=identity)
    stream = io.StringIO()
    pstats.Stats(profiler, stream=stream).sort_stats("cumulative").print_stats(20)
    path.write_text(stream.getvalue(), encoding="utf-8")


def benchmark(session, reference, output, *, repeat=3):
    if repeat < 1:
        raise ValueError("repeat must be positive")
    if output.exists():
        raise ValueError("choose a new output directory; original evidence is immutable")
    source_hash = sha(session)
    original = json.loads(reference.read_bytes())
    cutoff = original["asof"]
    bars, manifest, identity = inputs(session)
    output.mkdir(parents=True)
    samples = [measure(bars, manifest, cutoff, identity) for _ in range(repeat)]
    scaling = []
    for minutes in (720, 1440, 2880):
        subset = [bar for bar in bars if bar.start >= cutoff - minutes * MINUTE]
        scaling.append(
            {
                "input_minutes": minutes,
                "bars": len(subset),
                **measure(subset, manifest, cutoff, identity),
            }
        )
    profile_facts(bars, manifest, cutoff, identity, output / "profile.txt")
    # Allocation tracing is a separate build, excluded from normal elapsed samples.
    tracemalloc.start()
    allocation_result = episode_brief(bars, manifest, cutoff, identity=identity)
    retained, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    expected = digest(original)
    unchanged = sha(session) == source_hash
    matches = (
        all(row["facts_sha256"] == expected for row in samples)
        and digest(allocation_result) == expected
    )
    deterministic = len({row["compact_sha256"] for row in samples}) == 1
    result = {
        "protocol": "ict_archived_facts_runtime_v1",
        "state": "verified" if unchanged and matches and deterministic else "mismatch",
        "runtime_sha256": runtime_identity(),
        "probe_sha256": sha(Path(__file__)),
        "session": str(session.resolve()),
        "session_sha256": source_hash,
        "reference_sha256": sha(reference),
        "asof": cutoff,
        "source_unchanged": unchanged,
        "reference_matches": matches,
        "compact_deterministic": deterministic,
        "bars": len(bars),
        "bars_by_market_and_minutes": dict(
            Counter(f"{bar.market}/{(bar.end - bar.start) // MINUTE}" for bar in bars)
        ),
        "brief_profile": manifest.get("brief_profile"),
        "samples": samples,
        "facts_median_ms": median(row["facts_ms"] for row in samples),
        "facts_max_ms": max(row["facts_ms"] for row in samples),
        "pipeline_median_ms": median(row["pipeline_ms"] for row in samples),
        "scaling": scaling,
        "scaling_scope": "shorter observed input windows only; not a production filter or equal-output claim across sizes",
        "python_build_allocations": {"retained_bytes": retained, "peak_bytes": peak},
        "memory_scope": "Python allocations during a separate facts build; excludes input loading and is not process RSS",
        "profile_scope": "separate instrumented build; not an unprofiled elapsed sample",
        "acceptance_scope": "one archived observed prefix; not twenty-day p95, native VPS performance or model latency",
        "public_requests": 0,
        "model_calls": 0,
        "account_queries": 0,
        "orders": 0,
    }
    engineering = lookback_fixture(bars, cutoff)
    engineering_samples = [measure(engineering, manifest, cutoff, identity) for _ in range(repeat)]
    profile_facts(engineering, manifest, cutoff, identity, output / "engineering-profile.txt")
    result["engineering_lookback"] = {
        "basis": "35 days of generated minutes plus unchanged native backfill and calendar",
        "bars": len(engineering),
        "samples": engineering_samples,
        "facts_median_ms": median(row["facts_ms"] for row in engineering_samples),
        "facts_max_ms": max(row["facts_ms"] for row in engineering_samples),
        "pipeline_median_ms": median(row["pipeline_ms"] for row in engineering_samples),
    }
    (output / "verification.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    result = benchmark(args.session, args.reference, args.output, repeat=args.repeat)
    print(
        json.dumps(
            {
                key: result[key]
                for key in (
                    "state",
                    "bars",
                    "facts_median_ms",
                    "facts_max_ms",
                    "pipeline_median_ms",
                    "reference_matches",
                )
            }
        )
    )
    if result["state"] != "verified":
        raise SystemExit(2)


if __name__ == "__main__":
    main()

"""Preregistered synthetic DSL state gauntlet. No model, account or venue calls."""

import argparse
import copy
import hashlib
import json
from collections import Counter
from dataclasses import asdict, replace
from decimal import Decimal as D
from pathlib import Path
from random import Random

from pa_agent.ict_bot.playbook.host import decision_envelope
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar
from pa_agent.ict_bot.playbook.runner import (
    brief,
    canonical,
    digest,
    episode_identity,
    transport_json,
)
from pa_agent.ict_bot.playbook.scenario_engine import Session

from .af10_playbook_examples import example

FAMILIES = (
    "normal",
    "no_reclaim",
    "pair_missing",
    "pair_conflict",
    "invalidation",
    "confirmation_accept",
    "confirmation_reject",
    "confirmation_timeout",
    "confirmation_late",
    "confirmation_mutation",
    "cost_reject",
    "invalid_dsl",
    "mutual_exclusion",
    "stop_management",
    "exit_management",
    "cancel_pending",
    "missing_primary",
    "outage_recovery",
    "release_stop",
    "risk_stop",
    "gap_stop",
)
RISK_GATES = {
    "session_loss_budget",
    "daily_loss_budget",
    "weekly_loss_budget",
    "consecutive_loss_stop",
    "version_drawdown_stop",
    "version_expectation_stop",
    "release_not_active",
}


def base_input():
    sources = (
        Path(__file__).resolve().parents[1]
        / "knowledge_base/releases/0.6.1-curated-teaching-research/case_candidates"
    )
    return example("AF10-C01", sources)["positive"]


def make_case(base, index, seed):
    rng = Random(seed + index)
    family = FAMILIES[index % len(FAMILIES)]
    value = copy.deepcopy(base)
    manifest, draft = value["manifest"], value["decisions"][0]["script"]
    origin = value["decisions"][0]["asof"] - 45 * MINUTE
    rows = [Bar(**row) for row in value["bars"]]
    for market in XYZ:
        for minute in range(85, 126):
            low, high, opening = (
                (109, 115, 112)
                if minute in (97, 99)
                else (111, 121, 115)
                if minute in (98, 100)
                else (108, 112, 110)
            )
            rows.append(
                Bar(
                    market,
                    origin + minute * MINUTE,
                    origin + (minute + 1) * MINUTE,
                    origin + (minute + 1) * MINUTE,
                    str(opening),
                    str(high),
                    str(low),
                    str(opening),
                    market,
                    "1",
                )
            )
    scenario = draft["scenarios"][0]
    scenario["scenario_id"] = f"fuzz_{index}"
    scenario["grade"] = rng.choice(["A+", "A", "B"])
    scenario["order"]["entry"]["field"] = (
        rng.choice(["near", "ce", "far"])
        if family in ("normal", "mutual_exclusion", "confirmation_accept")
        else "ce"
    )
    if family == "no_reclaim":
        rows = [
            replace(row, o="103", l="101")
            if row.market == XYZ[0] and origin + 50 * MINUTE <= row.start < origin + 55 * MINUTE
            else row
            for row in rows
        ]
    if family == "pair_missing":
        rows = [
            row
            for row in rows
            if not (
                row.market == XYZ[1] and origin + 50 * MINUTE <= row.start < origin + 55 * MINUTE
            )
        ]
    if family == "pair_conflict":
        rows = [
            replace(row, l="90")
            if row.market == XYZ[1] and origin + 50 * MINUTE <= row.start < origin + 55 * MINUTE
            else row
            for row in rows
        ]
    if family == "invalidation":
        scenario["invalidation"] = [
            {"pred": "trade_beyond", "side": "up", "level": {"value": "150"}}
        ]
        rows = [
            replace(row, h="160")
            if row.market == XYZ[0] and origin + 60 * MINUTE <= row.start < origin + 65 * MINUTE
            else row
            for row in rows
        ]
    if family.startswith("confirmation_"):
        scenario["confirm_by_llm"] = True
    if family == "cost_reject":
        manifest["quotes"][0]["ask"] = "119"
    if family == "invalid_dsl":
        scenario["order"]["stop"] = {"variable": "not_bound", "field": "extreme"}
    if family == "mutual_exclusion":
        draft["scenarios"] = [
            copy.deepcopy(scenario) | {"scenario_id": f"fuzz_{index}_{n}"}
            for n in range(rng.randint(2, 3))
        ]
    if family in ("stop_management", "exit_management", "cancel_pending"):
        rule = {
            "when": "time",
            "at": origin + (66 if family == "cancel_pending" else 72) * MINUTE,
            "action": "move_stop"
            if family == "stop_management"
            else "exit_all"
            if family == "exit_management"
            else "cancel",
        }
        if family == "stop_management":
            rule["stop"] = {"value": "107"}
            scenario["order"]["targets"] = [
                {"at": {"value": "120"}, "fraction": "0.5"},
                {"at": {"value": "140"}, "fraction": "0.5"},
            ]
            scenario["order"]["break_even_after_first"] = True
            rows = [
                replace(row, o="110", h="112", l="108", c="111")
                if row.market == XYZ[0] and origin + 72 * MINUTE <= row.start < origin + 75 * MINUTE
                else row
                for row in rows
            ]
        scenario["management"] = [rule]
    if family == "missing_primary":
        rows = [
            row for row in rows if not (row.market == XYZ[0] and row.start == origin + 71 * MINUTE)
        ]
    if family == "gap_stop":
        rows = [
            replace(row, o="50", h="52", l="48", c="51")
            if row.market == XYZ[0] and row.start == origin + 71 * MINUTE
            else row
            for row in rows
        ]
    if family == "release_stop":
        manifest["entry_controls"] = [
            {"known": origin + 64 * MINUTE, "reason": "release_not_active"}
        ]
    if family == "risk_stop":
        manifest["risk_stop"] = "version_drawdown_stop"
    extra = rng.randrange(4)
    for selected in draft["scenarios"]:
        if extra & 1:
            selected["trigger"]["children"].append(
                {
                    "pred": "not",
                    "children": [{"pred": "trade_beyond", "side": "up", "level": {"value": "500"}}],
                }
            )
        if extra & 2:
            selected["trigger"]["children"].append(
                {
                    "pred": "any",
                    "children": [
                        {"pred": "trade_beyond", "side": "up", "level": {"value": "80"}},
                        {"pred": "close_beyond", "side": "up", "level": {"value": "70"}},
                    ],
                }
            )
    bearish, scale = bool(rng.randrange(2)), D(rng.randint(1, 8))
    # Keep every declared positive reference positive after mirroring, including 500.
    offset = scale * rng.randint(600, 1600)

    def price(value):
        return offset + scale * (200 - D(value) if bearish else D(value))

    def transform(node):
        if isinstance(node, dict):
            for key, item in node.items():
                if key == "value":
                    node[key] = str(price(item))
                elif key == "offset_ticks" and bearish:
                    node[key] = -item
                elif key == "side" and bearish:
                    node[key] = "down" if item == "up" else "up"
                else:
                    transform(item)
        elif isinstance(node, list):
            for child in node:
                transform(child)

    transform(draft)
    for selected in draft["scenarios"]:
        selected["direction"] = "short" if bearish else "long"
    adjusted = []
    for row in rows:
        low, high = sorted((price(row.l), price(row.h)))
        adjusted.append(replace(row, o=price(row.o), h=high, l=low, c=price(row.c)))
    manifest["risk_cash"], manifest["max_loss_cash"] = str(180 * scale), str(360 * scale)
    manifest["until"] = origin + 125 * MINUTE
    manifest["fuzz_case_index"] = index
    initial = manifest["quotes"][0]
    following = copy.deepcopy(initial) | {"bid": "112", "ask": "113", "known": origin + 96 * MINUTE}
    manifest["quotes"] = [initial, following]
    for quote in manifest["quotes"]:
        low, high = sorted((price(quote["bid"]), price(quote["ask"])))
        quote.update(bid=str(low), ask=str(high), tick=str(scale), slippage=str(scale), lot="0.25")
    full = adjusted
    initial_rows = (
        [row for row in full if row.end <= origin + 71 * MINUTE]
        if family == "outage_recovery"
        else full
    )
    frozen = brief(
        initial_rows, XYZ, origin + 45 * MINUTE, manifest["sessions"], episode_identity(manifest)
    )
    draft["snapshot"] = frozen["snapshot"]
    packet = {"brief": frozen, "deadline": origin + 47 * MINUTE}
    envelope = decision_envelope(
        packet,
        engine="scenario_v1",
        raw=draft,
        failure=None,
        admission_failure=None,
        delivered=origin + 45 * MINUTE + 1,
    )
    return {
        "index": index,
        "seed": seed + index,
        "family": family,
        "scale": str(scale),
        "offset": str(offset),
        "bearish": bearish,
        "origin": origin,
        "manifest": manifest,
        "bars": initial_rows,
        "full_bars": full,
        "draft": draft,
        "envelope": envelope,
        "price": price,
    }


def run_case(case, *, resume=False):
    manifest, origin = case["manifest"], case["origin"]
    session = Session(case["bars"], manifest)
    decisions = [case["envelope"]]
    assert decisions[0].get("failure") == (
        "invalid_decision" if case["family"] == "invalid_dsl" else None
    ), "unexpected generator schema or source refusal"
    session.receive(decisions[0])
    stops = {}

    def check():
        for index, trade in enumerate(session.trades):
            assert 0 <= trade.remaining <= trade.quantity, (
                "remaining quantity escaped original order"
            )
            if index in stops:
                assert trade.script.sign * (trade.stop - stops[index]) >= 0, "stop widened"
            stops[index] = trade.stop

    last = decisions[0]["delivered"]
    confirmed = False
    outage_seen = False
    next_gate = None
    first_statuses = []
    for minute in range(46, 126):
        at = origin + minute * MINUTE
        if at < last:
            continue
        session.advance(at)
        check()
        if case["family"].startswith("confirmation_") and not confirmed:
            pending = next(
                (
                    row
                    for row in reversed(session.events)
                    if row["event"] == "confirmation_required"
                ),
                None,
            )
            if pending is not None:
                confirmed = True
                raw = copy.deepcopy(pending["expected"])
                delivered = pending["known"] + 1
                failure = None
                if case["family"] == "confirmation_reject":
                    raw = {
                        "snapshot": raw["snapshot"],
                        "mode": "no_trade",
                        "thesis": "synthetic rejection",
                        "refs": raw["refs"],
                        "expires": raw["expires"],
                    }
                if case["family"] == "confirmation_timeout":
                    failure = "synthetic_model_timeout"
                    delivered = pending["deadline"]
                if case["family"] == "confirmation_late":
                    delivered = pending["deadline"] + 1
                if case["family"] == "confirmation_mutation":
                    raw["stop"] = D(raw["stop"]) + (-1 if case["bearish"] else 1) * D(case["scale"])
                packet = {
                    "brief": session.frozen(pending["known"]),
                    "deadline": pending["deadline"],
                    "confirmation": pending["expected"],
                }
                env = decision_envelope(
                    packet,
                    engine="scenario_v1",
                    raw=raw if failure is None else None,
                    failure=failure,
                    admission_failure=None,
                    delivered=delivered,
                )
                decisions.append(env)
                session.receive(env)
                last = delivered
                check()
        if resume and minute == 72:
            state = json.loads(canonical(session.checkpoint(decisions)))
            session, count = Session.restore(case["bars"], manifest, state, decisions)
            assert count == len(decisions)
            check()
        if minute == 95:
            first_statuses = [trade.status for trade in session.trades]
            absent = {
                "no_reclaim",
                "pair_missing",
                "pair_conflict",
                "invalidation",
                "confirmation_reject",
                "confirmation_timeout",
                "confirmation_late",
                "confirmation_mutation",
                "cost_reject",
                "invalid_dsl",
                "release_stop",
                "risk_stop",
            }
            assert len(first_statuses) == (0 if case["family"] in absent else 1), (
                "declared first-script branch was not exercised"
            )
            if case["family"] == "stop_management":
                assert any(event[0] == "declared_stop" for event in session.trade.events)
                assert sum(event[0] == "target_assumption" for event in session.trade.events) == 2
                assert (
                    session.trade.script.sign * (session.trade.stop - session.trade.script.entry)
                    > 0
                )
            if case["family"] == "exit_management":
                assert any(event[0] == "declared_exit" for event in session.trade.events)
            if case["family"] == "cancel_pending":
                assert first_statuses == ["cancelled"]
            if case["family"] == "invalidation":
                assert any(event["event"] == "scenario_invalidated" for event in session.events)
            if case["family"] == "mutual_exclusion":
                assert any(event["event"] == "scenario_disarmed" for event in session.events)
            if case["family"] == "outage_recovery":
                report = session.report(at)
                assert session.trade is not None and session.trade.status == "open"
                assert any(row["event"] == "path_outage" for row in report["events"])
                outage_seen = True
            else:
                assert not session.armed and all(
                    state in ("closed", "cancelled", "expired") for state in first_statuses
                ), "unexpected unresolved first-script state"
                assert len(session.trades) <= 1, (
                    "mutually exclusive scenarios created competing exposure"
                )
        if minute == 96 or (minute == 97 and case["family"] == "outage_recovery"):
            if minute == 97:
                recovered = [
                    replace(row, known=origin + 97 * MINUTE)
                    if origin + 71 * MINUTE <= row.start < origin + 97 * MINUTE
                    else row
                    for row in case["full_bars"]
                ]
                session.update(recovered, manifest["quotes"])
                session.advance(at)
                check()
            frozen = session.frozen(at)
            anchor = frozen["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
            raw = {
                "snapshot": frozen["snapshot"],
                "mode": "approved",
                "thesis": "new independent synthetic plan",
                "refs": [anchor],
                "structure_ref": anchor,
                "expires": origin + 120 * MINUTE,
                "direction": "short" if case["bearish"] else "long",
                "entry": case["price"](110),
                "stop": case["price"](100),
                "targets": [{"price": case["price"](120), "fraction": "1"}],
            }
            env = decision_envelope(
                {"brief": frozen, "deadline": at + 120000},
                engine="scenario_v1",
                raw=raw,
                failure=None,
                admission_failure=None,
                delivered=at + 1,
            )
            assert "failure" not in env, "fresh next-script validation failed"
            before = len(session.trades)
            event_count = len(session.events)
            decisions.append(env)
            session.receive(env)
            last = at + 1
            check()
            if case["family"] == "outage_recovery" and minute == 96:
                assert len(session.trades) == before
                assert session.events[-1]["reason"] == "existing_exposure"
            elif len(session.trades) == before:
                refused = [
                    row.get("reason")
                    for row in session.events[event_count:]
                    if row["event"] == "rejected"
                ]
                assert refused and refused[-1] in RISK_GATES, (
                    "old state blocked a fresh valid script without an explicit risk/authority gate"
                )
                next_gate = refused[-1]
            else:
                next_gate = None
    result = session.report(origin + 125 * MINUTE)
    assert not result["armed"]
    assert all(trade.status in ("closed", "cancelled", "expired") for trade in session.trades), (
        "final lifecycle did not finish"
    )
    if case["family"].startswith("confirmation_"):
        assert confirmed, "confirmation path was not exercised"
    return result, {
        "family": case["family"],
        "first_statuses": first_statuses,
        "next_gate": next_gate,
        "outage_observed_then_recovered": outage_seen,
        "decision_dispositions": [row.get("failure", "validated") for row in decisions],
        "terminal_states": [trade.status for trade in session.trades],
    }


def run(output, *, count=1000, seed=20261107, emit=print):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    base = base_input()
    (output / "base_input.json").write_text(transport_json(base) + "\n", encoding="utf-8")
    project = Path(__file__).resolve().parents[2]
    dependencies = [
        *sorted((project / "pa_agent/ict_bot/playbook").glob("*.py")),
        Path(__file__).resolve(),
        Path(__file__).with_name("af10_playbook_examples.py").resolve(),
        project / "ict_bot/application/PLAYBOOK_HANDBOOK.md",
    ]
    sources = {}
    for path in dependencies:
        relative = path.relative_to(project)
        sources[relative.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        snapshot = output / "source_snapshot" / (relative.as_posix() + ".txt")
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        with snapshot.open("xb") as stream:
            stream.write(path.read_bytes())
    registration = {
        "protocol": "ict_dsl_state_gauntlet_v1",
        "count": count,
        "seed": seed,
        "families": FAMILIES,
        "base_sha256": digest(base),
        "synthetic_only": True,
        "sources": sources,
    }
    (output / "preregistration.json").write_text(
        transport_json(registration) + "\n", encoding="utf-8"
    )
    records = []
    with (output / "cases.jsonl").open("x", encoding="utf-8") as stream:
        for index in range(count):
            case = None
            try:
                case = make_case(base, index, seed)
                original, record = run_case(case)
                restored, repeat = run_case(case, resume=True)
                assert canonical(original) == canonical(restored), (
                    "checkpoint/resume changed canonical events or execution"
                )
                assert record == repeat
            except Exception as exc:
                if case is None:
                    failed = {
                        "index": index,
                        "seed": seed + index,
                        "base": base,
                        "failure_type": type(exc).__name__,
                        "failure": str(exc),
                        "stage": "case_generation",
                    }
                    (output / f"first_failure_{index}.json").write_text(
                        transport_json(failed) + "\n", encoding="utf-8"
                    )
                    raise
                failed = {
                    key: value
                    for key, value in case.items()
                    if key not in ("price", "bars", "full_bars")
                }
                failed |= {
                    "bars": [asdict(row) for row in case["bars"]],
                    "full_bars": [asdict(row) for row in case["full_bars"]],
                    "failure_type": type(exc).__name__,
                    "failure": str(exc),
                }
                (output / f"first_failure_{index}.json").write_text(
                    transport_json(failed) + "\n", encoding="utf-8"
                )
                raise
            row = (
                record
                | {key: case[key] for key in ("index", "seed", "scale", "offset", "bearish")}
                | {"draft": case["draft"], "result_sha256": digest(original)}
            )
            stream.write(transport_json(row) + "\n")
            stream.flush()
            records.append(record)
            if (index + 1) % 25 == 0:
                emit(transport_json({"completed": index + 1, "target": count}), flush=True)
    report = {
        "protocol": "ict_dsl_state_gauntlet_result_v1",
        "count": count,
        "completed": len(records),
        "complete": len(records) == count,
        "families": dict(Counter(row["family"] for row in records)),
        "next_explicit_gates": dict(
            Counter(row["next_gate"] for row in records if row["next_gate"])
        ),
        "outages_preserved_and_recovered": sum(
            row["outage_observed_then_recovered"] for row in records
        ),
        "checkpoint_replays": len(records),
        "cases_sha256": hashlib.sha256((output / "cases.jsonl").read_bytes()).hexdigest(),
        "model_calls": 0,
        "account_queries": 0,
        "orders": 0,
        "profitability_evidence": False,
    }
    (output / "verification.json").write_text(transport_json(report) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=20261107)
    args = parser.parse_args()
    if not 1 <= args.count <= 1000:
        parser.error("count must be 1..1000")
    print(transport_json(run(args.output, count=args.count, seed=args.seed)))


if __name__ == "__main__":
    main()

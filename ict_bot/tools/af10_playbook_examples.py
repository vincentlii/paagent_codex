"""Three source-bound teaching translations; synthetic mechanisms, not author replay."""

# ruff: noqa: RUF001 -- preserve native punctuation in the Chinese teaching examples

import argparse
import copy
import hashlib
import json
from dataclasses import asdict, replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, Bar, ny_at
from pa_agent.ict_bot.playbook.runner import brief, episode_identity, run_episode, transport_json

SOURCES = {
    "AF10-C01": "af10_c01_candidate.json",
    "AF10-C02": "af10_c02_candidate.json",
    "AF10-C04": "af10_c04_candidate.json",
}


def example(case_id, sources, *, handbook=None):
    source = Path(sources) / SOURCES[case_id]
    raw = source.read_bytes()
    teaching = json.loads(raw)
    if teaching["source_case_id"] != case_id or teaching["empirical_trade_evidence"] is not False:
        raise ValueError("unexpected teaching source identity or evidence scope")
    handbook = (
        Path(handbook)
        if handbook is not None
        else Path(__file__).resolve().parents[1] / "application/PLAYBOOK_HANDBOOK.md"
    )
    handbook_raw = handbook.read_bytes()
    handbook_sha = hashlib.sha256(handbook_raw).hexdigest()
    bearish = case_id == "AF10-C04"
    source_smt = case_id in ("AF10-C02", "AF10-C04")
    day = date(2026, 11, 6)
    start = ny_at(day, 9, 15 if case_id == "AF10-C02" else 0)
    bands = [(101, 104)] * 6 + [
        (103, 110),
        (102, 108),
        (101, 106),
        (101, 105),
        (90, 104),
        (103, 112),
        (108, 116),
        (108, 117),
        (104, 110),
        (108, 142),
        (120, 125),
    ]
    if case_id == "AF10-C02":
        # News at 10:00, confirmation at 10:20, expansion after 10:45.
        bands[15:15] = [(108, 116)] * 3

    def price(value):
        return Decimal(200) - Decimal(value) if bearish else Decimal(value)

    bars = []
    for market in XYZ:
        for minute in range(-120, len(bands) * 5):
            low, high = bands[minute // 5] if minute >= 0 and market == XYZ[0] else (101, 105)
            if source_smt and -20 <= minute < -15:
                low = 85 if market == XYZ[0] else 100
            if source_smt and market == XYZ[1] and 50 <= minute < 55:
                low, high = 90, 104
            close = 109 if market == XYZ[0] and minute // 5 == 11 else high - 1
            low_price, high_price = sorted((price(low), price(high)))
            bars.append(
                Bar(
                    market,
                    start + minute * MINUTE,
                    start + (minute + 1) * MINUTE,
                    start + (minute + 1) * MINUTE,
                    str(price((Decimal(low) + high) / 2)),
                    str(high_price),
                    str(low_price),
                    str(price(close)),
                    market,
                    "1",
                )
            )
    manifest = {
        "engine": "scenario_v1",
        "teaching_identity": handbook_sha,
        "markets": list(XYZ),
        "sessions": [[start - 120 * MINUTE, start + 180 * MINUTE]],
        "flatten": start + 170 * MINUTE,
        "until": start + len(bands) * 5 * MINUTE,
        "risk_cash": "170",
        "max_loss_cash": "340",
        "quotes": [
            {
                "market": XYZ[0],
                "known": start + 45 * MINUTE,
                "expires": start + 170 * MINUTE,
                "basis": "paper_observed_inputs",
                "public_evidence": {"scope": "engineering_fixture_not_live_quote"},
                "bid": "85" if bearish else "114",
                "ask": "86" if bearish else "115",
                "maker": "0",
                "taker": "0",
                "slippage": "1",
                "funding_per_unit": "0",
                "depth_quantity": "1000",
                "tick": "1",
                "lot": "1",
                "multiplier": "1",
                "min_notional": "1",
            }
        ],
    }
    frozen = brief(bars, XYZ, start + 45 * MINUTE, manifest["sessions"], episode_identity(manifest))
    anchor = frozen["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
    htf = frozen["markets"][XYZ[0]]["frames"]["60"][-1]["id"]
    poi_refs = [anchor]
    if case_id == "AF10-C02":
        poi_refs.append(frozen["markets"][XYZ[0]]["reference_opens"]["09_30"]["id"])
    scenario = {
        "scenario_id": case_id + "_translation",
        "setup_ref": "PB-REV-AM",
        "direction": "short" if bearish else "long",
        "thesis": "教学机制构造：背景/位置由研究者声明，程序不认定有效ICT结构。",
        "structure_ref": anchor,
        "process": [
            {
                "step": step,
                "status": "pending" if step in ("smt", "displacement_csd") else "met",
                "refs": []
                if step in ("smt", "displacement_csd")
                else [htf]
                if step == "htf_dol"
                else poi_refs,
                "rationale": "原教学要求分清背景、对象及确认；本项是工程假设，不是作者历史判断。",
            }
            for step in ("htf_dol", "poi", "toi", "smt", "displacement_csd")
        ],
        "arm_start": start + 46 * MINUTE,
        "arm_end": ny_at(day, 11, 15) if case_id == "AF10-C02" else start + 90 * MINUTE,
        "trigger": {
            "pred": "all",
            "children": [
                {
                    "pred": "excursion_reclaim",
                    "level": {"value": "100"},
                    "side": "up" if bearish else "down",
                    "bind": "sweep",
                },
                {
                    "pred": "pair_not_beyond",
                    "market": XYZ[1],
                    "level": {"value": "100"},
                    "side": "up" if bearish else "down",
                    "during": "sweep",
                },
                {
                    "pred": "close_beyond_swing",
                    "swing_from": "sweep",
                    "side": "down" if bearish else "up",
                    "bind": "csd",
                },
                {
                    "pred": "gap_formed",
                    "during": "csd",
                    "side": "down" if bearish else "up",
                    "bind": "gap",
                },
            ],
        },
        "order": {
            "entry": {"variable": "gap", "field": "ce"},
            "stop": {"variable": "sweep", "field": "extreme", "offset_ticks": 1 if bearish else -1},
            "targets": [{"at": {"value": str(price(140))}, "fraction": "1"}],
            "valid_bars": 6,
        },
        "grade": "A+",
    }
    source_cues = []
    smt_roles = None
    if source_smt:
        comparison = {
            market: next(
                row
                for row in frozen["markets"][market]["frames"]["15"]
                if row["start"] <= start - 20 * MINUTE < row["end"]
            )
            for market in XYZ
        }
        field = "h" if bearish else "l"
        reference_field = "high" if bearish else "low"
        # The local excursion is a separate object, NOT the older SMT reference.
        scenario["trigger"]["children"][1:2] = [
            {
                "pred": "pair_beyond",
                "market": XYZ[1],
                "side": "up" if bearish else "down",
                "level": {"ref": comparison[XYZ[1]]["id"], "field": reference_field},
                "during": "sweep",
            },
            {
                "pred": "pair_not_beyond",
                "market": XYZ[0],
                "side": "up" if bearish else "down",
                "level": {"ref": comparison[XYZ[0]]["id"], "field": reference_field},
                "during": "sweep",
            },
        ]
        transcript = Path(sources).resolve().parent.parent / (
            "0.5.0-experience-and-claim-boundaries/source_snapshot/source_archive/"
            "courses/evidence/af10/transcript_index.jsonl"
        )
        transcript_raw = transcript.read_bytes()
        if (
            hashlib.sha256(transcript_raw).hexdigest()
            != teaching["source_review"]["subtitle_index_sha256"]
        ):
            raise ValueError("teaching transcript differs from the frozen source receipt")
        wanted = {172, 173} if case_id == "AF10-C02" else {381}
        source_cues = [
            row
            for line in transcript_raw.decode("utf-8").splitlines()
            if (row := json.loads(line))["cue"] in wanted
        ]
        smt_roles = {
            "primary": XYZ[0],
            "paired": XYZ[1],
            "primary_reference": comparison[XYZ[0]]["id"],
            "paired_reference": comparison[XYZ[1]]["id"],
            "primary_level": comparison[XYZ[0]][field],
            "paired_level": comparison[XYZ[1]][field],
            "primary_relation": "lower_high" if bearish else "higher_low",
            "paired_relation": "higher_high" if bearish else "lower_low",
            "local_excursion_level": "100",
            "transcript_sha256": hashlib.sha256(transcript_raw).hexdigest(),
        }
    if bearish:
        scenario["invalidation"] = [
            {"pred": "close_beyond", "tf": 5, "side": "up", "level": {"value": "120"}}
        ]
    envelope = {
        "asof": start + 45 * MINUTE,
        "delivered": start + 45 * MINUTE + 1,
        "script": {
            "snapshot": frozen["snapshot"],
            "mode": "armed",
            "thesis": "来源绑定的构造机制例；不是作者真实价单。",
            "refs": [anchor, htf],
            "expires": start + 140 * MINUTE,
            "scenarios": [scenario],
        },
    }
    negative_bars, negative_envelope = list(bars), copy.deepcopy(envelope)
    if case_id == "AF10-C01":
        negative_envelope["script"] = {
            "snapshot": frozen["snapshot"],
            "mode": "no_trade",
            "thesis": "工程反例：模型认定原DOL已耗尽，回到环境重评，不上臂。",
            "refs": [anchor, htf],
            "expires": start + 140 * MINUTE,
        }
        refusal = "model_declared_background_failed_no_trade"
    elif case_id == "AF10-C02":
        negative_bars = [
            row
            for row in bars
            if not (row.market == XYZ[1] and start + 50 * MINUTE <= row.start < start + 55 * MINUTE)
        ]
        refusal = "paired_observation_unknown_not_confirmed_smt"
    else:
        negative_bars = [
            replace(row, o="123", h="126", l="121", c="125")
            if row.market == XYZ[0] and start + 60 * MINUTE <= row.start < start + 65 * MINUTE
            else row
            for row in bars
        ]
        refusal = "declared_upward_invalidation_before_short_trigger"
    return {
        "protocol": "ict_af10_translation_example_v1",
        "case_id": case_id,
        "basis": "synthetic_teaching_translation_not_original_ohlc_not_model_performance",
        "source_file": str(source),
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "source_case_sha256": teaching["source_case_sha256"],
        "source_record": teaching,
        "handbook": {"sha256": handbook_sha, "text": handbook_raw.decode("utf-8")},
        "source_cues": source_cues,
        "smt_roles": smt_roles,
        "assumptions": [
            "HTF/DOL与POI是工程审阅声明，不是代码推断或作者历史事实。",
            "具体价位、tick缓冲、目标、分配和可执行窗口为本例选择，不是作者固定规则。",
            "此处选择缺口回撤变量仅示范该手册变体，不强制所有Breaker内部必须有FVG。",
            "新闻方向、周五称呼及ABC未决词不编码为交易信号；真实资金/行情/日历/费用验收独立。",
            "新闻例的10点事件是教学情境声明，不声称构造日期真实发布该新闻，不写入正式经济日历。",
            "C02/C04另加本市场局部扫取作为本变体时序锚；这不是原例已证实的必要条件，不等于SMT的旧高低参照。",
        ],
        "positive": {
            "bars": [asdict(row) for row in bars],
            "manifest": manifest,
            "decisions": [envelope],
        },
        "negative": {
            "bars": [asdict(row) for row in negative_bars],
            "manifest": manifest,
            "decisions": [negative_envelope],
            "reason": refusal,
        },
        "expectation": {
            "trigger_at": start + 65 * MINUTE,
            "early_until": start + 64 * MINUTE,
            "news_at": ny_at(day, 10) if case_id == "AF10-C02" else None,
            "later_expansion_window": [ny_at(day, 10, 45), ny_at(day, 11, 15)]
            if case_id == "AF10-C02"
            else None,
            "negative_triggers": 0,
            "negative_trades": 0,
        },
    }


def execute(value, branch):
    packet = value[branch]
    return run_episode(
        [Bar(**row) for row in packet["bars"]], packet["manifest"], packet["decisions"]
    )


def build(sources, output, *, handbook=None):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    records = []
    for case_id in SOURCES:
        value = example(case_id, sources, handbook=handbook)
        positive, negative = execute(value, "positive"), execute(value, "negative")
        if (
            len(positive["activations"]) != 1
            or positive["activations"][0]["at"] != value["expectation"]["trigger_at"]
            or negative["activations"]
            or negative["paper"]
        ):
            raise ValueError("teaching translation differs from its declared causal expectations")
        for suffix, body in (("example", value), ("positive", positive), ("negative", negative)):
            with (output / f"{case_id}-{suffix}.json").open("x", encoding="utf-8") as stream:
                stream.write(transport_json(body) + "\n")
        records.append(
            {
                "case_id": case_id,
                "source_sha256": value["source_sha256"],
                "trigger_at": positive["activations"][0]["at"],
                "negative_reason": value["negative"]["reason"],
                "negative_activations": len(negative["activations"]),
                "negative_trades": len(negative["paper"]),
            }
        )
    result = {
        "protocol": "ict_af10_translation_verification_v1",
        "examples": records,
        "original_author_ohlc": False,
        "professional_model_acceptance": False,
        "human_certification": False,
        "model_calls": 0,
        "orders": 0,
    }
    with (output / "verification.json").open("x", encoding="utf-8") as stream:
        stream.write(transport_json(result) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--handbook", type=Path)
    args = parser.parse_args()
    print(transport_json(build(args.sources, args.output, handbook=args.handbook)))


if __name__ == "__main__":
    main()

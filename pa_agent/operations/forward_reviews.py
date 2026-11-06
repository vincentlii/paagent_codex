"""同一执行产品的只读事实路径复盘, 不产生人工结果或交易决定。

调用方提供本计划完整、已核验归属的成交集合。原始 fill 需附账本实际
observed_at_ms; 不以交易所 fillTime 或本次计算时间补造接收时间。
"""

import math
from decimal import Decimal, InvalidOperation
from fractions import Fraction

HOUR_MS = 3_600_000
R_BASIS = "actual_entry_vwap_to_frozen_structure_stop_price_distance"


def _integer(value, *, exchange_string=False):
    if exchange_string and isinstance(value, str) and value.isascii() and value.isdigit():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("invalid nonnegative millisecond or count")
    return value


def _price(value):
    if isinstance(value, bool):
        raise ValueError("boolean is not a price or quantity")  # noqa: TRY004 - uniform invalid-data contract
    try:
        number = Decimal(str(value))
        if (
            not number.is_finite()
            or number <= 0
            or not math.isfinite(float(number))
            or float(number) == 0
        ):
            raise ValueError("price and quantity must be finite and positive")
        return Fraction(number)
    except (InvalidOperation, OverflowError) as error:
        raise ValueError("invalid price or quantity") from error


def _ids(value):
    if not isinstance(value, list) or any(not isinstance(v, str) or not v.strip() for v in value):
        raise ValueError("order ids must be a list of nonempty strings")
    return set(value)


def _validate_plan(plan, as_of):
    entry, stop, target = (_price(plan[k]) for k in ("entry", "stop", "tp1"))
    source_close = _integer(plan["source_bar_ms"]) + HOUR_MS
    generated = _integer(plan["generated_at_ms"])
    entries, exits = _ids(plan["entry_order_ids"]), _ids(plan["exit_order_ids"])
    if (
        plan["side"] not in ("buy", "sell")
        or plan["timeframe"] != "1h"
        or not source_close <= generated <= as_of
        or not entries
        or entries & exits
        or any(
            not isinstance(plan[k], str) or not plan[k].strip()
            for k in ("inst_id", "execution_venue")
        )
    ):
        raise ValueError("invalid plan identity, time or order membership")
    if not (stop < entry < target if plan["side"] == "buy" else target < entry < stop):
        raise ValueError("invalid frozen price geometry")
    return source_close, entries, exits, stop, target


def _fills(plan, rows, as_of, entries, exits):
    seen, reasons = {}, set()
    coverage = {
        "fills_received": len(rows),
        "fills_eligible": 0,
        "fills_duplicate_count": 0,
        "fills_excluded_future": 0,
    }
    for row in rows:
        try:
            if row.get("observed_at_ms") is None:
                reasons.add("fill_observation_time_missing")
                continue
            known = _integer(row["observed_at_ms"])
            if known > as_of:
                coverage["fills_excluded_future"] += 1
                continue
            when = _integer(row["fillTime"], exchange_string=True)
            if when > known or when < plan["generated_at_ms"]:
                raise ValueError("invalid fill chronology")
            inst, trade, order = (row[k] for k in ("instId", "tradeId", "ordId"))
            if any(not isinstance(v, str) or not v.strip() for v in (inst, trade, order)):
                raise ValueError("invalid fill identity")
            price, size = _price(row["fillPx"]), _price(row["fillSz"])
            core = (inst, trade, order, price, size, when, row["side"])
            key = (inst, trade)
            if key in seen:
                if seen[key]["core"] != core:
                    reasons.add("conflicting_fill")
                else:
                    coverage["fills_duplicate_count"] += 1
                    seen[key]["known"] = min(seen[key]["known"], known)
                continue
            entry = order in entries
            expected = plan["side"] if entry else ("sell" if plan["side"] == "buy" else "buy")
            if (
                inst != plan["inst_id"]
                or order not in entries | exits
                or row["side"] != expected
                or row.get("execution_venue", plan["execution_venue"]) != plan["execution_venue"]
            ):
                raise ValueError("fill identity, membership or side mismatch")
            seen[key] = {
                "core": core,
                "when": when,
                "known": known,
                "price": price,
                "size": size,
                "entry": entry,
            }
        except (KeyError, TypeError, ValueError, AttributeError):
            reasons.add("invalid_fill")
    coverage["fills_eligible"] = len(seen)
    return sorted(seen.values(), key=lambda f: (f["when"], f["core"][1])), coverage, reasons


def _lifecycle(fills):
    entries = [f for f in fills if f["entry"]]
    exits = [f for f in fills if not f["entry"]]
    if not entries:
        return {}, {"entry_fills_missing"}
    # 同毫秒先聚合, 不声称存在已知的毫秒内顺序。
    changes = {}
    for f in fills:
        changes[f["when"]] = changes.get(f["when"], Fraction(0)) + (
            f["size"] if f["entry"] else -f["size"]
        )
    position = Fraction(0)
    for _, change in sorted(changes.items()):
        position += change
        if position < 0:
            return {}, {"invalid_position_quantity_or_chronology"}
    quantity = sum((f["size"] for f in entries), Fraction(0))
    average = sum((f["price"] * f["size"] for f in entries), Fraction(0)) / quantity
    state = {
        "entry_time_ms": min(f["when"] for f in entries),
        "entry_time_known_at_ms": max(f["known"] for f in entries),
        "entry_avg_px": float(average),
        "average": average,
    }
    if position or not exits:
        return state, {"position_not_fully_exited"}
    state.update(
        exit_time_ms=max(f["when"] for f in exits),
        exit_time_known_at_ms=max(f["known"] for f in fills),
        exit_average=sum((f["price"] * f["size"] for f in exits), Fraction(0)) / quantity,
    )
    reasons = set()
    if len({f["when"] for f in entries}) > 1 or len({f["when"] for f in exits}) > 1:
        reasons.add("staggered_position_lifecycle")
    if state["entry_time_ms"] == state["exit_time_ms"]:
        reasons.add("zero_duration_lifecycle")
    return state, reasons


def _bars(plan, rows, as_of):
    seen, problems = {}, []
    coverage = {
        "bars_received": len(rows),
        "bars_eligible": 0,
        "bars_excluded_future": 0,
        "bars_unclosed": 0,
    }
    for row in rows:
        start = end = known = None
        try:
            known = _integer(row["observed_at_ms"])
            if known > as_of:
                coverage["bars_excluded_future"] += 1
                continue
            start = _integer(row["ts_open"])
            duration = _integer(row["duration_ms"])
            if not duration:
                raise ValueError("zero duration")
            end = start + duration
            if row["closed"] is not True:
                coverage["bars_unclosed"] += 1
                problems.append((start, end, "unclosed_bar", known))
                continue
            if known < end:
                raise ValueError("bar observed before its close")
            if (
                row.get("execution_venue", plan["execution_venue"]) != plan["execution_venue"]
                or row.get("inst_id", plan["inst_id"]) != plan["inst_id"]
            ):
                problems.append((start, end, "bar_identity_mismatch", known))
                continue
            prices = tuple(_price(row[k]) for k in ("open", "high", "low", "close"))
            opened, high, low, closed = prices
            if not low <= min(opened, closed) <= max(opened, closed) <= high:
                raise ValueError("invalid OHLC geometry")
            key = (start, end)
            if key in seen and seen[key]["prices"] != prices:
                problems.append((start, end, "conflicting_bar", known))
                continue
            if key in seen:
                seen[key]["known"] = min(known, seen[key]["known"])
            else:
                seen[key] = {
                    "start": start,
                    "end": end,
                    "known": known,
                    "prices": prices,
                    "high": high,
                    "low": low,
                }
        except (KeyError, TypeError, ValueError):
            problems.append((start, end, "invalid_bar", known))
    coverage["bars_eligible"] = len(seen)
    return sorted(seen.values(), key=lambda b: (b["start"], b["end"])), coverage, problems


def _window(bars, problems, start, end, scope):
    selected, reasons, known_times = [], set(), []
    for b in bars:
        if b["start"] < end and b["end"] > start:
            if b["start"] < start:
                reasons.add("partial_entry_bar" if scope == "holding" else "partial_post_exit_bar")
            elif b["end"] > end:
                reasons.add("partial_exit_bar" if scope == "holding" else "partial_post_exit_bar")
            else:
                selected.append(b)
            known_times.append(b["known"])
    for a, z, reason, known in problems:
        if a is None or z is None or (a < end and z > start):
            reasons.add(reason)
            if known is not None:
                known_times.append(known)
    cursor, covered = start, 0
    for b in selected:
        if b["start"] < cursor:
            reasons.add("overlapping_path_bars")
        covered += max(0, b["end"] - max(cursor, b["start"]))
        cursor = max(cursor, b["end"])
    if covered != end - start:
        reasons.add(f"{scope}_path_gap")
    coverage = {
        "from_ms": start,
        "through_ms": end,
        "required_ms": end - start,
        "covered_ms": covered,
        "bar_count": len(selected),
        "complete": not reasons,
        "known_at_ms": max(known_times, default=None),
    }
    return selected, coverage, reasons


def _empty(as_of, post_exit_bars):
    return {
        "protocol": "trade_review_v1",
        "observed_at_ms": as_of,
        "metrics_status": "unknown",
        "reasons": [],
        "source_close_ms": None,
        "entry_time_ms": None,
        "exit_time_ms": None,
        "entry_time_known_at_ms": None,
        "exit_time_known_at_ms": None,
        "bars_to_entry": None,
        "bars_to_exit": None,
        "entry_avg_px": None,
        "r_unit_price_distance": None,
        "r_basis": R_BASIS,
        "mae_r": None,
        "mfe_r": None,
        "excursions_known_at_ms": None,
        "review_known_at_ms": None,
        "observed_coverage": {},
        "post_exit": {
            "requested_bars": post_exit_bars,
            "from_ms": None,
            "through_ms": None,
            "status": "unknown",
            "tp1_touched": None,
            "stop_touched": None,
            "touch_order": "unknown",
            "known_at_ms": None,
        },
    }


def _excursions(result, state, bars, problems, stop, side, reasons):
    start, end = state["entry_time_ms"], state["exit_time_ms"]
    selected, coverage, issues = _window(bars, problems, start, end, "holding")
    result["observed_coverage"]["holding"] = coverage
    reasons.update(issues)
    risk = abs(state["average"] - stop)
    if not risk or not math.isfinite(float(risk)) or float(risk) == 0:
        reasons.add("invalid_actual_r_basis")
        return
    result["r_unit_price_distance"] = float(risk)
    if issues or "staggered_position_lifecycle" in reasons or "zero_duration_lifecycle" in reasons:
        return
    high = max([state["average"], state["exit_average"]] + [b["high"] for b in selected])
    low = min([state["average"], state["exit_average"]] + [b["low"] for b in selected])
    adverse, favorable = (
        (state["average"] - low, high - state["average"])
        if side == "buy"
        else (high - state["average"], state["average"] - low)
    )
    try:
        values = [float(max(Fraction(0), value) / risk) for value in (adverse, favorable)]
    except OverflowError:
        reasons.add("nonfinite_excursions")
        return
    if not all(math.isfinite(v) for v in values):
        reasons.add("nonfinite_excursions")
        return
    result["mae_r"], result["mfe_r"] = values
    result["excursions_known_at_ms"] = max(
        state["exit_time_known_at_ms"], *(b["known"] for b in selected)
    )


def _post_exit(result, state, bars, problems, stop, target, side, count, as_of, reasons):
    start = ((state["exit_time_ms"] + HOUR_MS - 1) // HOUR_MS) * HOUR_MS
    end = start + count * HOUR_MS
    post = result["post_exit"]
    post.update(from_ms=start, through_ms=end)
    selected, coverage, issues = _window(bars, problems, start, end, "post_exit")
    result["observed_coverage"]["post_exit"] = coverage
    if end > as_of:
        issues.add("post_exit_window_not_elapsed")
        coverage["complete"] = False
    reasons.update(issues)
    if issues:
        return
    high, low = max(b["high"] for b in selected), min(b["low"] for b in selected)
    post.update(
        status="available",
        tp1_touched=high >= target if side == "buy" else low <= target,
        stop_touched=low <= stop if side == "buy" else high >= stop,
        known_at_ms=max(state["exit_time_known_at_ms"], *(b["known"] for b in selected)),
    )


def review_trade_path(plan, fills, bars, *, path_identity, observed_at_ms, post_exit_bars=5):
    """返回 trade_review_v1 的事实投影; 输入对象保持不变。

    source_bar_ms 按 DemoIntent 契约是信号棒开盘, 源闭盘为 +3600000。
    bars_to_entry/exit = floor((真实成交毫秒 - 源闭盘)/3600000)。
    entry_time_ms 是首次入场, exit_time_ms 只在已提供生命周期数量闭合时为
    最后退出; 调用方仍负责完整成交集合与账本归属证明, 本函数不核实订单终态。

    同毫秒分拆可合并, 分时建仓/减仓不推算完整持仓极值。持仓路径采用
    [entry_time_ms, exit_time_ms) 内完整连续闭盘棒, 并包含实际均价端点;
    柱内边界只有更细、无重叠且完全覆盖的已验证棒才能证明。
    MAE/MFE 是非负价格距离 / abs(实际入场 VWAP - 冻结结构 SL), 不含费用。

    退出后窗口从下一完整 UTC 1h 边界开始(边界退出则从该边界开始),
    覆盖 post_exit_bars 小时。窗未完整时两个触价值均为 None。
    所有 known_at_ms 仅取实际使用的成交接收/闭盘观测时间, 不用计算时间填补。
    """
    as_of = _integer(observed_at_ms)
    count = _integer(post_exit_bars)
    if not count:
        raise ValueError("post_exit_bars must be positive")
    result = _empty(as_of, count)
    try:
        source_close, entry_ids, exit_ids, stop, target = _validate_plan(plan, as_of)
    except (KeyError, TypeError, ValueError):
        result["reasons"] = ["invalid_plan"]
        return result
    result["source_close_ms"] = source_close
    fill_rows, bar_rows = list(fills), list(bars)
    eligible, fill_coverage, reasons = _fills(plan, fill_rows, as_of, entry_ids, exit_ids)
    result["observed_coverage"].update(fill_coverage)
    if reasons:
        result["reasons"] = sorted(reasons)
        return result
    state, reasons = _lifecycle(eligible)
    for key in (
        "entry_time_ms",
        "exit_time_ms",
        "entry_time_known_at_ms",
        "exit_time_known_at_ms",
        "entry_avg_px",
    ):
        if key in state:
            result[key] = state[key]
    for key, time_key in (("bars_to_entry", "entry_time_ms"), ("bars_to_exit", "exit_time_ms")):
        if result[time_key] is not None:
            result[key] = (result[time_key] - source_close) // HOUR_MS
    identity_ok = (
        isinstance(path_identity, dict)
        and path_identity.get("verified") is True
        and all(path_identity.get(k) == plan[k] for k in ("execution_venue", "inst_id"))
    )
    if not identity_ok:
        reasons.add("path_identity_unverified_or_mismatched")
    elif result["exit_time_ms"] is not None:
        valid_bars, bar_coverage, problems = _bars(plan, bar_rows, as_of)
        result["observed_coverage"].update(bar_coverage)
        _excursions(result, state, valid_bars, problems, stop, plan["side"], reasons)
        _post_exit(
            result, state, valid_bars, problems, stop, target, plan["side"], count, as_of, reasons
        )
    known_times = [
        result[k]
        for k in ("entry_time_known_at_ms", "exit_time_known_at_ms", "excursions_known_at_ms")
    ]
    known_times.append(result["post_exit"]["known_at_ms"])
    known_times.extend(
        result["observed_coverage"].get(scope, {}).get("known_at_ms")
        for scope in ("holding", "post_exit")
    )
    result["review_known_at_ms"] = max((t for t in known_times if t is not None), default=None)
    ambiguous = {
        "partial_entry_bar",
        "partial_exit_bar",
        "overlapping_path_bars",
        "staggered_position_lifecycle",
        "zero_duration_lifecycle",
    }
    if result["mae_r"] is not None and result["post_exit"]["status"] == "available":
        result["metrics_status"] = "available"
    elif reasons & ambiguous:
        result["metrics_status"] = "ambiguous"
    elif result["entry_time_ms"] is not None:
        result["metrics_status"] = "partial"
    result["reasons"] = sorted(reasons)
    return result

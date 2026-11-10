"""纯描述统计; 调用方负责 cohort、品种、来源及实际/反事实的隔离。

本模块只消费显式结果, 不查询账本、不拟合概率、不改变执行资格。
所有数值输出均为 JSON 可用的有限浮点数, 未知统计量为 None。
"""

import math
import random
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from fractions import Fraction


def _beta_fraction(a, b, x):
    """用有界的 modified Lentz 连分式求不完全 beta 的比例因子。"""
    tiny = 1e-300
    c = 1.0
    d = 1.0 - (a + b) * x / (a + 1.0)
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    result = d
    for m in range(1, 513):
        even = m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m))
        odd = -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))
        for coefficient in (even, odd):
            d = 1.0 + coefficient * d
            c = 1.0 + coefficient / c
            if abs(d) < tiny:
                d = tiny
            if abs(c) < tiny:
                c = tiny
            d = 1.0 / d
            delta = d * c
            result *= delta
        if abs(delta - 1.0) < 3e-14:
            return result
    raise ArithmeticError("incomplete beta continued fraction did not converge")


def _beta_cdf(x, a, b):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    factor = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    )
    if x < (a + 1) / (a + b + 2):
        return factor * _beta_fraction(a, b, x) / a
    return 1.0 - factor * _beta_fraction(b, a, 1.0 - x) / b


def _beta_lower_quantile(a, b):
    """只求双侧 95% 区间的 0.025 分位; 二分次数固定, 不做拟合。"""
    lower, upper = 0.0, 1.0
    for _ in range(80):
        middle = (lower + upper) / 2
        if _beta_cdf(middle, a, b) < 0.025:
            lower = middle
        else:
            upper = middle
    return (lower + upper) / 2


def _clopper_pearson(wins, count):
    # 全胜/全负用解析式, 避免极端尾部相减丢精度。
    if wins == 0:
        return 0.0, -math.expm1(math.log(0.025) / count)
    if wins == count:
        return math.exp(math.log(0.025) / count), 1.0
    return (
        _beta_lower_quantile(wins, count - wins + 1),
        1.0 - _beta_lower_quantile(count - wins, wins + 1),
    )


def probability_summary(samples):
    """描述原始百分数 p 与 0/1 标签; 忽略无效行, 不产生校准后的 p。

    保留 forward_report 的字段、非空 10% 分箱及 sample_unit 声明。
    ci_lower/ci_upper 是 [0, 1] 的 95% Clopper-Pearson 精确二项区间;
    它们不修正样本相关性。每箱 sample_sufficient 仅描述 count >= 20,
    不表示统计功效达标, 也不是交易 Gate。ECE 是各箱绝对误差的样本加权均值。
    """
    buckets = [[] for _ in range(10)]
    for sample in samples:
        if not isinstance(sample, (tuple, list)) or len(sample) != 2:
            continue
        prior, label = sample
        if isinstance(prior, bool) or isinstance(label, (bool, str)):
            continue
        label = _decimal_or_none(label)
        if label is None or label not in (0, 1):
            continue
        percent = _decimal_or_none(prior)
        if percent is None or not 0 <= percent <= 100:
            continue
        buckets[min(int(percent) // 10, 9)].append((float(percent) / 100, int(label)))
    count = sum(len(bucket) for bucket in buckets)
    bins = []
    for index, bucket in enumerate(buckets):
        if not bucket:
            continue
        n = len(bucket)
        wins = sum(y for _, y in bucket)
        lower, upper = _clopper_pearson(wins, n)
        bins.append(
            {
                "lower_percent": index * 10,
                "upper_percent": (index + 1) * 10,
                "count": n,
                "mean_prior": math.fsum(p for p, _ in bucket) / n,
                "observed_tp_first_rate": wins / n,
                "ci_lower": lower,
                "ci_upper": upper,
                "sample_sufficient": n >= 20,
            }
        )
    brier = (
        math.fsum((p - y) ** 2 for bucket in buckets for p, y in bucket) / count if count else None
    )
    ece = (
        math.fsum(b["count"] * abs(b["mean_prior"] - b["observed_tp_first_rate"]) for b in bins)
        / count
        if count
        else None
    )
    return {
        "sample_count": count,
        "bins": bins,
        "brier_score": brier,
        "ece": ece,
        "interpretation": "descriptive_uncalibrated_prior_only",
        "sample_unit": "closed_plan_not_independent_episode",
        "event": "tp1_before_sl_after_confirmed_entry",
    }


def _decimal_or_none(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
        return number if number.is_finite() and math.isfinite(float(number)) else None
    except (InvalidOperation, ValueError, OverflowError):
        return None


def _mean(values):
    # 精确有理数累计防止巨数抵消, 不依赖调用方的 Decimal context。
    return float(sum((Fraction(v) for v in values), Fraction(0)) / len(values)) if values else None


def _unique_episodes(rows):
    unique = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("episode must be a dictionary")  # noqa: TRY004 - uniform invalid-row contract
        key, close = row.get("episode_id"), row.get("source_close_ms")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("episode_id must be a nonempty string")
        if isinstance(close, bool) or not isinstance(close, int) or close < 0:
            raise ValueError("source_close_ms must be a nonnegative integer cluster key")
        if not isinstance(row.get("status"), str) or not row["status"]:
            raise ValueError("episode status must be a nonempty string")
        if key in unique and unique[key] != row:
            raise ValueError(f"conflicting duplicate episode_id: {key}")
        unique[key] = row
    # 固定输入顺序, 避免调用方顺序改变种子抽样或 Decimal 累计顺序。
    return sorted(unique.values(), key=lambda row: (row["source_close_ms"], row["episode_id"]))


def _known_result(row):
    status = row["status"]
    net = _decimal_or_none(row.get("net_r"))
    if status in ("no_trade", "entry_not_filled"):
        for field in ("net_r", "fee_r"):
            raw = row.get(field)
            if raw is not None and _decimal_or_none(raw) != Decimal(0):
                raise ValueError(f"{status} conflicts with nonzero or invalid {field}")
        return "known", Decimal(0)
    if status == "closed":
        return ("known", net) if net is not None else ("missing", None)
    if status in ("missing", "unsupported"):
        return "missing", None
    # open / ambiguous / partial / unknown 及未来未识别状态均不能伪装成终态。
    return "censored", None


def _percentile(sorted_values, probability):
    position = (len(sorted_values) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    fraction = Fraction(str(position - lower))
    return float(sorted_values[lower] * (1 - fraction) + sorted_values[upper] * fraction)


def basis_percentiles(values):
    """Signed bps, equally weighted per supplied observation."""
    ordered = sorted(values)
    return {f'p{percent:02}_bps': _percentile(ordered, percent/100) if ordered else None
            for percent in (5, 50, 95)}


def cost_distribution(samples):
    known = [value for sample in samples if (value:=_decimal_or_none(sample)) is not None]
    ordered = sorted(Fraction(value) for value in known)
    return dict(known_count=len(known),unknown_count=len(samples)-len(known),mean=_mean(known),
                **{f'p{p:02}':_percentile(ordered,p/100) if ordered else None for p in (5,50,95)})


def public_cost_distribution(distribution):
    if not isinstance(distribution,dict):
        return {}
    return {key:distribution[key] for key in ('known_count','unknown_count','mean','p05','p50','p95')
            if key in distribution and type(distribution[key]) in (int,float,type(None))
            and (distribution[key] is None or _decimal_or_none(distribution[key]) is not None)}


def _cluster_interval(clusters, samples, seed):
    """每次抽取相同数量的收盘组; 保留组内全部 episode, 再求总体均值。"""
    groups = [
        (sum((Fraction(v) for v in values), Fraction(0)), len(values))
        for _, values in sorted(clusters.items())
    ]
    rng = random.Random(seed)
    means = []
    for _ in range(samples):
        selected = [groups[rng.randrange(len(groups))] for _ in groups]
        total_count = sum(count for _, count in selected)
        means.append(sum((total / total_count for total, _ in selected), Fraction(0)))
    means.sort()
    return [_percentile(means, 0.025), _percentile(means, 0.975)]


def episode_summary(rows, *, bootstrap_samples=1000, seed=0, dependency_status=None):
    """按唯一时段描述净R，按声明的依赖区块做cluster bootstrap。

    调用方必须先按 cohort/品种/来源/结果类型隔离, 并完整提供应有 episode。
    本函数不能发现未提供的时段。完全相同的重复字典去重, 任何字段冲突报错。

    intents 只计 entry_not_filled/closed/open/partial; filled 只计 closed/open/partial。
    ambiguous/unknown 无成交事实不能推断意图或成交。known_count 包含显式
    no_trade/entry_not_filled 的 0R, 以及有有限 net_r 的 closed; 其余分为
    missing(missing/unsupported/closed缺结果)和 censored(非可决终态)。

    known_net_r_mean仅描述已知子集。ITT要求全样本可决。调用方声明dependency_status
    时，按预登记的dependency_block_id抽样，要求最低区块数及完整窗口资格。
    未声明时保留原source_close_ms协议及至少两个收盘组的行为。均值按时段加权。

    net_r 是调用方已确认的净值, 不从 fee_r 重建、不重复扣费。fee_r 描述所有
    显式已知费用(含 0), 缺失/非法费用保持 unknown, 绝不因无成交而补零。
    """
    if dependency_status is not None:
        from pa_agent.operations.forward_dependencies import statistics_policy
        policy = statistics_policy()
        bootstrap_samples, seed = policy['samples'], policy['seed']
        minimum_blocks = policy['minimum_blocks']
        cluster_key = 'dependency_block_id'
    else:
        minimum_blocks = 2
        cluster_key = 'source_close_ms'
    if (
        isinstance(bootstrap_samples, bool)
        or not isinstance(bootstrap_samples, int)
        or bootstrap_samples < 1
    ):
        raise ValueError("bootstrap_samples must be a positive integer")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")  # noqa: TRY004 - uniform invalid-parameter contract
    episodes = _unique_episodes(rows)
    statuses = Counter(row["status"] for row in episodes)
    results = Counter()
    known, fees = [], []
    clusters = defaultdict(list)
    for row in episodes:
        kind, net = _known_result(row)
        results[kind] += 1
        if net is not None:
            known.append(net)
            clusters[row[cluster_key]].append(net)
        fee = _decimal_or_none(row.get("fee_r"))
        if fee is not None:
            fees.append(fee)
    count = len(episodes)
    cluster_count = len({row[cluster_key] for row in episodes})
    complete = bool(count) and results["known"] == count
    eligible = complete and cluster_count >= minimum_blocks and dependency_status in (None,'registered')
    interval = (
        _cluster_interval(clusters, bootstrap_samples, seed)
        if eligible
        else None
    )
    mean = _mean(known)
    closed_values=[_decimal_or_none(r.get('net_r')) for r in episodes if r['status']=='closed']
    closed_values=[v for v in closed_values if v is not None]
    bootstrap = dict(samples=bootstrap_samples,seed=seed,method='cluster_percentile',
                     sample_unit='source_close_ms',cluster_count=cluster_count)
    if dependency_status is not None:
        status = dependency_status
        if status == 'registered':
            status = 'available' if eligible else 'incomplete_results' if not complete else 'insufficient_blocks'
        bootstrap.update(sample_unit='dependency_block',rule=policy['protocol'],status=status,
                         minimum_blocks=minimum_blocks)
    return {
        "episode_count": count,
        "status_counts": dict(statuses),
        "intents": sum(statuses[s] for s in ("entry_not_filled", "closed", "open", "partial")),
        "filled": sum(statuses[s] for s in ("closed", "open", "partial")),
        "known_count": results["known"],
        "censored_count": results["censored"],
        "missing_count": results["missing"],
        "known_closed_count": len(closed_values),
        "net_win_count": sum(v>0 for v in closed_values),
        "net_loss_count": sum(v<0 for v in closed_values),
        "net_breakeven_count": sum(v==0 for v in closed_values),
        "known_net_r_mean": mean,
        "itt_net_r_mean": mean if complete else None,
        "itt_ci_95": interval,
        "fee_r": {
            "count": len(fees),
            "missing_count": count - len(fees),
            "mean": _mean(fees),
            "min": float(min(fees)) if fees else None,
            "max": float(max(fees)) if fees else None,
            "p50": _percentile(sorted(Fraction(v) for v in fees),.5) if fees else None,
            "p90": _percentile(sorted(Fraction(v) for v in fees),.9) if fees else None,
        },
        "bootstrap": bootstrap,
    }

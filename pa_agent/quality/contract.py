"""Load and validate the machine-readable release quality contract."""
from __future__ import annotations

import ast
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from decimal import Decimal


def qualify_external_execution(*, net_reward: Decimal, net_risk: Decimal, min_net_rr: Decimal,
                               probability: Decimal | None = None, calibration_id: str | None = None):
    """The v1 external gate uses net RR; no calibrated probability is registered yet."""
    values = (net_reward, net_risk, min_net_rr)
    if any(not v.is_finite() for v in values) or net_risk <= 0 or min_net_rr <= 0:
        raise ValueError('invalid_external_execution_math')
    if probability is not None or calibration_id is not None:
        raise ValueError('external_probability_requires_calibration_registry')
    return net_reward > 0 and net_reward / net_risk >= min_net_rr


_PROBABILITY_READERS = {
    ("pa_agent/util/trade_metrics.py", "validate_order_trade_metrics"): "authorized Brooks gross equation",
    ("pa_agent/util/trade_metrics.py", "format_estimated_win_rate"): "display only",
    ("pa_agent/ai/execution_policy.py", "_metric_reason_codes"): "existing diagnostic labels",
    ("pa_agent/ai/trade_execution_context.py", "TradeExecutionContext.commission_check"):
        "frozen legacy commission equation and forward diagnostics; v1 gate tested separately",
}


def check_execution_probability_sources(sources: dict[str, str]) -> list[str]:
    """Flag new raw-prior references in execution sources checked by release tests.

    There is no fitted calibration registry in v1. A new probability gate must
    therefore introduce its own reviewed protocol before this allowlist changes.
    This checks source references, not arbitrary Python data-flow equivalence.
    """
    failures = []
    for path, source in sorted(sources.items()):
        scope = []

        class ReaderVisitor(ast.NodeVisitor):
            def visit_FunctionDef(self, node):
                scope.append(node.name)
                self.generic_visit(node)
                scope.pop()

            visit_AsyncFunctionDef = visit_FunctionDef
            visit_ClassDef = visit_FunctionDef

            def visit_Constant(self, node):
                if node.value == "estimated_win_rate":
                    self.check(node)

            def visit_Attribute(self, node):
                if node.attr == "estimated_win_rate":
                    self.check(node)
                self.generic_visit(node)

            def check(self, node):
                owner = ".".join(scope) or "<module>"
                if (path, owner) not in _PROBABILITY_READERS:
                    failures.append(f"{path}:{node.lineno} {owner}: raw probability requires calibrated gate protocol")

        ReaderVisitor().visit(ast.parse(source, filename=path))
    return failures


@dataclass(frozen=True)
class QualityContract:
    version: int
    invariants: dict[str, int]
    structured_output: dict[str, float | int]
    performance: dict[str, float | int]
    research: dict[str, float | int | bool]

    def __post_init__(self) -> None:
        if self.version < 1:
            raise ValueError("quality contract version must be positive")
        if not self.invariants:
            raise ValueError("quality contract must define invariants")
        for name, value in self.invariants.items():
            if not name.startswith("max_") or int(value) < 0:
                raise ValueError(f"invalid invariant threshold: {name}")
        _require_fraction(
            self.structured_output,
            "certified_provider_first_pass_rate",
            lower_open=True,
        )
        _require_fraction(
            self.structured_output,
            "max_false_hard_reject_rate",
        )
        _require_fraction(
            self.research,
            "max_unexplained_trade_frequency_decline",
        )
        _require_fraction(self.research, "max_a_disagreement_rate")
        _require_fraction(self.research, "max_b_disagreement_rate")
        required_performance = {
            "max_call_p50_latency_ms",
            "max_call_p95_latency_ms",
            "max_run_p50_latency_ms",
            "max_run_p95_latency_ms",
            "max_run_p50_tokens",
            "max_run_p95_tokens",
            "max_b_to_a_latency_ratio_p95",
            "max_b_to_a_token_ratio_p95",
        }
        required_research = {
            "minimum_independent_snapshots",
            "minimum_repeatability_snapshots",
            "max_a_disagreement_rate",
            "max_b_disagreement_rate",
        }
        _require_positive_keys(self.performance, required_performance)
        _require_positive_keys(self.research, required_research)


def _require_fraction(
    section: dict[str, Any],
    key: str,
    *,
    lower_open: bool = False,
) -> None:
    value = float(section[key])
    valid_lower = value > 0 if lower_open else value >= 0
    if not valid_lower or value > 1:
        raise ValueError(f"{key} must be within {'(0, 1]' if lower_open else '[0, 1]'}")


def _require_positive_keys(section: dict[str, Any], keys: set[str]) -> None:
    missing = keys.difference(section)
    if missing:
        raise ValueError(f"quality contract missing thresholds: {sorted(missing)}")
    for key in keys:
        if float(section[key]) <= 0:
            raise ValueError(f"{key} must be positive")


def load_quality_contract(path: str | Path) -> QualityContract:
    raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    required = {
        "version",
        "invariants",
        "structured_output",
        "performance",
        "research",
    }
    missing = required.difference(raw)
    if missing:
        raise ValueError(f"quality contract missing sections: {sorted(missing)}")
    return QualityContract(
        version=int(raw["version"]),
        invariants={key: int(value) for key, value in raw["invariants"].items()},
        structured_output=dict(raw["structured_output"]),
        performance=dict(raw["performance"]),
        research=dict(raw["research"]),
    )

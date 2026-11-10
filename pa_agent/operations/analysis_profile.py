"""Credential-free, versioned model choices for the VPS analysis runtime."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Literal, Mapping

from pydantic import BaseModel, ConfigDict, model_serializer, model_validator
from pa_agent.ai.take_profit_policy import RewardRiskRatio

DeepSeekModel = Literal["deepseek-v4-flash", "deepseek-v4-pro"]
DeepSeekEffort = Literal["low", "medium", "high", "max"]
CodexModel = Literal[
    "gpt-6-astra",
    "gpt-6-luna",
    "gpt-5.6-sol",
    "gpt-5.6-terra",
    "gpt-5.6-luna",
    "gpt-5.5",
    "gpt-5.4",
    "gpt-5.4-mini",
]
CodexEffort = Literal["low", "medium", "high", "xhigh", "max", "ultra"]
MarketSymbol = Literal["XAUUSDT", "BTCUSDT", "ETHUSDT"]
MARKET_SYMBOLS = ("XAUUSDT", "BTCUSDT", "ETHUSDT")

_CODEX_EFFORTS: Mapping[str, tuple[str, ...]] = {
    "gpt-6-astra": ("low", "medium", "high", "xhigh", "max", "ultra"),
    "gpt-6-luna": ("low", "medium", "high", "xhigh", "max"),
    "gpt-5.6-sol": ("low", "medium", "high", "xhigh", "max", "ultra"),
    "gpt-5.6-terra": ("low", "medium", "high", "xhigh", "max", "ultra"),
    "gpt-5.6-luna": ("low", "medium", "high", "xhigh", "max"),
    "gpt-5.5": ("low", "medium", "high", "xhigh"),
    "gpt-5.4": ("low", "medium", "high", "xhigh"),
    "gpt-5.4-mini": ("low", "medium", "high", "xhigh"),
}


@dataclass(frozen=True)
class ModelCapability:
    id: str
    label: str
    efforts: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["efforts"] = list(self.efforts)
        return payload


class CodexRoleEfforts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    stage1: CodexEffort
    vpa_evidence: CodexEffort
    stage2: CodexEffort


CODEX_TREATMENT_FIELDS = frozenset({"stage2_session_mode", "role_reasoning_effort", "evidence_transport_policy"})


class AnalysisProfile(BaseModel):
    """Allowlisted operating choices; evidence and trading boundaries stay fixed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    deepseek_model: DeepSeekModel = "deepseek-v4-flash"
    deepseek_thinking: bool = True
    deepseek_reasoning_effort: DeepSeekEffort = "high"
    codex_model: CodexModel = "gpt-5.6-sol"
    codex_reasoning_effort: CodexEffort = "high"
    stage2_session_mode: Literal["fresh"] | None = None
    role_reasoning_effort: CodexRoleEfforts | None = None
    evidence_transport_policy: Literal["stable_forward_evidence_v1"] | None = None
    source: Literal["binance_usdm"] = "binance_usdm"
    exchange: Literal["BINANCE"] = "BINANCE"
    symbol: MarketSymbol = "XAUUSDT"
    symbols: tuple[MarketSymbol, ...] = ("XAUUSDT",)
    decision_stance: Literal["conservative", "balanced", "aggressive"] = "balanced"
    take_profit_mode: Literal["pa", "fixed_rr"] = "pa"
    fixed_reward_risk_ratio: RewardRiskRatio = "1.5"
    timeframe: Literal["1h"] = "1h"
    vpa_mode: Literal["shadow"] = "shadow"
    higher_timeframe_enabled: Literal[True] = True
    higher_timeframe_override: Literal["4h"] = "4h"
    higher_timeframe_bar_count: Literal[60] = 60
    max_concurrency: Literal[1, 2, 3] = 1

    @model_validator(mode="before")
    @classmethod
    def _explicit_scope(cls, value: object) -> object:
        if isinstance(value, Mapping) and "symbols" in value:
            symbols = value["symbols"]
            if isinstance(symbols, (list, tuple)) and symbols and "symbol" not in value:
                value = {**value, "symbol": symbols[0]}
        elif isinstance(value, Mapping) and "symbol" in value:
            value = {**value, "symbols": (value["symbol"],)}
        return value

    @property
    def enabled_symbols(self) -> tuple[str, ...]:
        return self.symbols

    def codex_treatment(self) -> dict[str, object]:
        if self.role_reasoning_effort is None:
            return {}
        treatment = {
            "stage2_session_mode": self.stage2_session_mode,
            "role_reasoning_effort": self.role_reasoning_effort.model_dump(mode="json"),
        }
        if self.evidence_transport_policy is not None:
            treatment["evidence_transport_policy"] = self.evidence_transport_policy
        return treatment

    @model_serializer(mode="wrap")
    def _omit_unselected_treatment(self, handler):
        payload = handler(self)
        if self.stage2_session_mode is None:
            for key in CODEX_TREATMENT_FIELDS:
                payload.pop(key, None)
        if self.evidence_transport_policy is None:
            payload.pop("evidence_transport_policy", None)
        return payload

    @model_validator(mode="after")
    def _supported_codex_pair(self) -> AnalysisProfile:
        if not self.symbols:
            raise ValueError("at least one analysis symbol is required")
        if len(set(self.symbols)) != len(self.symbols):
            raise ValueError("analysis symbols must be unique")
        if self.symbol != self.symbols[0]:
            raise ValueError("primary symbol must match the first analysis symbol")
        if self.codex_reasoning_effort not in _CODEX_EFFORTS[self.codex_model]:
            raise ValueError(
                f"unsupported Codex model/effort pair: "
                f"{self.codex_model}/{self.codex_reasoning_effort}"
            )
        if (self.stage2_session_mode is None) != (self.role_reasoning_effort is None):
            raise ValueError("fresh session and role reasoning efforts must be selected together")
        if self.evidence_transport_policy is not None and self.stage2_session_mode != "fresh":
            raise ValueError("stable evidence transport requires fresh session controls")
        if self.role_reasoning_effort is not None:
            if any(effort not in _CODEX_EFFORTS[self.codex_model]
                   for effort in self.role_reasoning_effort.model_dump().values()):
                raise ValueError("unsupported Codex role reasoning effort")
            if self.role_reasoning_effort.stage2 != self.codex_reasoning_effort:
                raise ValueError("Codex baseline effort must match the selected Stage 2 effort")
        return self


def validate_frozen_codex_treatment(
    profile: AnalysisProfile, mode: str, runtime: Mapping[str, object],
) -> None:
    """Validate the profile-to-runtime binding at both submission and recovery."""
    observed = {key: runtime[key] for key in CODEX_TREATMENT_FIELDS if key in runtime}
    if observed != profile.codex_treatment():
        raise ValueError("frozen fresh session or role effort differs from profile")
    if observed and (mode != "codex_only" or runtime.get("service_tier") is not None
                     or runtime.get("model") != profile.codex_model
                     or runtime.get("reasoning_effort") != profile.codex_reasoning_effort):
        raise ValueError("fresh joint session requires bound Codex-only standard runtime")


def validate_analysis_profile(value: AnalysisProfile | Mapping[str, object]) -> AnalysisProfile:
    if isinstance(value, AnalysisProfile):
        return value
    return AnalysisProfile.model_validate(value)


def codex_model_effort_supported(model: str, effort: str) -> bool:
    """Return whether a credential-free Codex selection is in the release catalog."""
    # Explicit engineering backend; not yet promoted to the Dashboard catalog.
    if model == "deepseek-flash":
        return effort in {"low", "high", "max"}
    return effort in _CODEX_EFFORTS.get(model, ())


def frozen_codex_role_effort(runtime: Mapping[str, object], role: str) -> str | None:
    """Resolve a new role-bound effort; legacy runtime identities have no override."""
    if CODEX_TREATMENT_FIELDS.isdisjoint(runtime):
        return None
    if (runtime.get("stage2_session_mode") != "fresh" or runtime.get("service_tier") is not None
            or runtime.get("stage_subagents", "off") != "off"
            or runtime.get("knowledge_delivery_policy") is not None
            or not (runtime.get("profile_fingerprint") or runtime.get("analysis_profile_fingerprint"))):
        raise ValueError("invalid frozen fresh session controls")
    if runtime.get("evidence_transport_policy") not in {None, "stable_forward_evidence_v1"}:
        raise ValueError("unknown frozen evidence transport policy")
    choices = CodexRoleEfforts.model_validate(runtime.get("role_reasoning_effort")).model_dump()
    if (role not in choices or choices["stage2"] != runtime.get("reasoning_effort")
            or any(not codex_model_effort_supported(str(runtime.get("model")), effort)
                   for effort in choices.values())):
        raise ValueError("invalid frozen Codex role reasoning effort")
    return choices[role]


def profile_fingerprint(profile: AnalysisProfile | Mapping[str, object]) -> str:
    validated = validate_analysis_profile(profile)
    payload = profile_identity_payload(validated)
    # Default additions must not invalidate accepted jobs from the previous release.
    if validated.enabled_symbols == (validated.symbol,):
        payload.pop("symbols")
    if validated.decision_stance == "balanced":
        payload.pop("decision_stance")
    encoded = json.dumps(
        payload,
        ensure_ascii=True,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def profile_identity_payload(profile: AnalysisProfile) -> dict[str, object]:
    """Keep default PA identities byte-compatible with pre-policy accepted tasks."""
    payload = profile.model_dump(mode="json")
    if profile.take_profit_mode == "pa" and profile.fixed_reward_risk_ratio == "1.5":
        payload.pop("take_profit_mode")
        payload.pop("fixed_reward_risk_ratio")
    return payload


def analysis_capabilities() -> dict[str, list[dict[str, object]]]:
    deepseek = (
        ModelCapability(
            id="deepseek-v4-flash",
            label="DeepSeek V4 Flash",
            efforts=("low", "medium", "high", "max"),
        ),
        ModelCapability(
            id="deepseek-v4-pro",
            label="DeepSeek V4 Pro",
            efforts=("low", "medium", "high", "max"),
        ),
    )
    labels = {
        "gpt-6-astra": "GPT-6 Astra",
        "gpt-6-luna": "GPT-6 Luna",
        "gpt-5.6-sol": "GPT-5.6 Sol",
        "gpt-5.6-terra": "GPT-5.6 Terra",
        "gpt-5.6-luna": "GPT-5.6 Luna",
        "gpt-5.5": "GPT-5.5",
        "gpt-5.4": "GPT-5.4",
        "gpt-5.4-mini": "GPT-5.4 Mini",
    }
    codex = tuple(
        ModelCapability(id=model, label=labels[model], efforts=efforts)
        for model, efforts in _CODEX_EFFORTS.items()
    )
    return {
        "deepseek_models": [item.to_dict() for item in deepseek],
        "codex_models": [item.to_dict() for item in codex],
        "market_symbols": [
            {"id": symbol, "label": label}
            for symbol, label in zip(MARKET_SYMBOLS, ("黄金永续 XAU", "比特币 BTC", "以太坊 ETH"))
        ],
        "decision_stances": [
            {"id": stance, "label": label}
            for stance, label in (("conservative", "保守"), ("balanced", "平衡"), ("aggressive", "激进"))
        ],
        "concurrency_choices": [{"id": str(n), "label": str(n)} for n in (1, 2, 3)],
        "take_profit_modes": [
            {"id": "pa", "label": "PA Agent 分析进出场"},
            {"id": "fixed_rr", "label": "固定盈亏比"},
        ],
        "reward_risk_ratios": [{"id": n, "label": f"1:{n}"} for n in ("1", "1.5", "2", "2.5")],
    }

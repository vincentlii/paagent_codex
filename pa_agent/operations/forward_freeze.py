"""独立固定前向窗口登记;不读取运行配置、任务 DB,也不激活分析或交易。

集成入口:prepare_freeze 接受 ledger/codec 已冻结的 AnalysisTask,register 仅登记
prepared;start/end 是显式观察事件。每个 Profile asset 必须有且仅有一个真实任务锚点。
旧缺失身份任务拒绝登记,绝不升级任务。样本数由 report 连接真实 source-close 计算。

source_commit 和 runtime_assets_digest 是调用者对发布来源的显式声明;后者应是包含
Runtime 资产及知识文件的完整发布清单 SHA-256(不是仅 skills 的 asset_digest)。本模块
不读取 Git/知识目录来冒充现场验证。另保存任务中实际 Runtime asset digest 和 backend
identity digest;cohort 原值保留其原有代码/知识绑定,无法从 cohort 逆推发布 commit。
定义 JSON 只含白名单配置、身份和摘要,不保存原始 payload、历史 record 或 backend 路径。
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Iterable, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from pa_agent.monitoring.frozen_task_codec import decode_task, encode_task
from pa_agent.monitoring.scheduler import AnalysisTask
from pa_agent.operations.analysis_profile import (
    CODEX_TREATMENT_FIELDS,
    AnalysisProfile,
    profile_fingerprint,
    profile_identity_payload,
)
from pa_agent.operations.demo_settings import DemoExecutionPolicy
from pa_agent.operations.forward_dependencies import statistics_policy
from pa_agent.operations.forward_counterfactual import counterfactual_policy

PROTOCOL = "forward_freeze_v3"
_STATISTICS_PROTOCOL = "forward_freeze_v2"
_LEGACY_PROTOCOL = "forward_freeze_v1"
_DEFINITIONS = "forward_freeze_definitions_v1"
_EVENTS = "forward_freeze_events_v1"
_BACKEND_FIELDS = {
    "backend",
    "provider",
    "model",
    "reasoning_effort",
    "runtime_version",
    "runtime_asset_digest",
    "codex_binary",
    "codex_binary_digest",
    "model_catalog_digest",
    "profile_fingerprint",
    "analysis_profile_fingerprint",
    "service_tier",
} | CODEX_TREATMENT_FIELDS
_ASSET_FIELDS = {
    "asset_key",
    "source",
    "venue",
    "symbol",
    "timeframe",
    "task_id",
    "snapshot_hash",
    "cohort_id",
    "created_at_ms",
    "payload_digest",
    "backend_mode",
    "backend_identity_digest",
    "runtime_asset_digest",
    "execution_target",
    "execution_epoch",
    "task_execution_policy",
    "configuration_fingerprint",
}
_DEFINITION_FIELDS = {
    "protocol",
    "freeze_id",
    "status",
    "first_review_after_days",
    "recorded_at_ms",
    "source_commit",
    "runtime_assets_digest",
    "profile",
    "profile_fingerprint",
    "execution_policy",
    "fast_mode",
    "assets",
}


def _canonical(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    )


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _hex(value: Any, size: int = 64) -> str:
    if (
        not isinstance(value, str)
        or re.fullmatch(f"[0-9a-f]{{{size}}}", value) is None
        or value == "0" * size
    ):
        raise ValueError("invalid_identity_digest")
    return value


def _time(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("invalid_timestamp")
    return value


def _identifier(value: Any) -> str:
    if (
        not isinstance(value, str)
        or len(value) > 200
        or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/+-]*", value) is None
        or value.lower() in {"unknown", "none", "null", "unavailable", "-"}
    ):
        raise ValueError("unknown_identity")
    return value


def _keys(value: Any, fields: set[str]) -> None:
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError("invalid_fields")


def _reject_secret_fields(value: Any) -> None:
    """Open-ended historical metadata is never a credential transport."""
    if isinstance(value, dict):
        for key, item in value.items():
            name = re.sub(r"[^a-z0-9]", "", str(key).lower())
            if any(
                part in name for part in ("secret", "password", "passphrase", "credential")
            ) or name in {
                "apikey",
                "apikeyencrypted",
                "accesstoken",
                "refreshtoken",
                "authorization",
                "privatekey",
                "cookie",
                "token",
            }:
                raise ValueError("secret_fields_forbidden")
            _reject_secret_fields(item)
    elif isinstance(value, list):
        for item in value:
            _reject_secret_fields(item)


def _profile(value: Any) -> tuple[dict, str]:
    if isinstance(value, AnalysisProfile):
        value = value.model_dump(mode="json")
    fields = set(AnalysisProfile.model_fields)
    if isinstance(value, dict) and "evidence_transport_policy" not in value:
        fields.discard("evidence_transport_policy")
    if isinstance(value, dict) and CODEX_TREATMENT_FIELDS.isdisjoint(value):
        fields -= CODEX_TREATMENT_FIELDS
    _keys(value, fields)
    try:
        p = AnalysisProfile.model_validate(value)
        # Pydantic's bool coercion is unsuitable for a frozen identity.
        if any(
            type(value[k]) is not bool for k in ("deepseek_thinking", "higher_timeframe_enabled")
        ):
            raise ValueError
        return p.model_dump(mode="json"), profile_fingerprint(p)
    except (TypeError, ValueError):
        raise ValueError("invalid_profile") from None


def _policy(value: Any) -> dict:
    if isinstance(value, DemoExecutionPolicy):
        value = value.model_dump(mode="json")
    required = {"schema_version", "notional_usdt", "limit_validity_hours", "generation"}
    if (
        not isinstance(value, dict)
        or not required.issubset(value)
        or set(value) - set(DemoExecutionPolicy.model_fields)
        or type(value.get("schema_version")) is not int
    ):
        raise ValueError("invalid_execution_policy")
    try:
        return DemoExecutionPolicy.model_validate(value).model_dump(mode="json")
    except (TypeError, ValueError):
        raise ValueError("invalid_execution_policy") from None


def _configuration(definition: dict, asset: dict) -> str:
    # Same task cannot be relabelled with another manifest, policy, profile or Fast flag.
    return _digest(
        {
            "source_commit": definition["source_commit"],
            "runtime_assets_digest": definition["runtime_assets_digest"],
            "profile": definition["profile"],
            "execution_policy": definition["execution_policy"],
            "fast_mode": definition["fast_mode"],
            **({"statistics_policy": definition["statistics_policy"]} if "statistics_policy" in definition else {}),
            **({"counterfactual_policy": definition["counterfactual_policy"]} if "counterfactual_policy" in definition else {}),
            "asset": {
                k: v
                for k, v in asset.items()
                if k not in {"configuration_fingerprint", "payload_digest", "created_at_ms"}
            },
        }
    )


def prepare_freeze(
    tasks: Iterable[AnalysisTask],
    *,
    source_commit: str,
    runtime_assets_digest: str,
    profile: AnalysisProfile | Mapping,
    execution_policy: DemoExecutionPolicy | Mapping,
    fast_mode: bool,
    recorded_at_ms: int,
) -> dict:
    """构造安全定义,不写文件;不得使用模板 cohort 或补齐旧任务身份。"""
    p, fp = _profile(profile)
    policy = _policy(execution_policy)
    if type(fast_mode) is not bool:
        raise ValueError("invalid_fast_mode")
    definition = {
        "protocol": PROTOCOL,
        "status": "prepared",
        "first_review_after_days": 28,
        "recorded_at_ms": _time(recorded_at_ms),
        "source_commit": _hex(source_commit, 40),
        "runtime_assets_digest": _hex(runtime_assets_digest),
        "profile": p,
        "profile_fingerprint": fp,
        "execution_policy": policy,
        "fast_mode": fast_mode,
        "statistics_policy": statistics_policy(),
        "counterfactual_policy": counterfactual_policy(),
        "assets": [],
    }
    expected_profile = {
        **profile_identity_payload(AnalysisProfile.model_validate(p)),
        "profile_fingerprint": fp,
    }
    for task in tasks:
        if not isinstance(task, AnalysisTask):
            raise TypeError("requires_frozen_analysis_task")
        try:
            raw, payload_digest = encode_task(task)
            exported = json.loads(raw)
            _reject_secret_fields(exported)
            _canonical(exported)  # Reject nonfinite JSON even in open metadata.
            restored = decode_task(raw, payload_digest)
        except (TypeError, ValueError, KeyError):
            raise ValueError("invalid_frozen_task") from None
        payload = restored.payload
        if (
            payload.analysis_profile_identity != expected_profile
            or payload.analysis_profile_fingerprint != fp
        ):
            raise ValueError("frozen_profile_mismatch")
        if (
            payload.demo_execution_policy is None
            or _policy(payload.demo_execution_policy) != policy
        ):
            raise ValueError("frozen_execution_policy_mismatch")
        backend = dict(payload.analysis_backend_identity)
        if set(backend) - _BACKEND_FIELDS:
            raise ValueError("invalid_backend_fields")
        runtime_digest = None
        if payload.analysis_backend_mode == "deepseek_only":
            if backend or fast_mode:
                raise ValueError("direct_backend_fast_or_identity_mismatch")
        elif payload.analysis_backend_mode in {"codex_only", "auto"}:
            runtime_digest = _hex(backend.get("runtime_asset_digest"))
            _hex(backend.get("codex_binary_digest"))
            for name in (
                "backend",
                "provider",
                "model",
                "reasoning_effort",
                "runtime_version",
                "codex_binary",
            ):
                _identifier(backend.get(name))
            if (
                backend["backend"] != "codex_agent"
                or backend["model"] != p["codex_model"]
                or backend["reasoning_effort"] != p["codex_reasoning_effort"]
                or backend.get("service_tier") not in {None, "fast"}
                or (backend.get("service_tier") == "fast") != fast_mode
            ):
                raise ValueError("frozen_backend_mismatch")
            for name in ("profile_fingerprint", "analysis_profile_fingerprint"):
                if name in backend and backend[name] != fp:
                    raise ValueError("frozen_backend_profile_mismatch")
            if "model_catalog_digest" in backend:
                _hex(backend["model_catalog_digest"])
        else:
            raise ValueError("unknown_backend")
        if payload.execution_target != "okx_demo":
            raise ValueError("unknown_execution_target")
        asset = {
            "asset_key": task.asset_key,
            "source": task.source,
            "venue": task.venue,
            "symbol": task.symbol,
            "timeframe": task.timeframe,
            "task_id": task.task_id,
            "snapshot_hash": task.snapshot_hash,
            "cohort_id": task.cohort_id,
            "created_at_ms": _time(task.created_at_ms),
            "payload_digest": payload_digest,
            "backend_mode": payload.analysis_backend_mode,
            "backend_identity_digest": _digest(backend),
            "runtime_asset_digest": runtime_digest,
            "execution_target": payload.execution_target,
            "execution_epoch": _identifier(payload.execution_epoch),
            "task_execution_policy": payload.execution_policy,
        }
        asset["configuration_fingerprint"] = _configuration(definition, asset)
        definition["assets"].append(asset)
    definition["assets"].sort(key=lambda a: a["asset_key"])
    definition["freeze_id"] = _digest(definition)
    return validate_freeze(definition)


def validate_freeze(value: dict) -> dict:
    """校验 prepare_freeze 的安全定义;不接受额外字段、不升级旧定义。"""
    protocol = value.get('protocol') if isinstance(value,dict) else None
    extension = {'statistics_policy'} if protocol in (PROTOCOL,_STATISTICS_PROTOCOL) else set()
    if protocol==PROTOCOL:
        extension.add('counterfactual_policy')
    _keys(value, _DEFINITION_FIELDS | extension)
    if (
        protocol not in (PROTOCOL,_STATISTICS_PROTOCOL,_LEGACY_PROTOCOL)
        or value["status"] != "prepared"
        or type(value["first_review_after_days"]) is not int
        or value["first_review_after_days"] != 28
        or type(value["fast_mode"]) is not bool
    ):
        raise ValueError("invalid_freeze_protocol")
    if protocol in (PROTOCOL,_STATISTICS_PROTOCOL) and _canonical(value['statistics_policy']) != _canonical(statistics_policy()):
        raise ValueError('invalid_forward_statistics_policy')
    if protocol==PROTOCOL and _canonical(value['counterfactual_policy']) != _canonical(counterfactual_policy()):
        raise ValueError('invalid_forward_counterfactual_policy')
    _hex(value["source_commit"], 40)
    _hex(value["runtime_assets_digest"])
    _time(value["recorded_at_ms"])
    p, fp = _profile(value["profile"])
    if p != value["profile"] or fp != value["profile_fingerprint"]:
        raise ValueError("invalid_profile_fingerprint")
    if _policy(value["execution_policy"]) != value["execution_policy"]:
        raise ValueError("noncanonical_execution_policy")
    assets = value["assets"]
    if not isinstance(assets, list) or not assets:
        raise ValueError("missing_frozen_tasks")
    scopes = set()
    for a in assets:
        _keys(a, _ASSET_FIELDS)
        for key in ("source", "venue", "symbol", "timeframe", "execution_epoch"):
            _identifier(a[key])
        for key in (
            "task_id",
            "snapshot_hash",
            "cohort_id",
            "payload_digest",
            "backend_identity_digest",
            "configuration_fingerprint",
        ):
            _hex(a[key])
        if (
            a["source"] != p["source"]
            or a["venue"] != p["exchange"]
            or a["symbol"] not in p["symbols"]
            or a["timeframe"] != p["timeframe"]
            or a["execution_target"] != "okx_demo"
            or a["task_execution_policy"] not in {None, "limit_3bar_v1"}
        ):
            raise ValueError("frozen_scope_mismatch")
        if a["backend_mode"] == "deepseek_only":
            if a["runtime_asset_digest"] is not None or value["fast_mode"]:
                raise ValueError("invalid_direct_identity")
        elif a["backend_mode"] in {"codex_only", "auto"}:
            _hex(a["runtime_asset_digest"])
        else:
            raise ValueError("unknown_backend")
        recreated = AnalysisTask.create(
            source=a["source"],
            venue=a["venue"],
            symbol=a["symbol"],
            timeframe=a["timeframe"],
            cohort_id=a["cohort_id"],
            snapshot_hash=a["snapshot_hash"],
            payload=None,
            created_at_ms=_time(a["created_at_ms"]),
        )
        if (
            recreated.task_id != a["task_id"]
            or recreated.asset_key != a["asset_key"]
            or a["created_at_ms"] > value["recorded_at_ms"]
            or a["configuration_fingerprint"] != _configuration(value, a)
        ):
            raise ValueError("frozen_task_identity_mismatch")
        if a["asset_key"] in scopes:
            raise ValueError("duplicate_asset_scope")
        scopes.add(a["asset_key"])
    if {a["symbol"] for a in assets} != set(p["symbols"]):
        raise ValueError("incomplete_profile_scope")
    if assets != sorted(assets, key=lambda a: a["asset_key"]):
        raise ValueError("noncanonical_asset_order")
    if _hex(value["freeze_id"]) != _digest({k: v for k, v in value.items() if k != "freeze_id"}):
        raise ValueError("freeze_digest_mismatch")
    return json.loads(_canonical(value))


class ForwardFreezeStore:
    """只操作自有新增 append-only 表;构造和 list_windows 永不建库。

    register/start/end 返回窗口投影(含 definition、status、started_at_ms、ended_at_ms、
    end_reason);start/end 的 at_ms 是调用者明确提供的真实事件时间。结束后的同 ID 不再
    start;新身份须新定义。同 asset scope 跨 cohort/版本仍互斥,历史窗口也不能重叠。
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)

    @contextmanager
    def _connection(self, *, write: bool, create: bool = False):
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        mode = "rwc" if create else "rw" if write else "ro"
        db = sqlite3.connect(self.path.resolve().as_uri() + f"?mode={mode}", uri=True, timeout=10)
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            else:
                db.execute("PRAGMA query_only=ON")
            yield db
            if write:
                db.commit()
        except BaseException:
            if write:
                db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _schema(db):
        db.execute(
            f"CREATE TABLE IF NOT EXISTS {_DEFINITIONS} (freeze_id TEXT PRIMARY KEY, definition_json TEXT NOT NULL)"
        )
        db.execute(f"""CREATE TABLE IF NOT EXISTS {_EVENTS} (
            freeze_id TEXT NOT NULL REFERENCES {_DEFINITIONS}(freeze_id),
            kind TEXT NOT NULL CHECK(kind IN ('start','end')), at_ms INTEGER NOT NULL,
            reason TEXT, PRIMARY KEY(freeze_id, kind))""")
        for table in (_DEFINITIONS, _EVENTS):
            for action in ("UPDATE", "DELETE"):
                db.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_no_{action.lower()}
                    BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, 'append_only'); END""")

    @staticmethod
    def _windows(db) -> list[dict]:
        # sqlite_master is only used to discover our own table, never another ledger.
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (_DEFINITIONS,)
        ).fetchone()
        if not exists:
            return []
        events = {}
        for fid, kind, at, reason in db.execute(
            f"SELECT freeze_id, kind, at_ms, reason FROM {_EVENTS}"
        ):
            events.setdefault(fid, {})[kind] = (at, reason)
        result = []
        for fid, raw in db.execute(
            f"SELECT freeze_id, definition_json FROM {_DEFINITIONS} ORDER BY rowid"
        ):
            d = validate_freeze(json.loads(raw))
            if fid != d["freeze_id"]:
                raise ValueError("registry_identity_mismatch")
            e = events.get(fid, {})
            start, end = e.get("start", (None, None))[0], e.get("end", (None, None))[0]
            if (start is not None and _time(start) < d["recorded_at_ms"]) or (
                end is not None and (start is None or _time(end) < start)
            ):
                raise ValueError("invalid_registry_chronology")
            result.append(
                {
                    "definition": d,
                    "freeze_id": fid,
                    "status": (
                        "ended"
                        if end is not None
                        else "active" if start is not None else "prepared"
                    ),
                    "started_at_ms": start,
                    "ended_at_ms": end,
                    "end_reason": e.get("end", (None, None))[1],
                }
            )
        return result

    def list_windows(self) -> list[dict]:
        if not self.path.exists():
            return []
        with self._connection(write=False) as db:
            return self._windows(db)

    def register(self, definition: dict) -> dict:
        d = validate_freeze(definition)
        with self._connection(write=True, create=True) as db:
            self._schema(db)
            for previous in self._windows(db):
                if previous["freeze_id"] == d["freeze_id"]:
                    return previous
                bindings = {a["task_id"]: a for a in previous["definition"]["assets"]}
                for a in d["assets"]:
                    old = bindings.get(a["task_id"])
                    if old is not None and any(
                        old[k] != a[k] for k in ("payload_digest", "configuration_fingerprint")
                    ):
                        raise ValueError("task_configuration_conflict")
            db.execute(f"INSERT INTO {_DEFINITIONS} VALUES (?,?)", (d["freeze_id"], _canonical(d)))
            return next(w for w in self._windows(db) if w["freeze_id"] == d["freeze_id"])

    def _event(self, freeze_id: str, at_ms: int, reason: str | None, *, kind: str) -> dict:
        _hex(freeze_id)
        _time(at_ms)
        if not self.path.exists():
            raise ValueError("freeze_not_registered")
        if kind == "end" and (
            not isinstance(reason, str)
            or not reason.strip()
            or len(reason) > 500
            or any(ord(c) < 32 for c in reason)
        ):
            raise ValueError("end_reason_required")
        with self._connection(write=True) as db:
            windows = self._windows(db)
            w = next((w for w in windows if w["freeze_id"] == freeze_id), None)
            if w is None:
                raise ValueError("freeze_not_registered")
            if kind == "start":
                if w["status"] == "ended":
                    raise ValueError("ended_window_cannot_restart")
                if w["status"] == "active":
                    if at_ms == w["started_at_ms"]:
                        return w
                    raise ValueError("window_already_started")
                if at_ms < w["definition"]["recorded_at_ms"]:
                    raise ValueError("start_before_registration")
                scopes = {a["asset_key"] for a in w["definition"]["assets"]}
                for other in windows:
                    if other["freeze_id"] == freeze_id or other["started_at_ms"] is None:
                        continue
                    if scopes.intersection(
                        a["asset_key"] for a in other["definition"]["assets"]
                    ) and (other["ended_at_ms"] is None or at_ms < other["ended_at_ms"]):
                        raise ValueError("conflicting_scope_window")
            else:
                if w["status"] == "ended":
                    if at_ms == w["ended_at_ms"] and reason == w["end_reason"]:
                        return w
                    raise ValueError("window_already_ended")
                if w["started_at_ms"] is None or at_ms < w["started_at_ms"]:
                    raise ValueError("end_before_start")
            db.execute(f"INSERT INTO {_EVENTS} VALUES (?,?,?,?)", (freeze_id, kind, at_ms, reason))
            return next(w for w in self._windows(db) if w["freeze_id"] == freeze_id)

    def start(self, freeze_id: str, at_ms: int) -> dict:
        return self._event(freeze_id, at_ms, None, kind="start")

    def end(self, freeze_id: str, at_ms: int, reason: str) -> dict:
        return self._event(freeze_id, at_ms, reason, kind="end")

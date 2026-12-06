"""Concrete local operator preparation; no implicit model, venue or release approval."""

# ruff: noqa: RUF001 -- generated Chinese operator instructions retain native punctuation

import argparse
import json
import os
import sqlite3
import tempfile
from contextlib import closing, suppress
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from ..research_budget import HISTORY_SHA256
from . import first_paper
from .calendar import (
    VERIFIED_YEARS,
    calendar_coverage_status,
    load_verified_xyz_calendar,
    observed_xyz_calendar,
    observed_xyz_calendar_range,
)
from .cost import CostPolicy
from .economic import RELAY_POLICY
from .measurements import PRICING_SESSION_PROFILE
from .model import MAX_INPUT_BYTES, TOOLS_PROTOCOL, Batch, runtime_identity
from .playbook_market import NY
from .playbook_paper import EXPECTED_COST_MODEL
from .releases import ReleaseApproval, ReleaseBinding, Releases, fingerprint
from .resources import build_assets, load_settings, verify_assets
from .runner import clock, digest, transport_json
from .scenarios import MORNING_ENTRY_POLICIES, MORNING_REVERSAL_V2
from .supervisor import original_budget_root, session_settings


def write_new(path, value):
    raw = (transport_json(value) + "\n").encode() if not isinstance(value, str) else value.encode()
    temporary = None
    try:
        if not path.exists():
            with tempfile.NamedTemporaryFile(
                dir=path.parent, prefix=".ict-write-", delete=False
            ) as output:
                temporary = Path(output.name)
                output.write(raw)
                output.flush()
                os.fsync(output.fileno())
            try:
                # Publish completed bytes without replacing even a racing writer's artifact.
                if os.name == "nt":
                    temporary.rename(path)  # Windows rename requires the destination to be absent.
                else:
                    os.link(temporary, path)
                return
            except FileExistsError:
                pass
        if path.read_bytes() != raw:
            raise ValueError("operator artifact already exists with another identity: " + path.name)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def preparation_time(path, binding, now):
    if not path.exists():
        write_new(path, {"binding": binding, "requested_at": now})
    saved = json.loads(path.read_bytes())
    requested_at = saved["requested_at"]
    if saved["binding"] != binding or type(requested_at) is not int or not 0 <= requested_at <= now:
        raise ValueError("preparation already belongs to another identity or clock")
    return requested_at


def initialize(
    root,
    assets,
    *,
    equity,
    day,
    model="gpt-6-luna",
    reasoning="xhigh",
    transport=None,
    afternoon_replan=False,
    calendar_path=None,
    first_paper_only=False,
):
    from .cli_transport import transport_for
    from .forward_review import POLICY as RETROSPECTIVE_POLICY
    from .host import AFTERNOON_REPLAN_POLICY
    from .reasoning import effort_for

    root = Path(root).resolve()
    if root.exists():
        raise ValueError(
            "operator directory already exists; preserve it and create a distinct reviewed preparation"
        )
    amount = Decimal(equity)
    if not amount.is_finite() or amount <= 0:
        raise ValueError("modeled account equity must be positive")
    selected = date.fromisoformat(day)
    if calendar_path is None:
        if selected.month <= 2 and (selected.year - 1) in VERIFIED_YEARS and selected.year in VERIFIED_YEARS:
            calendar = observed_xyz_calendar_range((selected.year - 1, selected.year))
        else:
            calendar = observed_xyz_calendar(selected.year)
    else:
        calendar = load_verified_xyz_calendar(calendar_path, selected)
    if not calendar["days"][day] or calendar["days"][day]["opening"] is None:
        raise ValueError("selected date has no verified analysis session")
    effort_for({"reasoning_effort": reasoning})
    chosen_transport = transport_for({"transport": transport})
    asset = verify_assets(assets)
    risk = amount * Decimal("0.005")
    profile = {
        "engine": "scenario_v1",
        "confirmation_policy": "trigger_snapshot_v1",
        "retrospective_policy": RETROSPECTIVE_POLICY,
        "retrospective_max_daily_tokens": 1600000,
        "brief_profile": PRICING_SESSION_PROFILE,
        "assets": {
            "root": str(Path(assets).resolve()),
            "manifest_sha256": asset["manifest_sha256"],
        },
        "calendar": calendar,
        "cost_policy": None,
        "cost_model": EXPECTED_COST_MODEL,
        "economic_policy": RELAY_POLICY,
        "risk": {"risk_cash": str(risk), "max_loss_cash": str(risk * 2)},
        "model_batch": {
            "protocol": TOOLS_PROTOCOL,
            "model": model,
            "reasoning_effort": reasoning,
            "batch_id": "ict-paper-" + day,
            "max_tasks": 3,
            "max_input_bytes": MAX_INPUT_BYTES,
            "max_output_tokens": 64000,
            "max_reported_tokens": 800000,
            "timeout_seconds": 120,
        },
    }
    if afternoon_replan:
        profile["afternoon_replan_policy"] = AFTERNOON_REPLAN_POLICY
    else:
        profile["entry_policy"] = MORNING_REVERSAL_V2
    if chosen_transport is not None:
        profile["model_batch"]["transport"] = chosen_transport.model_dump()
    if first_paper_only:
        if (
            afternoon_replan
            or model != "gpt-6-luna"
            or reasoning != "xhigh"
            or chosen_transport is None
        ):
            raise ValueError(
                "first Paper requires morning reversal and the dedicated Luna xhigh CLI"
            )
        profile[first_paper.DAY] = day
        del profile["retrospective_policy"], profile["retrospective_max_daily_tokens"]
        profile["model_batch"].update(batch_id="ict-first-paper-" + day, max_tasks=2)
    # Validate model name/bounds without granting an execution identity.
    Batch.model_validate(
        profile["model_batch"]
        | {
            "approved_for_execution": False,
            "starts_ms": calendar["days"][day]["opening"],
            "ends_ms": calendar["days"][day]["flatten"],
            **dict.fromkeys(
                ("state_sha256", "budget_root_sha256", "profile_sha256", "runtime_sha256"), "0" * 64
            ),
            "history_sha256": HISTORY_SHA256,
        }
    )
    root.mkdir(parents=True)
    write_new(root / "profile.json", profile)
    write_new(
        root / "operator.json",
        {
            "protocol": "ict_playbook_operator_v1",
            "day": day,
            "modeled_equity": str(amount),
            "risk_fraction": "0.005",
            "state": "paper",
            "budget_root_sha256": _budget_identity(profile),
            **({first_paper.DAY: day} if first_paper_only else {}),
        },
    )
    write_new(
        root / "run-observation.ps1",
        """param([string]$Python = "python")
$ErrorActionPreference = "Stop"
& $Python -B -m pa_agent.ict_bot.playbook.supervisor (Join-Path $PSScriptRoot "paper") (Join-Path $PSScriptRoot "profile.json") @args
exit $LASTEXITCODE
""",
    )
    write_new(
        root / "run-observation.sh",
        """#!/bin/sh
set -eu
ICT_OPERATOR_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "${PYTHON:-python3}" -B -m pa_agent.ict_bot.playbook.supervisor "$ICT_OPERATOR_DIR/paper" "$ICT_OPERATOR_DIR/profile.json" "$@"
""",
    )
    write_new(
        root / "操作说明.md",
        """# 本地 ICT 运行资料

默认只采集公共行情和推进本地观察，不调用模型或启用交易账户。费用未知保持 null；原教学和历史额度从已校验的外部资产读取。

1. `python -B -m pa_agent.ict_bot.playbook.operator doctor <本目录>` 查看缺失条件。
2. `run-observation.ps1` 或 `sh run-observation.sh` 启动公共观察；加 `--once` 只运行一次。
3. 在原入场时段内运行 `capture-cost <本目录> <cost.json> <新证据.json>`，用公开行情核对费用草案。审阅后用 `set-cost <本目录> <cost.json>` 明确绑定费用；已登记配置不可改写。
4. `prepare-paper <本目录>` 生成 release-approval.json、bound-profile.json 和 batch.json。默认全部未批准，不调用模型。
5. 复核后明确填写批准文件，运行 `approve-paper <本目录>` 登记；仍不启动模型。`run-paper <本目录>` 再启动已批准批次。
6. 批次或模型登录不可用时，使用 `recover-paper <原目录> --day <纽约交易日>` 继续原模拟订单。加 `--once` 只推进一轮。
7. 若原前向模型调用中断并阻塞预检，用 `settle-paper-attempt <原目录> --day <纽约交易日>` 核对原账本。仍可能在调用时窗内时等待原期限，未知结果不重发、不退额度。

API 密钥仅从 ICT_PLAYBOOK_OPENAI_API_KEY 环境变量读取，不写入这些文件。若 init 明确选择 transport，则模型使用冻结的隔离 CLI 登录目录；需要另行登录，不复制本应用或 PA 的凭据，也不自动回退 API。真实账户独立使用 execution_service 的明确批准和专用 API signer。这里的 equity 仅用于 modeled Paper 风险预算，不能冒充实际账户余额。

过期批次不得改写或自动延长；旧观察、首次答案、失败和预算保留。新准备须使用原预算目录及新的明确批次，不能通过换目录清空消耗。最终运行前仍须核验实时成本、日历、实际模型支持、知识与源码身份。资料准备不认证盈利或实际场所执行。
""",
    )
    return {
        "mode": "public_observation",
        "root": str(root),
        "profile": str(root / "profile.json"),
        "model_enabled": False,
        "exchange_enabled": False,
    }


def _budget_identity(settings):
    from ..research_batch import state_identity

    return state_identity(first_paper.budget_for(original_budget_root(), settings))


def bindings(root):
    from ..research_batch import state_identity

    root = Path(root).resolve()
    info = json.loads((root / "operator.json").read_bytes())
    if info["protocol"] != "ict_playbook_operator_v1" or info[
        "budget_root_sha256"
    ] != _budget_identity(info):
        raise ValueError("operator must use the original fixed ICT budget directory")
    state = (root / info["state"]).resolve()
    if not state.is_relative_to(root) or state == root:
        raise ValueError("operator state path exceeds its isolated directory")
    return info, state, state_identity(state)


def recovery_binding(root, day):
    root = Path(root).resolve()
    info, state, state_sha = bindings(root)
    day = date.fromisoformat(day if day is not None else info["day"]).isoformat()
    settings = load_settings(root / "bound-profile.json")
    batch = Batch.model_validate_json((root / "batch.json").read_bytes())
    if (
        not state.is_dir()
        or not batch.approved_for_execution
        or batch.state_sha256 != state_sha
        or batch.budget_root_sha256 != info["budget_root_sha256"]
        or batch.profile_sha256 != digest(settings)
        or batch.runtime_sha256 != runtime_identity()
        or settings.get(first_paper.DAY) != info.get(first_paper.DAY)
        or not batch.matches_model_settings(settings.get("model_batch", {}))
    ):
        raise ValueError("Paper recovery requires the original approved profile and runtime")
    return state, settings, batch, day


def recover_paper(root, *, day=None, once=False):
    from .supervisor import exclusive_host, recover_session

    state, settings, _, day = recovery_binding(root, day)
    with exclusive_host(state):
        recover_session(state, settings, day, once=once)


def settle_paper_attempt(root, *, day=None):
    from pa_agent.execution.demo_worker import WorkerLock

    from .model import settle_interrupted_paper
    from .supervisor import exclusive_host, existing_approved_host

    state, settings, batch, day = recovery_binding(root, day)
    original_budget = original_budget_root().resolve()
    budget = first_paper.budget_for(original_budget, settings)
    database = budget / "observations.sqlite"
    if not database.is_file():
        raise ValueError("original ICT budget store is required to settle a Paper attempt")
    with (
        exclusive_host(state),
        closing(WorkerLock(original_budget / "host.lock")),
        closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True)) as db,
    ):
        if first_paper.DAY in settings:
            identity = digest(batch.model_dump())
            first_paper.check_marker(original_budget, identity)
            first_paper.require(db, identity)
        host = existing_approved_host(state, settings, day)
        return settle_interrupted_paper(db, host, batch, now=clock())


def model_window_end(manifest, day, cost):
    from .forward_review import POLICY, review_window

    if first_paper.DAY in manifest:
        return min(manifest["entry_until"], cost.valid_until)
    if manifest.get("retrospective_policy") == POLICY:
        return review_window(day)[1]
    return min(manifest["flatten"], cost.valid_until)


def capture_cost(root, cost_path, output):
    """Record one reproducible public observation for the configured entry session."""
    from .cost import CostGateError, from_public, public_quote_inputs

    root = Path(root).resolve()
    info, _, _ = bindings(root)
    settings = load_settings(root / "profile.json")
    if settings.get(first_paper.DAY) != info.get(first_paper.DAY):
        raise ValueError("operator preparation differs from the approved budget scope")
    policy = CostPolicy.model_validate_json(cost_path.read_bytes())
    policy.require_entry_policy()
    selected = session_settings(settings, info["day"])
    now = clock()
    evidence = {
        "protocol": "ict_paper_cost_observation_v1",
        "source": "hyperliquid_mainnet_public_info",
        "day": info["day"],
        "profile_sha256": digest(settings),
        "policy": policy.model_dump(mode="json"),
        "policy_sha256": digest(policy.model_dump()),
        "cost_model": settings.get("cost_model"),
        "checked_at": now,
        "model_enabled": False,
        "exchange_enabled": False,
    }
    if output.exists():
        raise ValueError("cost evidence output already exists")
    if selected is None:
        evidence["state"] = "verified_session_missing"
    else:
        manifest, opening = selected
        entry_until = manifest["entry_until"]
        evidence["entry_window"] = [opening, entry_until]
        if not opening <= now < entry_until:
            evidence["state"] = "outside_entry_window"
        elif now >= policy.valid_until:
            evidence["state"] = "cost_policy_expired"
        else:
            try:
                started, received, book, metadata = public_quote_inputs()
            except (OSError, ValueError) as exc:
                evidence.update(state="public_capture_unavailable", failure=type(exc).__name__)
            else:
                evidence.update(
                    started_at=started, received_at=received, book=book, metadata=metadata
                )
                try:
                    quote = from_public(
                        policy,
                        book,
                        metadata,
                        received,
                        requested_at=started,
                        cost_model=evidence["cost_model"],
                    )
                except CostGateError as exc:
                    evidence.update(state="quote_rejected", failure=exc.reason)
                except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
                    evidence.update(state="quote_rejected", failure=type(exc).__name__)
                else:
                    if not now <= started <= received < entry_until or book["time"] < opening:
                        evidence["state"] = "quote_outside_entry_window"
                    else:
                        evidence.update(
                            state="quote_matches_policy", quote=quote.model_dump(mode="json")
                        )
    write_new(output, evidence)
    return {key: value for key, value in evidence.items() if key not in ("book", "metadata")} | {
        "evidence": str(output.resolve()),
    }


def prepare_paper(root, *, now=None):
    now = clock() if now is None else now
    root = Path(root).resolve()
    info, _, state_sha = bindings(root)
    settings = load_settings(root / "profile.json")
    if settings.get(first_paper.DAY) != info.get(first_paper.DAY):
        raise ValueError("operator preparation differs from the approved budget scope")
    if settings.get("cost_policy") is None:
        raise ValueError("explicit cost policy is required before model preparation")
    cost = CostPolicy.model_validate(settings["cost_policy"])
    cost.require_entry_policy()
    session = session_settings(settings, info["day"])
    if session is None:
        raise ValueError("operator day is not a verified session")
    manifest, opening = session
    ends = model_window_end(manifest, info["day"], cost)
    if not max(now, opening) < ends:
        raise ValueError("cost policy or selected model window has expired")
    original_budget = original_budget_root()
    pilot = first_paper.DAY in settings
    budget = first_paper.budget_for(original_budget, settings)
    if not pilot and not (budget / "observations.sqlite").is_file():
        raise ValueError(
            "original ICT budget store is missing; do not create a replacement ceiling"
        )
    output = root / "prepared.json"
    input_sha, runtime_sha = digest(settings), runtime_identity()
    if output.exists():
        saved = json.loads(output.read_bytes())
        if saved["input_sha256"] != input_sha or saved["runtime_sha256"] != runtime_sha:
            raise ValueError(
                "prepared artifacts already exist under another profile or code identity"
            )
        return saved
    request = preparation_time(
        root / "prepare-request.json",
        digest(
            {
                "profile": input_sha,
                "runtime": runtime_sha,
                "day": info["day"],
                "state": state_sha,
                "budget": info["budget_root_sha256"],
            }
        ),
        now,
    )
    store = Releases(budget / "playbook-releases.sqlite")
    candidate = store.candidate(settings, now=lambda: request)
    profile = json.loads((root / "profile.json").read_bytes()) | {
        "release": candidate["settings_binding"]
    }
    bound = settings | {"release": candidate["settings_binding"]}
    batch = Batch.model_validate(
        settings["model_batch"]
        | {
            "approved_for_execution": False,
            "starts_ms": max(request, opening),
            "ends_ms": ends,
            "state_sha256": state_sha,
            "budget_root_sha256": info["budget_root_sha256"],
            "profile_sha256": digest(bound),
            "runtime_sha256": runtime_sha,
            "history_sha256": HISTORY_SHA256,
        }
    )
    if pilot:
        first_paper.validate_scope(bound, batch, opening, manifest["entry_until"])
    write_new(root / "release-candidate.json", candidate)
    write_new(root / "release-approval.json", candidate["approval"])
    write_new(root / "bound-profile.json", profile)
    write_new(root / "batch.json", batch.model_dump())
    result = {
        "profile": str(root / "bound-profile.json"),
        "batch": str(root / "batch.json"),
        "approval": str(root / "release-approval.json"),
        "release_id": candidate["release_id"],
        "input_sha256": input_sha,
        "runtime_sha256": runtime_sha,
        "model_enabled": False,
        "exchange_enabled": False,
    }
    write_new(output, result)
    return result


def inspect(root, *, now=None, environ=None, fee_observation=None, venue_spec=None):
    from ..research_batch import state_identity
    from .playbook_market import check_fee_drift

    now = clock() if now is None else now
    environ = os.environ if environ is None else environ
    root = Path(root).resolve()
    info, state, _state_sha = bindings(root)
    path = root / (
        "bound-profile.json" if (root / "bound-profile.json").is_file() else "profile.json"
    )
    settings = load_settings(path)
    batch_path = root / "batch.json"
    batch = Batch.model_validate_json(batch_path.read_bytes()) if batch_path.is_file() else None
    blockers = []
    warnings = []
    calendar_coverage = calendar_coverage_status(
        settings.get("calendar"), datetime.fromtimestamp(now / 1000, NY).date()
    )
    if calendar_coverage["warning"]:
        warnings.append(calendar_coverage["warning"])
    fee_sentinel_report = None
    selected = session_settings(settings, info["day"])
    observation = selected is not None
    if not observation:
        blockers.append("verified_session_missing")
    if settings.get("cost_policy") is None:
        blockers.append("cost_policy_unverified")
    else:
        policy = CostPolicy.model_validate(settings["cost_policy"])
        if policy.max_mark_oracle_bps is None:
            blockers.append("mark_oracle_policy_unverified")
        from .forward_review import POLICY, review_window

        review_only = (
            settings.get("retrospective_policy") == POLICY
            and review_window(info["day"])[0] <= now < review_window(info["day"])[1]
        )
        if now >= policy.valid_until and not review_only:
            blockers.append("cost_policy_expired")
        if (
            fee_observation is not None
            or venue_spec is not None
            or policy.max_maker_fee is not None
            or policy.max_taker_fee is not None
        ):
            obs = fee_observation or {}
            spec = policy.to_venue_spec(venue_spec) if venue_spec is None else venue_spec
            sentinel = check_fee_drift(
                spec,
                observed_maker=obs.get("maker", policy.maker),
                observed_taker=obs.get("taker", policy.taker),
                observed_growth_mode=obs.get("growth_mode", policy.growth_mode),
                observed_deployer_fee_scale=obs.get(
                    "deployer_fee_scale", policy.deployer_fee_scale
                ),
            )
            fee_sentinel_report = sentinel.to_dict()
            warnings.extend(sentinel.warnings)
            if sentinel.blocked:
                blockers.append("fee_terms_changed")
    if settings.get(first_paper.DAY) != info.get(first_paper.DAY):
        blockers.append("operator_budget_scope_differs")
    budget_root = first_paper.budget_for(original_budget_root(), settings)
    budget_report, batch_report, budget_blockers = inspect_budget(
        budget_root / "observations.sqlite", settings, batch
    )
    blockers.extend(budget_blockers)
    from .cli_transport import transport_for

    transport = transport_for(settings.get("model_batch", {}))
    if transport is None:
        if not environ.get("ICT_PLAYBOOK_OPENAI_API_KEY"):
            blockers.append("dedicated_model_key_missing")
    else:
        try:
            transport.ready()
        except (OSError, ValueError):
            blockers.append("dedicated_cli_integrity_or_login_missing")
    if batch is None:
        blockers.append("batch_not_prepared")
    else:
        if not batch.matches_model_settings(settings.get("model_batch", {})):
            blockers.append("batch_model_settings_differ")
        if not batch.approved_for_execution:
            blockers.append("batch_not_approved")
        if not batch.starts_ms <= now < batch.ends_ms:
            blockers.append("batch_outside_window")
        if (
            batch.runtime_sha256 != runtime_identity()
            or batch.profile_sha256 != digest(settings)
            or batch.state_sha256 != state_identity(state)
            or batch.budget_root_sha256 != _budget_identity(info)
        ):
            blockers.append("batch_identity_differs")
    registry = budget_root / "playbook-releases.sqlite"
    if "release" not in settings or not registry.is_file():
        blockers.append("release_not_active")
    else:
        try:
            Releases(registry, create=False).require(settings)
        except (OSError, ValueError, sqlite3.Error):
            blockers.append("release_not_active")
    preopen_ready = (
        first_paper.DAY in settings
        and selected is not None
        and batch is not None
        and batch.starts_ms == selected[1] > now
        and datetime.fromtimestamp(now / 1000, NY).date().isoformat() == info["day"]
        and blockers == ["batch_outside_window"]
        and batch_report["state"] in ("unregistered", "ready")
    )
    return {
        "protocol": "ict_playbook_operator_check_v1",
        "observation_ready": observation,
        "model_ready": not blockers,
        "model_calls_ready": not blockers and batch_report["state"] in ("unregistered", "ready"),
        **({"preopen_ready": preopen_ready} if first_paper.DAY in settings else {}),
        "batch_state": batch_report,
        "exchange_enabled": False,
        "blockers": blockers,
        "warnings": warnings,
        "calendar_coverage": calendar_coverage,
        **({"fee_sentinel": fee_sentinel_report} if fee_sentinel_report is not None else {}),
        "budget": budget_report,
        "state": str(state),
        "profile": str(path),
        "checked": now,
        "limits": "Offline configuration only; current market/cost, calendar and provider checks still run at admission.",
    }


def inspect_budget(path, settings, batch):
    """Report balances only from a stable snapshot with no outstanding journal."""
    unknown = {"remaining": None, "pending": None}
    unknown_batch = {"state": "unknown" if batch else "not_prepared", "remaining_tasks": None}
    pilot = first_paper.DAY in settings
    if pilot:
        unknown |= {"original_remaining": None, "original_pending": None}
        if batch is None:
            return unknown, unknown_batch, ["first_paper_grant_not_prepared"]
        try:
            first_paper.check_marker(path.parent.parent, digest(batch.model_dump()))
        except (OSError, ValueError):
            return unknown, unknown_batch, ["first_paper_grant_unavailable"]
    try:
        path = path.resolve()
        original = budget_file_identity(path)
    except FileNotFoundError:
        return (
            unknown,
            unknown_batch,
            ["first_paper_budget_store_missing" if pilot else "original_budget_store_missing"],
        )
    except OSError:
        return unknown, unknown_batch, ["original_budget_store_unreadable"]

    unstable = ["original_budget_live_owner_requires_reconciliation"]
    journals = tuple(path.with_name(path.name + suffix) for suffix in ("-wal", "-journal"))
    try:
        if any(journal.exists() for journal in journals):
            return unknown, unknown_batch, unstable
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            if pilot:
                budget_report, batch_report, blockers = inspect_first_paper_rows(db, batch, unknown)
            else:
                budget_report, batch_report, blockers = inspect_budget_rows(db, settings, batch)
        if any(journal.exists() for journal in journals) or budget_file_identity(path) != original:
            return unknown, unknown_batch, unstable
    except FileNotFoundError:
        return unknown, unknown_batch, unstable
    except (OSError, sqlite3.Error, ValueError):
        return unknown, unknown_batch, ["original_budget_store_unreadable"]
    return budget_report, batch_report or unknown_batch, blockers


def inspect_first_paper_rows(db, batch, unknown):
    first_paper.require(db, digest(batch.model_dump()))
    tables = {name for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    remaining = 2 - db.execute("SELECT COUNT(*) FROM first_paper_slots").fetchone()[0]
    pending = (
        db.execute("SELECT COUNT(*) FROM ict_playbook_attempt WHERE result IS NULL").fetchone()[0]
        if "ict_playbook_attempt" in tables
        else 0
    )
    return (
        unknown | {"remaining": remaining, "pending": pending},
        inspect_batch_registration(db, tables, batch),
        ["playbook_provider_outcome_unresolved"] if pending else [],
    )


def budget_file_identity(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def inspect_budget_rows(db, settings, batch):
    from ..research_budget import (
        HistoryIntegrityError,
        ResearchHistory,
        missing_history_slots,
        verify_installed_history,
    )
    from .resources import history_bytes

    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    if "ict_wake_job" not in tables:
        return {"remaining": None, "pending": None}, None, ["original_budget_schema_unavailable"]
    pending = db.execute("SELECT COUNT(*) FROM ict_wake_job WHERE outcome IS NULL").fetchone()[0]
    used = db.execute("SELECT COUNT(*) FROM ict_wake_job").fetchone()[0]
    history = ResearchHistory.from_bytes(history_bytes(settings))
    remaining, blockers = None, []
    try:
        verify_installed_history(db, history)
    except HistoryIntegrityError:
        blockers.append("original_research_history_inconsistent")
    else:
        inherited = len(missing_history_slots(db, history=history))
        remaining = max(0, 20 - used - inherited)
    if pending:
        blockers.append("original_budget_pending_calls")
    if remaining == 0:
        blockers.append("original_research_budget_exhausted")
    if "ict_playbook_attempt" in tables:
        pending_kinds = {
            row[0]
            for row in db.execute(
                """SELECT json_extract(w.payload,'$.reasons[0]') FROM ict_playbook_attempt a
                   LEFT JOIN ict_wake_job w ON w.id=a.task WHERE a.result IS NULL"""
            )
        }
        if "playbook_retrospective_attempt" in pending_kinds:
            blockers.append("playbook_retrospective_outcome_unresolved")
        if pending_kinds - {"playbook_retrospective_attempt"}:
            blockers.append("playbook_provider_outcome_unresolved")
    batch_report = inspect_batch_registration(db, tables, batch) if batch else None
    if batch_report and batch_report["state"] == "identity_conflict":
        blockers.append("registered_batch_identity_differs")
    return {"remaining": remaining, "pending": pending}, batch_report, blockers


def inspect_batch_registration(db, tables, batch):
    if "ict_playbook_batch" not in tables:
        return {"state": "unregistered", "remaining_tasks": batch.max_tasks}
    row = db.execute(
        "SELECT sha,stop_reason FROM ict_playbook_batch WHERE id=?", (batch.batch_id,)
    ).fetchone()
    if row is None:
        return {"state": "unregistered", "remaining_tasks": batch.max_tasks}
    if row[0] != digest(batch.model_dump()):
        return {"state": "identity_conflict", "remaining_tasks": None}
    used = db.execute(
        "SELECT COUNT(*) FROM ict_playbook_attempt WHERE batch=?", (batch.batch_id,)
    ).fetchone()[0]
    remaining = max(0, batch.max_tasks - used)
    state = "stopped" if row[1] else "ready" if remaining else "task_limit_reached"
    return {"state": state, "remaining_tasks": remaining}


def approve_paper(root):
    root = Path(root).resolve()
    info, _, state_sha = bindings(root)
    settings = load_settings(root / "bound-profile.json")
    batch = Batch.model_validate_json((root / "batch.json").read_bytes())
    if (
        not batch.approved_for_execution
        or batch.profile_sha256 != digest(settings)
        or batch.runtime_sha256 != runtime_identity()
        or batch.state_sha256 != state_sha
        or batch.budget_root_sha256 != info["budget_root_sha256"]
        or settings.get(first_paper.DAY) != info.get(first_paper.DAY)
    ):
        raise ValueError("explicit bounded batch approval and current identities are required")
    if not batch.matches_model_settings(settings.get("model_batch", {})):
        raise ValueError("approved batch model settings differ from the profile")
    binding = ReleaseBinding.model_validate(settings.get("release", {}))
    approval = ReleaseApproval.model_validate_json((root / "release-approval.json").read_bytes())
    if approval.release_id != binding.release_id:
        raise ValueError("approval refers to another release")
    if binding.fingerprint != fingerprint(settings):
        raise ValueError("release fingerprint differs from the profile")
    original_budget = original_budget_root()
    budget = first_paper.budget_for(original_budget, settings)
    releases = Releases(budget / "playbook-releases.sqlite", create=False)
    if first_paper.DAY in settings:
        from pa_agent.execution.demo_worker import WorkerLock

        if settings[first_paper.DAY] != info["day"]:
            raise ValueError("first Paper approval date differs from the operator date")
        selected = session_settings(settings, info["day"])
        if selected is None or clock() >= batch.ends_ms:
            raise ValueError("first Paper requires a verified, unexpired morning")
        manifest, opening = selected
        first_paper.validate_scope(settings, batch, opening, manifest["entry_until"])
        with closing(WorkerLock(original_budget / "host.lock")):
            if (original_budget / "observations.sqlite").exists():
                raise ValueError("the original budget has been found and must be reconciled")
            releases.publish(approval)
            first_paper.register(original_budget, budget, digest(batch.model_dump()))
    else:
        releases.publish(approval)
    return {"release_registered": True, "model_enabled": False, "exchange_enabled": False}


def prepare_execution(
    root, *, account, signer, network, asset, max_notional, reviews=False, now=None
):
    from pa_agent.config.paths import resolve_runtime_paths

    from ..research_batch import state_identity
    from .execution import ExecutionPolicy
    from .execution_service import Approval, ForwardReceiptSource
    from .risk import RiskLimits
    from .supervisor import strategy_version

    now = clock() if now is None else now
    root = Path(root).resolve()
    info, state, _state_sha = bindings(root)
    settings = load_settings(root / "bound-profile.json")
    batch = Batch.model_validate_json((root / "batch.json").read_bytes())
    if first_paper.DAY in settings:
        raise ValueError("first Paper approval cannot authorize exchange execution")
    if not batch.approved_for_execution or not batch.starts_ms <= now < batch.ends_ms:
        raise ValueError("a current approved Paper batch is required before execution preparation")
    entry_until = batch.ends_ms
    if (
        settings.get("retrospective_policy")
        or settings.get("entry_policy") in MORNING_ENTRY_POLICIES
    ):
        manifest, _ = session_settings(settings, info["day"])
        cost = CostPolicy.model_validate(settings["cost_policy"])
        entry_until = min(entry_until, manifest["entry_until"], cost.valid_until)
        if not now < entry_until:
            raise ValueError("the approved entry window has expired")
    Releases(original_budget_root() / "playbook-releases.sqlite", create=False).require(settings)
    policy = ExecutionPolicy(
        account=account.lower(),
        market="xyz:XYZ100",
        network=network,
        max_notional=max_notional,
        risk_cash=settings["risk"]["risk_cash"],
        max_account_age_ms=5000,
        cost_model=settings.get("cost_model"),
    )
    approval = Approval(
        policy=policy,
        signer=signer.lower(),
        asset=asset,
        owner_root_sha256=state_identity(resolve_runtime_paths().runtime_dir / "ict-xyz-execution"),
        batch_sha256=digest(batch.model_dump()),
        task=None,
        follow_batch=True,
        entry_until=entry_until,
        approved_for_exchange=False,
        management_reviews=reviews,
        risk_limits=RiskLimits(
            version=strategy_version(settings), **settings["risk"].get("risk_limits", {})
        ),
    )
    ForwardReceiptSource(approval, state, settings, batch, original_budget_root())
    target = root / "execution-approval.json"
    write_new(target, approval.model_dump())
    return {
        "approval": str(target),
        "exchange_enabled": False,
        "model_enabled": False,
        "risk_cash_basis": "modeled Paper allocation; actual account/margin and signer require runtime verification",
    }


def next_batch(root, *, day, batch_id, now=None):
    """Append a bounded candidate; retain the same release, state, risk and budget."""
    now = clock() if now is None else now
    root = Path(root).resolve()
    info, state, state_sha = bindings(root)
    settings = load_settings(root / "bound-profile.json")
    if first_paper.DAY in settings:
        raise ValueError("the first Paper grant cannot be renewed")
    Releases(original_budget_root() / "playbook-releases.sqlite", create=False).require(settings)
    previous = Batch.model_validate_json((root / "batch.json").read_bytes())
    if (
        not previous.approved_for_execution
        or previous.runtime_sha256 != runtime_identity()
        or previous.profile_sha256 != digest(settings)
        or previous.state_sha256 != state_sha
        or previous.budget_root_sha256 != info["budget_root_sha256"]
        or not previous.matches_model_settings(settings.get("model_batch", {}))
    ):
        raise ValueError(
            "next batch requires the unchanged approved batch and its original bindings"
        )
    selected = session_settings(settings, date.fromisoformat(day).isoformat())
    if selected is None:
        raise ValueError("next batch day has no verified session")
    manifest, opening = selected
    cost = CostPolicy.model_validate(settings["cost_policy"])
    cost.require_entry_policy()
    ends = model_window_end(manifest, day, cost)
    candidate = previous.model_copy(
        update={
            "batch_id": batch_id,
            "starts_ms": max(now, opening),
            "ends_ms": ends,
            "approved_for_execution": False,
        }
    )
    # model_copy skips validation; validate before using batch_id as a directory.
    candidate = Batch.model_validate(candidate.model_dump())
    if not candidate.starts_ms < candidate.ends_ms or batch_id == previous.batch_id:
        raise ValueError("next batch needs a distinct identity and an unexpired cost/window")
    target = root / "batches" / batch_id
    profile = json.loads((root / "bound-profile.json").read_bytes())
    if "assets" in settings:
        # Nested batch profiles retain the already resolved asset root.
        profile["assets"] = settings["assets"]
    profile["model_batch"] = profile["model_batch"] | {"batch_id": batch_id}
    bound = settings | {"model_batch": settings["model_batch"] | {"batch_id": batch_id}}
    target.mkdir(parents=True, exist_ok=True)
    request = preparation_time(
        target / "prepare-request.json",
        digest({"previous_batch": previous.model_dump(), "day": day, "batch_id": batch_id}),
        now,
    )
    candidate = Batch.model_validate(
        candidate.model_dump()
        | {
            "profile_sha256": digest(bound),
            "starts_ms": max(request, opening),
            "state_sha256": state_sha,
            "budget_root_sha256": info["budget_root_sha256"],
        }
    )
    write_new(target / "profile.json", profile)
    write_new(target / "batch.json", candidate.model_dump())
    return {
        "profile": str(target / "profile.json"),
        "batch": str(target / "batch.json"),
        "state": str(state),
        "model_enabled": False,
        "exchange_enabled": False,
        "start": "After explicit batch approval, use supervisor with the returned original state, profile and --batch paths.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    assets = commands.add_parser("assets")
    assets.add_argument("destination", type=Path)
    assets.add_argument("--source", type=Path)
    verify = commands.add_parser("verify-assets")
    verify.add_argument("assets", type=Path)
    init = commands.add_parser("init")
    init.add_argument("root", type=Path)
    init.add_argument("assets", type=Path)
    init.add_argument("--equity", required=True)
    init.add_argument("--day", required=True)
    init.add_argument("--model", default="gpt-6-luna")
    init.add_argument("--reasoning", default="xhigh")
    init.add_argument("--afternoon-replan", action="store_true")
    init.add_argument(
        "--first-paper", action="store_true", help="prepare the approved single morning"
    )
    init.add_argument("--verified-calendar", type=Path)
    init.add_argument(
        "--transport", type=Path, help="explicit CLI transport JSON; omitted means Responses API"
    )
    capture_audit = commands.add_parser(
        "capture-coverage", help="audit the public archive without opening an account or model"
    )
    capture_audit.add_argument("archive", type=Path)
    capture_audit.add_argument("profile", type=Path)
    capture_audit.add_argument("--start-ms", type=int, required=True)
    capture_audit.add_argument("--end-ms", type=int, required=True)
    capture_audit.add_argument("--max-delay-ms", type=int, required=True)
    drafts = commands.add_parser("review-drafts", help="read sealed Paper retrospective drafts")
    drafts.add_argument("root", type=Path)
    drafts.add_argument("--day", required=True)
    first = commands.add_parser(
        "review-first-answers", help="read original Paper decision evidence"
    )
    first.add_argument("session", type=Path)
    first.add_argument("--task", help="include the complete original packet and first answer")
    panel = commands.add_parser("comparison-register", help="preregister forward control dates")
    panel.add_argument("root", type=Path)
    panel.add_argument("--day", action="append", required=True)
    forward = commands.add_parser(
        "comparison-forward", help="read the preregistered forward comparison"
    )
    forward.add_argument("root", type=Path)
    for command in (
        "doctor",
        "prepare-paper",
        "approve-paper",
        "run-paper",
        "recover-paper",
        "settle-paper-attempt",
        "capture-cost",
        "set-cost",
        "prepare-execution",
        "next-batch",
    ):
        item = commands.add_parser(command)
        item.add_argument("root", type=Path)
        if command in ("set-cost", "capture-cost"):
            item.add_argument("cost", type=Path)
        if command == "capture-cost":
            item.add_argument("output", type=Path)
        if command in ("run-paper", "recover-paper"):
            item.add_argument("--once", action="store_true")
        if command in ("recover-paper", "settle-paper-attempt"):
            item.add_argument("--day", help="existing New York session, defaults to the batch day")
        if command == "prepare-execution":
            item.add_argument("--account", required=True)
            item.add_argument("--signer", required=True)
            item.add_argument("--network", choices=("mainnet", "testnet"), required=True)
            item.add_argument("--asset", type=int, required=True)
            item.add_argument("--max-notional", required=True)
            item.add_argument("--model-management", action="store_true")
        if command == "next-batch":
            item.add_argument("--day", required=True)
            item.add_argument("--batch-id", required=True)
    args = parser.parse_args()
    if args.command == "assets":
        result = build_assets(args.destination, source=args.source)
        result = {key: value for key, value in result.items() if key != "members"} | {
            "files": len(result["members"])
        }
    elif args.command == "verify-assets":
        result = verify_assets(args.assets)
        result = {key: value for key, value in result.items() if key != "members"} | {
            "files": len(result["members"])
        }
    elif args.command == "capture-coverage":
        from .capture_coverage import coverage

        calendar = json.loads(args.profile.read_bytes())["calendar"]
        result = coverage(
            args.archive,
            calendar,
            args.start_ms,
            args.end_ms,
            checked=clock(),
            max_delay_ms=args.max_delay_ms,
        )
    elif args.command == "init":
        result = initialize(
            args.root,
            args.assets,
            equity=args.equity,
            day=args.day,
            model=args.model,
            reasoning=args.reasoning,
            transport=json.loads(args.transport.read_bytes()) if args.transport else None,
            afternoon_replan=args.afternoon_replan,
            calendar_path=args.verified_calendar,
            first_paper_only=args.first_paper,
        )
    elif args.command == "doctor":
        result = inspect(args.root)
    elif args.command == "prepare-paper":
        result = prepare_paper(args.root)
    elif args.command == "approve-paper":
        result = approve_paper(args.root)
    elif args.command == "recover-paper":
        with suppress(KeyboardInterrupt):
            recover_paper(args.root, day=args.day, once=args.once)
        return
    elif args.command == "settle-paper-attempt":
        result = settle_paper_attempt(args.root, day=args.day)
    elif args.command == "capture-cost":
        result = capture_cost(args.root, args.cost, args.output)
    elif args.command == "prepare-execution":
        result = prepare_execution(
            args.root,
            account=args.account,
            signer=args.signer,
            network=args.network,
            asset=args.asset,
            max_notional=args.max_notional,
            reviews=args.model_management,
        )
    elif args.command == "next-batch":
        result = next_batch(args.root, day=args.day, batch_id=args.batch_id)
    elif args.command == "review-drafts":
        from ..research_batch import state_identity
        from .forward_review import drafts as read_drafts

        saved = json.loads((args.root / "bound-profile.json").read_bytes())
        _, state, _ = bindings(args.root)
        result = read_drafts(
            original_budget_root() / "observations.sqlite",
            saved["release"]["release_id"],
            args.day,
            state_identity(state),
        )
    elif args.command == "review-first-answers":
        from .forward_review import first_answers

        result = first_answers(args.session, task_id=args.task)
    elif args.command in ("comparison-register", "comparison-forward"):
        from .forward_comparison import forward_comparison, register_panel

        _, state, _ = bindings(args.root)
        settings = load_settings(args.root / "bound-profile.json")
        budget = original_budget_root()
        result = (
            register_panel(state, settings, budget, args.day)
            if args.command == "comparison-register"
            else forward_comparison(state, settings, budget)
        )
    elif args.command == "set-cost":
        root = args.root.resolve()
        if (root / "prepared.json").exists():
            raise ValueError("prepared cost configuration cannot be overwritten")
        policy = CostPolicy.model_validate_json(args.cost.read_bytes())
        policy.require_entry_policy()
        profile = json.loads((root / "profile.json").read_bytes())
        if profile["cost_policy"] is not None:
            raise ValueError("cost policy is already bound; retain its original preparation")
        profile["cost_policy"] = json.loads(policy.model_dump_json())
        (root / "profile.json").write_text(transport_json(profile) + "\n", encoding="utf8")
        result = {"cost_bound": True, "model_enabled": False, "exchange_enabled": False}
    else:
        from .supervisor import exclusive_host, run_approved

        report = inspect(args.root)
        if "playbook_retrospective_outcome_unresolved" in report["blockers"]:
            from pa_agent.execution.demo_worker import WorkerLock

            from .forward_review import recover_interrupted

            budget = original_budget_root().resolve()
            database = (budget / "observations.sqlite").as_uri()
            with (
                closing(WorkerLock(budget / "host.lock")),
                closing(sqlite3.connect(database + "?mode=rw", uri=True)) as db,
                db,
            ):
                recover_interrupted(db, clock())
            report = inspect(args.root)
        if not (report["model_ready"] or report.get("preopen_ready")):
            print(transport_json(report))
            raise SystemExit(2)
        root = args.root.resolve()
        settings = load_settings(root / "bound-profile.json")
        state = Path(report["state"])
        state.mkdir(parents=True, exist_ok=True)
        with exclusive_host(state):
            run_approved(
                state,
                settings,
                CostPolicy.model_validate(settings["cost_policy"]),
                root / "batch.json",
                once=args.once,
            )
        return
    print(transport_json(result))
    if args.command == "doctor" and not result["model_ready"]:
        raise SystemExit(2)
    if args.command == "capture-cost" and result["state"] != "quote_matches_policy":
        raise SystemExit(2)


if __name__ == "__main__":
    main()

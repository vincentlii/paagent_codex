"""本地前向窗口预检/登记;只读显式导出文件,不读配置、生产 DB 或执行 API。

任务文件格式:[{'payload_json': encode_task(task)[0], 'payload_digest': encode_task(task)[1]}]。
--runtime-assets-digest 为调用者核验的 Runtime 资产及知识清单联合 SHA-256。
默认只输出 prepared 定义;--register 才建登记库。--start/--end 独立操作,使用
--recorded-at-ms 指定事件时刻,不提供时使用当前时刻。--fast-mode 显式开启 Fast 声明,
默认关闭,必须与所有真实任务一致。不会开通交易,也不生成样本数。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path


from pa_agent.monitoring.frozen_task_codec import decode_task, encode_task
from pa_agent.operations.forward_freeze import ForwardFreezeStore, prepare_freeze


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _loads(raw):
    def reject_constant(_):
        raise ValueError("nonfinite_json")

    return json.loads(raw, object_pairs_hook=_pairs, parse_constant=reject_constant)


def _read(path):
    return _loads(path.read_text(encoding="utf-8"))


def _tasks(path):
    rows = _read(path)
    if not isinstance(rows, list) or not rows:
        raise ValueError("missing_frozen_tasks")
    tasks = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"payload_json", "payload_digest"}:
            raise ValueError("invalid_task_export")
        if not isinstance(row["payload_json"], str) or not isinstance(row["payload_digest"], str):
            raise TypeError("invalid_task_export")
        original = _loads(row["payload_json"])
        task = decode_task(row["payload_json"], row["payload_digest"])
        # The codec tolerates some legacy fields; this new CLI must not ignore additions
        # or silently fill old payload members for a new registration.
        reencoded, _ = encode_task(task)
        if _loads(reencoded) != original or reencoded != row["payload_json"]:
            raise ValueError("noncanonical_or_extra_task_fields")
        tasks.append(task)
    return tasks


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--register", action="store_true")
    action.add_argument("--start", metavar="FREEZE_ID")
    action.add_argument("--end", metavar="FREEZE_ID")
    action.add_argument("--list", action="store_true", help="只读展示,不建库")
    parser.add_argument("--frozen-task-file", type=Path)
    parser.add_argument("--source-commit")
    parser.add_argument("--runtime-assets-digest")
    parser.add_argument("--profile-file", type=Path)
    parser.add_argument("--execution-policy-file", type=Path)
    parser.add_argument("--registry-db", type=Path)
    parser.add_argument("--recorded-at-ms", type=int)
    parser.add_argument("--fast-mode", action="store_true")
    parser.add_argument("--reason")
    args = parser.parse_args(argv)
    inputs = (
        args.frozen_task_file,
        args.source_commit,
        args.runtime_assets_digest,
        args.profile_file,
        args.execution_policy_file,
    )
    if (args.register or args.start or args.end or args.list) and args.registry_db is None:
        parser.error("--registry-db is required for registry operations")
    if args.reason is not None and not args.end:
        parser.error("--reason is only valid with --end")
    if args.end and not args.reason:
        parser.error("--end requires --reason")
    if args.start or args.end or args.list:
        if any(v is not None for v in inputs) or args.fast_mode:
            parser.error("window operations cannot also prepare a definition")
        if args.list and args.recorded_at_ms is not None:
            parser.error("--list does not accept an event time")
    elif any(v is None for v in inputs):
        parser.error(
            "preflight/register requires task export, commit, runtime digest, profile and policy files"
        )
    at = args.recorded_at_ms if args.recorded_at_ms is not None else time.time_ns() // 1_000_000
    try:
        if args.start or args.end or args.list:
            store = ForwardFreezeStore(args.registry_db)
            value = (
                store.start(args.start, at)
                if args.start
                else store.end(args.end, at, args.reason) if args.end else store.list_windows()
            )
        else:
            definition = prepare_freeze(
                _tasks(args.frozen_task_file),
                source_commit=args.source_commit,
                runtime_assets_digest=args.runtime_assets_digest,
                profile=_read(args.profile_file),
                execution_policy=_read(args.execution_policy_file),
                fast_mode=args.fast_mode,
                recorded_at_ms=at,
            )
            value = (
                ForwardFreezeStore(args.registry_db).register(definition)
                if args.register
                else definition
            )
    except (OSError, TypeError, ValueError, KeyError, sqlite3.Error):
        # Validation libraries can include input_value, credentials and private paths in
        # exceptions. Do not echo the original exception or file bytes.
        print("forward_freeze_input_or_registry_rejected", file=sys.stderr)
        return 2
    print(json.dumps(value, ensure_ascii=True, sort_keys=True, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

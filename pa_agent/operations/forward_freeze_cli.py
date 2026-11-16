"""前向窗口预检和登记，读取显式任务导出或调度账本副本，不调用执行 API。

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
from contextlib import closing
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


def _decode_export(raw, digest):
    if not isinstance(raw, str) or not isinstance(digest, str):
        raise TypeError("invalid_task_export")
    _loads(raw)
    task = decode_task(raw, digest)
    # The codec tolerates legacy fields. A new registration must preserve the exact envelope.
    if encode_task(task) != (raw, digest):
        raise ValueError("noncanonical_or_extra_task_fields")
    return task


def _tasks(path):
    rows = _read(path)
    if not isinstance(rows, list) or not rows:
        raise ValueError("missing_frozen_tasks")
    tasks = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"payload_json", "payload_digest"}:
            raise ValueError("invalid_task_export")
        tasks.append(_decode_export(row["payload_json"], row["payload_digest"]))
    return tasks


def _audited_tasks(path, task_ids):
    if len(set(task_ids)) != len(task_ids):
        raise ValueError("duplicate_task_id")
    tasks = []
    uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        for task_id in task_ids:
            row = db.execute(
                "SELECT j.task_id, j.asset_key, j.source, j.venue, j.symbol, j.timeframe, "
                "j.snapshot_hash, j.cohort_id, f.payload_json, f.payload_digest "
                "FROM monitoring_jobs AS j JOIN monitoring_frozen_tasks AS f "
                "ON f.task_id = j.task_id WHERE j.task_id = ?",
                (task_id,),
            ).fetchone()
            if row is None:
                raise ValueError("missing_audited_task")
            task = _decode_export(row["payload_json"], row["payload_digest"])
            for field in ("task_id", "asset_key", "source", "venue", "symbol", "timeframe",
                          "snapshot_hash", "cohort_id"):
                if getattr(task, field) != row[field]:
                    raise ValueError("audit_task_identity_mismatch")
            tasks.append(task)
    return tasks


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--register", action="store_true")
    action.add_argument("--start", metavar="FREEZE_ID")
    action.add_argument("--end", metavar="FREEZE_ID")
    action.add_argument("--list", action="store_true", help="只读展示,不建库")
    anchors = parser.add_mutually_exclusive_group()
    anchors.add_argument("--frozen-task-file", type=Path)
    anchors.add_argument("--monitoring-db", type=Path, help="只读调度账本副本")
    parser.add_argument("--task-id", action="append", help="每个Profile品种指定一个已受理冻结任务，可重复传入")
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
        args.frozen_task_file or args.monitoring_db,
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
    if bool(args.monitoring_db) != bool(args.task_id):
        parser.error("--monitoring-db and --task-id must be supplied together")
    if args.start or args.end or args.list:
        if any(v is not None for v in inputs) or args.fast_mode:
            parser.error("window operations cannot also prepare a definition")
        if args.list and args.recorded_at_ms is not None:
            parser.error("--list does not accept an event time")
    elif any(v is None for v in inputs):
        parser.error(
            "preflight/register requires task anchors, commit, runtime digest, profile and policy files"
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
            if args.monitoring_db is not None:
                if (args.register and args.registry_db.exists()
                        and args.monitoring_db.samefile(args.registry_db)):
                    raise ValueError("registry_must_differ_from_monitoring_db")
                tasks = _audited_tasks(args.monitoring_db, args.task_id)
            else:
                tasks = _tasks(args.frozen_task_file)
            definition = prepare_freeze(
                tasks,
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

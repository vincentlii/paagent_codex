"""Shared accounting for primary, diagnostic and process-review calls."""

import sqlite3
from contextlib import closing
from pathlib import Path

CALL_TABLES = (
    "replay_model_calls",
    "diagnostic_calls",
    "process_review_calls",
    "postmortem_review_calls",
)


def call_tables(db):
    existing = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    return tuple(name for name in CALL_TABLES if name in existing)


def unresolved(db):
    return any(
        db.execute(
            f"SELECT 1 FROM {name} WHERE started IS NOT NULL AND finished IS NULL"
        ).fetchone()
        for name in call_tables(db)
    )


def daily_usage(db, start, end):
    count, total = 0, 0
    for name in call_tables(db):
        size, tokens = db.execute(
            f"SELECT COUNT(*), COALESCE(SUM(COALESCE(json_extract(receipt,'$.usage.total_tokens'),reserved_tokens)),0) FROM {name} WHERE started>=? AND started<?",
            (start, end),
        ).fetchone()
        count += size
        total += tokens
    return count, total


def registry_daily_usage(root, current, db, start, end):
    """Read every cohort under the existing model-owner lock, counting current once."""
    count, total = daily_usage(db, start, end)
    root = Path(root).resolve()
    seen = {Path(current).resolve()}
    for file in root.glob("*-*.sqlite"):
        path = file.resolve()
        if not path.is_relative_to(root):
            raise ValueError("replay usage store leaves its original registry")
        if path in seen:
            continue
        seen.add(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as other:
            calls, tokens = daily_usage(other, start, end)
        count += calls
        total += tokens
    return count, total

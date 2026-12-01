"""Independent public history collection with one bounded network worker."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor, wait

from .playbook_market import MINUTE, NATIVE_BACKFILL_INTERVALS, XYZ
from .runner import collect_xyz_native, save_bars


class NativeBackfill:
    def __init__(self, archive, now):
        self.archive, self.now = archive, now
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ict-native")
        self.due = {(market, frame): 0 for market in XYZ for frame in NATIVE_BACKFILL_INTERVALS}
        self.pending, self.completed, self.failed = {}, {}, {}

    def fetch(self, market, frame, previous):
        return save_bars(self.archive, collect_xyz_native(market, frame, previous))

    def poll(self, *, schedule=True):
        rows = []
        for scope, future in list(self.pending.items()):
            if not future.done():
                continue
            del self.pending[scope]
            try:
                accepted = future.result()
            except (
                OSError,
                TypeError,
                ValueError,
                KeyError,
                ArithmeticError,
                sqlite3.Error,
            ) as exc:
                self.failed[scope] = type(exc).__name__
                self.due[scope] = self.now() + 5 * MINUTE
            else:
                rows.extend(accepted)
                self.completed[scope] = max(row.end for row in accepted)
                self.failed.pop(scope, None)
                self.due[scope] = self.now() + 60 * MINUTE
        if schedule:
            for scope, due in self.due.items():
                if scope not in self.pending and self.now() >= due:
                    self.pending[scope] = self.pool.submit(
                        self.fetch, *scope, self.completed.get(scope)
                    )
        return rows, {
            "pending": len(self.pending),
            "complete": len(self.completed.keys() - self.failed.keys()),
            "failed": len(self.failed),
            "errors": {
                f"{market}/{frame}": error for (market, frame), error in self.failed.items()
            },
        }

    def wait(self, timeout=None):
        wait(tuple(self.pending.values()), timeout=timeout)

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)

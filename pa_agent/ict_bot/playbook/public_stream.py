"""Public minute-rollover hints. HTTP remains the authority for closed candles."""

import json
import time
from contextlib import suppress
from threading import Event, Lock, Thread

from .playbook_market import MINUTE, XYZ
from .runner import clock

ENDPOINT = "wss://api.hyperliquid.xyz/ws"


class MinuteWake:
    def __init__(self, *, now=clock):
        self.now = now
        self.latest = {}
        self._seen = set()
        self._mutex = Lock()
        self._ready = Event()
        self._stop = Event()
        self._thread = None
        self.state = "connecting"

    def start(self):
        self._thread = Thread(target=self._run, name="ict-public-stream", daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=8)

    def wait(self, seconds):
        self._ready.wait(seconds)
        with self._mutex:
            ready = self._ready.is_set()
            self._ready.clear()
            return ready

    def message(self, raw):
        """Consume clocks only. A snapshot or duplicate cannot advance the host."""
        if not isinstance(raw, (str, bytes)) or len(raw) > 64_000:
            return False
        try:
            event = json.loads(raw)
        except (ValueError, UnicodeError):
            return False
        if not isinstance(event, dict) or event.get("channel") != "candle":
            return False
        payload = event.get("data")
        rows = payload if isinstance(payload, list) else [payload]
        newest = {}
        now = self.now()
        for row in rows:
            if not isinstance(row, dict):
                continue
            market, start = row.get("s"), row.get("t")
            if (
                market in XYZ
                and row.get("i") == "1m"
                and type(start) is int
                and 0 <= start <= now
                and start % MINUTE == 0
                and type(row.get("T")) is int
                and row["T"] == start + MINUTE - 1
            ):
                newest[market] = max(start, newest.get(market, 0))
        with self._mutex:
            self._seen.update(newest)
            rollover = any(
                start > self.latest.get(market, start) for market, start in newest.items()
            )
            for market, start in newest.items():
                self.latest[market] = max(start, self.latest.get(market, 0))
            if rollover:
                self._ready.set()
        return rollover

    def _run(self):
        try:
            from websocket import WebSocketException, WebSocketTimeoutException, create_connection
        except ImportError:
            self.state = "poll_only_dependency_missing"
            return

        delay = 1
        while not self._stop.is_set():
            connection = None
            try:
                connection = create_connection(ENDPOINT, timeout=5)
                with self._mutex:
                    self._seen.clear()
                self.state = "poll_only_waiting_for_pair"
                for market in XYZ:
                    connection.send(
                        json.dumps(
                            {
                                "method": "subscribe",
                                "subscription": {
                                    "type": "candle",
                                    "coin": market,
                                    "interval": "1m",
                                },
                            }
                        )
                    )
                connection.settimeout(2)
                last_message = time.monotonic()
                next_ping = last_message + 30
                while not self._stop.is_set():
                    tick = time.monotonic()
                    if tick - last_message >= 55:
                        raise TimeoutError("public stream heartbeat expired")
                    if tick >= next_ping:
                        connection.send('{"method":"ping"}')
                        next_ping = tick + 30
                    try:
                        raw = connection.recv()
                    except WebSocketTimeoutException:
                        continue
                    if not raw:
                        raise OSError("public stream disconnected")
                    last_message = time.monotonic()
                    self.message(raw)
                    if len(self._seen) == len(XYZ):
                        self.state = "minute_hints_connected"
                        delay = 1
            except (OSError, WebSocketException):
                self.state = "poll_only_reconnecting"
            finally:
                if connection is not None:
                    with suppress(OSError, WebSocketException):
                        connection.close(timeout=1)
            if not self._stop.wait(delay):
                delay = min(delay * 2, 15)

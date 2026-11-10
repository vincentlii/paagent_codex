"""Independent Demo ledger. Network operations never occur inside a transaction."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pa_agent.execution.demo_contracts import (
    DemoIntent,
    DemoOrderRequest,
    DemoReceipt,
    DemoEventSync,
    canonical,
    definite_rejection_code,
    digest,
    client_id,
)
from pa_agent.execution.demo_exposure import plan_exposure

ENTRY_TERMINAL = frozenset({"filled", "canceled", "rejected"})
LEG_TERMINAL = frozenset({"effective", "canceled", "order_failed", "rejected", "filled"})


class DemoStore:
    def __init__(self, db_path: Path):
        self.path = Path(db_path)
        if self.path.is_symlink():
            raise ValueError("invalid_demo_database_path")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            tables = {
                row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if (
                tables
                and not {"metadata", "intents", "legs", "watermarks", "events", "fills", "bills"}
                <= tables
            ):
                raise ValueError("foreign_database")
            if db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1):
                raise ValueError("unsupported_demo_schema")
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS intents(
                    id TEXT PRIMARY KEY,task TEXT NOT NULL,epoch TEXT NOT NULL,body TEXT NOT NULL,
                    receipt TEXT NOT NULL,request TEXT,entry_state TEXT NOT NULL DEFAULT 'queued',
                    protection TEXT NOT NULL DEFAULT 'none',trade_state TEXT NOT NULL DEFAULT 'active',
                    filled TEXT NOT NULL DEFAULT '0',reason TEXT NOT NULL DEFAULT '',
                    terminal_at_ms INTEGER NOT NULL DEFAULT 0,terminal_filled TEXT NOT NULL DEFAULT '0',
                    UNIQUE(task,epoch));
                CREATE TABLE IF NOT EXISTS legs(
                    client_id TEXT PRIMARY KEY,intent_id TEXT NOT NULL,leg TEXT NOT NULL,generation INTEGER NOT NULL,
                    params TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'prepared',response TEXT NOT NULL DEFAULT '{}',
                    UNIQUE(intent_id,leg,generation));
                CREATE TABLE IF NOT EXISTS watermarks(key TEXT PRIMARY KEY,bar_ms INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,intent_id TEXT,kind TEXT,payload TEXT,at_ms INTEGER);
                CREATE INDEX IF NOT EXISTS demo_events_intent_kind_clock ON events(intent_id,kind,at_ms);
                CREATE TABLE IF NOT EXISTS fills(key TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS bills(key TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS triggered_orders(
                    parent_client_id TEXT NOT NULL,inst_id TEXT NOT NULL,order_id TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'unknown',body TEXT NOT NULL DEFAULT '{}',
                    PRIMARY KEY(parent_client_id,order_id));
            """)
            db.execute("PRAGMA user_version=1")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")
        try:
            with db:
                yield db
        finally:
            db.close()

    def quick_check(self):
        with self.connect() as db:
            return db.execute("PRAGMA quick_check").fetchone()[0] == "ok"

    def pin_account(self, account):
        if not account:
            raise ValueError("account_not_pinned")
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO metadata VALUES('account',?)", (account,))
            if (
                db.execute("SELECT value FROM metadata WHERE key='account'").fetchone()[0]
                != account
            ):
                raise ValueError("account_identity_changed")

    def register_intent(self, intent):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT id,receipt FROM intents WHERE task=? AND epoch=?",
                (intent.task_id, intent.cutover_id),
            ).fetchone()
            if old:
                if old["id"] != intent.content_digest:
                    raise ValueError("intent_identity_conflict")
                return DemoReceipt.model_validate_json(old["receipt"])
            key = canonical([intent.source_identity, intent.inst_id, intent.timeframe])
            row = db.execute("SELECT bar_ms FROM watermarks WHERE key=?", (key,)).fetchone()
            legacy = intent.schema_version == "okx_demo_intent_v1"
            stale = legacy and row is not None and intent.source_bar_ms <= row[0]
            receipt = DemoReceipt(
                intent_digest=intent.content_digest,
                task_id=intent.task_id,
                cutover_id=intent.cutover_id,
                disposition="rejected" if stale else "accepted",
                reason="stale_decision" if stale else "",
                accepted_at_ms=intent.generated_at_ms,
            )
            db.execute(
                "INSERT INTO intents(id,task,epoch,body,receipt,trade_state) VALUES(?,?,?,?,?,?)",
                (
                    intent.content_digest,
                    intent.task_id,
                    intent.cutover_id,
                    intent.model_dump_json(),
                    receipt.model_dump_json(),
                    "rejected" if stale else "active",
                ),
            )
            if not stale and legacy:
                db.execute(
                    "INSERT INTO watermarks VALUES(?,?) ON CONFLICT(key) DO UPDATE SET bar_ms=excluded.bar_ms",
                    (key, intent.source_bar_ms),
                )
            return receipt if stale else None

    def save_prepared(self, intent, request):
        if ((intent.disposition == "trigger") != (request.trigger_price is not None)
                or request.trigger_price is not None and (
                    request.trigger_price != intent.entry or request.px != intent.entry_limit_price)):
            raise ValueError("request_trigger_binding_mismatch")
        mode = intent.trade_execution_context.protection_mode if intent.trade_execution_context else "market"
        if (request.exit_order_type is not None and request.exit_order_type != mode
                or mode == "stop_market_tp_limit" and request.exit_order_type != mode):
            raise ValueError("request_exit_mode_mismatch")
        attached = bool(intent.trade_execution_context and intent.trade_execution_context.protection_binding)
        expected = client_id(request.account_key, intent, "oco", 1) if attached else None
        if request.attached_algo_client_id != expected:
            raise ValueError("attached_protection_binding_mismatch")
        with self.connect() as db:
            row = db.execute(
                "SELECT request FROM intents WHERE id=?", (intent.content_digest,)
            ).fetchone()
            if row is None or (
                row[0] is not None and DemoOrderRequest.model_validate_json(row[0]) != request
            ):
                raise ValueError("request_semantics_conflict")
            db.execute(
                "UPDATE intents SET request=? WHERE id=?",
                (request.model_dump_json(), intent.content_digest),
            )

    def is_latest(self, intent):
        key = canonical([intent.source_identity, intent.inst_id, intent.timeframe])
        with self.connect() as db:
            row = db.execute("SELECT bar_ms FROM watermarks WHERE key=?", (key,)).fetchone()
        return row is not None and row[0] == intent.source_bar_ms

    def prepare_leg(self, intent_id, leg, params, *, generation):
        if (
            leg not in {"entry", "oco", "emergency"}
            or generation < 1
            or (leg == "entry" and generation != 1)
        ):
            raise ValueError("invalid_leg_generation")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body,request FROM intents WHERE id=?", (intent_id,)).fetchone()
            intent = DemoIntent.model_validate_json(row["body"])
            request = DemoOrderRequest.model_validate_json(row["request"])
            cid = client_id(request.account_key, intent, leg, generation)
            old = db.execute("SELECT params FROM legs WHERE client_id=?", (cid,)).fetchone()
            if old:
                if old[0] != canonical(params):
                    raise ValueError("leg_semantics_conflict")
                return cid
            previous = db.execute(
                "SELECT generation,status FROM legs WHERE intent_id=? AND leg=? ORDER BY generation DESC LIMIT 1",
                (intent_id, leg),
            ).fetchone()
            independent = intent.independent
            if generation > 1 and (
                previous is None
                or previous[0] != generation - 1
                or (not independent and previous[1] not in LEG_TERMINAL)
            ):
                raise ValueError("previous_leg_not_terminal")
            native = params.get("attached_entry_client_id") is not None
            if native:
                if not (
                    independent and leg == "oco" and generation == 1
                    and intent.trade_execution_context
                    and intent.trade_execution_context.protection_binding == "entry_attached"
                    and request.attached_algo_client_id == cid
                    and params == dict(stop=str(request.stop), tp1=str(request.tp1),
                        quantity=str(request.sz), side="sell" if request.side == "buy" else "buy",
                        exit_order_type=intent.trade_execution_context.protection_mode,
                        attached_entry_client_id=request.client_id)
                    and db.execute("SELECT 1 FROM legs WHERE client_id=? AND leg='entry'",
                                   (request.client_id,)).fetchone()
                ):
                    raise ValueError("attached_protection_binding_mismatch")
            if independent and leg != "entry" and not native:
                exposure = self._exposure(db, intent_id)
                quantity = Decimal(params["quantity"])
                if (
                    not quantity.is_finite()
                    or quantity <= 0
                    or exposure.inconsistent
                    or quantity > exposure.remaining - exposure.reserved_exit
                ):
                    raise ValueError("exit_budget_unavailable")
            db.execute(
                "INSERT INTO legs(client_id,intent_id,leg,generation,params) VALUES(?,?,?,?,?)",
                (cid, intent_id, leg, generation, canonical(params)),
            )
            return cid

    def legs(self, intent_id):
        with self.connect() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM legs WHERE intent_id=? ORDER BY generation", (intent_id,)
                )
            ]

    def order_fills(self, inst_id, order_ids, *, client_id=None):
        if not order_ids and not client_id:
            return []
        conditions, params = [], [inst_id]
        if order_ids:
            conditions.append("json_extract(body,'$.ordId') IN (" + ",".join("?" for _ in order_ids) + ")")
            params.extend(sorted(order_ids))
        if client_id:
            conditions.append("json_extract(body,'$.clOrdId')=?")
            params.append(client_id)
        with self.connect() as db:
            return [json.loads(row[0]) for row in db.execute(
                "SELECT body FROM fills WHERE json_extract(body,'$.instId')=? AND (" + " OR ".join(conditions) + ")",
                params,
            )]

    @staticmethod
    def _exposure(db, intent_id):
        legs = [dict(r) for r in db.execute("SELECT * FROM legs WHERE intent_id=?", (intent_id,))]
        children = [
            dict(r)
            for r in db.execute(
                "SELECT t.* FROM triggered_orders t JOIN legs l ON l.client_id=t.parent_client_id WHERE l.intent_id=?",
                (intent_id,),
            )
        ]
        entry = next((l for l in legs if l["leg"] == "entry"), None)
        return plan_exposure(entry, legs, children)

    def plan_exposure(self, intent_id):
        with self.connect() as db:
            return self._exposure(db, intent_id)

    def update_leg(self, cid, status, response=None):
        with self.connect() as db:
            self._update_leg(db, cid, status, response)

    def _update_leg(self, db, cid, status, response):
        previous = db.execute(
            "SELECT status,response FROM legs WHERE client_id=?", (cid,)
        ).fetchone()
        body = json.loads(previous["response"]) if previous else {}
        unactivated = (previous and previous["status"] == "canceled" and body.get("_unactivated_attachment"))
        if previous and previous["status"] in LEG_TERMINAL and status not in LEG_TERMINAL and not unactivated:
            return
        first_rejection = body.get("_rejection")
        body = self._merge_observation(body, response or {})
        if first_rejection:
            body["_rejection"] = first_rejection
        if unactivated and response and not response.get("_unactivated_attachment"):
            body.pop("_unactivated_attachment", None)
        db.execute(
            "UPDATE legs SET status=?,response=? WHERE client_id=?",
            (status, canonical(body), cid),
        )

    @staticmethod
    def _rejection_response(code, source, at_ms):
        code = definite_rejection_code(code)
        return {"sCode": code, "_rejection": dict(code=code, source=source, observed_at_ms=at_ms)} if code else {}

    def reject_leg(self, cid, code, *, observed_at_ms, source="submission"):
        self.update_leg(cid, "rejected", self._rejection_response(code, source, observed_at_ms))

    def reject_legacy_protection(self, intent, cid, code, *, observed_at_ms):
        with self.connect() as db:
            self._update_leg(db, cid, "rejected", self._rejection_response(code, "submission", observed_at_ms))
            db.execute("UPDATE intents SET protection='protection_failed' WHERE id=?", (intent.content_digest,))

    def reject_entry_submission(self, intent, request, code, *, reason, observed_at_ms):
        with self.connect() as db:
            self._update_leg(db, request.client_id, "rejected",
                self._rejection_response(code, "submission", observed_at_ms))
            if request.attached_algo_client_id:
                self._update_leg(db, request.attached_algo_client_id, "rejected", None)
            db.execute("UPDATE intents SET entry_state='rejected',trade_state='rejected',reason=? WHERE id=?",
                       (reason, intent.content_digest))

    @staticmethod
    def _merge_observation(old, new):
        body = old | new
        if "accFillSz" in old and "accFillSz" in new:
            a, b = Decimal(old["accFillSz"]), Decimal(new["accFillSz"])
            if not a.is_finite() or not b.is_finite() or min(a, b) < 0:
                raise ValueError("invalid_fill")
            body["accFillSz"] = str(max(a, b))
            if b < a:
                # Cumulative quantity and its price/cost observation are one fact.
                for key in ("avgPx", "fee", "feeCcy", "fillPx", "fillSz", "fillTime", "tradeId"):
                    if key in old:
                        body[key] = old[key]
                    else:
                        body.pop(key, None)
        return body

    def register_triggered(self, parent_client_id, inst_id, order_ids):
        with self.connect() as db:
            for order_id in order_ids:
                db.execute(
                    "INSERT OR IGNORE INTO triggered_orders(parent_client_id,inst_id,order_id) VALUES(?,?,?)",
                    (parent_client_id, inst_id, order_id),
                )

    def triggered_orders(self, intent_id):
        with self.connect() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT t.* FROM triggered_orders t JOIN legs l "
                    "ON l.client_id=t.parent_client_id WHERE l.intent_id=?",
                    (intent_id,),
                )
            ]

    def observe_triggered(self, parent_client_id, order_id, response):
        with self.connect() as db:
            old = db.execute(
                "SELECT state,body FROM triggered_orders WHERE parent_client_id=? AND order_id=?",
                (parent_client_id, order_id),
            ).fetchone()
            state = str(response.get("state", "unknown"))
            if old and old[0] in ENTRY_TERMINAL and state not in ENTRY_TERMINAL:
                return
            db.execute(
                "UPDATE triggered_orders SET state=?,body=? WHERE parent_client_id=? AND order_id=?",
                (
                    state,
                    canonical(self._merge_observation(json.loads(old[1]) if old else {}, response)),
                    parent_client_id,
                    order_id,
                ),
            )

    def row(self, intent_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM intents WHERE id=?", (intent_id,)).fetchone()
            return dict(row) if row else None

    def update(self, intent_id, **values):
        allowed = {
            "entry_state",
            "protection",
            "trade_state",
            "filled",
            "reason",
            "terminal_at_ms",
            "terminal_filled",
        }
        if not values or not set(values) <= allowed:
            raise ValueError("invalid_state_update")
        with self.connect() as db:
            old = db.execute("SELECT * FROM intents WHERE id=?", (intent_id,)).fetchone()
            if "filled" in values:
                fill = Decimal(values["filled"])
                if not fill.is_finite() or fill < 0:
                    raise ValueError("invalid_fill")
                values["filled"] = str(max(fill, Decimal(old["filled"])))
            if old["entry_state"] in ENTRY_TERMINAL:
                values.pop("entry_state", None)
            elif (
                Decimal(values.get("filled", old["filled"])) > 0
                and values.get("entry_state") == "live"
            ):
                values["entry_state"] = "partially_filled"
            if values:
                db.execute(
                    "UPDATE intents SET " + ",".join(f"{k}=?" for k in values) + " WHERE id=?",
                    (*values.values(), intent_id),
                )

    def pending_intents(self):
        with self.connect() as db:
            return tuple(
                DemoIntent.model_validate_json(row[0])
                for row in db.execute(
                    "SELECT body FROM intents WHERE trade_state='active' ORDER BY rowid"
                )
            )

    def record_observation(self, intent_id, kind, payload, *, observed_at_ms, once=False):
        with self.connect() as db:
            body = canonical(payload)
            if once:
                db.execute('INSERT INTO events(intent_id,kind,payload,at_ms) SELECT ?,?,?,? '
                    'WHERE NOT EXISTS (SELECT 1 FROM events WHERE intent_id=? AND kind=? AND payload=?)',
                    (intent_id,kind,body,observed_at_ms,intent_id,kind,body))
            else:
                db.execute(
                    "INSERT INTO events(intent_id,kind,payload,at_ms) VALUES(?,?,?,?)",
                    (intent_id, kind, body, observed_at_ms),
                )

    def apply_snapshot(self, snapshot, *, started_at_ms=None, observed_at_ms=None):
        self.pin_account(snapshot.account_key)
        coverage = dict(snapshot.coverage)
        sync = {key: value.model_copy(deep=True) for key, value in snapshot.event_sync.items()}
        with self.connect() as db:
            db.execute(
                "INSERT INTO metadata VALUES('snapshot_started_at_ms',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(started_at_ms if started_at_ms is not None else snapshot.observed_at_ms),),
            )
            db.execute(
                "INSERT OR IGNORE INTO metadata VALUES('ledger_start_ms',?)",
                (str(snapshot.observed_at_ms),),
            )
            for table, rows, keys in (
                ("fills", snapshot.fills, ("instId", "tradeId")),
                ("bills", snapshot.bills, ("billId",)),
            ):
                for row in rows:
                    if not all(row.get(key) for key in keys):
                        raise ValueError("missing_exchange_event_identity")
                    identity = digest([snapshot.account_key, *[row[key] for key in keys]])
                    old = db.execute(f"SELECT body FROM {table} WHERE key=?", (identity,)).fetchone()
                    previous = json.loads(old[0]) if old else None
                    immutable = (
                        ("instId", "tradeId", "billId", "ordId", "side", "fillPx", "fillSz", "fee", "feeCcy", "fillTime", "ts")
                        if table == "fills" else
                        ("billId", "instId", "type", "subType", "ccy", "balChg", "pnl", "fee", "feeCcy", "ts")
                    )
                    differences = []
                    for field in immutable if previous is not None else ():
                        if field not in previous or field not in row:
                            continue
                        before, after = previous[field], row[field]
                        if before != after and field in {"fillPx", "fillSz", "fee", "balChg", "pnl"}:
                            try:
                                before, after = Decimal(before), Decimal(after)
                            except InvalidOperation:
                                pass
                        if before != after:
                            differences.append(field)
                    if differences:
                        coverage[table] = False
                        payload = canonical({"stream": table, "identity": identity,
                                             "old_digest": digest(previous), "new_digest": digest(row),
                                             "fields": differences})
                        if not db.execute("SELECT 1 FROM events WHERE kind='exchange_event_conflict' AND payload=? LIMIT 1", (payload,)).fetchone():
                            db.execute("INSERT INTO events(intent_id,kind,payload,at_ms) VALUES(NULL,'exchange_event_conflict',?,?)",
                                       (payload, snapshot.observed_at_ms))
                        db.execute("INSERT OR IGNORE INTO metadata VALUES(?, '1')", ("event_conflict:" + table,))
                        continue
                    db.execute(
                        f"INSERT OR IGNORE INTO {table} VALUES(?,?)", (identity, canonical(row))
                    )
                    if table == 'fills' and observed_at_ms is not None:
                        event = canonical(dict(inst_id=row['instId'], trade_id=row['tradeId'], payload_digest=digest(row)))
                        if (int(row.get('fillTime') or row.get('ts') or 0) <= observed_at_ms
                                and not db.execute("SELECT 1 FROM events WHERE kind='exchange_fill_observed_v1' AND payload=? LIMIT 1",
                                                   (event,)).fetchone()):
                            db.execute("INSERT INTO events(intent_id,kind,payload,at_ms) VALUES(NULL,'exchange_fill_observed_v1',?,?)",
                                       (event, observed_at_ms))
                if db.execute("SELECT 1 FROM metadata WHERE key=?", ("event_conflict:" + table,)).fetchone():
                    coverage[table] = False
                    if table in sync:
                        sync[table].status = "event_conflict"
                if table in sync:
                    state = sync[table]
                    expected_filter = {"instType": "SWAP"} if table == "fills" else {}
                    if (state.stream != table or state.account_key != snapshot.account_key
                            or state.query_filter != expected_filter):
                        raise ValueError("event_sync_identity_mismatch")
                    old = db.execute("SELECT value FROM metadata WHERE key=?", ("event_sync:" + table,)).fetchone()
                    if old:
                        prior = DemoEventSync.model_validate_json(old[0])
                        if state.through_ms < prior.through_ms or (prior.origin_ms and state.origin_ms != prior.origin_ms):
                            raise ValueError("event_sync_watermark_regressed")
                        if state.status == "event_conflict":
                            state.through_ms = prior.through_ms
                            state.last_id, state.last_ts_ms = prior.last_id, prior.last_ts_ms
                    elif state.status == "event_conflict":
                        state.through_ms = 0
                        cursor_key = "fill_cursor" if table == "fills" else "bill_cursor"
                        previous_cursor = db.execute("SELECT value FROM metadata WHERE key=?", (cursor_key,)).fetchone()
                        state.last_id = previous_cursor[0] if previous_cursor else None
                    db.execute("INSERT INTO metadata VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                               ("event_sync:" + table, state.model_dump_json()))
            snapshot = snapshot.model_copy(update={"coverage": coverage, "event_sync": sync})
            db.execute(
                "INSERT INTO metadata VALUES('snapshot',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (snapshot.model_dump_json(),),
            )
            for name, rows, complete in (
                ("bill_cursor", snapshot.bills, snapshot.coverage.get("bills")),
                ("fill_cursor", snapshot.fills, snapshot.coverage.get("fills")),
            ):
                stream = "fills" if name == "fill_cursor" else "bills"
                event_id = sync[stream].last_id if stream in sync else (rows[0].get("billId") if rows else None)
                if complete and event_id:
                    db.execute(
                        "INSERT INTO metadata VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (name, event_id),
                    )
        return snapshot

    def sync_state(self):
        """Read new coverage metadata, or derive an unproven recovery scope for old ledgers."""
        result = {}
        with self.connect() as db:
            values = dict(db.execute("SELECT key,value FROM metadata"))
            account = values.get("account")
            if not account:
                return result
            for stream, cursor_key in (("fills", "fill_cursor"), ("bills", "bill_cursor")):
                raw = values.get("event_sync:" + stream)
                if raw:
                    state = DemoEventSync.model_validate_json(raw)
                else:
                    anchor = values.get(cursor_key)
                    row = db.execute(f"SELECT body FROM {stream} WHERE json_extract(body,'$.billId')=? LIMIT 1", (anchor,)).fetchone() if anchor else None
                    anchor_ms = int(json.loads(row[0]).get("ts") or 0) if row else 0
                    origin = int(values.get("ledger_start_ms") or 0)
                    if anchor:
                        # The legacy cursor proves preceding pages were accepted.
                        # Recover from that event, not the original ledger birthday.
                        origin = anchor_ms
                    state = DemoEventSync(account_key=account, stream=stream,
                                          query_filter={"instType": "SWAP"} if stream == "fills" else {},
                                          origin_ms=origin, last_id=anchor, last_ts_ms=anchor_ms)
                expected_filter = {"instType": "SWAP"} if stream == "fills" else {}
                if (state.account_key != account or state.stream != stream
                        or state.query_filter != expected_filter):
                    raise ValueError("event_sync_identity_mismatch")
                if "event_conflict:" + stream in values:
                    state.status = "event_conflict"
                result[stream] = state.model_dump(mode="json")
        return result

    def sync_cursors(self):
        with self.connect() as db:
            values = dict(
                db.execute(
                    "SELECT key,value FROM metadata WHERE key IN ('bill_cursor','fill_cursor')"
                )
            )
        return values.get("bill_cursor"), (
            {"SWAP": values["fill_cursor"]} if values.get("fill_cursor") else {}
        )

    def unreflected_margin(self, snapshot):
        total = Decimal(0)
        with self.connect() as db:
            start = db.execute(
                "SELECT value FROM metadata WHERE key='snapshot_started_at_ms'"
            ).fetchone()
        snapshot_started = int(start[0]) if start else snapshot.observed_at_ms
        for intent in self.pending_intents():
            row = self.row(intent.content_digest)
            if row["request"]:
                request = DemoOrderRequest.model_validate_json(row["request"])
                # Only this balance snapshot can prove exchange-side reservation;
                # a later GET acknowledging a live order does not prove availBal saw it.
                reflected = any(o.get("clOrdId") == request.client_id for o in snapshot.orders)
                if not reflected and intent.independent:
                    entry = next(
                        (l for l in self.legs(intent.content_digest) if l["leg"] == "entry"), None
                    )
                    observed = json.loads(entry["response"]) if entry else {}
                    fill_time = int(observed.get("_fill_observed_at_ms", 0))
                    if fill_time and snapshot_started > fill_time:
                        if row["entry_state"] not in ENTRY_TERMINAL:
                            total += request.margin * max(
                                Decimal(0), 1 - Decimal(row["filled"]) / request.sz
                            )
                    elif row["entry_state"] not in ENTRY_TERMINAL or Decimal(row["filled"]) > 0:
                        total += request.margin
                    continue
                if not reflected and row["entry_state"] not in ENTRY_TERMINAL:
                    position = next(
                        (p for p in snapshot.positions if p.get("instId") == intent.inst_id), {}
                    )
                    known_filled = min(
                        abs(Decimal(position.get("pos", "0"))), Decimal(row["filled"]), request.sz
                    )
                    total += request.margin * (1 - known_filled / request.sz)
        return total

    def reserved_margin(self):
        total = Decimal(0)
        for intent in self.pending_intents():
            row = self.row(intent.content_digest)
            if row["request"] and row["entry_state"] not in ENTRY_TERMINAL:
                request = DemoOrderRequest.model_validate_json(row["request"])
                total += request.margin * max(Decimal(0), 1 - Decimal(row["filled"]) / request.sz)
        return total

    def projection_rows(self, *, now_ms):
        with self.connect() as db:
            start = db.execute("SELECT value FROM metadata WHERE key='ledger_start_ms'").fetchone()
            return {
                "intents": [
                    dict(r)
                    for r in db.execute(
                        "SELECT * FROM intents WHERE request IS NOT NULL "
                        "OR json_extract(body,'$.disposition') IN ('limit','trigger','rejected') "
                        "ORDER BY (trade_state='active') DESC,rowid DESC LIMIT 150"
                    )
                ],
                "decisions": [dict(r) for r in db.execute(
                    "SELECT * FROM intents ORDER BY rowid DESC LIMIT 150"
                )],
                "fills": [
                    json.loads(r[0])
                    for r in db.execute(
                        "SELECT body FROM fills ORDER BY "
                        "CAST(COALESCE(NULLIF(json_extract(body,'$.fillTime'),''), "
                        "json_extract(body,'$.ts'),0) AS INTEGER) DESC,rowid DESC LIMIT 150"
                    )
                ],
                "bills": [
                    json.loads(r[0])
                    for r in db.execute("SELECT body FROM bills ORDER BY rowid LIMIT 20000")
                ],
                "ledger_complete": db.execute("SELECT COUNT(*) FROM bills").fetchone()[0] <= 20000,
                "ledger_start_ms": int(start[0]) if start else None,
                "total_orders": db.execute(
                    "SELECT COUNT(*) FROM intents WHERE request IS NOT NULL"
                ).fetchone()[0],
                "total_decisions": db.execute("SELECT COUNT(*) FROM intents").fetchone()[0],
            }

"""Freeze CME study cases and Paper reports from the same verified source."""

import hashlib
import hmac
import json
import sqlite3
from contextlib import closing, nullcontext
from datetime import datetime, time, timedelta
from decimal import ROUND_FLOOR, Decimal
from itertools import pairwise

from .host import AFTERNOON_REPLAN_POLICY, REPLAN_INSTRUCTIONS, afternoon_replan_slot
from .measurements import (
    BRIEF_PROFILES,
    MARKET_HEADER_PROFILES,
    PRICE_FIELDS,
    VOLATILITY_LOOKBACK_DAYS,
)
from .playbook_market import MINUTE, NY, Bar
from .playbook_paper import validate_cost_model
from .replay_confirmation import INSTRUCTIONS, POLICY, paired_boundary, project_confirmation
from .research import HISTORICAL_SPLITS, SKIPPED_FOLLOWUPS, Case, replay_followup
from .runner import (
    MODEL_CONTRACT,
    blind_brief,
    canonical,
    digest,
    episode_brief,
    episode_identity,
    run_episode,
)
from .scenarios import MORNING_ENTRY_POLICIES, morning_instructions

CME = ("CME:NQ", "CME:ES")
DAY = 1440 * MINUTE
EVENT_TYPES = frozenset(("CPI", "PPI", "PCE", "NFP", "FOMC", "GDP", "RETAIL_SALES", "ISM"))
BLIND_CONTRACT = MODEL_CONTRACT + (
    "The clock is relative and prices use each market's published price_ticks. "
    "Submit the primary market's levels on that transformed grid. Do not infer original dates or prices."
)


def weekly_blind(policy, origin):
    secret = policy["secret"]
    ticks = {market: Decimal(policy["price_ticks"][market]) for market in CME}
    if len(secret.encode()) < 32 or any(
        not tick.is_finite() or tick <= 0 for tick in ticks.values()
    ):
        raise ValueError("weekly blind policy requires a strong secret and positive source grids")
    scales, offsets = {}, {}
    for market, tick in ticks.items():
        key = hmac.digest(secret.encode(), f"ict-replay-v1:{origin}:{market}".encode(), "sha256")
        scale = Decimal(850 + int.from_bytes(key[:4]) % 301) / 1000
        grid = scale * tick
        base = Decimal(policy["price_offsets"][market])
        if not base.is_finite():
            raise ValueError("invalid weekly blind offset")
        steps = (base / grid).to_integral_value(rounding=ROUND_FLOOR)
        offsets[market] = str((steps + int.from_bytes(key[4:8]) % 401) * grid)
        scales[market] = str(scale)
    return {
        "secret": secret,
        "clock_origin": origin,
        "price_offsets": offsets,
        "price_scales": scales,
        "price_ticks": {market: str(tick) for market, tick in ticks.items()},
    }


def read_replay_store(path, *, earliest=0, latest=0, observe=None):
    """Hash the logical archive in the same read snapshot used for selected bars."""
    if isinstance(path, ReplayArchive):
        return path.read(earliest=earliest, latest=latest, observe=observe)
    fingerprint = hashlib.sha256(b"ict-cme-1m-store-v1\n")
    bars = []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for identity, payload in db.execute("SELECT id,payload FROM bars ORDER BY id"):
            market, _, start, end = identity.rsplit("/", 3)
            start, end = int(start), int(end)
            if market not in CME or end - start != MINUTE:
                raise ValueError("replay store must contain CME NQ/ES one-minute bars")
            fingerprint.update((canonical([identity, payload]) + "\n").encode())
            if observe is not None:
                observe(market, start, identity, payload)
            if earliest <= start < latest:
                bar = Bar(**json.loads(payload))
                if bar.id != identity:
                    raise ValueError("historical row identity differs from stored key")
                bars.append(bar)
    return fingerprint.hexdigest(), bars


class ReplayArchive:
    """One verified source snapshot with a disposable, disk-backed time index."""

    def __init__(self, path, expected_hash):
        self.path, self.expected_hash = path, expected_hash
        self.db = None

    def __enter__(self):
        self.db = sqlite3.connect("")
        try:
            self.db.execute("CREATE TABLE bars (id TEXT PRIMARY KEY, start INTEGER, payload TEXT)")

            def copy(market, start, identity, payload):
                self.db.execute("INSERT INTO bars VALUES (?,?,?)", (identity, start, payload))

            self.fingerprint, _ = read_replay_store(self.path, observe=copy)
            if self.fingerprint != self.expected_hash:
                raise ValueError("comparison archive differs from the reserved data")
            self.db.execute("CREATE INDEX bar_time ON bars(start)")
            self.db.commit()
        except BaseException:
            self.db.close()
            self.db = None
            raise
        return self

    def __exit__(self, *_):
        self.db.close()
        self.db = None

    def read(self, *, earliest=0, latest=0, observe=None):
        if self.db is None:
            raise ValueError("replay archive snapshot is not open")
        rows = (
            self.db.execute("SELECT id,start,payload FROM bars ORDER BY id")
            if observe is not None
            else self.db.execute(
                "SELECT id,start,payload FROM bars WHERE start>=? AND start<? ORDER BY id",
                (earliest, latest),
            )
        )
        bars = []
        for identity, start, payload in rows:
            if observe is not None:
                observe(identity.rsplit("/", 3)[0], start, identity, payload)
            if earliest <= start < latest:
                bar = Bar(**json.loads(payload))
                if bar.id != identity:
                    raise ValueError("historical row identity differs from stored key")
                bars.append(bar)
        return self.fingerprint, bars


def visible_prices(market):
    return [
        Decimal(row[key])
        for group in (
            *market["frames"].values(),
            market["candidates"],
            market.get("measurements", ()),
            market.get("coordinates", ()),
            market.get("reference_comparisons", ()),
            market.get("volatility_sources", ()),
            market.get("point_facts", ()),
            market.get("weekend_gaps", ()),
            market.get("opening_gaps", ()),
            market.get("range_context", ()),
            market.get("structure_comparisons", ()),
            market.get("archived_candidates", ()),
            market.get("archive_bars", ()),
            market["levels"].values(),
            market.get("reference_opens", {}).values(),
            market.get("internal_path", ()),
            market.get("internal_sources", ()),
            market.get("internal_candidates", ()),
            *market.get("calendar_background", {}).values(),
            market["completed_sessions"],
            *market["venue_native_background"].values(),
            *market.get("venue_native_history", {}).values(),
        )
        for row in group
        if row is not None
        for key in PRICE_FIELDS
        if key in row
    ]


def check_blind_view(frozen, masked):
    allowed = {
        "version",
        "asof",
        "weekday",
        "ny_time",
        "session_mode",
        "paired_references",
        "windows",
        "venue_sessions",
        "markets",
        "price_ticks",
        "pair",
        "snapshot",
    }
    if "economic_events" in frozen:
        allowed.add("economic_events")
    if "header" in frozen:
        allowed.add("header")
    if "paired_structure" in frozen:
        allowed.update(("paired_structure", "paired_structure_markets"))
    if "entry_policy" in frozen:
        allowed.add("entry_policy")
    if set(masked) != allowed:
        raise ValueError("unexpected field in blinded market view")
    for market in CME:
        raw = visible_prices(frozen["markets"][market])
        projected = visible_prices(masked["markets"][market])
        if raw and not (min(projected) > max(raw) or max(projected) < min(raw)):
            raise ValueError("blinded market view overlaps the original price interval")


class ReplaySource:
    """Read one preregistered session without exposing the manifest to the model."""

    def __init__(self, study, store, manifest, episode):
        if study.replay_split is None or digest(manifest) != study.profile.get(
            "replay_manifest_sha256"
        ):
            raise ValueError("replay manifest differs from the reserved profile")
        if tuple(manifest["markets"]) != CME:
            raise ValueError("replay source requires the CME NQ/ES pair")
        confirmation = manifest.get("confirmation_policy")
        if confirmation not in (None, POLICY):
            raise ValueError("unknown historical confirmation policy")
        self.confirmations = confirmation == POLICY
        if self.confirmations and manifest.get("engine", "scenario_v1") != "scenario_v1":
            raise ValueError("historical confirmation requires the scenario engine")
        spec = manifest["days"][episode]
        start, end = spec["session"]
        flatten, until = spec["flatten"], spec["until"]
        sessions = manifest["sessions"]
        if (
            any(type(a) is not int or type(b) is not int or not 0 <= a < b for a, b in sessions)
            or any(a[1] > b[0] for a, b in pairwise(sessions))
            or [start, end] not in [list(span) for span in sessions]
            or not start < flatten < end <= until <= end + DAY
        ):
            raise ValueError("invalid replay session or calendar")
        cutoffs = spec["decisions"]
        if (
            not cutoffs
            or any(
                type(a) is not int or type(b) is not int or not start <= a < b <= flatten
                for a, b in cutoffs
            )
            or any(a[1] > b[0] for a, b in pairwise(cutoffs))
        ):
            raise ValueError("decision schedule is outside the registered session or overlaps")
        day = datetime.fromtimestamp(flatten / 1000, NY).date()
        low, high = HISTORICAL_SPLITS[study.replay_split]
        if not low <= day < high:
            raise ValueError("session is outside the reserved historical split")
        events = spec.get("economic_events", [])
        if any(
            set(event) != {"kind", "known", "scheduled"}
            or event["kind"] not in EVENT_TYPES
            or any(type(event[key]) is not int for key in ("known", "scheduled"))
            or not 0 <= event["known"] <= event["scheduled"]
            or datetime.fromtimestamp(event["scheduled"] / 1000, NY).date() != day
            for event in events
        ) or len({(event["kind"], event["scheduled"]) for event in events}) != len(events):
            raise ValueError(
                "economic calendar requires unique, previously known event type and time"
            )
        monday = day - timedelta(days=day.weekday())
        origin = int(datetime.combine(monday, time(), NY).timestamp() * 1000)
        blind = weekly_blind(manifest["blind"], origin)
        brief_profile = manifest.get("brief_profile")
        if brief_profile is not None and brief_profile not in BRIEF_PROFILES:
            raise ValueError("unknown Brief profile")
        earliest = max(0, start - (VOLATILITY_LOOKBACK_DAYS if brief_profile else 8) * DAY)
        actual, bars = read_replay_store(store, earliest=earliest, latest=until)
        if actual != study.profile["data_sha256"]:
            raise ValueError("historical data differs from the reserved profile")
        if len({(bar.market, bar.start) for bar in bars}) != len(bars):
            raise ValueError("overlapping contract paths require explicit roll mapping")
        self.study, self.episode, self.cutoffs, self.bars = study, episode, cutoffs, bars
        self.config = {
            "risk_version": study.profile["profile_sha256"],
            "engine": manifest.get("engine", "scenario_v1"),
            "markets": list(CME),
            "sessions": [span for span in sessions if span[0] >= earliest and span[0] < until],
            "risk_cash": manifest["risk_cash"],
            "max_loss_cash": manifest["max_loss_cash"],
            "quotes": spec["quotes"],
            "flatten": flatten,
            "until": until,
            "blind": blind,
        }
        self.config["entry_start"] = int(datetime.combine(day, time(7), NY).timestamp() * 1000)
        if self.confirmations:
            self.config["confirmation_policy"] = POLICY
        if brief_profile:
            self.config["brief_profile"] = brief_profile
        if "cost_model" in manifest:
            self.config["cost_model"] = validate_cost_model(manifest["cost_model"])
        self.config["entry_until"] = min(
            flatten, int(datetime.combine(day, time(15, 30), NY).timestamp() * 1000)
        )
        if "entry_policy" in manifest:
            if (
                manifest["entry_policy"] not in MORNING_ENTRY_POLICIES
                or self.config["engine"] != "scenario_v1"
                or "afternoon_replan_policy" in manifest
            ):
                raise ValueError("invalid historical morning reversal entry policy")
            self.config["entry_policy"] = manifest["entry_policy"]
            self.config["entry_until"] = min(
                flatten, int(datetime.combine(day, time(11, 30), NY).timestamp() * 1000)
            )
        if "afternoon_replan_policy" in manifest:
            if (
                manifest["afternoon_replan_policy"] != AFTERNOON_REPLAN_POLICY
                or self.config["engine"] != "scenario_v1"
                or len(cutoffs) != 1
            ):
                raise ValueError("afternoon replan requires one registered opening and scenario_v1")
            afternoon = afternoon_replan_slot(
                day, cutoffs[0][0], self.config["entry_until"], [spec["session"]]
            )
            if afternoon is not None:
                if cutoffs[0][1] > afternoon:
                    raise ValueError(
                        "the opening deadline overlaps the historical afternoon replan"
                    )
                self.config["afternoon_replan"] = afternoon
        if events or (brief_profile in MARKET_HEADER_PROFILES and "economic_events" in spec):
            self.config["economic_events"] = sorted(
                events, key=lambda e: (e["scheduled"], e["kind"])
            )

    def _briefs(self):
        identity = episode_identity(self.config)
        for cutoff, deadline in self.cutoffs:
            frozen = episode_brief(self.bars, self.config, cutoff, identity=identity)
            masked, _ = blind_brief(frozen, self.config["blind"])
            check_blind_view(frozen, masked)
            case = Case(
                episode=self.episode,
                arm=self.study.replay_split,
                market_basis="cme_history",
                asof=cutoff,
                deadline=deadline,
                snapshot=masked["snapshot"],
            )
            yield case, masked, frozen

    def register(self, teaching):
        return [
            self.study._register(
                case,
                masked,
                teaching,
                BLIND_CONTRACT + morning_instructions(self.config.get("entry_policy")),
                private={
                    "brief": frozen,
                    "blind": self.config["blind"],
                    "execution_context": {
                        key: self.config[key] - self.config["blind"]["clock_origin"]
                        for key in ("flatten", "entry_until")
                    },
                }
                | ({"confirmation_policy": POLICY} if self.confirmations else {})
                | (
                    {"afternoon_replan_policy": AFTERNOON_REPLAN_POLICY}
                    if "afternoon_replan" in self.config
                    else {}
                ),
            )
            for case, masked, frozen in self._briefs()
        ]

    def run(self):
        attempts = self.ready_decisions()
        from .paper_risk import prior_replay_history

        history = prior_replay_history(self.study, self.episode)
        result = run_episode(self.bars, self.config | {"risk_history": history}, attempts)
        report = self.report(result)
        self.study.publish_replay(self.episode, report)
        return report

    def report(self, result, *, db=None):
        """Project original follow-up receipts without dispatching or changing the study."""
        report = {
            "cohort": self.study.cohort,
            "episode": self.episode,
            "data_sha256": self.study.profile["data_sha256"],
            "manifest_sha256": self.study.profile["replay_manifest_sha256"],
            "result": result,
        }
        if self.confirmations:
            with (
                closing(self.study.connect(readonly=True))
                if db is None
                else nullcontext(db) as connection
            ):
                report["confirmations"] = {
                    json.loads(packet)["private_replay"]["confirmation_event"]: {
                        "case_id": identity,
                        "status": attempt["status"],
                        "delivered": attempt["delivered"],
                        "failure": attempt["failure"],
                        "mode": attempt["raw"]["mode"] if attempt["eligible_for_review"] else None,
                    }
                    for identity, packet, receipt in connection.execute(
                        """SELECT c.id,c.payload,r.payload FROM cases c JOIN records r ON c.id=r.case_id
                           WHERE c.episode=? AND r.stage='attempt'
                           AND json_type(c.payload,'$.private_replay.confirmation') IS NOT NULL""",
                        (self.episode,),
                    )
                    for attempt in (json.loads(receipt),)
                }
        if "afternoon_replan" in self.config:
            with (
                closing(self.study.connect(readonly=True))
                if db is None
                else nullcontext(db) as connection
            ):
                stored = connection.execute(
                    """SELECT c.id,c.payload,r.payload FROM cases c JOIN records r ON c.id=r.case_id
                       WHERE c.episode=? AND r.stage='attempt'
                       AND json_type(c.payload,'$.private_replay.replan_context') IS NOT NULL""",
                    (self.episode,),
                ).fetchone()
                if stored is None:
                    raise ValueError("historical afternoon receipt is missing")
                case_id, packet, attempt = stored
            packet, attempt = json.loads(packet), json.loads(attempt)
            report["afternoon_replan"] = {
                "case_id": case_id,
                "state": "skipped"
                if packet["private_replay"].get("replan_not_dispatched")
                else attempt["status"],
                "asof": packet["case"]["asof"],
                "deadline": packet["case"]["deadline"],
                "reason": attempt["failure"],
                "delivered": attempt["delivered"],
            }
        return report

    def ready_decisions(self):
        readiness = self.next_management(self._teaching())
        while readiness["state"] in SKIPPED_FOLLOWUPS:
            readiness = self.next_management(self._teaching())
        if readiness["state"] != "no_management_due":
            raise ValueError(
                "historical confirmation, management or preceding process reviews remain incomplete: "
                + readiness["state"]
            )
        return self.study.replay_ready(
            self.episode, (self.study.case_identity(case) for case, _, _ in self._briefs())
        )

    def _teaching(self):
        from .research import Teaching

        with closing(self.study.connect(readonly=True)) as db:
            row = db.execute(
                "SELECT payload FROM cases WHERE episode=? ORDER BY asof LIMIT 1", (self.episode,)
            ).fetchone()
        if row is None:
            raise ValueError("register the primary replay cases first")
        text = json.loads(row[0])["teaching"]
        return Teaching(text, hashlib.sha256(text.encode()).hexdigest())

    def next_management(self, teaching):
        """Freeze the earliest unhandled event using only the prior first answers."""
        from .management import paper_context
        from .paper_risk import prior_replay_history
        from .replay_management import BLIND_MANAGEMENT_CONTRACT, blind_context
        from .scenario_engine import Session

        if self.config["engine"] != "scenario_v1":
            return {"state": "no_management_due"}
        with closing(self.study.connect(readonly=True)) as db:
            rows = db.execute(
                "SELECT cases.id,cases.asof,cases.payload,attempt.payload,process.payload FROM cases "
                "LEFT JOIN records AS attempt ON attempt.case_id=cases.id AND attempt.stage='attempt' "
                "LEFT JOIN records AS process ON process.case_id=cases.id AND process.stage='process' "
                "WHERE episode=? ORDER BY asof",
                (self.episode,),
            ).fetchall()
            published = db.execute(
                "SELECT 1 FROM replay_reports WHERE episode=?", (self.episode,)
            ).fetchone()
        if not rows:
            raise ValueError("register primary replay cases before management")
        missing_review = [
            identity
            for identity, _at, _packet, attempt, process in rows
            if attempt and json.loads(attempt)["eligible_for_review"] and not process
        ]
        if missing_review:
            return {"state": "process_review_required", "case_ids": missing_review}
        missing = [row for row in rows if row[3] is None]
        horizon = (
            missing[0][1] - (0 if self.confirmations else 1) if missing else self.config["flatten"]
        )
        if missing and (role := replay_followup(json.loads(missing[0][2]))):
            return {"state": f"{role}_ready", "case_id": missing[0][0]}
        replan = self.config.get("afternoon_replan")
        due_replan = (
            replan is not None
            and not missing
            and not any(replay_followup(json.loads(row[2])) == "replan" for row in rows)
        )
        if due_replan:
            deliveries = [json.loads(row[3])["delivered"] for row in rows]
            horizon = min(self.config["flatten"] - MINUTE, max(replan, max(deliveries) + 1))
        session = Session(
            self.bars,
            self.config | {"risk_history": prior_replay_history(self.study, self.episode)},
        )
        attempts = self.study.decisions(self.episode)
        for envelope in attempts:
            if envelope["delivered"] <= horizon:
                session.receive(envelope)
        session.report(horizon)
        replan_failure = None
        if due_replan:
            # Follow the causal availability frontier, just as the forward host
            # waits for paired data. Never backfill the 13:15 snapshot with a
            # bar whose known time is later than the actual dispatch.
            limit = min(
                replan + 5 * MINUTE, self.config["entry_until"], self.config["flatten"] - MINUTE
            )
            clocks = sorted(
                {bar.known for bar in self.bars if horizon < bar.known < limit}
                | {quote.known for quote in session.quotes if horizon < quote.known < limit}
                | {
                    event["scheduled"] + 2 * MINUTE + 1
                    for event in self.config.get("economic_events", ())
                    if horizon < event["scheduled"] + 2 * MINUTE + 1 < limit
                }
            )
            opportunity = next(
                event for event in session.events if event["event"] == "afternoon_replan_due"
            )
            for clock in clocks:
                if opportunity["reason"] or self._replan_block(session, horizon, replan) is None:
                    break
                horizon = clock
                session.report(horizon)
            if not opportunity["reason"]:
                replan_failure = self._replan_block(session, horizon, replan)
                if replan_failure and horizon < limit:
                    # Absence throughout the window is only known when it
                    # closes. Do not backdate that failure to 13:15.
                    horizon = limit
                    session.report(horizon)
        used = {
            private.get(f"{role}_event")
            for row in rows
            for private in (json.loads(row[2]).get("private_replay", {}),)
            for role in ("management", "confirmation")
        }
        kinds = {"management_required"}
        if self.confirmations:
            kinds.add("confirmation_required")
        event = next(
            (
                event
                for event in session.events
                if event["event"] in kinds and event["id"] not in used
            ),
            None,
        )
        if event is None:
            if due_replan:
                if published:
                    raise ValueError("cannot add an afternoon replan after outcome revelation")
                return self._register_replan(
                    teaching, session, horizon, replan, rows, reason=replan_failure
                )
            return (
                {"state": "analysis_attempt_required", "case_id": missing[0][0]}
                if missing
                else {"state": "no_management_due"}
            )
        if published:
            raise ValueError(
                "cannot add historical management after revealing an immutable outcome"
            )
        if event["event"] == "confirmation_required":
            return self._register_confirmation(teaching, event, session, rows, attempts)
        at = event["known"]
        occupied = {row[1] for row in rows}
        while at in occupied:
            at += 1
        if at >= event["deadline"]:
            raise ValueError("no causal management slot remains before its original deadline")
        first_slot = at
        # The same logical actor cannot start a management call before a
        # previously started regular judgment has actually delivered.
        previous_delivery = max(
            (
                json.loads(row[3])["delivered"]
                for row in rows
                if row[1] <= event["known"] and row[3]
            ),
            default=at - 1,
        )
        dispatch = max(at, previous_delivery + 1)
        skipped = dispatch >= event["deadline"]
        skip_reason = "management_dispatch_deadline_exhausted" if skipped else None
        at = first_slot if skipped else dispatch
        while at in occupied:
            at += 1
        if at >= event["deadline"]:
            skipped, skip_reason, dispatch, at = (
                True,
                "management_dispatch_deadline_exhausted",
                at,
                first_slot,
            )
        prefix = Session(
            self.bars,
            self.config | {"risk_history": prior_replay_history(self.study, self.episode)},
        )
        for envelope in attempts:
            if envelope["delivered"] <= at:
                prefix.receive(envelope)
        prefix.report(at)
        if (
            prefix.trade is None
            or prefix.trade.status != "open"
            or digest(paper_context(prefix.trade)) != digest(event["context"])
        ):
            skipped, skip_reason = True, "management_event_changed_before_dispatch"
            dispatch, at = max(dispatch, at), first_slot
            prefix = Session(
                self.bars,
                self.config | {"risk_history": prior_replay_history(self.study, self.episode)},
            )
            for envelope in attempts:
                if envelope["delivered"] <= at:
                    prefix.receive(envelope)
            prefix.report(at)
        frozen = prefix.frozen(at)
        masked, _ids = blind_brief(frozen, self.config["blind"])
        check_blind_view(frozen, masked)
        context, trigger = blind_context(
            event["context"], event["provenance"], self.config["blind"], CME[0]
        )
        case = Case(
            episode=self.episode,
            arm=self.study.replay_split,
            market_basis="cme_history",
            asof=at,
            deadline=event["deadline"],
            snapshot=masked["snapshot"],
        )
        identity = self.study._register(
            case,
            masked,
            teaching,
            BLIND_MANAGEMENT_CONTRACT,
            private={
                "brief": frozen,
                "blind": self.config["blind"],
                "management": context,
                "management_trigger": trigger,
                "original_management": event["context"],
                "original_management_trigger": event["provenance"],
                "management_event": event["id"],
            }
            | ({"confirmation_policy": POLICY} if self.confirmations else {}),
        )
        if skipped:
            self.study.record_attempt(identity, delivered=dispatch, failure=skip_reason)
            return {
                "state": "management_skipped",
                "case_id": identity,
                "reason": skip_reason,
            }
        return {"state": "management_ready", "case_id": identity}

    def _replan_block(self, session, dispatch, scheduled):
        frozen = session.frozen(dispatch)
        opportunity = next(
            event for event in session.events if event["event"] == "afternoon_replan_due"
        )
        reason = opportunity["reason"]
        if reason is None and (
            dispatch >= scheduled + 5 * MINUTE
            or dispatch >= min(self.config["entry_until"], self.config["flatten"] - MINUTE)
        ):
            reason = "replan_dispatch_window_exhausted"
        elif reason is None and (
            (
                session.pending_confirmation is not None
                and dispatch < session.pending_confirmation.event["deadline"]
            )
            or any(
                status in ("open", "pending", "unknown_path")
                for status in (trade.status for trade in session.trades)
            )
        ):
            reason = "replan_original_execution_active"
        elif reason is None and any(
            not data["frames"]["15"]
            or not any(bar["end"] == scheduled for bar in data["frames"]["5"])
            or max(
                (bar.end for bar in self.bars if bar.market == market and bar.known <= dispatch),
                default=0,
            )
            <= dispatch - 2 * MINUTE
            for market, data in frozen["markets"].items()
        ):
            reason = "replan_paired_context_unavailable"
        elif reason is None and session.quote(dispatch) is None:
            reason = "replan_cost_inputs_unavailable"
        elif reason is None and any(
            event["known"] <= dispatch and abs(dispatch - event["scheduled"]) <= 2 * MINUTE
            for event in self.config.get("economic_events", ())
        ):
            reason = "replan_scheduled_release_window"
        return reason

    def _register_replan(self, teaching, session, dispatch, scheduled, rows, *, reason=None):
        frozen = session.frozen(dispatch)
        masked, _ = blind_brief(frozen, self.config["blind"])
        check_blind_view(frozen, masked)
        context = {
            "armed": [scenario.scenario_id for scenario, _, _ in session.armed],
            "paper_statuses": [trade.status for trade in session.trades],
        }
        history = [
            {
                "asof": original["brief"]["asof"],
                "delivered": original["brief"]["asof"] + attempt["delivered"] - row[1],
                "decision": attempt["raw"],
                "status": attempt["status"],
                "failure": attempt.get("admission_failure")
                or attempt["failure"]
                or (attempt["status"] if attempt["status"] != "timely_decision" else None),
            }
            for row in rows
            if row[3] and row[1] < dispatch
            for original, attempt in ((json.loads(row[2]), json.loads(row[3])),)
            if replay_followup(original) not in ("management", "replan")
            and attempt["delivered"] <= dispatch
        ]
        deadline = min(
            dispatch + 120_000, self.config["entry_until"], self.config["flatten"] - MINUTE
        )
        reason = reason or self._replan_block(session, dispatch, scheduled)
        asof = dispatch
        if reason:
            asof = scheduled
            occupied = {row[1] for row in rows}
            while asof in occupied:
                asof += 1
            deadline = max(asof + 1, deadline)
        case = Case(
            episode=self.episode,
            arm=self.study.replay_split,
            market_basis="cme_history",
            asof=asof,
            deadline=deadline,
            snapshot=masked["snapshot"],
        )
        identity = self.study._register(
            case,
            masked,
            teaching,
            BLIND_CONTRACT + REPLAN_INSTRUCTIONS,
            private={
                "brief": frozen,
                "blind": self.config["blind"],
                "afternoon_replan_policy": AFTERNOON_REPLAN_POLICY,
                "replan_context": context,
                "replan_history": history,
                "execution_context": {
                    key: self.config[key] - self.config["blind"]["clock_origin"]
                    for key in ("flatten", "entry_until")
                },
            }
            | ({"replan_not_dispatched": True} if reason else {}),
            terminal_failure=(max(dispatch, asof), reason) if reason else None,
        )
        if reason:
            return {"state": "replan_skipped", "case_id": identity, "reason": reason}
        return {"state": "replan_ready", "case_id": identity}

    def _register_confirmation(self, teaching, event, session, rows, attempts):
        from .scenario_engine import Session

        known = event["known"]
        original_deadline = event["deadline"]
        frozen = session.frozen(known)
        masked, _ = blind_brief(frozen, self.config["blind"])
        check_blind_view(frozen, masked)
        index = session.events.index(event)
        triggered = session.events[index - 1]
        order, trigger = project_confirmation(
            event, triggered, masked, self.config["blind"], CME[0]
        )
        occupied = {row[1] for row in rows}
        slot = known
        while slot in occupied:
            slot += 1
        if slot >= original_deadline:
            raise ValueError("no unique confirmation clock remains before its original deadline")
        previous_delivery = max(
            (json.loads(row[3])["delivered"] for row in rows if row[1] <= known and row[3]),
            default=slot - 1,
        )
        dispatch = max(slot, previous_delivery + 1)
        while dispatch in occupied:
            dispatch += 1
        next_cutoff = min(
            (row[1] for row in rows if row[1] >= known and not replay_followup(json.loads(row[2]))),
            default=original_deadline,
        )
        deadline = min(original_deadline, next_cutoff)
        boundary = paired_boundary(event, triggered, CME[0])
        reason = None
        if dispatch >= deadline:
            reason = "confirmation_dispatch_deadline_exhausted"
        elif any(
            not data["frames"]["15"]
            or not any(bar["end"] == boundary for bar in data["frames"]["5"])
            for data in frozen["markets"].values()
        ):
            reason = "confirmation_paired_context_unavailable"
        else:
            prefix = Session(self.bars, session.manifest)
            for envelope in attempts:
                if envelope["delivered"] <= dispatch:
                    prefix.receive(envelope)
            prefix.advance(dispatch)
            following = prefix.events[index + 1 :]
            if (
                index >= len(prefix.events)
                or prefix.events[index]["id"] != event["id"]
                or prefix.pending_confirmation is None
                or any(
                    item["event"] in ("approved", "observe", "armed", "no_trade")
                    for item in following
                )
                or (prefix.trade is not None and prefix.trade.status in ("open", "pending"))
            ):
                reason = "confirmation_event_changed_before_dispatch"
        case = Case(
            episode=self.episode,
            arm=self.study.replay_split,
            market_basis="cme_history",
            asof=slot if reason else dispatch,
            deadline=original_deadline if reason else deadline,
            snapshot=masked["snapshot"],
        )
        identity = self.study._register(
            case,
            masked,
            teaching,
            BLIND_CONTRACT + INSTRUCTIONS,
            private={
                "brief": frozen,
                "blind": self.config["blind"],
                "confirmation": order,
                "confirmation_trigger": trigger,
                "original_confirmation": event,
                "original_trigger": triggered,
                "confirmation_event": event["id"],
                "confirmation_policy": POLICY,
            }
            | ({"confirmation_not_dispatched": True} if reason else {}),
            terminal_failure=(dispatch, reason) if reason else None,
        )
        if reason:
            return {"state": "confirmation_skipped", "case_id": identity, "reason": reason}
        return {"state": "confirmation_ready", "case_id": identity}

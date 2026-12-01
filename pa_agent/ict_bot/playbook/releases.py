"""Offline hypothesis queue and operator-approved, immutable strategy releases."""

import argparse
import hashlib
import json
import sqlite3
from contextlib import ExitStack, closing
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .playbook_paper import Contract
from .runner import canonical, clock, digest

SHA = r"^[0-9a-f]{64}$"


def components(settings):
    from .cli_transport import transport_for
    from .compact import PROTOCOL
    from .model import API, REQUEST_LIMIT_FIELDS, runtime_identity
    from .reasoning import effort_for

    batch = settings.get("model_batch", {})
    execution_files = (
        "execution.py",
        "execution_host.py",
        "execution_service.py",
        "execution_versions.py",
        "account.py",
        "venue.py",
        "cashbook.py",
        "native_reviews.py",
        "management.py",
    )
    return {
        "runtime": runtime_identity(),
        "profile": digest(
            {k: v for k, v in settings.items() if k not in ("model_batch", "release")}
        ),
        "model": digest(
            {
                "model": batch.get("model", "public_observation"),
                "reasoning_effort": effort_for(batch),
                "protocol": batch.get("protocol", PROTOCOL),
                "provider_api": API,
                **(
                    {"transport": transport_for(batch).model_dump()}
                    if transport_for(batch) is not None
                    else {}
                ),
                **{k: batch[k] for k in REQUEST_LIMIT_FIELDS if k in batch},
            }
        ),
        "execution": digest(
            {
                name: digest(Path(__file__).with_name(name).read_bytes().hex())
                for name in execution_files
            }
        ),
    }


def fingerprint(settings):
    return digest(components(settings))


def statistics_version(settings):
    binding = settings.get("release")
    return (
        ReleaseBinding.model_validate(binding).statistics_version
        if binding
        else fingerprint(settings)
    )


class ReleaseBinding(Contract):
    release_id: str = Field(pattern=SHA)
    fingerprint: str = Field(pattern=SHA)
    statistics_version: str = Field(pattern=SHA)


class Hypothesis(Contract):
    parent: str = Field(pattern=SHA)
    title: str = Field(min_length=1, max_length=200)
    observation: str = Field(min_length=1, max_length=4000)
    proposed_change: str = Field(min_length=1, max_length=4000)
    falsifier: str = Field(min_length=1, max_length=4000)
    evidence: tuple[str, ...] = Field(min_length=1, max_length=20)


class ReleaseApproval(Contract):
    release_id: str = Field(pattern=SHA)
    candidate_sha256: str = Field(pattern=SHA)
    approved: bool = Field(strict=True)
    reviewer: str = Field(min_length=1, max_length=200)
    rationale: str = Field(min_length=1, max_length=4000)


class ReleaseCandidate(Contract):
    protocol: Literal["ict_playbook_release_v1"] = "ict_playbook_release_v1"
    created: int = Field(ge=0, strict=True)
    kind: Literal["initial", "strategy", "patch"]
    parent: str | None = Field(default=None, pattern=SHA)
    fingerprint: str = Field(pattern=SHA)
    components: dict[str, str]
    hypotheses: tuple[str, ...] = Field(max_length=3)
    evidence: tuple[str, ...] = Field(max_length=20)

    @model_validator(mode="after")
    def scope(self):
        if (
            (self.kind == "initial") != (self.parent is None)
            or (self.kind == "strategy" and not self.hypotheses)
            or (self.kind == "initial" and self.hypotheses)
            or (self.kind == "patch" and (self.hypotheses or len(self.evidence) != 1))
            or len(set(self.hypotheses)) != len(self.hypotheses)
            or len(set(self.evidence)) != len(self.evidence)
            or set(self.components)
            not in ({"runtime", "profile", "model"}, {"runtime", "profile", "model", "execution"})
            or digest(self.components) != self.fingerprint
        ):
            raise ValueError("invalid frozen release scope or declared changes")
        return self


def capture_study(path, *, store=None, manifest=None, settings=None):
    """Freeze a logical read snapshot, including failures and missing observations."""
    from .diagnostic_gate import diagnostic_status
    from .research import Case, ReplayStudies, Study

    verified_source = any(value is not None for value in (store, manifest, settings))
    if verified_source and any(value is None for value in (store, manifest, settings)):
        raise ValueError(
            "validation capture requires the original archive, manifest and candidate settings"
        )
    path = Path(path).resolve()
    validation = None
    policy_matches = False
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        profile = json.loads(db.execute("SELECT body FROM profile WHERE id=1").fetchone()[0])
        Study.check_profile(profile)
        packets = []
        for identity, episode, arm, at, raw in db.execute(
            "SELECT id,episode,arm,asof,payload FROM cases ORDER BY asof,id"
        ):
            packet = json.loads(raw)
            case = Case.model_validate(packet["case"])
            if (
                (episode, arm, at) != (case.episode, case.arm, case.asof)
                or packet["cohort"] != digest(profile)
                or identity != digest({"cohort": digest(profile), "case": case.model_dump()})
            ):
                raise ValueError("study evidence case identity differs from its frozen cohort")
            packets.append((identity, episode, arm, at, raw))
        cases = [
            {
                "id": identity,
                "episode": episode,
                "arm": arm,
                "asof": at,
                "packet_sha256": digest(json.loads(packet)),
            }
            for identity, episode, arm, at, packet in packets
        ]
        records = [
            {"case_id": key, "stage": stage, "value": json.loads(raw)}
            for key, stage, raw in db.execute(
                "SELECT case_id,stage,payload FROM records ORDER BY case_id,stage"
            )
        ]
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        reports = (
            [
                {"episode": episode, "value": json.loads(raw)}
                for episode, raw in db.execute(
                    "SELECT episode,payload FROM replay_reports ORDER BY episode"
                )
            ]
            if "replay_reports" in tables
            else []
        )
        unresolved = sum(
            db.execute(query).fetchone()[0]
            for table, query in (
                (
                    "replay_model_calls",
                    "SELECT COUNT(*) FROM replay_model_calls WHERE finished IS NULL",
                ),
                ("diagnostic_calls", "SELECT COUNT(*) FROM diagnostic_calls WHERE receipt IS NULL"),
                (
                    "process_review_calls",
                    "SELECT COUNT(*) FROM process_review_calls WHERE finished IS NULL",
                ),
                (
                    "postmortem_review_calls",
                    "SELECT COUNT(*) FROM postmortem_review_calls WHERE finished IS NULL",
                ),
            )
            if table in tables
        )
        rejected = (
            any(
                json.loads(row[0]).get("blinding_rejected")
                for row in db.execute("SELECT body FROM diagnostic_findings")
            )
            if "diagnostic_findings" in tables
            else False
        )
        diagnostics = diagnostic_status(db, digest(profile))
        if verified_source:
            from .replay_comparison import comparison

            study = ReplayStudies(path.parent, create=False).open(profile, existing_only=True)
            if study.path != path or study.replay_split != "validation":
                raise ValueError("validation capture requires the registered validation ledger")
            validation = comparison(
                study, store, manifest, require_provider_lineage=True, connection=db
            )
            policy_matches = validation_policy_matches(settings, profile, manifest, validation)
    by_case = {}
    for record in records:
        by_case.setdefault(record["case_id"], {})[record["stage"]] = record["value"]
    reviewed = sum(
        item.get("attempt", {}).get("status") == "timely_decision"
        and item.get("attempt", {}).get("eligible_for_review") is True
        and "process" in item
        for item in by_case.values()
    )
    missing = [
        case["id"]
        for case in cases
        if "attempt" not in by_case.get(case["id"], {})
        or (
            by_case[case["id"]]["attempt"].get("eligible_for_review")
            and "process" not in by_case[case["id"]]
        )
    ]
    split = profile.get("historical_split") or "forward"
    if any(case["arm"] != split for case in cases):
        raise ValueError("study evidence crosses research splits")
    if (
        split != "forward"
        and ReplayStudies(path.parent, create=False)
        .open(profile, existing_only=True)
        .path.resolve()
        != path
    ):
        raise ValueError("historical evidence is not the registered split ledger")
    episodes = sorted({case["episode"] for case in cases})
    failed_episodes = {
        case["episode"]
        for case in cases
        if not by_case.get(case["id"], {}).get("attempt", {}).get("eligible_for_review")
    }
    completed = []
    for report in reports:
        if (
            report["value"]["cohort"] != digest(profile)
            or report["value"]["episode"] != report["episode"]
            or report["value"]["data_sha256"] != profile["data_sha256"]
            or report["value"]["manifest_sha256"] != profile["replay_manifest_sha256"]
        ):
            raise ValueError("replay evidence differs from its registered source")
        if any(
            trade["status"] in ("open", "pending", "unknown_path")
            for trade in report["value"]["result"]["paper"]
        ):
            continue
        confirmations = report["value"].get("confirmations")
        if confirmations is not None and (
            report["episode"] in failed_episodes
            or any(
                confirmations.get(event["id"], {}).get("status") != "timely_decision"
                for event in report["value"]["result"]["events"]
                if event["event"] == "confirmation_required"
            )
        ):
            continue
        completed.append(report["episode"])
    result = {
        "protocol": "ict_release_study_evidence_v2",
        "profile": profile,
        "cohort": digest(profile),
        "candidate_fingerprint": profile["profile_sha256"],
        "split": split,
        "cases": cases,
        "records": records,
        "reports": reports,
        "sample_unit": "registered_episode",
        "registered_episodes": len(episodes),
        "completed_episodes": len(completed),
        "reviewed_decisions": reviewed,
        "attempt_status_counts": {
            status: sum(
                item.get("attempt", {}).get("status") == status for item in by_case.values()
            )
            for status in sorted(
                {item["attempt"]["status"] for item in by_case.values() if "attempt" in item}
            )
        },
        "missing_case_ids": missing,
        "unresolved_calls": unresolved,
        "blinding_rejected": rejected,
        "diagnostics": diagnostics,
        "complete": bool(cases)
        and not missing
        and not unresolved
        and not rejected
        and (split == "forward" or diagnostics["qualified"])
        and (
            set(completed) == set(episodes)
            if split != "forward"
            else all("outcome" in by_case.get(case["id"], {}) for case in cases)
        ),
    }
    if validation is not None:
        result.update(
            protocol="ict_release_study_evidence_v3",
            comparison=validation,
            candidate_policy_matches=policy_matches,
            completed_episodes=validation["paired_complete_episodes"],
            complete=bool(cases)
            and not missing
            and not unresolved
            and not rejected
            and diagnostics["qualified"]
            and policy_matches
            and validation["state"] == "complete"
            and validation["provider_lineage"]["state"] == "verified",
        )
    return result


def validation_policy_matches(settings, profile, manifest, report):
    from decimal import Decimal

    from .cli_transport import transport_for
    from .compact import PROTOCOL
    from .model import REQUEST_LIMIT_FIELDS
    from .reasoning import effort_for
    from .risk import RiskLimits

    model = settings.get("model_batch", {})
    risk = settings["risk"]
    version = fingerprint(settings)
    return (
        profile["profile_sha256"] == version
        and profile["teaching_sha256"] == hashlib.sha256(settings["teaching"].encode()).hexdigest()
        and profile["model"] == model.get("model")
        and profile["protocol"] == model.get("protocol", PROTOCOL)
        and effort_for(profile) == effort_for(model)
        and transport_for(profile) == transport_for(model)
        and report["provider_lineage"]["request_limits"]
        == [{key: model.get(key) for key in REQUEST_LIMIT_FIELDS}]
        and manifest.get("engine", "scenario_v1") == settings.get("engine", "scenario_v1")
        and all(
            manifest.get(key) == settings.get(key)
            for key in (
                "brief_profile",
                "cost_model",
                "confirmation_policy",
                "entry_policy",
                "afternoon_replan_policy",
            )
        )
        and Decimal(manifest["max_loss_cash"]) / Decimal(manifest["risk_cash"])
        == Decimal(risk["max_loss_cash"]) / Decimal(risk["risk_cash"])
        and RiskLimits(version=version, **risk.get("risk_limits", {}))
        == RiskLimits(version=version)
    )


class Releases:
    def __init__(self, path, *, create=True):
        self.path = Path(path).resolve()
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path)) as db, db:
                for name in ("hypotheses", "evidence", "candidates", "approvals"):
                    db.execute(
                        f"CREATE TABLE IF NOT EXISTS {name}(id TEXT PRIMARY KEY,body TEXT NOT NULL)"
                    )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS activations(seq INTEGER PRIMARY KEY,release_id TEXT NOT NULL,known INTEGER NOT NULL)"
                )

    def connect(self, *, readonly=False):
        return sqlite3.connect(
            self.path.as_uri() + ("?mode=ro" if readonly else "?mode=rw"), uri=True
        )

    @staticmethod
    def _put(db, table, value, *, key=None):
        identity, body = key or digest(value), canonical(value)
        prior = db.execute(f"SELECT body FROM {table} WHERE id=?", (identity,)).fetchone()
        if prior and prior[0] != body:
            raise ValueError("immutable release record differs")
        db.execute(f"INSERT OR IGNORE INTO {table} VALUES (?,?)", (identity, body))
        return identity

    @staticmethod
    def _get(db, table, key):
        row = db.execute(f"SELECT body FROM {table} WHERE id=?", (key,)).fetchone()
        if row is None:
            raise ValueError(f"registered {table} evidence is missing")
        value = json.loads(row[0])
        if table != "approvals" and digest(value) != key:
            raise ValueError("release record digest differs")
        return value

    def capture(self, study, *, store=None, manifest=None, settings=None):
        value = capture_study(study, store=store, manifest=manifest, settings=settings)
        with closing(self.connect()) as db, db:
            return self._put(db, "evidence", value)

    def capture_postmortem(self, path, store, manifest, episode):
        from .postmortem import historical_postmortem
        from .research import ReplayStudies

        path = Path(path).resolve()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            profile = json.loads(db.execute("SELECT body FROM profile WHERE id=1").fetchone()[0])
        study = ReplayStudies(path.parent, create=False).open(profile, existing_only=True)
        if study.path.resolve() != path:
            raise ValueError("postmortem evidence requires the registered historical ledger")
        value = historical_postmortem(study, store, manifest, episode)
        if value["state"] != "complete":
            raise ValueError("postmortem evidence is incomplete: " + value["state"])
        with closing(self.connect()) as db, db:
            return self._put(db, "evidence", value)

    def enqueue(self, hypothesis):
        hypothesis = Hypothesis.model_validate(hypothesis)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._get(db, "approvals", hypothesis.parent)
            for item in hypothesis.evidence:
                self._get(db, "evidence", item)
            return self._put(db, "hypotheses", hypothesis.model_dump())

    def capture_patch(self, state, settings):
        from .patches import capture

        binding = self.require(settings)
        value = capture(state, settings, binding.release_id, self.path.parent)
        with closing(self.connect()) as db, db:
            return self._put(db, "evidence", value)

    def verify_patch(self, capture_id, settings):
        from .patches import verify

        with closing(self.connect(readonly=True)) as db:
            captured = self._get(db, "evidence", capture_id)
            if captured.get("protocol") != "ict_patch_capture_v1":
                raise ValueError("patch verification needs an original capture")
            parent = self._get(db, "candidates", captured["parent"])
            self._get(db, "approvals", captured["parent"])
        current = components(settings)
        if parent["components"]["runtime"] != captured["runtime"] or any(
            current.get(key) != parent["components"].get(key)
            for key in ("profile", "model", "execution")
        ):
            raise ValueError(
                "patch changes strategy settings, teaching or model/execution contract"
            )
        value = verify(captured, settings)
        with closing(self.connect()) as db, db:
            return self._put(db, "evidence", value)

    def _statistics(self, db, release_id):
        seen = set()
        while release_id not in seen:
            seen.add(release_id)
            value = self._get(db, "candidates", release_id)
            if value["kind"] != "patch":
                return release_id
            self._patch_evidence(db, value)
            release_id = value["parent"]
        raise ValueError("release statistics lineage is cyclic")

    def _patch_evidence(self, db, value):
        proof = self._get(db, "evidence", value["evidence"][0])
        parent = self._get(db, "candidates", value["parent"])
        if (
            proof.get("protocol") != "ict_patch_equivalence_v1"
            or proof.get("equivalent") is not True
            or proof["parent"] != value["parent"]
            or proof["candidate_fingerprint"] != value["fingerprint"]
            or any(
                value["components"].get(key) != parent["components"].get(key)
                for key in ("profile", "model", "execution")
            )
        ):
            raise ValueError("patch proof is not bound to this unchanged strategy and candidate")
        return self._get(db, "evidence", proof["capture_sha256"])

    def candidate(self, settings, *, parent=None, hypotheses=(), evidence=(), kind=None, now=clock):
        value = ReleaseCandidate(
            created=now(),
            kind=kind or ("strategy" if parent else "initial"),
            parent=parent,
            fingerprint=fingerprint(settings),
            components=components(settings),
            hypotheses=hypotheses,
            evidence=evidence,
        ).model_dump()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if parent:
                previous = self._get(db, "candidates", parent)
                self._get(db, "approvals", parent)
                if previous["fingerprint"] == value["fingerprint"]:
                    raise ValueError("unchanged strategy cannot reset version statistics")
            for item in hypotheses:
                if self._get(db, "hypotheses", item)["parent"] != parent:
                    raise ValueError("hypothesis belongs to another parent release")
            for item in evidence:
                self._get(db, "evidence", item)
            if value["kind"] == "patch":
                self._patch_evidence(db, value)
            identity = self._put(db, "candidates", value)
            statistics = self._statistics(db, identity)
        return {
            "release_id": identity,
            "candidate": value,
            "approval": {
                "release_id": identity,
                "candidate_sha256": digest(value),
                "approved": False,
                "reviewer": "",
                "rationale": "",
            },
            "settings_binding": ReleaseBinding(
                release_id=identity, fingerprint=value["fingerprint"], statistics_version=statistics
            ).model_dump(),
        }

    def publish(self, approval, *, now=clock):
        approval = ReleaseApproval.model_validate(approval)
        if not approval.approved:
            raise ValueError("operator approval is required")
        with ExitStack() as gates, closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            value = self._get(db, "candidates", approval.release_id)
            ReleaseCandidate.model_validate(value)
            from .model import runtime_identity

            if value["components"]["runtime"] != runtime_identity():
                raise ValueError("candidate code differs from the current implementation")
            if digest(value) != approval.candidate_sha256:
                raise ValueError("approved candidate differs")
            active = db.execute(
                "SELECT release_id FROM activations ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            if active and active[0] == approval.release_id:
                self._put(db, "approvals", approval.model_dump(), key=approval.release_id)
                return
            if (active[0] if active else None) != value["parent"]:
                raise ValueError("release parent differs from the current active version")
            if value["kind"] == "patch":
                from .patches import source_guard

                gates.enter_context(source_guard(self._patch_evidence(db, value)))
            if value["kind"] == "strategy":
                evidence = [self._get(db, "evidence", key) for key in value["evidence"]]
                if not any(
                    row.get("candidate_fingerprint") == value["fingerprint"]
                    and row.get("split") == "validation"
                    and row.get("protocol") == "ict_release_study_evidence_v3"
                    and row.get("diagnostics", {}).get("qualified") is True
                    and row.get("candidate_policy_matches") is True
                    and row.get("comparison", {}).get("state") == "complete"
                    and row["comparison"].get("provider_lineage", {}).get("state") == "verified"
                    and row["complete"]
                    and row["completed_episodes"] > 0
                    and row["reviewed_decisions"] > 0
                    for row in evidence
                ):
                    raise ValueError(
                        "strategy release needs complete, candidate-bound out-of-sample evidence"
                    )
            self._put(db, "approvals", approval.model_dump(), key=approval.release_id)
            db.execute(
                "INSERT INTO activations(release_id,known) VALUES (?,?)",
                (approval.release_id, now()),
            )

    def require(self, settings):
        binding = ReleaseBinding.model_validate(settings.get("release", {}))
        with closing(self.connect(readonly=True)) as db:
            value = self._get(db, "candidates", binding.release_id)
            approval = ReleaseApproval.model_validate(
                self._get(db, "approvals", binding.release_id)
            )
            active = db.execute(
                "SELECT release_id FROM activations ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            statistics = self._statistics(db, binding.release_id)
        if (
            not active
            or active[0] != binding.release_id
            or not approval.approved
            or approval.release_id != binding.release_id
            or approval.candidate_sha256 != digest(value)
            or fingerprint(settings) != binding.fingerprint
            or value["fingerprint"] != binding.fingerprint
            or binding.statistics_version != statistics
        ):
            raise ValueError("runtime differs from the approved active release")
        return binding


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("registry", type=Path)
    commands = parser.add_subparsers(dest="operation", required=True)
    capture_study_parser = commands.add_parser("capture-study")
    capture_study_parser.add_argument("study", type=Path)
    for name in ("store", "manifest", "settings"):
        capture_study_parser.add_argument("--" + name, type=Path)
    postmortem = commands.add_parser("capture-postmortem")
    for name in ("study", "store", "manifest"):
        postmortem.add_argument(name, type=Path)
    postmortem.add_argument("episode")
    commands.add_parser("enqueue").add_argument("hypothesis", type=Path)
    candidate = commands.add_parser("candidate")
    candidate.add_argument("settings", type=Path)
    candidate.add_argument("--parent")
    candidate.add_argument("--hypothesis", action="append", default=[])
    candidate.add_argument("--evidence", action="append", default=[])
    candidate.add_argument("--kind", choices=("initial", "strategy", "patch"))
    capture_patch = commands.add_parser("capture-patch")
    capture_patch.add_argument("state", type=Path)
    capture_patch.add_argument("settings", type=Path)
    verify_patch = commands.add_parser("verify-patch")
    verify_patch.add_argument("capture_id")
    verify_patch.add_argument("settings", type=Path)
    commands.add_parser("publish").add_argument("approval", type=Path)
    args = parser.parse_args()
    store = Releases(args.registry)
    if args.operation == "capture-study":
        from .resources import load_settings

        result = {
            "evidence": store.capture(
                args.study,
                store=args.store,
                manifest=json.loads(args.manifest.read_bytes()) if args.manifest else None,
                settings=load_settings(args.settings) if args.settings else None,
            )
        }
    elif args.operation == "capture-postmortem":
        result = {
            "evidence": store.capture_postmortem(
                args.study, args.store, json.loads(args.manifest.read_bytes()), args.episode
            )
        }
    elif args.operation == "enqueue":
        result = {"hypothesis": store.enqueue(json.loads(args.hypothesis.read_bytes()))}
    elif args.operation in ("candidate", "capture-patch", "verify-patch"):
        from .resources import load_settings

        settings = load_settings(args.settings)
        if args.operation == "capture-patch":
            result = {"capture": store.capture_patch(args.state, settings)}
        elif args.operation == "verify-patch":
            result = {"proof": store.verify_patch(args.capture_id, settings)}
        else:
            result = store.candidate(
                settings,
                parent=args.parent,
                hypotheses=args.hypothesis,
                evidence=args.evidence,
                kind=args.kind,
            )
    else:
        store.publish(json.loads(args.approval.read_bytes()))
        result = {"published": True, "account_or_model_enabled": False}
    print(canonical(result))


if __name__ == "__main__":
    main()

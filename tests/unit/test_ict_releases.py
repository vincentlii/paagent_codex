"""Release authority and execution-generation transitions, entirely offline."""

import json
import sqlite3
from contextlib import closing
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from pa_agent.ict_bot.playbook.execution import AccountView, ExecutionPolicy
from pa_agent.ict_bot.playbook.execution_host import ExecutionHost
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ, ny_at
from pa_agent.ict_bot.playbook.releases import Releases, capture_study, fingerprint
from pa_agent.ict_bot.playbook.research import Case, ReplayStudies
from pa_agent.ict_bot.playbook.runner import canonical, digest


def settings():
    return {
        "teaching": "engineering initial",
        "risk": {"risk_cash": "100"},
        "model_batch": {
            "model": "fixture",
            "max_output_tokens": 128,
            "timeout_seconds": 30,
            "protocol": "ict_xyz_responses_paper_v1",
        },
    }


def approve(candidate):
    return candidate["approval"] | {
        "approved": True,
        "reviewer": "engineering-only fixture",
        "rationale": "No real model or venue is enabled.",
    }


def initial(root):
    store = Releases(root / "playbook-releases.sqlite")
    profile = settings()
    candidate = store.candidate(profile, now=lambda: 1)
    store.publish(approve(candidate), now=lambda: 2)
    return store, profile | {"release": candidate["settings_binding"]}, candidate


def study_fixture(root, candidate, *, missing=False):
    profile = {
        "historical_split": "validation",
        "profile_sha256": fingerprint(candidate),
        "model": "fixture",
        "protocol": "engineering",
        "teaching_sha256": digest(candidate["teaching"]),
        "data_sha256": "b" * 64,
        "replay_manifest_sha256": "c" * 64,
    }
    study = ReplayStudies(root).open(profile)
    at = ny_at(date(2025, 1, 2), 8, 45)
    case = Case(
        episode="engineering-day",
        arm="validation",
        market_basis="cme_history",
        asof=at,
        deadline=at + MINUTE,
        snapshot="a" * 64,
    )
    case_id = study.case_identity(case)
    packet = {"case": case.model_dump(), "cohort": study.cohort}
    with closing(study.connect()) as db, db:
        db.execute(
            "INSERT INTO cases VALUES (?,?,?,?,?)",
            (case_id, case.episode, case.arm, at, canonical(packet)),
        )
        if not missing:
            db.execute(
                "INSERT INTO records VALUES (?, 'attempt', ?)",
                (case_id, canonical({"status": "technical_failure", "eligible_for_review": False})),
            )
            # Deliberately retain a failed first answer. It is coverage, never a profitable trade.
            db.execute(
                "INSERT INTO replay_reports VALUES (?,?)",
                (
                    case.episode,
                    canonical(
                        {
                            "cohort": study.cohort,
                            "episode": case.episode,
                            "data_sha256": profile["data_sha256"],
                            "manifest_sha256": profile["replay_manifest_sha256"],
                            "result": {"paper": []},
                        }
                    ),
                ),
            )
            valid_case = case.model_copy(
                update={"asof": at + 5 * MINUTE, "deadline": at + 6 * MINUTE}
            )
            valid_id = study.case_identity(valid_case)
            db.execute(
                "INSERT INTO cases VALUES (?,?,?,?,?)",
                (
                    valid_id,
                    valid_case.episode,
                    valid_case.arm,
                    valid_case.asof,
                    canonical({"case": valid_case.model_dump(), "cohort": study.cohort}),
                ),
            )
            db.execute(
                "INSERT INTO records VALUES (?, 'attempt', ?)",
                (
                    valid_id,
                    canonical(
                        {
                            "status": "timely_decision",
                            "eligible_for_review": True,
                            "raw": {"mode": "no_trade"},
                        }
                    ),
                ),
            )
            db.execute(
                "INSERT INTO records VALUES (?, 'process', ?)",
                (
                    valid_id,
                    canonical(
                        {
                            "evidence": "supported",
                            "application": "sound",
                            "revision": "not_applicable",
                            "rationale": "Engineering fixture only.",
                        }
                    ),
                ),
            )
            # Minimal frozen engineering panel; not real model/research evidence.
            panel = {
                "cohort": study.cohort,
                "case_ids": [valid_id],
                "roles": ["consistency_2", "consistency_3", "recall"],
            }
            panel_sha = digest(panel)
            db.execute("INSERT INTO diagnostic_plan VALUES (1,?,?)", (panel_sha, canonical(panel)))
            for role in panel["roles"]:
                db.execute(
                    "INSERT INTO diagnostic_calls VALUES (?,?,?,1,'fixture',100,2,?)",
                    (valid_id, role, "fixture", canonical({"status": "valid"})),
                )
            db.execute(
                "INSERT INTO diagnostic_findings VALUES (?,?)",
                (
                    panel_sha,
                    canonical(
                        {
                            "cohort": study.cohort,
                            "diagnostic_sha256": panel_sha,
                            "complete": True,
                            "finalized": True,
                            "blinding_rejected": False,
                            "probe_week_count": 1,
                            "consistency_case_count": 1,
                        }
                    ),
                ),
            )
    return study


def test_release_approval_is_explicit_and_cannot_reinitialize_same_strategy(tmp_path):
    store = Releases(tmp_path / "releases.sqlite")
    profile = settings()
    first = store.candidate(profile, now=lambda: 1)
    assert first["approval"]["approved"] is False
    bound = profile | {"release": first["settings_binding"]}
    with pytest.raises(ValueError, match="approvals"):
        store.require(bound)
    with pytest.raises(ValueError, match="operator approval"):
        store.publish(approve(first) | {"approved": False})
    store.publish(approve(first), now=lambda: 2)
    assert store.require(bound).release_id == first["release_id"]
    assert fingerprint(profile) == fingerprint(bound)
    assert fingerprint(bound) == fingerprint(
        bound | {"model_batch": bound["model_batch"] | {"max_tasks": 12, "starts_ms": 99}}
    )
    with pytest.raises(ValueError, match="approved active"):
        store.require(bound | {"teaching": "changed without approval"})
    another = store.candidate(profile, now=lambda: 3)
    with pytest.raises(ValueError, match="parent"):
        store.publish(approve(another))


def test_hypotheses_stay_isolated_and_publication_requires_candidate_bound_oos(tmp_path):
    store, profile, first = initial(tmp_path)
    changed = profile | {"teaching": "engineering hypothesis revision"}
    incomplete = study_fixture(tmp_path / "missing", changed, missing=True)
    evidence = store.capture(incomplete.path)
    hypothesis = store.enqueue(
        {
            "parent": first["release_id"],
            "title": "fixture hypothesis",
            "observation": "one registered engineering case",
            "proposed_change": "one handbook clarification",
            "falsifier": "frozen validation disagrees",
            "evidence": [evidence],
        }
    )
    with pytest.raises(ValueError, match="unchanged"):
        store.candidate(profile, parent=first["release_id"], hypotheses=[hypothesis])
    with pytest.raises(ValueError):
        store.candidate(
            changed, parent=first["release_id"], hypotheses=[str(i) * 64 for i in range(4)]
        )
    blocked = store.candidate(
        changed,
        parent=first["release_id"],
        hypotheses=[hypothesis],
        evidence=[evidence],
        now=lambda: 3,
    )
    with pytest.raises(ValueError, match="out-of-sample"):
        store.publish(approve(blocked))
    assert store.require(profile).release_id == first["release_id"]
    failures = study_fixture(tmp_path / "failures-only", changed)
    with closing(failures.connect()) as db, db:
        valid_ids = [
            row[0] for row in db.execute("SELECT case_id FROM records WHERE stage='process'")
        ]
        for case_id in valid_ids:
            db.execute("DELETE FROM diagnostic_calls WHERE case_id=?", (case_id,))
            db.execute("DELETE FROM records WHERE case_id=?", (case_id,))
            db.execute("DELETE FROM cases WHERE id=?", (case_id,))
    failure_evidence = store.capture(failures.path)
    all_failed = capture_study(failures.path)
    assert not all_failed["complete"] and all_failed["reviewed_decisions"] == 0
    failed_candidate = store.candidate(
        changed,
        parent=first["release_id"],
        hypotheses=[hypothesis],
        evidence=[failure_evidence],
        now=lambda: 4,
    )
    with pytest.raises(ValueError, match="out-of-sample"):
        store.publish(approve(failed_candidate))
    study = study_fixture(tmp_path / "complete", changed)
    evidence = store.capture(study.path)
    snapshot = capture_study(study.path)
    assert snapshot["complete"] and snapshot["registered_episodes"] == 1
    assert snapshot["attempt_status_counts"]["technical_failure"] == 1
    assert snapshot["reviewed_decisions"] == 1
    candidate = store.candidate(
        changed,
        parent=first["release_id"],
        hypotheses=[hypothesis],
        evidence=[evidence],
        now=lambda: 4,
    )
    with pytest.raises(ValueError, match="out-of-sample"):
        store.publish(approve(candidate), now=lambda: 5)
    assert store.require(profile).release_id == first["release_id"]
    assert "frozen validation disagrees" not in canonical(candidate)


def test_study_export_checks_split_registration_and_keeps_unresolved_cases(tmp_path):
    study = study_fixture(tmp_path, settings(), missing=True)
    snapshot = capture_study(study.path)
    assert not snapshot["complete"] and snapshot["missing_case_ids"]
    with closing(study.connect()) as db, db:
        db.execute("UPDATE cases SET arm='forward'")
    with pytest.raises(ValueError, match="case identity"):
        capture_study(study.path)


@pytest.mark.parametrize(
    "mode",
    [
        "qualified",
        "roll",
        "legacy",
        "manual",
        "wrong_model",
        "missing_process",
        "input_limit",
        "reported_limit",
        "replay_budget_mismatch",
        "changed_primary_report",
        "changed_mechanical_report",
        "changed_random_report",
    ],
)
def test_strategy_publish_requires_same_candidate_with_verified_historical_comparison(
    tmp_path, mode, monkeypatch, capsys
):
    registry, profile, first = initial(tmp_path)
    changed = validation_settings(profile, "revised engineering fixture")
    if mode == "legacy":
        study = study_fixture(tmp_path / "legacy", changed)
        evidence = registry.capture(study.path)
    else:
        study, archive, manifest = validation_fixture(tmp_path, changed, mode)
        if mode in ("input_limit", "reported_limit"):
            key = "max_input_bytes" if mode == "input_limit" else "max_reported_tokens"
            changed["model_batch"][key] = 128
        if mode == "missing_process":
            with closing(study.connect()) as db, db:
                db.execute("DELETE FROM records WHERE stage='process'")
        changed_arm = {
            "changed_primary_report": "primary",
            "changed_mechanical_report": "mechanical_all",
            "changed_random_report": "random_skip",
        }.get(mode)
        if changed_arm:
            table, column = (
                ("replay_reports", "payload")
                if changed_arm == "primary"
                else ("baseline_reports", "body")
            )
            with closing(study.connect()) as db, db:
                stored = json.loads(db.execute(f"SELECT {column} FROM {table}").fetchone()[0])
                result = (
                    stored["result"] if changed_arm == "primary" else stored["results"][changed_arm]
                )
                result["events"][0]["at"] += 1
                db.execute(f"UPDATE {table} SET {column}=?", (canonical(stored),))
        before = study.path.read_bytes()
        if mode == "qualified":
            from pa_agent.ict_bot.playbook.releases import main

            candidate_path, manifest_path = tmp_path / "candidate.json", tmp_path / "manifest.json"
            candidate_path.write_text(canonical(changed), encoding="utf-8")
            manifest_path.write_text(canonical(manifest), encoding="utf-8")
            monkeypatch.setattr(
                "sys.argv",
                [
                    "releases",
                    str(registry.path),
                    "capture-study",
                    str(study.path),
                    "--store",
                    str(archive),
                    "--manifest",
                    str(manifest_path),
                    "--settings",
                    str(candidate_path),
                ],
            )
            main()
            evidence = json.loads(capsys.readouterr().out)["evidence"]
        else:
            evidence = registry.capture(
                study.path, store=archive, manifest=manifest, settings=changed
            )
        assert study.path.read_bytes() == before
        with closing(registry.connect(readonly=True)) as db:
            snapshot = registry._get(db, "evidence", evidence)
        report = snapshot["comparison"]
        if changed_arm:
            assert report["state"] == "incomplete"
            assert f"{changed_arm}:report_not_reproduced" in report["episodes"][0]["issues"]
        if mode in ("roll", "missing_process"):
            reason = "execution_contract_roll" if mode == "roll" else "process_review_missing"
            assert reason in report["episodes"][0]["issues"]
        if mode == "manual":
            assert report["provider_lineage"]["state"] == "incomplete"
        if mode == "wrong_model":
            assert report["state"] == "complete" and not snapshot["candidate_policy_matches"]
        if mode == "replay_budget_mismatch":
            assert report["provider_lineage"]["state"] == "verified"
            assert not snapshot["candidate_policy_matches"]
    hypothesis = registry.enqueue(
        {
            "parent": first["release_id"],
            "title": "fixture hypothesis",
            "observation": "frozen validation sample",
            "proposed_change": "one teaching revision",
            "falsifier": "frozen validation disagrees",
            "evidence": [evidence],
        }
    )
    candidate = registry.candidate(
        changed, parent=first["release_id"], hypotheses=[hypothesis], evidence=[evidence]
    )
    if mode == "qualified":
        registry.publish(approve(candidate))
        assert (
            registry.require(changed | {"release": candidate["settings_binding"]}).release_id
            == candidate["release_id"]
        )
        with pytest.raises(ValueError, match="active"):
            registry.require(profile)
        with pytest.raises(ValueError, match="parent"):
            registry.publish(approve(first))
    else:
        with pytest.raises(ValueError, match="out-of-sample"):
            registry.publish(approve(candidate))
        assert registry.require(profile).release_id == first["release_id"]


def validation_fixture(root, candidate, mode="qualified"):
    from tests.unit.test_ict_forward_comparison import historical

    root.mkdir(parents=True, exist_ok=True)
    study, store, manifest = historical(
        root,
        candidate | {"release": {"fingerprint": fingerprint(candidate)}},
        {
            "manual": "manual",
            "wrong_model": "version_mismatch",
            "replay_budget_mismatch": "replay_budget_mismatch",
        }.get(mode, "zero"),
        validation=True,
        roll=mode == "roll",
    )
    with closing(study.connect()) as db, db:
        identity = db.execute("SELECT id FROM cases").fetchone()[0]
        plan = {
            "cohort": study.cohort,
            "case_ids": [identity],
            "roles": ["consistency_2", "consistency_3", "recall"],
        }
        plan_sha = digest(plan)
        db.execute("INSERT INTO diagnostic_plan VALUES (1,?,?)", (plan_sha, canonical(plan)))
        for role in plan["roles"]:
            db.execute(
                "INSERT INTO diagnostic_calls VALUES (?,?,?,1,'fixture',100,2,?)",
                (identity, role, "fixture", canonical({"status": "valid"})),
            )
        db.execute(
            "INSERT INTO diagnostic_findings VALUES (?,?)",
            (
                plan_sha,
                canonical(
                    {
                        "cohort": study.cohort,
                        "diagnostic_sha256": plan_sha,
                        "complete": True,
                        "finalized": True,
                        "blinding_rejected": False,
                    }
                ),
            ),
        )
    return study, store, manifest


def validation_settings(profile, teaching):
    from pa_agent.ict_bot.playbook.compact import PROTOCOL

    return profile | {
        "teaching": teaching,
        "risk": {"risk_cash": "170", "max_loss_cash": "340"},
        "model_batch": profile["model_batch"]
        | {
            "protocol": PROTOCOL,
            "max_input_bytes": 100000,
            "max_reported_tokens": 1000,
        },
    }


@pytest.mark.parametrize("missing", ["report", "panel"])
def test_completed_calls_do_not_qualify_without_final_diagnostic_finding(tmp_path, missing):
    study = study_fixture(tmp_path, settings())
    with closing(study.connect()) as db, db:
        db.execute("DELETE FROM diagnostic_findings")
        if missing == "panel":
            db.execute("DELETE FROM diagnostic_calls")
            db.execute("DELETE FROM diagnostic_plan")
    report = capture_study(study.path)
    assert not report["complete"]
    assert not report["diagnostics"]["qualified"]


def dependencies(now):
    policy = ExecutionPolicy(
        account="0x" + "a" * 40,
        market=XYZ[0],
        network="testnet",
        max_notional="10000",
        risk_cash="100",
        max_account_age_ms=5000,
    )
    account = AccountView(
        account=policy.account,
        market=policy.market,
        network=policy.network,
        known=now[0],
        complete=True,
        position="0",
        available_margin="10000",
        open_orders=(),
    )
    source = SimpleNamespace(policy=policy, account=account)
    source.read = lambda: SimpleNamespace(account=source.account)
    transport = SimpleNamespace(account=policy.account, network=policy.network)
    return policy, source, transport


def test_generation_switch_rejects_unresolved_intent_and_recovers_original_owner(tmp_path):
    now = [1000]
    policy, source, transport = dependencies(now)
    with ExecutionHost(
        tmp_path,
        policy,
        source,
        transport,
        approved=True,
        now=lambda: now[0],
        version="a" * 64,
        statistics_version="a" * 64,
    ) as host:
        old = host.ledger.path
        with closing(sqlite3.connect(old)) as db, db:
            db.execute("INSERT INTO intents VALUES ('engineering','{}','submitted_unknown')")
    with pytest.raises(ValueError, match="unresolved intent"):
        ExecutionHost(
            tmp_path,
            policy,
            source,
            transport,
            approved=True,
            now=lambda: now[0],
            version="b" * 64,
            statistics_version="b" * 64,
        )
    with ExecutionHost(
        tmp_path, policy, source, transport, approved=True, now=lambda: now[0]
    ) as recovery:
        assert recovery.ledger.path == old and recovery.statistics_version == "a" * 64
        with closing(sqlite3.connect(old)) as db, db:
            db.execute("UPDATE intents SET state='abandoned'")
    with ExecutionHost(
        tmp_path,
        policy,
        source,
        transport,
        approved=True,
        now=lambda: now[0],
        version="b" * 64,
        statistics_version="b" * 64,
    ) as successor:
        assert successor.ledger.path != old and old.is_file()
        assert successor.cashbook_path.name == "b" * 64 + ".sqlite"
    with pytest.raises(ValueError, match="retired"):
        ExecutionHost(
            tmp_path,
            policy,
            source,
            transport,
            approved=True,
            now=lambda: now[0],
            version="a" * 64,
            statistics_version="a" * 64,
        )


def test_generation_handoff_checks_account_freshness_after_polling(tmp_path):
    from pa_agent.ict_bot.playbook.account import AccountSource

    tick = [1000]
    policy, _, transport = dependencies(tick)

    def now():
        tick[0] += 1
        return tick[0]

    def post(_url, payload, _timeout):
        if payload["type"] == "clearinghouseState":
            return {"assetPositions": [], "withdrawable": "10000", "time": now()}
        assert payload["type"] == "frontendOpenOrders"
        now()
        return []

    source = AccountSource(policy, now=now, post=post)
    for version in ("a" * 64, "b" * 64):
        started = tick[0]
        with ExecutionHost(
            tmp_path,
            policy,
            source,
            transport,
            approved=True,
            now=now,
            version=version,
            statistics_version=version,
        ) as host:
            registry = host.ledger.path.parents[2] / "generations.sqlite"
            with closing(sqlite3.connect(registry)) as db:
                row = db.execute("SELECT body FROM transitions ORDER BY seq DESC").fetchone()
            transition = json.loads(row[0])
            assert transition["next"] == version
            assert started < transition["account"]["known"] < transition["known"]


def test_generation_switch_requires_cash_settlement_and_fresh_flat_account(tmp_path):
    from pa_agent.ict_bot.playbook.cashbook import Cashbook, RiskLimits
    from pa_agent.ict_bot.playbook.execution_service import ExecutionService

    now = [1000]
    policy, source, transport = dependencies(now)
    with ExecutionHost(
        tmp_path,
        policy,
        source,
        transport,
        approved=True,
        now=lambda: now[0],
        version="a" * 64,
        statistics_version="a" * 64,
    ) as host:
        old, book = host.ledger.path, host.cashbook_path
        with closing(sqlite3.connect(old)) as db, db:
            db.execute(
                "INSERT INTO intents VALUES ('engineering',?,'terminal')",
                (canonical({"risk_version": "a" * 64}),),
            )
            for kind, value in (
                ("submit_claim", {"at": 10}),
                (
                    "reconcile",
                    {
                        "state": "terminal",
                        "account": {"position": "0", "open_orders": [], "known": 20},
                        "parent": {"filled": "0"},
                    },
                ),
            ):
                db.execute(
                    "INSERT INTO execution_events(intent,kind,body) VALUES ('engineering',?,?)",
                    (kind, canonical(value)),
                )

    def change():
        return ExecutionHost(
            tmp_path,
            policy,
            source,
            transport,
            approved=True,
            now=lambda: now[0],
            version="b" * 64,
            statistics_version="b" * 64,
        )

    with pytest.raises(ValueError, match="settled cashbook"):
        change()
    source.settlement = lambda context: {
        "net_cash": "0",
        "traded": False,
        "closed_at": context["through"],
    }
    with ExecutionHost(
        tmp_path, policy, source, transport, approved=True, now=lambda: now[0]
    ) as recovery:
        service = ExecutionService(
            recovery,
            None,
            SimpleNamespace(policy=policy, risk_limits=RiskLimits(version="b" * 64)),
            None,
            paused=lambda: False,
            now=lambda: now[0],
        )
        with pytest.raises(ValueError, match="cashbook is missing"):
            service.poll()
        assert not book.exists()
        cashbook = Cashbook(book, RiskLimits(version="a" * 64), Decimal(100))
        assert service.poll() == {"state": "flat"}
        assert cashbook.recorded() == {"engineering"}
    source.account = source.account.model_copy(update={"position": Decimal(1)})
    with pytest.raises(ValueError, match="empty account"):
        change()
    source.account = source.account.model_copy(update={"position": Decimal(0), "known": 0})
    now[0] = 10000
    with pytest.raises(ValueError, match="fresh"):
        change()
    source.account = source.account.model_copy(update={"known": now[0] + 1})
    with pytest.raises(ValueError, match="fresh"):
        change()
    source.account = source.account.model_copy(update={"known": now[0]})
    with change() as successor:
        assert successor.cashbook_path != book
        assert cashbook.recorded() == {"engineering"}
        assert not successor.ledger.accounting_contexts()


def test_model_release_retired_during_transport_keeps_first_answer_and_usage(tmp_path):
    from pa_agent.ict_bot.playbook.model import PROTOCOL, ApprovedModel, Batch, runtime_identity
    from pa_agent.ict_bot.playbook.runner import MODEL_CONTRACT, brief
    from pa_agent.ict_bot.research_batch import state_identity
    from pa_agent.ict_bot.research_budget import HISTORY_SHA256
    from pa_agent.ict_bot.wake import WakePolicy, WakeStore

    root = tmp_path / "budget"
    store, profile, first = initial(root)
    WakeStore(root / "observations.sqlite", "engineering", WakePolicy())
    changed = validation_settings(profile, "engineering replacement")
    study, archive, manifest = validation_fixture(tmp_path, changed)
    evidence = store.capture(study.path, store=archive, manifest=manifest, settings=changed)
    hypothesis = store.enqueue(
        {
            "parent": first["release_id"],
            "title": "fixture",
            "observation": "fixture",
            "proposed_change": "one clarification",
            "falsifier": "validation does not support it",
            "evidence": [evidence],
        }
    )
    successor = store.candidate(
        changed, parent=first["release_id"], hypotheses=[hypothesis], evidence=[evidence]
    )
    now = MINUTE + 1
    batch = Batch(
        protocol=PROTOCOL,
        approved_for_execution=True,
        batch_id="engineering",
        state_sha256=state_identity(tmp_path / "paper"),
        budget_root_sha256=state_identity(root),
        profile_sha256=digest(profile),
        runtime_sha256=runtime_identity(),
        history_sha256=HISTORY_SHA256,
        model="fixture",
        starts_ms=now - 1,
        ends_ms=now + MINUTE,
        max_tasks=1,
        max_input_bytes=100000,
        max_output_tokens=128,
        max_reported_tokens=1000,
        timeout_seconds=30,
    )
    frozen = brief([], XYZ, MINUTE, [[0, 10 * MINUTE]], "engineering")
    raw = {
        "snapshot": frozen["snapshot"],
        "mode": "no_trade",
        "thesis": "engineering",
        "refs": [],
        "expires": 5 * MINUTE,
    }
    calls = []

    def send(*_):
        calls.append(True)
        store.publish(approve(successor))
        return {
            "status": "completed",
            "usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(raw)}],
                }
            ],
        }

    model = ApprovedModel(
        batch, tmp_path / "paper", root, profile, "fixture", now=lambda: now, send=send
    )
    packet = {
        "brief": frozen,
        "teaching": profile["teaching"],
        "contract": MODEL_CONTRACT,
        "wake": "opening",
        "deadline": now + MINUTE,
        "version": profile["release"],
    }
    result = model(packet)
    assert result.raw == raw and result.usage["total_tokens"] == 150
    assert result.admission_failure == "release_not_active"
    assert model(packet).failure == "release_not_active" and len(calls) == 1
    with closing(sqlite3.connect(root / "observations.sqlite")) as db:
        persisted = json.loads(db.execute("SELECT result FROM ict_playbook_attempt").fetchone()[0])
        assert persisted["raw"] == raw and persisted["usage"]["total_tokens"] == 150


def test_new_paper_namespace_cannot_hide_previous_generation_unknown_work(tmp_path):
    from pa_agent.ict_bot.playbook.host import Host
    from pa_agent.ict_bot.playbook.supervisor import (
        approved_session_root,
        require_retired_paper_drained,
    )

    root = approved_session_root(tmp_path, "a" * 64)
    root.mkdir(parents=True)
    host = Host(
        root / "session-2026-11-05.sqlite",
        {
            "engine": "scenario_v1",
            "markets": list(XYZ),
            "sessions": [[0, 60 * MINUTE]],
            "flatten": 30 * MINUTE,
            "risk_cash": "100",
            "max_loss_cash": "200",
        },
        opening=15 * MINUTE,
        teaching="engineering",
        max_tasks=1,
    )
    with closing(sqlite3.connect(host.path)) as db, db:
        db.execute("INSERT INTO tasks VALUES ('engineering','engineering','{}','claimed',1,NULL)")
    with pytest.raises(ValueError, match="drain or recovery"):
        require_retired_paper_drained(tmp_path, "b" * 64)
    require_retired_paper_drained(tmp_path, "a" * 64)
    with closing(sqlite3.connect(host.path)) as db, db:
        db.execute("UPDATE tasks SET state='expired'")
    require_retired_paper_drained(tmp_path, "b" * 64)
    assert host.path.is_file()

"""Operator preparation is concrete, reviewable and never grants paid/order permission."""

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from pa_agent.ict_bot.playbook.playbook_market import NY


@pytest.fixture(scope="module")
def assets_fixture(tmp_path_factory):
    from pa_agent.ict_bot.playbook.resources import build_assets

    root = tmp_path_factory.mktemp("assets") / "assets"
    build_assets(root)
    return root


def test_operator_initializes_public_observation_with_unknown_costs_and_no_budget_mutation(
    tmp_path, monkeypatch, assets_fixture
):
    from pa_agent.ict_bot.playbook import operator
    from pa_agent.ict_bot.playbook.resources import load_settings
    from pa_agent.ict_bot.playbook.supervisor import session_settings

    assets = assets_fixture
    budget = tmp_path / "original-budget"
    monkeypatch.setattr(operator, "original_budget_root", lambda: budget)
    path = tmp_path / "operator"
    result = operator.initialize(path, assets, equity="10000", day="2026-11-06")
    assert result["mode"] == "public_observation"
    assert not budget.exists()
    settings = load_settings(path / "profile.json")
    manifest, _ = session_settings(settings, "2026-11-06")
    assert manifest["brief_profile"] == "pricing_sessions_v1" and len(manifest["sessions"]) > 40
    assert manifest["entry_policy"] == "morning_reversal_v2"
    assert datetime.fromtimestamp(manifest["entry_until"] / 1000, NY).strftime("%H:%M") == "11:30"
    assert manifest["economic_policy"] == "issuer_or_nyfed_v1"
    assert settings["model_batch"]["max_input_bytes"] == 1_000_000
    assert settings["cost_policy"] is None
    assert settings["risk"] == {"risk_cash": "50.000", "max_loss_cash": "100.000"}
    assert len(json.loads(settings["teaching"])["application_units"]) == 17
    assert (path / "run-observation.ps1").is_file() and (path / "run-observation.sh").is_file()
    now = int(datetime(2026, 11, 6, 10, tzinfo=NY).timestamp() * 1000)
    before = {
        p.relative_to(path).as_posix(): p.read_bytes() for p in path.rglob("*") if p.is_file()
    }
    report = operator.inspect(path, now=now, environ={})
    assert report["observation_ready"] and not report["model_ready"]
    assert "cost_policy_unverified" in report["blockers"]
    assert "original_budget_store_missing" in report["blockers"]
    assert before == {
        p.relative_to(path).as_posix(): p.read_bytes() for p in path.rglob("*") if p.is_file()
    }
    assert not budget.exists()
    with pytest.raises(ValueError, match="exist"):
        operator.initialize(path, assets, equity="10000", day="2026-11-06")


def test_first_paper_uses_its_two_slots_without_reopening_original_budget(
    tmp_path, monkeypatch, assets_fixture
):
    from contextlib import closing
    from hashlib import sha256

    from pa_agent.ict_bot.playbook import first_paper, operator, supervisor
    from pa_agent.ict_bot.playbook.model import ApprovedModel, Batch
    from pa_agent.ict_bot.playbook.resources import load_settings
    from pa_agent.ict_bot.playbook.runner import digest

    original = tmp_path / "ict-study"
    root = tmp_path / "operator"
    monkeypatch.setattr(operator, "original_budget_root", lambda: original)
    binary = tmp_path / "codex-fixture"
    binary.write_bytes(b"never started")
    home = tmp_path / "ict-codex-home"
    home.mkdir()
    (home / "auth.json").write_text("local marker, no credentials", encoding="utf8")
    day = "2026-11-30"
    now = int(datetime(2026, 11, 30, 8, 45, tzinfo=NY).timestamp() * 1000)
    monkeypatch.setattr(operator, "clock", lambda: now)
    operator.initialize(
        root,
        assets_fixture,
        equity="10000",
        day=day,
        first_paper_only=True,
        transport={
            "kind": "codex_cli_v1",
            "binary": str(binary),
            "binary_sha256": sha256(binary.read_bytes()).hexdigest(),
            "codex_home": str(home),
            "login_method": "chatgpt",
            "output_limit": "reported_only",
        },
    )
    profile_path = root / "profile.json"
    profile = json.loads(profile_path.read_bytes())
    profile["cost_policy"] = {
        "valid_until": now + 4 * 3600000,
        "growth_mode": "enabled",
        "deployer_fee_scale": "1",
        "maker": "0.00003",
        "taker": "0.00009",
        "min_notional": "10",
        "multiplier": "1",
        "max_spread": "5",
        "slippage_points": "1",
        "funding_rate_stress": "0.0001",
        "funding_periods": 2,
        "price_tick": "0.1",
        "max_age_ms": 10000,
        "max_mark_oracle_bps": "50",
    }
    profile_path.write_text(json.dumps(profile), encoding="utf8")
    prepared = operator.prepare_paper(root, now=now)
    settings = load_settings(Path(prepared["profile"]))
    budget = first_paper.budget_for(original, settings)
    assert not (budget / "observations.sqlite").exists()
    assert supervisor.session_settings(settings, "2026-12-01") is None
    batch_path, approval_path = (Path(prepared[key]) for key in ("batch", "approval"))
    batch = Batch.model_validate_json(batch_path.read_bytes())
    assert not batch.approved_for_execution and batch.max_tasks == 2
    with pytest.raises(ValueError, match="batch approval"):
        operator.approve_paper(root)
    batch = batch.model_copy(update={"approved_for_execution": True})
    batch_path.write_text(batch.model_dump_json(), encoding="utf8")
    approval = json.loads(approval_path.read_bytes()) | {
        "approved": True,
        "reviewer": "engineering fixture",
        "rationale": "fixture-only grant",
    }
    approval_path.write_text(json.dumps(approval), encoding="utf8")
    operator.approve_paper(root)
    check = operator.inspect(root, now=now, environ={})
    assert check["model_calls_ready"] and check["budget"] == {
        "remaining": 2,
        "pending": 0,
        "original_remaining": None,
        "original_pending": None,
    }
    preopen = now - 15 * 60000
    checks = operator.inspect(root, now=preopen, environ={})
    assert checks["preopen_ready"] and not checks["model_calls_ready"]
    assert not operator.inspect(root, now=preopen - 24 * 3600000, environ={})["preopen_ready"]
    assert not operator.inspect(root, now=batch.ends_ms, environ={})["preopen_ready"]
    marker = home / "auth.json"
    marker.unlink()
    assert not operator.inspect(root, now=preopen, environ={})["preopen_ready"]
    marker.write_text("local marker, no credentials", encoding="utf8")

    calls = []

    def capture_host_start(state, settings, cost, batch_path, *, once):
        calls.append((state, settings[first_paper.DAY], batch_path, once))

    with monkeypatch.context() as early:
        early.setattr(operator, "clock", lambda: preopen)
        early.setattr(supervisor, "run_approved", capture_host_start)
        early.setattr("sys.argv", ["operator", "run-paper", str(root), "--once"])
        operator.main()
    assert calls == [(root / "paper", day, batch_path, True)]

    state = root / "paper"
    model = ApprovedModel(batch, state, budget, settings, None, now=lambda: now)
    packet = {"version": settings["release"], "brief": {"asof": now}, "deadline": now + 60000}
    assert model._claim("review", packet | {"wake": "review:level"})[1] == (
        "first_paper_task_outside_grant"
    )
    opening = packet | {"wake": "opening"}
    warmed = ApprovedModel(batch, state, budget, settings, None, now=lambda: preopen)
    early_packet = opening | {"brief": {"asof": preopen}}
    assert warmed._claim(digest(early_packet), early_packet)[1] == "batch_or_task_outside_window"
    assert model._claim(digest(opening), opening)[1] is None
    again = ApprovedModel(batch, state, budget, settings, None, now=lambda: now)
    assert again._claim("another", opening)[1] == "prior_model_attempt_unresolved"
    check = operator.inspect(root, now=now, environ={})
    assert not check["model_ready"] and check["budget"]["remaining"] == 1
    with closing(again.connect()) as db, db:
        db.execute("UPDATE ict_playbook_attempt SET result='{}', finished=?", (now + 1,))
    assert again._claim("another", opening)[1] == "first_paper_slot_spent"
    confirmation = packet | {
        "wake": "confirm:trigger",
        "confirmation_event": "trigger",
        "confirmation": {},
        "confirmation_policy": "trigger_snapshot_v1",
    }
    assert again._claim(digest(confirmation), confirmation)[1] is None
    assert not (original / "observations.sqlite").exists()
    with pytest.raises(ValueError, match="cannot be renewed"):
        operator.next_batch(root, day=day, batch_id="another", now=now)
    with pytest.raises(ValueError, match="cannot authorize exchange"):
        operator.prepare_execution(
            root, account="", signer="", network="testnet", asset=110000, max_notional="1", now=now
        )


@pytest.mark.parametrize(
    ("case", "blocker"),
    [
        ("invalid_file", "original_budget_store_unreadable"),
        ("rollback_journal", "original_budget_live_owner_requires_reconciliation"),
        ("changed_during_read", "original_budget_live_owner_requires_reconciliation"),
    ],
)
def test_budget_doctor_refuses_unusable_backups_read_only(
    tmp_path, monkeypatch, assets_fixture, case, blocker
):
    import sqlite3
    from contextlib import closing

    from pa_agent.ict_bot.playbook import operator
    from pa_agent.ict_bot.wake import WakePolicy, WakeStore

    root = tmp_path / "operator"
    budget = tmp_path / "original-budget"
    monkeypatch.setattr(operator, "original_budget_root", lambda: budget)
    operator.initialize(root, assets_fixture, equity="10000", day="2026-11-06")
    database = budget / "observations.sqlite"
    WakeStore(database, "engineering backup", WakePolicy())
    journal = budget / "observations.sqlite-journal"
    if case == "invalid_file":
        database.write_bytes(b"not a sqlite database")
    elif case == "changed_during_read":
        from pa_agent.ict_bot import research_budget

        original = research_budget.verify_installed_history

        def inspect_then_write(db, history):
            original(db, history)
            # Simulate another owner changing SQLite immediately after the initial
            # probe. No sidecar need remain by the time the read completes.
            with closing(sqlite3.connect(database)) as writer, writer:
                writer.execute("PRAGMA user_version=33")

        monkeypatch.setattr(research_budget, "verify_installed_history", inspect_then_write)

    def assert_unknown():
        before = {path.name: path.read_bytes() for path in budget.iterdir() if path.is_file()}
        report = operator.inspect(root, now=1793977200000, environ={})
        assert report["observation_ready"] and not report["model_ready"]
        assert blocker in report["blockers"]
        assert report["budget"] == {"remaining": None, "pending": None}
        after = {path.name: path.read_bytes() for path in budget.iterdir() if path.is_file()}
        if case != "changed_during_read":
            assert before == after
        else:
            assert set(before) == set(after)

    if case == "rollback_journal":
        with closing(sqlite3.connect(database)) as writer:
            assert writer.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("PRAGMA user_version=33")
            assert journal.exists()
            assert_unknown()
            writer.rollback()
        assert not journal.exists()
        report = operator.inspect(root, now=1793977200000, environ={})
        assert report["budget"] == {"remaining": 13, "pending": 0}
    else:
        assert_unknown()


def test_operator_uses_an_explicit_cross_year_schedule(tmp_path, assets_fixture):
    from pa_agent.ict_bot.playbook import operator
    from pa_agent.ict_bot.playbook.calendar import observed_xyz_calendar
    from pa_agent.ict_bot.playbook.supervisor import session_settings

    calendar = observed_xyz_calendar(2026)
    day = "2027-01-04"
    # A local fixture proves import and isolation. It never supplies an official 2027 calendar.
    row = calendar["days"]["2026-12-28"]
    offset = 7 * 24 * 60 * 60 * 1000
    calendar["days"][day] = {
        "opening": row["opening"] + offset,
        "flatten": row["flatten"] + offset,
        "sessions": [[a + offset, b + offset] for a, b in row["sessions"]],
    }
    source = tmp_path / "fixture-calendar.json"
    source.write_text(json.dumps(calendar), encoding="utf-8")
    root = tmp_path / "operator"
    operator.initialize(root, assets_fixture, equity="10000", day=day, calendar_path=source)
    settings = json.loads((root / "profile.json").read_bytes())
    manifest, _ = session_settings(settings, day)
    assert manifest["flatten"] == row["flatten"] + offset
    assert session_settings(settings, "2027-01-05") is None


def test_prepare_paper_freezes_assets_costs_release_and_bounded_unapproved_batch(
    tmp_path, monkeypatch, assets_fixture
):
    from pa_agent.ict_bot.playbook import operator
    from pa_agent.ict_bot.playbook.model import Batch
    from pa_agent.ict_bot.playbook.resources import load_settings

    assets = assets_fixture
    budget = tmp_path / "original-budget"
    monkeypatch.setattr(operator, "original_budget_root", lambda: budget)
    path = tmp_path / "operator"
    operator.initialize(path, assets, equity="10000", day="2026-11-06")
    with pytest.raises(ValueError, match="cost"):
        operator.prepare_paper(path, now=1)
    now = int(datetime(2026, 11, 6, 10, tzinfo=NY).timestamp() * 1000)
    # Explicit engineering policy; never inferred from an account or zero-filled.
    cost = {
        "valid_until": now + 3600000,
        "growth_mode": "enabled",
        "deployer_fee_scale": "1",
        "maker": "0.00003",
        "taker": "0.00009",
        "min_notional": "10",
        "multiplier": "1",
        "max_spread": "5",
        "slippage_points": "1",
        "funding_rate_stress": "0.0001",
        "funding_periods": 8,
        "price_tick": "0.1",
        "max_age_ms": 10000,
        "max_mark_oracle_bps": "50",
    }
    profile = json.loads((path / "profile.json").read_bytes())
    profile["cost_policy"] = cost
    (path / "profile.json").write_text(json.dumps(profile), encoding="utf8")
    # An existing original store is required, rather than silently making a new ceiling.
    with pytest.raises(ValueError, match=r"original.*budget"):
        operator.prepare_paper(path, now=now)
    from pa_agent.ict_bot.wake import WakePolicy, WakeStore

    WakeStore(budget / "observations.sqlite", "fixture", WakePolicy())
    write_new = operator.write_new

    def before_batch(destination, value):
        if destination.name == "batch.json":
            raise OSError("fixture interrupted preparation")
        return write_new(destination, value)

    monkeypatch.setattr(operator, "write_new", before_batch)
    with pytest.raises(OSError, match="interrupted preparation"):
        operator.prepare_paper(path, now=now)
    original_candidate = (path / "release-candidate.json").read_bytes()
    assert not (path / "prepared.json").exists()
    monkeypatch.setattr(operator, "write_new", write_new)
    prepared = operator.prepare_paper(path, now=now + 1000)
    assert (path / "release-candidate.json").read_bytes() == original_candidate
    assert prepared["model_enabled"] is False and prepared["exchange_enabled"] is False
    bound = load_settings(Path(prepared["profile"]))
    batch = Batch.model_validate_json(Path(prepared["batch"]).read_bytes())
    assert not batch.approved_for_execution and batch.max_tasks == 3
    assert batch.max_reported_tokens == 800000
    assert bound["retrospective_max_daily_tokens"] == 1600000
    assert batch.reasoning_effort == "xhigh" and batch.ends_ms > batch.starts_ms == now
    assert datetime.fromtimestamp(batch.ends_ms / 1000, NY).hour == 17
    assert bound["retrospective_policy"] == "ny_1615_v1"
    assert bound["cost_policy"] == cost
    assert bound["cost_model"] == "expected_p035_v1"
    # The caller may keep a relative asset reference in the original profile.
    # A nested future batch must resolve it against the original directory.
    import os

    relative = json.loads(Path(prepared["profile"]).read_bytes())
    relative["assets"]["root"] = os.path.relpath(assets, path)
    Path(prepared["profile"]).write_text(json.dumps(relative), encoding="utf8")
    with operator.Releases(budget / "playbook-releases.sqlite", create=False).connect(
        readonly=True
    ) as db:
        assert db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 1
    report = operator.inspect(
        path, now=now, environ={"ICT_PLAYBOOK_OPENAI_API_KEY": "private-not-printed"}
    )
    assert "private-not-printed" not in json.dumps(report)
    assert "batch_not_approved" in report["blockers"] and "release_not_active" in report["blockers"]
    assert not report["model_ready"]
    assert prepared == operator.prepare_paper(path, now=now)
    # Local engineering approval of this fixture never starts a provider or venue.
    approval = json.loads(Path(prepared["approval"]).read_bytes()) | {
        "approved": True,
        "reviewer": "fixture",
        "rationale": "offline acceptance",
    }
    Path(prepared["approval"]).write_text(json.dumps(approval), encoding="utf8")
    with pytest.raises(ValueError, match="batch approval"):
        operator.approve_paper(path)
    Path(prepared["batch"]).write_text(
        batch.model_copy(update={"approved_for_execution": True}).model_dump_json(), encoding="utf8"
    )
    assert operator.approve_paper(path)["model_enabled"] is False
    assert operator.inspect(path, now=now, environ={"ICT_PLAYBOOK_OPENAI_API_KEY": "fixture"})[
        "model_ready"
    ]
    approved_file = Path(prepared["batch"])
    accepted_batch_bytes = approved_file.read_bytes()
    changed_batch = Batch.model_validate_json(accepted_batch_bytes).model_copy(
        update={"reasoning_effort": "high"}
    )
    approved_file.write_text(changed_batch.model_dump_json(), encoding="utf8")
    report = operator.inspect(path, now=now, environ={"ICT_PLAYBOOK_OPENAI_API_KEY": "fixture"})
    assert not report["model_ready"] and "batch_model_settings_differ" in report["blockers"]
    with pytest.raises(ValueError, match="batch model settings"):
        operator.approve_paper(path)
    with pytest.raises(ValueError, match="original bindings"):
        operator.next_batch(path, day="2026-11-06", batch_id="wrong-model", now=now)
    approved_file.write_bytes(accepted_batch_bytes)

    approval_file = Path(prepared["approval"])
    approval_bytes = approval_file.read_bytes()
    approval_file.write_text(json.dumps(approval | {"release_id": "a" * 64}), encoding="utf8")
    with pytest.raises(ValueError, match="approval refers to another release"):
        operator.approve_paper(path)
    approval_file.write_bytes(approval_bytes)
    execution = operator.prepare_execution(
        path,
        account="0x" + "a" * 40,
        signer="0x" + "b" * 40,
        network="testnet",
        asset=110000,
        max_notional="1000",
        reviews=True,
        now=now,
    )
    from pa_agent.ict_bot.playbook.execution_service import Approval

    actual = Approval.model_validate_json(Path(execution["approval"]).read_bytes())
    assert not actual.approved_for_exchange and actual.management_reviews
    assert actual.entry_until == cost["valid_until"] < batch.ends_ms
    assert actual.policy.risk_cash == Decimal(50)
    assert actual.policy.cost_model == bound["cost_model"]
    assert actual.risk_limits.version == bound["release"]["statistics_version"]
    original_batch = Path(prepared["batch"]).read_bytes()
    monkeypatch.setattr(operator, "write_new", before_batch)
    with pytest.raises(OSError, match="interrupted preparation"):
        operator.next_batch(path, day="2026-11-06", batch_id="fixture-next", now=now + 60000)
    monkeypatch.setattr(operator, "write_new", write_new)
    renewed = operator.next_batch(path, day="2026-11-06", batch_id="fixture-next", now=now + 61000)
    renewed_batch = Batch.model_validate_json(Path(renewed["batch"]).read_bytes())
    renewed_profile = load_settings(Path(renewed["profile"]))
    assert not renewed_batch.approved_for_execution and renewed_batch.starts_ms == now + 60000
    assert (
        renewed_batch.state_sha256 == batch.state_sha256
        and renewed_batch.budget_root_sha256 == batch.budget_root_sha256
    )
    assert renewed_profile["release"] == bound["release"]
    assert Path(prepared["batch"]).read_bytes() == original_batch
    assert renewed == operator.next_batch(
        path, day="2026-11-06", batch_id="fixture-next", now=now + 62000
    )
    source_profile = Path(prepared["profile"])
    original_profile = source_profile.read_bytes()
    altered_profile = json.loads(original_profile)
    altered_profile["model_batch"]["max_tasks"] = 2
    source_profile.write_text(json.dumps(altered_profile), encoding="utf8")
    with pytest.raises(ValueError, match="original bindings"):
        operator.next_batch(path, day="2026-11-06", batch_id="altered-source", now=now + 63000)
    assert not (path / "batches" / "altered-source").exists()
    source_profile.write_bytes(original_profile)
    # The normal startup command must reach owner-locked recovery even when the
    # earlier fee window expired. It cannot resend the unknown review.
    from contextlib import closing
    from datetime import date

    from pa_agent.ict_bot.playbook import supervisor
    from pa_agent.ict_bot.playbook.forward_review import review_usage, review_window
    from pa_agent.ict_bot.playbook.model import ApprovedModel
    from pa_agent.ict_bot.playbook.runner import digest

    approved_batch = Batch.model_validate_json(Path(prepared["batch"]).read_bytes())
    due, _ = review_window(date(2026, 11, 6).isoformat())
    state = Path(report["state"])
    owner = ApprovedModel(approved_batch, state, budget, bound, "fixture", now=lambda: due)
    review_packet = {
        "version": bound["release"],
        "deadline": approved_batch.ends_ms,
        "brief": {"asof": now},
    }
    pending = digest({"fixture": "interrupted retrospective"})
    assert owner._claim(pending, review_packet, review_limit=1000)[1] is None
    monkeypatch.setattr(operator, "clock", lambda: due)
    monkeypatch.setenv("ICT_PLAYBOOK_OPENAI_API_KEY", "fixture")
    before = operator.inspect(path, now=due)
    assert "playbook_retrospective_outcome_unresolved" in before["blockers"]
    assert "cost_policy_expired" not in before["blockers"]
    called = []
    monkeypatch.setattr(
        supervisor, "run_approved", lambda *args, **kwargs: called.append((args, kwargs))
    )
    monkeypatch.setattr("sys.argv", ["ict-operator", "run-paper", str(path), "--once"])
    operator.main()
    assert len(called) == 1 and called[0][1]["once"]
    with closing(owner.connect()) as db:
        sealed = json.loads(
            db.execute(
                "SELECT result FROM ict_playbook_attempt WHERE task=?", (pending,)
            ).fetchone()[0]
        )
        assert sealed["failure"] == "interrupted_retrospective_outcome_unknown"
        assert review_usage(db, "2026-11-06") == 1000
    with closing(owner.connect()) as db, db:
        db.execute(
            "UPDATE ict_playbook_batch SET stop_reason=? WHERE id=?",
            ("provider_transport_or_format_failure", approved_batch.batch_id),
        )
    assert owner.entry_gate() == "batch_stopped"
    stopped = operator.inspect(path, now=due)
    assert stopped["model_ready"] and not stopped["model_calls_ready"]
    assert stopped["batch_state"] == {"state": "stopped", "remaining_tasks": 2}
    operator.main()
    assert len(called) == 2
    with closing(owner.connect()) as db, db:
        db.execute("UPDATE ict_research_carryover SET payload=json_set(payload,'$.aliases','[]')")
    original_store = budget / "observations.sqlite"
    original_bytes = original_store.read_bytes()
    damaged = operator.inspect(path, now=due)
    assert not damaged["model_ready"] and damaged["budget"]["remaining"] is None
    assert "original_research_history_inconsistent" in damaged["blockers"]
    assert original_store.read_bytes() == original_bytes


def test_operator_unknown_year_or_nonpositive_equity_creates_no_partial_profile(tmp_path):
    from pa_agent.ict_bot.playbook.operator import initialize

    for equity, day in (("0", "2026-11-06"), ("10000", "2028-01-03")):
        target = tmp_path / ("year" if day.startswith("2028") else "equity")
        with pytest.raises(ValueError):
            initialize(target, Path("unavailable-assets"), equity=equity, day=day)
        assert not target.exists()


def test_public_observation_entrypoint_accepts_unknown_costs_and_never_invents_fee_inputs(
    tmp_path, monkeypatch
):
    from pa_agent.ict_bot.playbook import supervisor

    profile = tmp_path / "profile.json"
    profile.write_text(
        json.dumps({"teaching": "engineering", "cost_policy": None}), encoding="utf8"
    )
    captured = []
    monkeypatch.setattr(
        supervisor, "run_public", lambda *args, **kwargs: captured.append((args, kwargs))
    )
    monkeypatch.setattr("sys.argv", ["supervisor", str(tmp_path / "paper"), str(profile), "--once"])
    supervisor.main()
    assert len(captured) == 1 and captured[0][0][2] is None
    assert captured[0][1]["once"]

"""Preregistered forward policy comparisons use recorded Paper sources only."""

import json
from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.model import ApprovedModel
from pa_agent.ict_bot.playbook.playbook_market import MINUTE, XYZ
from tests.unit.test_ict_forward_retrospective import prepared_session


@pytest.mark.parametrize(
    "mode",
    [
        "zero",
        "missing",
        "closed",
        "version_mismatch",
        "window_mismatch",
        "manual",
        "halt",
        "outage",
        "limits_mismatch",
        "multi_round",
        "afternoon",
    ],
)
def test_forward_controls_preserve_verified_zero_and_unknown(tmp_path, mode, monkeypatch, capsys):
    from pa_agent.ict_bot.playbook.forward_comparison import forward_comparison, register_panel

    day = "2026-11-04"
    panel = []

    def register(state, settings, budget, opening):
        panel.append(
            register_panel(state, settings, budget, (day,), seed="s" * 32, now=opening - 1)
        )

    host, task, packet, _, bars, opening, due, batch, paper, budget, settings = prepared_session(
        tmp_path, before_opening=register, with_london=True, with_afternoon=mode == "afternoon"
    )
    now = [opening + 2]

    def send(request, _timeout, _key):
        content = request["input"]
        if isinstance(content, list):
            content = content[0]["content"]
        current_brief = json.loads(content)["brief"]
        raw = {
            "snapshot": current_brief["snapshot"],
            "mode": "no_trade",
            "thesis": "Fixture",
            "refs": [],
            "expires": current_brief["asof"] + 15 * MINUTE,
        }
        if mode in ("closed", "outage"):
            from pa_agent.ict_bot.playbook.compact import FrozenCatalogue

            anchor = packet["brief"]["markets"][XYZ[0]]["frames"]["15"][-1]["id"]
            alias = FrozenCatalogue(packet["brief"]).aliases[anchor]
            raw |= {
                "mode": "approved",
                "direction": "long",
                "grade": "A",
                "entry": "101",
                "stop": "80",
                "targets": [{"price": "120", "fraction": "1"}],
                "structure_ref": alias,
                "refs": [alias],
            }
        return {
            "status": "completed",
            "usage": {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(raw)}],
                }
            ],
        }

    model = ApprovedModel(batch, paper, budget, settings, "fixture", now=lambda: now[0], send=send)
    decision = model(packet)
    assert decision.raw and not decision.admission_failure
    host.receive(task, delivered=now[0] + 1, raw=decision.raw)
    if mode == "afternoon":
        at = host.manifest["afternoon_replan"]
        host.ingest([bar for bar in bars if bar.known <= at], None, now=at)
        host.step(at)
        afternoon_task, afternoon_packet = host.claim(now=at + 1)
        now[0] = at + 2
        answer = model(afternoon_packet)
        assert answer.raw and not answer.failure
        host.receive(afternoon_task, delivered=now[0] + 1, raw=answer.raw)
    if mode == "halt":
        host.observe_entry_gate("release_not_active", now=opening + MINUTE)
    if mode == "outage":
        from dataclasses import replace

        early, interrupted, recovered = (opening + n * MINUTE for n in (2, 7, 8))
        host.ingest([bar for bar in bars if bar.known <= early], None, now=early)
        host.step(early)
        paused = host.step(interrupted)
        assert any(event["event"] == "path_outage" for event in paused["events"])
        bars = [
            replace(bar, known=max(bar.known, recovered)) if bar.known > early else bar
            for bar in bars
        ]
    now[0] = due
    if mode == "missing":
        bars = [
            bar for bar in bars if not (bar.market == XYZ[1] and bar.start == opening + 10 * MINUTE)
        ]
    host.ingest(bars, None, now=due)
    host.step(due)
    originals = {path: path.read_bytes() for path in (host.path, model.path, panel[0]["path"])}
    result = forward_comparison(paper, settings, budget, now=due)
    assert originals == {path: path.read_bytes() for path in originals}
    assert result["registered_episodes"] == 1
    if mode in ("missing", "halt"):
        assert result["state"] == "incomplete" and result["paired"] is None
        reason = {
            "missing": "minute_coverage_incomplete",
            "halt": "release_authority_unavailable",
        }[mode]
        assert reason in result["episodes"][0]["issues"]
    elif mode in ("closed", "outage"):
        assert result["state"] == "complete" and result["random_selected_count"] == 1
        closed = result["paired"]["arms"]["primary"]["grades"]["A"]
        assert closed["count"] == 1 and closed["mean_net_r"] > 0
        assert closed["mean_estimated_entry_cost_r"] > 0
        if mode == "outage":
            assert result["episodes"][0]["observed_path_outages"] > 0
            assert not result["episodes"][0]["arms"]["primary"]["issues"]
    else:
        assert result["state"] == "complete"
        assert result["paired"]["arms"]["primary"]["zero_fill_episodes"] == 1
        assert result["paired"]["arms"]["primary"]["mean_net_base_r_per_episode"] == 0
        assert result["random_selected_count"] == 0
    if mode in (
        "closed",
        "version_mismatch",
        "window_mismatch",
        "manual",
        "limits_mismatch",
        "multi_round",
        "afternoon",
    ):
        from pa_agent.ict_bot.playbook.forward_comparison import cross_comparison

        study, store, manifest = historical(tmp_path, settings, mode)
        saved = study.path.read_bytes()
        cross = cross_comparison(study, store, manifest, paper, settings, budget, now=due)
        assert study.path.read_bytes() == saved
        if mode in ("version_mismatch", "window_mismatch", "limits_mismatch"):
            assert cross["state"] == "incomparable" and cross["historical_minus_forward"] is None
            reason = {
                "version_mismatch": "frozen_strategy_or_model_differs",
                "window_mismatch": "preregistered_opportunity_schedule_differs",
                "limits_mismatch": "approved_model_request_limits_differ",
            }[mode]
            assert reason in cross["issues"]
        elif mode == "manual":
            assert cross["state"] == "incomplete" and cross["historical_minus_forward"] is None
            assert cross["historical"]["state"] == "complete"
            assert "historical_provider_lineage_unavailable" in cross["issues"]
        elif mode == "multi_round":
            assert cross["state"] == "complete"
            assert cross["historical"]["provider_lineage"]["state"] == "verified"
        elif mode == "afternoon":
            assert cross["state"] == "complete"
            assert cross["historical"]["primary_case_count"] == 1
            assert (
                cross["historical"]["episodes"][0]["afternoon_replan"]["state"] == "timely_decision"
            )
        else:
            assert cross["state"] == "complete"
            differences = cross["historical_minus_forward"]
            assert differences["primary_minus_random_skip_mean_base_r"] < 0
            assert differences["primary_grades"]["A"]["forward_count"] == 1
            assert differences["primary_grades"]["A"]["mean_net_r"] is None
            _assert_cli(tmp_path, study, store, manifest, settings, budget, monkeypatch, capsys)


def _assert_cli(root, study, store, manifest, settings, budget, monkeypatch, capsys):
    from types import SimpleNamespace

    from pa_agent.config import paths
    from pa_agent.ict_bot.playbook import operator, research_cli
    from pa_agent.ict_bot.playbook.runner import canonical
    from pa_agent.ict_bot.research_batch import state_identity

    (root / "operator.json").write_text(
        canonical(
            {
                "protocol": "ict_playbook_operator_v1",
                "state": "paper",
                "budget_root_sha256": state_identity(budget),
            }
        ),
        encoding="utf-8",
    )
    (root / "bound-profile.json").write_text(canonical(settings), encoding="utf-8")
    profile = root / "historical-profile.json"
    profile.write_text(canonical(study.profile), encoding="utf-8")
    manifest_path = root / "historical-manifest.json"
    manifest_path.write_text(canonical(manifest), encoding="utf-8")
    monkeypatch.setattr(operator, "original_budget_root", lambda: budget)
    monkeypatch.setattr(
        paths,
        "resolve_runtime_paths",
        lambda: SimpleNamespace(runtime_status_path=study.path.parent.parent / "status.json"),
    )
    monkeypatch.setattr("sys.argv", ["operator", "comparison-forward", str(root)])
    operator.main()
    assert json.loads(capsys.readouterr().out)["state"] == "complete"
    monkeypatch.setattr(
        "sys.argv",
        [
            "research_cli",
            "historical",
            str(profile),
            "compare-forward",
            str(store),
            str(manifest_path),
            str(root),
        ],
    )
    research_cli.main()
    result = json.loads(capsys.readouterr().out)
    assert result["state"] == "complete"
    assert Decimal(result["historical_minus_forward"]["primary_minus_random_skip_mean_base_r"]) < 0


def historical(tmp_path, settings, mode, *, validation=False, roll=False):
    import hashlib

    from pa_agent.ict_bot.playbook.baselines import Baselines
    from pa_agent.ict_bot.playbook.model import runtime_identity
    from pa_agent.ict_bot.playbook.replay_model import ReplayBatch, ReplayModel
    from pa_agent.ict_bot.playbook.replay_source import ReplaySource, read_replay_store
    from pa_agent.ict_bot.playbook.research import Assessment, ReplayStudies, Teaching
    from pa_agent.ict_bot.playbook.runner import digest, save_bars
    from pa_agent.ict_bot.research_batch import state_identity
    from tests.unit.test_ict_scenarios import diagnostic_inputs

    root = tmp_path / "historical"
    root.mkdir()
    diagnostic_inputs(
        root, complete_path=True, with_london=True, afternoon_replan=mode == "afternoon"
    )
    store = root / "cme.sqlite"
    manifest = json.loads((root / "manifest.json").read_bytes())
    if validation:
        from dataclasses import replace
        from datetime import date

        from pa_agent.ict_bot.playbook.playbook_market import ny_at

        delta = ny_at(date(2025, 1, 8), 0) - ny_at(date(2023, 1, 4), 0)
        _, bars = read_replay_store(store, latest=manifest["days"]["episode"]["until"])
        store = root / "validation.sqlite"
        cutoff = manifest["days"]["episode"]["decisions"][0][0]
        save_bars(
            store,
            (
                replace(
                    bar,
                    start=bar.start + delta,
                    end=bar.end + delta,
                    known=bar.known + delta,
                    contract="ESM5"
                    if roll and bar.market == "CME:ES" and bar.start >= cutoff
                    else bar.contract,
                )
                for bar in bars
            ),
        )
        manifest["sessions"] = [[a + delta, b + delta] for a, b in manifest["sessions"]]
        spec = manifest["days"]["episode"]
        spec["session"] = [a + delta for a in spec["session"]]
        spec["decisions"] = [[a + delta, b + delta] for a, b in spec["decisions"]]
        for key in ("flatten", "until"):
            spec[key] += delta
        for quote in spec["quotes"]:
            quote["known"] += delta
            quote["expires"] += delta
    slot = manifest["days"]["episode"]
    asof = slot["decisions"][0][0]
    if mode != "window_mismatch":
        slot["decisions"][0][1] = asof + 2 * MINUTE
    slot["flatten"] = slot["decisions"][0][0] + 55 * MINUTE
    text = settings["teaching"]
    teaching = Teaching(text, hashlib.sha256(text.encode()).hexdigest())
    registry = ReplayStudies(root / "ict-playbook-replay")
    study = registry.open(
        {
            "historical_split": "validation" if validation else "development",
            "model": (
                "other_fixture" if mode == "version_mismatch" else settings["model_batch"]["model"]
            ),
            "protocol": settings["model_batch"]["protocol"],
            "teaching_sha256": teaching.sha256,
            "profile_sha256": settings["release"]["fingerprint"],
            "data_sha256": read_replay_store(store)[0],
            "replay_manifest_sha256": digest(manifest),
        }
    )
    source = ReplaySource(study, store, manifest, "episode")
    (identity,) = source.register(teaching)
    controls = Baselines(study)
    controls.register([identity], seed="r" * 32)
    brief = study.packet(identity)["brief"]
    raw = {
        "snapshot": brief["snapshot"],
        "mode": "no_trade",
        "thesis": "Historical fixture",
        "refs": [],
        "expires": brief["asof"] + 15 * MINUTE,
    }
    if mode == "manual":
        study.record_attempt(identity, delivered=asof + 1, raw=raw)
    else:
        wall = asof + 366 * 86_400_000
        batch = ReplayBatch(
            batch_id="managed",
            approved_for_execution=True,
            cohort=study.cohort,
            root_sha256=state_identity(registry.root),
            runtime_sha256=runtime_identity(),
            model=study.profile["model"],
            case_ids=(identity,),
            starts_ms=wall - 1,
            ends_ms=wall + MINUTE,
            max_daily_calls=2 if mode == "afternoon" else 1,
            max_daily_tokens=3000 if mode == "afternoon" else 1000,
            max_input_bytes=200000 if mode == "replay_budget_mismatch" else 100000,
            max_output_tokens=256 if mode == "limits_mismatch" else 128,
            max_reported_tokens=1000,
            timeout_seconds=30,
        )

        calls = []

        def send(_request, _timeout, _key):
            calls.append(_request)
            if mode == "multi_round" and len(calls) == 1:
                from pa_agent.ict_bot.playbook.compact import FrozenCatalogue

                snapshot = brief["snapshot"]
                market = next(iter(brief["markets"]))
                fact = brief["markets"][market]["frames"]["15"][-1]["id"]
                alias = FrozenCatalogue(brief).aliases[fact]
                return {
                    "status": "completed",
                    "usage": {"input_tokens": 20, "output_tokens": 80, "total_tokens": 100},
                    "output": [
                        {
                            "type": "function_call",
                            "call_id": "read-original-facts",
                            "name": "read_facts",
                            "arguments": json.dumps(
                                {
                                    "snapshot": snapshot,
                                    "market": market,
                                    "ids": [alias],
                                }
                            ),
                        }
                    ],
                }
            return {
                "status": "completed",
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 80 if mode == "multi_round" else 10,
                    "total_tokens": 180 if mode == "multi_round" else 110,
                },
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": json.dumps(raw)}],
                    }
                ],
            }

        ticks = iter((0, 1_000_000))
        model = ReplayModel(
            study, registry.root, batch, now=lambda: wall, monotonic=lambda: next(ticks), send=send
        )
        assert model.run_next("fixture")["state"] == "timely_decision"
    study.review(
        identity,
        Assessment(
            evidence="supported",
            application="sound",
            revision="not_applicable",
            rationale="Fixture",
        ),
    )
    if mode == "afternoon":
        ready = source.next_management(teaching)
        assert ready["state"] == "replan_ready"
        afternoon = ready["case_id"]
        view = study.packet(afternoon)
        raw.update(snapshot=view["brief"]["snapshot"], expires=view["brief"]["asof"] + 15 * MINUTE)
        clocks = iter((0, 1_000_000))
        later = ReplayModel(
            study,
            registry.root,
            batch.model_copy(update={"batch_id": "afternoon", "case_ids": (afternoon,)}),
            now=lambda: wall,
            monotonic=lambda: next(clocks),
            send=send,
        )
        assert later.run_next("fixture")["state"] == "timely_decision"
        study.review(
            afternoon,
            Assessment(
                evidence="supported",
                application="sound",
                revision="not_applicable",
                rationale="Fixture",
            ),
        )
    source.run()
    controls.run(source)
    return study, store, manifest


def test_late_registration_cannot_backfill_a_control_panel(tmp_path):
    from pa_agent.ict_bot.playbook.forward_comparison import register_panel

    _, _, _, _, _, opening, _, _, paper, budget, settings = prepared_session(tmp_path)
    with pytest.raises(ValueError, match="before its first opening"):
        register_panel(paper, settings, budget, ("2026-11-04",), seed="s" * 32, now=opening)


def test_unknown_calendar_day_cannot_be_treated_as_closed():
    from pa_agent.ict_bot.playbook.forward_comparison import _schedule

    days = ("2026-11-04", "2026-11-06")
    with pytest.raises(ValueError, match="missing a civil date"):
        _schedule({"calendar": {"days": dict.fromkeys(days)}}, days)

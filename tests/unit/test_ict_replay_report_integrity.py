"""Historical comparison must reproduce sealed results without changing evidence."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from decimal import Decimal

import pytest

from pa_agent.ict_bot.playbook.baselines import Baselines
from pa_agent.ict_bot.playbook.replay_comparison import comparison
from pa_agent.ict_bot.playbook.replay_source import (
    DAY,
    ReplayArchive,
    ReplaySource,
    read_replay_store,
)
from pa_agent.ict_bot.playbook.research import Assessment, ReplayStudies, Teaching
from pa_agent.ict_bot.playbook.runner import canonical, digest, save_bars
from tests.unit.test_ict_scenarios import diagnostic_inputs


def test_replay_model_batch_reads_one_archive_and_keeps_one_episode(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    from pa_agent.ict_bot.playbook import replay_source, research_cli

    study, _, _, _, _, _, _ = diagnostic_inputs(tmp_path, with_london=True, complete_path=True)
    store = tmp_path / "cme.sqlite"
    profile, batch, manifest = (
        tmp_path / name for name in ("profile.json", "batch.json", "manifest.json")
    )
    profile.write_text(json.dumps(study.profile), encoding="utf-8")
    batch.write_text("{}", encoding="utf-8")
    scans, archives, constructed = [], [], []
    original_read = replay_source.read_replay_store

    def track_scan(path, **options):
        scans.append(path)
        return original_read(path, **options)

    def source(_study, archive, _manifest, episode):
        constructed.append(episode)
        archives.append(archive)
        if isinstance(archive, ReplayArchive):
            assert archive.read()[0] == study.profile["data_sha256"]
        else:
            track_scan(archive)
        return SimpleNamespace(episode=episode)

    def model(_study, _root, _batch, *, recovery_only, sources):
        assert not recovery_only
        schedule = iter(("first", "first", "second", "first"))

        def next_step(_credential):
            episode = next(schedule, None)
            if episode is None:
                return {"state": "complete"}
            assert sources(episode).episode == episode
            return {"state": "timely_decision"}

        return SimpleNamespace(preflight=lambda: {"state": "verified"}, run_next=next_step)

    monkeypatch.setattr(replay_source, "read_replay_store", track_scan)
    monkeypatch.setattr(research_cli, "ReplaySource", source)
    monkeypatch.setattr(research_cli, "ReplayModel", model)
    monkeypatch.setattr(
        research_cli, "ReplayBatch", SimpleNamespace(model_validate=lambda value: value)
    )
    monkeypatch.setattr(
        research_cli,
        "ReplayStudies",
        lambda *_a, **_kw: SimpleNamespace(open=lambda *_a, **_kw: study),
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "research",
            "historical",
            str(profile),
            "replay-model",
            str(batch),
            "--execute",
            "--all",
            "--store",
            str(store),
            "--manifest",
            str(manifest),
        ],
    )
    before = store.read_bytes()
    research_cli.main()
    assert json.loads(capsys.readouterr().out)["attempts"][-1] == {"state": "complete"}
    assert scans == [store] and constructed == ["first", "second", "first"]
    assert all(archive is archives[0] for archive in archives) and archives[0].db is None
    assert store.read_bytes() == before


@pytest.mark.parametrize("damaged", [False, True])
def test_replay_fingerprints_preflight_checks_paths_before_registering(
    tmp_path, monkeypatch, capsys, damaged
):
    from pa_agent.ict_bot.playbook import research_cli
    from pa_agent.ict_bot.playbook.playbook_market import MINUTE

    _, _, fixture_source, _, _, _, _ = diagnostic_inputs(
        tmp_path, with_london=True, complete_path=True
    )
    manifest_path = tmp_path / "manifest.json"
    store = tmp_path / "preflight.sqlite"
    start = fixture_source.cutoffs[0][0]
    bars = fixture_source.bars
    if damaged:
        bars = [
            replace(bar, contract="NQ-roll-boundary")
            if bar.market == "CME:NQ" and bar.start == start - MINUTE
            else bar
            for bar in bars
            if not (bar.market == "CME:ES" and bar.start == start + MINUTE)
        ]
    save_bars(store, bars)
    before = {path.name for path in tmp_path.iterdir()}
    monkeypatch.setenv("PA_AGENT_HOME", str(tmp_path / "uncreated-runtime"))
    monkeypatch.setattr(
        "sys.argv",
        [
            "research",
            "historical",
            str(tmp_path / "uncreated-profile.json"),
            "replay-fingerprints",
            str(store),
            str(manifest_path),
            "--check-paths",
        ],
    )
    if damaged:
        with pytest.raises(SystemExit) as exc:
            research_cli.main()
        assert exc.value.code == 2
    else:
        research_cli.main()
    report = json.loads(capsys.readouterr().out)
    assert report["data_sha256"] == read_replay_store(store)[0]
    assert report["replay_manifest_sha256"] == digest(json.loads(manifest_path.read_bytes()))
    assert {path.name for path in tmp_path.iterdir()} == before
    (episode,) = report["execution_paths"]["episodes"]
    if damaged:
        assert report["execution_paths"]["state"] == "incomplete"
        assert episode["issues"] == ["minute_coverage_incomplete", "execution_contract_roll"]
        es = episode["minute_coverage"]["CME:ES"]
        assert es["expected"] == es["known_by_report"] + 1
    else:
        assert report["execution_paths"]["state"] == "complete" and episode["issues"] == []


@pytest.mark.parametrize("arm", ["primary", "mechanical_all", "random_skip"])
def test_comparison_recomputes_each_original_arm_before_accepting_metrics(tmp_path, arm):
    study, _, source, case_id, _, _, raw = diagnostic_inputs(
        tmp_path, with_london=True, complete_path=True
    )
    controls = Baselines(study)
    controls.register([case_id])
    study.record_attempt(case_id, delivered=source.cutoffs[0][0] + 1, raw=raw)
    study.review(
        case_id,
        Assessment(
            evidence="supported",
            application="sound",
            revision="not_applicable",
            rationale="fixture",
        ),
    )
    source.run()
    controls.run(source)
    store = tmp_path / "cme.sqlite"
    manifest = json.loads((tmp_path / "manifest.json").read_bytes())
    assert comparison(study, store, manifest)["state"] == "complete"
    table, column = (
        ("replay_reports", "payload") if arm == "primary" else ("baseline_reports", "body")
    )
    with closing(study.connect()) as db, db:
        stored = json.loads(db.execute(f"SELECT {column} FROM {table}").fetchone()[0])
        report = stored["result"] if arm == "primary" else stored["results"][arm]
        # Inject an altered result into this test-owned evidence. Identity,
        # source hashes and original judgments remain unchanged.
        report["events"][0]["at"] += 1
        db.execute(f"UPDATE {table} SET {column}=?", (canonical(stored),))
    before = study.path.read_bytes()
    result = comparison(study, store, manifest)
    assert study.path.read_bytes() == before
    assert result["state"] == "incomplete" and result["paired"] is None
    assert f"{arm}:report_not_reproduced" in result["episodes"][0]["issues"]


def test_reproduction_keeps_each_arm_history_and_rejects_changed_prior_cash(tmp_path, monkeypatch):
    import pa_agent.ict_bot.playbook.replay_source as replay_module

    original, _, source, case_id, _, _, _ = diagnostic_inputs(
        tmp_path, with_london=True, complete_path=True
    )
    store = tmp_path / "cme.sqlite"
    save_bars(
        store,
        [
            replace(bar, start=bar.start + DAY, end=bar.end + DAY, known=bar.known + DAY)
            for bar in source.bars
        ],
    )
    manifest = json.loads((tmp_path / "manifest.json").read_bytes())
    first = manifest["days"]["episode"]
    manifest["days"]["second"] = first | {
        "session": [value + DAY for value in first["session"]],
        "flatten": first["flatten"] + DAY,
        "until": first["until"] + DAY,
        "quotes": [
            quote | {"known": quote["known"] + DAY, "expires": quote["expires"] + DAY}
            for quote in first["quotes"]
        ],
        "decisions": [[value + DAY for value in row] for row in first["decisions"]],
    }
    manifest["sessions"].append(manifest["days"]["second"]["session"])
    study = ReplayStudies(tmp_path / "paired_registry").open(
        original.profile
        | {"data_sha256": read_replay_store(store)[0], "replay_manifest_sha256": digest(manifest)}
    )
    teaching = Teaching(original.packet(case_id)["teaching"], study.profile["teaching_sha256"])
    sources = [ReplaySource(study, store, manifest, episode) for episode in manifest["days"]]
    identities = [item.register(teaching)[0] for item in sources]
    controls = Baselines(study)
    controls.register(identities, seed="reproduction-fixed-control-seed-at-least-32-bytes")
    assessment = Assessment(
        evidence="supported", application="sound", revision="not_applicable", rationale="fixture"
    )
    for index, (item, identity) in enumerate(zip(sources, identities, strict=True)):
        frozen = study.packet(identity)["brief"]
        raw = {
            "snapshot": frozen["snapshot"],
            "mode": "no_trade",
            "thesis": "fixture",
            "refs": [],
            "expires": frozen["asof"] + 600000,
        }
        if index == 0:
            blind = item.config["blind"]
            scale, offset = (
                Decimal(blind[key]["CME:NQ"]) for key in ("price_scales", "price_offsets")
            )
            anchor = frozen["markets"]["CME:NQ"]["frames"]["15"][-1]["id"]
            raw |= {
                "mode": "approved",
                "direction": "long",
                "grade": "A",
                "entry": str(101 * scale + offset),
                "stop": str(80 * scale + offset),
                "targets": [{"price": str(120 * scale + offset), "fraction": "1"}],
                "structure_ref": anchor,
                "refs": [anchor],
            }
        study.record_attempt(identity, delivered=item.cutoffs[0][0] + 1, raw=raw)
        study.review(identity, assessment)
    for item in sources:
        item.run()
        controls.run(item)
    original_reader = replay_module.read_replay_store
    source_scans = []

    def read(path, **kwargs):
        if not isinstance(path, ReplayArchive):
            source_scans.append(path)
        return original_reader(path, **kwargs)

    monkeypatch.setattr(replay_module, "read_replay_store", read)
    before = study.path.read_bytes()
    qualified = comparison(study, store, manifest)
    assert qualified["state"] == "complete"
    assert study.path.read_bytes() == before
    assert len(source_scans) == 1
    assert all(
        set(row["report_reproduction"].values()) == {"verified"} for row in qualified["episodes"]
    )
    with closing(study.connect()) as db, db:
        stored = json.loads(
            db.execute("SELECT payload FROM replay_reports WHERE episode='episode'").fetchone()[0]
        )
        closed = stored["result"]["paper"][0]
        assert closed["status"] == "closed"
        closed["modeled_net_cash"] = str(Decimal(closed["modeled_net_cash"]) + 1000)
        db.execute(
            "UPDATE replay_reports SET payload=? WHERE episode='episode'", (canonical(stored),)
        )
    result = comparison(study, store, manifest)
    assert result["state"] == "incomplete" and result["paired"] is None
    assert "primary:report_not_reproduced" in result["episodes"][0]["issues"]
    assert "primary:risk_history_unverified" in result["episodes"][1]["issues"]
    assert result["episodes"][1]["report_reproduction"]["mechanical_all"] == "verified"
    assert result["episodes"][1]["report_reproduction"]["random_skip"] == "verified"


def test_verified_archive_keeps_one_source_snapshot_and_closes_on_error(tmp_path):
    _, _, source, _, _, _, _ = diagnostic_inputs(tmp_path, complete_path=True)
    store = tmp_path / "cme.sqlite"
    fingerprint, bars = read_replay_store(store, earliest=0, latest=source.config["until"])
    archive = ReplayArchive(store, fingerprint)
    with pytest.raises(RuntimeError, match="fixture"), archive:
        # This test-owned source changes after the original read snapshot.
        with closing(sqlite3.connect(store)) as db, db:
            db.execute("DELETE FROM bars")
        assert read_replay_store(archive, earliest=0, latest=source.config["until"]) == (
            fingerprint,
            bars,
        )
        raise RuntimeError("fixture")
    assert archive.db is None
    with pytest.raises(ValueError, match="not open"):
        archive.read()
    with pytest.raises(ValueError, match="differs"), ReplayArchive(store, fingerprint):
        pytest.fail("a changed source cannot reuse its prior hash")

"""The historical route cannot launch new real calls or consume new budgets."""

from pathlib import Path

import pytest

from pa_agent.ict_bot import evaluation, runtime, service


def test_legacy_cli_rejects_real_launch_before_reading_assets(tmp_path, capsys):
    with pytest.raises(SystemExit) as error:
        service.main(["--windows", str(tmp_path / "absent.json"), "--run-model"])
    assert error.value.code == 2
    assert "retired" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_legacy_runner_rejects_real_launch_before_opening_job(tmp_path):
    with pytest.raises(ValueError, match="retired"):
        runtime.run_codex({}, runtime.RunnerConfig(tmp_path / "home", tmp_path / "runs"))
    assert list(tmp_path.iterdir()) == []


def test_legacy_host_rejects_real_owner_before_creating_state(tmp_path):
    root = tmp_path / "state"
    with pytest.raises(ValueError, match="retired"):
        service.StudyHost(
            root, runner_config=runtime.RunnerConfig(tmp_path / "home", root / "runs")
        )
    assert not root.exists()


def test_retrospective_diagnostic_rejects_before_reading_assets_or_allocating_attempt(tmp_path):
    with pytest.raises(ValueError, match="retired"):
        evaluation.diagnose(
            {},
            tmp_path / "diagnostics",
            object(),
            catalog_path=tmp_path / "missing-catalog.json",
            source_root=tmp_path / "missing-sources",
        )
    assert list(tmp_path.iterdir()) == []


def test_retrospective_cli_rejects_before_opening_input(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.argv",
        [
            "evaluation",
            "--input",
            str(tmp_path / "missing-input.json"),
            "--root",
            str(tmp_path / "diagnostics"),
            "--codex-home",
            str(tmp_path / "home"),
        ],
    )
    with pytest.raises(SystemExit) as error:
        evaluation.main()
    assert error.value.code == 2
    assert "retired" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_recovery_only_cli_does_not_freeze_new_observations(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    windows = tmp_path / "windows.json"
    windows.write_text(json.dumps({"required_windows": {}}), encoding="utf-8")
    calls = []

    class Source:
        def collect_path(self):
            return []

        def disconnect(self):
            calls.append("disconnect")

    class Host:
        def __init__(self, root, **kwargs):
            assert kwargs["runner_config"] is None

        def advance_path(self, path):
            calls.append("protect")

        def reconcile(self):
            calls.append("recover")

        def step(self, value):
            pytest.fail("recovery must not freeze or reserve new opportunities")

        def publish(self, paths):
            calls.append("publish")

        def close(self):
            calls.append("close")

    monkeypatch.setattr(service, "StudyHost", Host)
    monkeypatch.setattr(service, "OkxStudySource", Source)
    monkeypatch.setattr(
        service, "signal", SimpleNamespace(signal=lambda *_: None, SIGINT=2, SIGTERM=15)
    )
    monkeypatch.setattr(
        service,
        "resolve_runtime_paths",
        lambda: SimpleNamespace(runtime_status_path=Path("unused.json")),
    )
    service.main(
        [
            "--windows",
            str(windows),
            "--state-root",
            str(tmp_path / "state"),
            "--recover-only",
            "--once",
        ]
    )
    assert calls == ["protect", "recover", "publish", "close", "disconnect"]

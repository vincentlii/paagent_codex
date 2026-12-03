from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from pa_agent.config.settings import Settings


def test_vps_example_enables_only_the_fixed_xau_analysis_scope_without_secrets() -> None:
    root = Path(__file__).resolve().parents[2]
    raw = json.loads((root / "config" / "settings.vps.example.json").read_text("utf-8"))
    settings = Settings.model_validate(raw)

    assert settings.provider.api_key == ""
    assert settings.provider.model == "deepseek-v4-flash"
    assert settings.monitoring.enabled is True
    assert settings.monitoring.max_concurrency == 1
    assert settings.monitoring.max_data_concurrency == 1
    assert settings.monitoring.run_on_startup is False
    assert settings.prompt.vpa_mode == "shadow"
    assert settings.prompt.vpa_enabled is True
    assert settings.general.higher_timeframe_enabled is True
    assert settings.general.higher_timeframe_override == "4h"
    assert settings.general.higher_timeframe_bar_count == 60
    assert settings.paper_trading.enabled is True
    assert [
        (asset.source, asset.exchange, asset.symbol, asset.timeframe)
        for asset in settings.monitoring.assets
        if asset.enabled
    ] == [("binance_usdm", "BINANCE", "XAUUSDT", "1h")]


def test_codex_joint_example_is_explicit_and_does_not_require_direct_key() -> None:
    root = Path(__file__).resolve().parents[2]
    raw = json.loads(
        (root / "config" / "settings.vps.codex-joint.example.json").read_text("utf-8")
    )
    settings = Settings.model_validate(raw)

    assert settings.analysis_pipeline is not None
    assert settings.analysis_pipeline.pipeline == "pa_vpa_joint"
    assert settings.provider.api_key == ""
    assert settings.monitoring.analysis_timeout_seconds == 900
    assert settings.general.higher_timeframe_enabled is True
    assert settings.prompt.vpa_enabled is True
    assert settings.paper_trading.enabled is True
    assert [(asset.source, asset.symbol, asset.timeframe) for asset in settings.monitoring.assets] == [
        ("binance_usdm", "XAUUSDT", "1h")
    ]
    override = (root / "deploy" / "systemd" / "pa-agent-codex-only.conf").read_text("utf-8")
    assert "LoadCredential=\n" in override
    codex_env = (
        root / "deploy" / "systemd" / "pa-agent-codex-joint.env.example"
    ).read_text("utf-8")
    assert "PA_AGENT_CODEX_MODEL=gpt-6-luna" in codex_env
    assert "PA_AGENT_CODEX_REASONING=xhigh" in codex_env
    backup_service = (
        root / "deploy" / "systemd" / "pa-agent-backup.service"
    ).read_text("utf-8")
    assert "SupplementaryGroups=pa-agent-codex-spool" in backup_service
    assert "/var/lib/pa-agent-codex/jobs" in backup_service
    assert "/var/lib/pa-agent-codex/results/.accepted" in backup_service
    assert "ReadWritePaths=/var/backups/pa-agent /var/lib/pa-agent/records/audit /var/lib/pa-agent/trade_records" in backup_service


def test_vps_environment_and_systemd_assets_are_headless_and_non_live() -> None:
    root = Path(__file__).resolve().parents[2]
    environment = (root / "environment-vps.yml").read_text("utf-8")
    service = (root / "deploy" / "systemd" / "pa-agent.service").read_text("utf-8")
    dashboard_service = (
        root / "deploy" / "systemd" / "pa-agent-dashboard.service"
    ).read_text("utf-8")
    codex_service = (
        root / "deploy" / "systemd" / "pa-agent-codex-worker.service"
    ).read_text("utf-8")
    installer = (root / "deploy" / "install_vps.sh").read_text("utf-8")
    ci = (root / ".github" / "workflows" / "ci.yml").read_text("utf-8")
    attributes = (root / ".gitattributes").read_text("utf-8")

    assert "name: pa-agent" in environment
    assert "- python=3.11" in environment
    assert "uv==0.11.19" in environment
    assert "ExecStartPre=" in service and "--check" in service
    assert "ExecStart=" in service and "pa-agent-headless" in service
    assert "--probe-data" not in service
    assert "LoadCredential=pa_agent_api_key:" in service
    assert "pa-agent-dashboard" in dashboard_service
    assert "--host 127.0.0.1" in dashboard_service
    assert "LoadCredential=pa_agent_dashboard_token:" in dashboard_service
    assert "pa_agent_api_key" not in dashboard_service
    assert "User=pa-agent-dashboard" in dashboard_service
    assert "PA_AGENT_OPERATION_DIR=/var/lib/pa-agent-control" in dashboard_service
    assert "ReadWritePaths=/var/lib/pa-agent-control/control" in dashboard_service
    assert "ReadOnlyPaths=/var/lib/pa-agent-control/status" in dashboard_service
    assert "ReadWritePaths=/var/lib/pa-agent\n" not in dashboard_service
    assert "NoNewPrivileges=true" in dashboard_service
    assert "ReadOnlyPaths=/opt/pa-agent" in service
    assert "ProtectKernelTunables=true" in service
    assert "PrivateDevices=true" in service
    assert "CapabilityBoundingSet=" in service
    assert "systemctl enable" not in installer
    assert '"$ENV_UV" export' in installer
    assert "--frozen" in installer
    assert "--require-hashes" in installer
    assert '--editable "$APP_DIR"' not in installer
    assert 'PACKAGE_SOURCE=$APP_DIR' in installer
    assert '  "$PACKAGE_SOURCE"\n' in installer
    assert "cd /\n" in installer
    assert 'trap \'rm -f "$LOCK_REQUIREMENTS"\' EXIT' in installer
    assert "YOUR_API_KEY" not in installer
    assert "pa-agent-dashboard.service" in installer
    assert "CONTROL_GROUP=pa-agent-control" in installer
    assert "/var/lib/pa-agent-control/status" in installer
    assert "/var/lib/pa-agent-control/control" in installer
    assert "RuntimeControlStore" in installer
    assert 'set_desired_state("paused", actor="installer")' in installer
    assert "CODEX_USER=pa-agent-codex" in installer
    assert "/var/lib/pa-agent-codex/home" in installer
    assert "User=pa-agent-codex" in codex_service
    assert "LoadCredential=" not in codex_service
    assert "EnvironmentFile=-/etc/pa-agent/pa-agent-codex-secret.env" in codex_service
    assert "ReadOnlyPaths=/opt/pa-agent" in codex_service
    assert "ReadOnlyPaths=/opt/pa-agent /opt/miniconda3/envs/pa-agent /var/lib/pa-agent-codex/jobs" in codex_service
    assert "/var/lib/pa-agent\n" not in codex_service
    assert "pa-agent-codex-worker.service" in installer
    assert "pa-agent-codex-secret.env.example" in installer
    assert '"$CONFIG_DIR/pa-agent-codex-secret.env"' in installer
    assert "pa_agent.agent_runtime.runtime_audit" in installer
    assert '--source-assets "$APP_DIR/pa_agent/agent_runtime/assets"' in installer
    assert 'chmod -R go-w "$APP_DIR"' in installer
    assert 'chmod 0755 "$APP_DIR"' in installer
    assert '-m 2750 /var/lib/pa-agent-control' in installer
    assert 'cd "$APP_DIR"' in installer
    assert "${APP_DIR:-" not in installer
    assert "${STATE_DIR:-" not in installer
    assert "Validate frozen VPS profile" in ci
    assert "uv export --frozen --extra vps --no-dev --no-emit-project" in ci
    assert "uv pip check" in ci
    assert "python -m pip check" not in ci
    assert "*.sh text eol=lf" in attributes


def test_vps_environment_keeps_codex_disabled_until_explicit_authentication() -> None:
    root = Path(__file__).resolve().parents[2]
    environment = (
        root / "deploy" / "systemd" / "pa-agent-codex.env.example"
    ).read_text("utf-8")

    assert "PA_AGENT_CODEX_ENABLED=0" in environment
    assert "PA_AGENT_CODEX_MODEL=" in environment
    assert "PA_AGENT_CODEX_BINARY=/usr/local/bin/codex" in environment
    assert "PA_AGENT_CODEX_STATE_DIR=/var/lib/pa-agent-codex" in environment
    assert "PA_AGENT_CODEX_MAX_WORKERS=3" in environment
    joint = (root / "deploy/systemd/pa-agent-codex-joint.env.example").read_text("utf-8")
    assert "PA_AGENT_CODEX_MAX_WORKERS=3" in joint


def test_vps_provider_environment_matches_the_default_dashboard_profile() -> None:
    root = Path(__file__).resolve().parents[2]
    environment = (
        root / "deploy" / "systemd" / "pa-agent.env.example"
    ).read_text("utf-8")

    assert "PA_AGENT_MODEL=deepseek-v4-flash" in environment


def test_codex_worker_has_bounded_task_capacity_for_three_analyses() -> None:
    root = Path(__file__).resolve().parents[2]
    service = (root / "deploy/systemd/pa-agent-codex-worker.service").read_text("utf-8")
    fields = dict(
        line.split("=", 1)
        for line in service.splitlines()
        if "=" in line and not line.startswith("#")
    )
    # Tasks include threads: three CLI/MCP stacks need room beyond one 64-task budget.
    assert 3 * 64 + 16 <= int(fields["TasksMax"]) <= 256
    assert fields["MemoryMax"] == "2G"
    assert fields["CPUQuota"] == "300%"


def test_installer_rejects_active_services_before_mutating_the_release() -> None:
    root = Path(__file__).resolve().parents[2]
    installer = (root / "deploy" / "install_vps.sh").read_text("utf-8")

    guard = installer.index('systemctl show --property=ActiveState --value "$service"')
    for service in (
        "pa-agent.service",
        "pa-agent-codex-worker.service",
        "pa-agent-dashboard.service",
        "pa-agent-demo-worker.service",
        "pa-agent-backup.service",
        "pa-agent-demo-backup.service",
        "pa-agent-backup.timer",
    ):
        assert service in installer[:guard]
    assert guard < installer.index('cd "$APP_DIR"')
    assert guard < installer.index('"$CONDA_EXE" env update')
    assert 'Stop PA Agent units before installing' in installer


def _installer_preflight(tmp_path, *, state="inactive", unit="pa-agent-demo-worker.service", arguments=()):
    bash = shutil.which("bash")
    if bash is None and os.name == "nt" and shutil.which("git"):
        candidate = Path(shutil.which("git")).resolve().parents[1] / "bin/bash.exe"
        if candidate.is_file():
            bash = str(candidate)
    if bash is None:
        pytest.skip("Bash is required for the installer boundary test")
    source = (Path(__file__).resolve().parents[2] / "deploy/install_vps.sh").read_text("utf-8")
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "pyproject.toml").touch()
    preflight = source.split('cd "$APP_DIR"', 1)[0]
    install = source[source.index("LOCK_REQUIREMENTS=$(mktemp)"):source.index('cd /\n')]
    code = "\n".join([
        "id() { printf '0\\n'; }",
        'systemctl() { if [[ "${!#}" = "$CHECK_UNIT" ]]; then',
        '    if [[ $CHECK_STATE = "query_error" ]]; then return 1; fi',
        '    printf "%s\\n" "$CHECK_STATE"; [[ $1 = "show" || $CHECK_STATE = "active" ]];',
        '  else printf "inactive\\n"; [[ $1 = "show" ]]; fi; }',
        'record_uv() { printf "uv:%s\\n" "$@"; }',
        preflight.replace("APP_DIR=/opt/pa-agent", f"APP_DIR={shlex.quote(source_dir.as_posix())}")
                 .replace("CONDA_EXE=/opt/miniconda3/bin/conda", "CONDA_EXE=$(command -v bash)")
                 .replace("ENV_UV=/opt/miniconda3/envs/pa-agent/bin/uv", "ENV_UV=record_uv"),
        'cd "$APP_DIR"',
        install,
    ])
    return subprocess.run([bash, "-c", code, "installer-test", *arguments], capture_output=True,
                          text=True, timeout=20, env={**os.environ, "CHECK_STATE": state, "CHECK_UNIT": unit})


@pytest.mark.parametrize("state,unit", [
    ("active", "pa-agent.service"),
    ("deactivating", "pa-agent-demo-worker.service"),
    ("activating", "pa-agent-codex-worker.service"),
    ("active", "pa-agent-backup.timer"),
    ("", "pa-agent-demo-backup.service"),
    ("query_error", "pa-agent-demo-worker.service"),
])
def test_installer_stops_before_packaging_if_a_unit_is_busy_or_unknown(tmp_path, state, unit):
    result = _installer_preflight(tmp_path, state=state, unit=unit)
    assert result.returncode == 2
    assert unit in result.stderr
    assert "uv:" not in result.stdout


@pytest.mark.parametrize("valid", [True, False])
def test_installer_uses_only_the_verified_candidate_wheel_when_requested(tmp_path, valid):
    wheel = tmp_path / "candidate assets" / "pa_agent-0.1.0-py3-none-any.whl"
    wheel.parent.mkdir()
    wheel.write_bytes(b"synthetic wheel content")
    expected = hashlib.sha256(wheel.read_bytes()).hexdigest() if valid else "0" * 64
    result = _installer_preflight(tmp_path, arguments=("--wheel", wheel.as_posix(), expected))
    if valid:
        assert result.returncode == 0, result.stderr
        assert any(line.startswith("uv:") and line.endswith(f"/candidate assets/{wheel.name}")
                   for line in result.stdout.splitlines())
        assert "uv:--reinstall-package\nuv:pa-agent\n" in result.stdout
    else:
        assert result.returncode == 2
        assert "SHA-256" in result.stderr
        assert "uv:" not in result.stdout


def test_installer_keeps_the_default_source_install(tmp_path):
    result = _installer_preflight(tmp_path)
    assert result.returncode == 0, result.stderr
    assert f"uv:{(tmp_path / 'source').as_posix()}" in result.stdout
    assert "uv:--reinstall-package\nuv:pa-agent\n" in result.stdout

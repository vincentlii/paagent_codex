import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from pa_agent.operations.codex_egress import read_allowed_domains


@pytest.mark.parametrize("host", [
    ".openai.com", "*.openai.com", "auth.openai.com:443", "https://chatgpt.com",
    "127.0.0.1", "169.254.169.254", "[::1]", "::1", "chatgpt.com/secret",
    "0177.0.0.1", "0x7f.0.0.1", "127.1", "0x7f.0x0.0x0.0x1",
    "AUTH.OPENAI.COM", "auth.openai.com.", "-auth.openai.com", "auth..openai.com",
    "auth.openai.com # extra", "auth.openai.com\tallow", "localhost",
    "a"*64 + ".com", "éxample.com",
])
def test_allowlist_cannot_expand_to_wildcards_ip_or_configuration_syntax(tmp_path, host):
    path = tmp_path / "domains"
    path.write_text(host, encoding="utf-8")
    with pytest.raises((ValueError, UnicodeError)):
        read_allowed_domains(path)


def test_allowlist_accepts_only_bounded_unique_exact_hosts(tmp_path):
    path = tmp_path / "domains"
    path.write_text("# model and refresh\nchatgpt.com\nauth.openai.com\n", encoding="ascii")
    assert read_allowed_domains(path) == ("chatgpt.com", "auth.openai.com")
    for content in ("", "# comment\n", "chatgpt.com\nchatgpt.com\n",
                    "\n".join(f"host{i}.example" for i in range(129)), "#"*16385):
        path.write_text(content, encoding="ascii")
        with pytest.raises(ValueError):
            read_allowed_domains(path)


def test_cli_invalid_policy_does_not_disclose_input_and_creates_no_state(tmp_path):
    path = tmp_path / "domains"
    path.write_text("PRIVATE-SECRET https://example.com/?token=SECRET", encoding="ascii")
    environment = {**os.environ, "PA_AGENT_HOME": str(tmp_path / "state")}
    result = subprocess.run([sys.executable, "-m", "pa_agent.operations.codex_egress",
                             "--domains", str(path)], env=environment,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 2 and not result.stdout
    assert "PRIVATE" not in result.stderr and "SECRET" not in result.stderr
    assert not (tmp_path / "state").exists()
    path.write_text("chatgpt.com\n", encoding="ascii")
    result = subprocess.run([sys.executable, "-m", "pa_agent.operations.codex_egress",
                             "--domains", str(path)], env=environment,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0
    assert json.loads(result.stdout) == {"protocol": "codex_egress_v1", "exact_host_count": 1}
    assert not (tmp_path / "state").exists()


def test_windows_git_archive_keeps_nftables_rules_lf(tmp_path):
    import io
    import zipfile

    git = shutil.which("git")
    if git is None:
        pytest.skip("Git is required to verify source archive conversion")
    root = Path(__file__).resolve().parents[2]
    (tmp_path / ".gitattributes").write_bytes((root / ".gitattributes").read_bytes())
    rules = (root / "deploy/egress/codex.nft").read_bytes().replace(b"\r\n", b"\n")
    (tmp_path / "codex.nft").write_bytes(rules)
    environment = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    command = [git, "-c", "core.autocrlf=true", "-C", str(tmp_path)]
    subprocess.run(command + ["init", "--quiet"], env=environment, check=True, capture_output=True)
    subprocess.run(command + ["add", ".gitattributes", "codex.nft"], env=environment,
                   check=True, capture_output=True)
    tree = subprocess.check_output(command + ["write-tree"], env=environment, text=True).strip()
    archive = subprocess.check_output(command + ["archive", "--format=zip", tree], env=environment)
    with zipfile.ZipFile(io.BytesIO(archive)) as contents:
        assert contents.read("codex.nft") == rules


def test_deployed_policy_requires_proxy_and_scopes_direct_denial_to_analysis_user():
    root = Path(__file__).resolve().parents[2]
    proxy = (root / "deploy/egress/squid.conf").read_text("utf-8")
    rules = [line for line in (root / "deploy/egress/codex.nft").read_text("utf-8").splitlines()
             if line and not line.startswith("#")]
    assert rules[0] == "add table inet pa_agent_codex_egress"
    assert rules[1] == "flush table inet pa_agent_codex_egress"
    assert len(rules) == 5
    assert 'meta skuid "pa-agent-codex" ip daddr 127.0.0.1 tcp dport 18443 counter accept' in rules[3]
    assert rules[4].endswith('meta skuid "pa-agent-codex" counter reject')
    assert "flush ruleset" not in "\n".join(rules)
    access = [line for line in proxy.splitlines() if line.startswith("http_access")]
    assert access == [
        "http_access deny !local_worker", "http_access deny !connect_method",
        "http_access deny !tls_port", "http_access deny !approved_host",
        "http_access deny private_destination",
        "http_access allow local_worker connect_method tls_port approved_host", "http_access deny all",
    ]
    assert 'dstdomain -n "/etc/pa-agent-egress/allowed-domains.txt"' in proxy
    assert "acl tls_port port 443" in proxy and "http_port 127.0.0.1:18443" in proxy
    assert "access_log none" in proxy and "cache_log /dev/null" in proxy
    assert "logfile_rotate 0" in proxy
    assert "ssl-bump generate-host-certificates=off" in proxy
    assert "tls-cert=/etc/pa-agent-egress/peek-cert.pem tls-key=/etc/pa-agent-egress/peek-key.pem" in proxy
    assert "acl client_tls_host ssl::server_name --client-requested" in proxy
    assert [line for line in proxy.splitlines() if line.startswith("ssl_bump")] == [
        "ssl_bump peek client_hello", "ssl_bump splice client_tls_host", "ssl_bump terminate all",
    ]
    assert read_allowed_domains(root / "deploy/egress/allowed-domains.txt") == ("chatgpt.com", "auth.openai.com")
    override = (root / "deploy/systemd/pa-agent-codex-egress.conf").read_text("utf-8")
    assert "Requires=pa-agent-codex-egress.service pa-agent-codex-proxy.service" in override
    assert "BindsTo=pa-agent-codex-proxy.service" in override
    assert "EnvironmentFile=/etc/pa-agent-egress/proxy.env" in override
    assert "UnsetEnvironment=NO_PROXY no_proxy" in override
    assert "RestrictAddressFamilies=\nRestrictAddressFamilies=AF_INET AF_INET6" in override
    assert "SystemCallArchitectures=native" in override
    syscall_filters = [line for line in override.splitlines() if line.startswith("SystemCallFilter=")]
    assert syscall_filters == [
        "SystemCallFilter=~io_uring_setup:ENOSYS io_uring_enter:ENOSYS io_uring_register:ENOSYS"
    ]
    assert "InaccessiblePaths=-/run/systemd/resolve -/run/dbus -/run/nscd -/run/user" in override
    environment = (root / "deploy/egress/proxy.env").read_text("utf-8")
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        assert f"{key}=http://127.0.0.1:18443" in environment
    firewall_unit = (root / "deploy/systemd/pa-agent-codex-egress.service").read_text("utf-8")
    assert "ExecStop=" not in firewall_unit
    assert "RemainAfterExit=yes" in firewall_unit


@pytest.mark.parametrize("restore_failure", [False, True])
def test_installer_exit_restores_policy_or_retains_recovery_backup(tmp_path, restore_failure):
    bash = shutil.which("bash")
    if bash is None and os.name == "nt" and shutil.which("git"):
        candidate = Path(shutil.which("git")).resolve().parents[1] / "bin/bash.exe"
        if candidate.is_file():
            bash = str(candidate)
    if bash is None:
        pytest.skip("Bash is required for installer rollback execution")
    script = (Path(__file__).resolve().parents[2] / "deploy/install_codex_egress.sh").read_text("utf-8")
    cleanup = script[script.index("cleanup() {"):script.index("\ntrap cleanup EXIT")]
    stage = tmp_path / "staging"
    stage.mkdir()
    (stage / "backup-0").write_text("previous policy", encoding="utf-8")
    existing = tmp_path / "existing"
    existing.write_text("partly updated", encoding="utf-8")
    created = tmp_path / "new"
    created.write_text("new file", encoding="utf-8")
    log = tmp_path / "reload"
    code = '\n'.join([
        'stage=$1', 'targets=("$2" "$3")', 'reload_log=$4', 'committing=1',
        'systemctl() { printf "%s\\n" "$*" >> "$reload_log"; }',
        'cp() { return 1; }' if restore_failure else '',
        cleanup, 'trap cleanup EXIT', 'exit 23',
    ])
    result = subprocess.run([bash, "-c", code, "rollback-test", str(stage), str(existing),
                             str(created), str(log)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 23
    assert not created.exists()
    assert (stage / "backup-0").read_text("utf-8") == "previous policy"
    assert log.read_text("utf-8").strip() == "daemon-reload"
    if restore_failure:
        assert existing.read_text("utf-8") == "partly updated"
        assert "backups retained" in result.stderr
    else:
        assert existing.read_text("utf-8") == "previous policy"
        assert not result.stderr

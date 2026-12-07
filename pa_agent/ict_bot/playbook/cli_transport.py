"""Explicit isolated CLI transport for the current playbook, with no API fallback."""

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .playbook_paper import Contract
from .runner import canonical, digest, ordered_transport_json, transport_json


class CliTransport(Contract):
    kind: Literal["codex_cli_v1"]
    binary: str = Field(min_length=1)
    binary_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    codex_home: str = Field(min_length=1)
    login_method: Literal["chatgpt"]
    output_limit: Literal["reported_only"]

    @model_validator(mode="after")
    def paths(self):
        if not Path(self.binary).is_absolute() or not Path(self.codex_home).is_absolute():
            raise ValueError("CLI paths must be absolute and explicitly frozen")
        home = Path(self.codex_home).resolve()
        desktop_home = os.environ.get("CODEX_HOME")
        if (
            home.name.casefold() == ".codex"
            or home == Path.home().resolve()
            or (desktop_home and home == Path(desktop_home).resolve())
        ):
            raise ValueError("use a dedicated CLI home, not the desktop/user home")
        return self

    def ready(self):
        """Presence/integrity only: never open credentials or claim login validity."""
        binary, home = Path(self.binary), Path(self.codex_home)
        if (
            not binary.is_file()
            or hashlib.sha256(binary.read_bytes()).hexdigest() != self.binary_sha256
        ):
            raise ValueError("frozen CLI executable differs or is unavailable")
        try:
            auth = (home / "auth.json").stat(follow_symlinks=False)
        except FileNotFoundError as exc:
            raise ValueError("dedicated CLI login is unavailable") from exc
        if (
            not stat.S_ISREG(auth.st_mode)
            or auth.st_nlink != 1
            or getattr(auth, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError("dedicated CLI login must use an independent regular file")
        if any(
            (home / name).exists()
            for name in ("AGENTS.md", "AGENTS.override.md", "agents", "plugins")
        ):
            raise ValueError("CLI home contains unversioned instructions or plugins")
        skills = home / "skills"
        if skills.exists() and any(path.name != ".system" for path in skills.iterdir()):
            raise ValueError("CLI home contains unversioned user skills")


def transport_for(profile):
    value = profile.get("transport")
    return None if value is None else CliTransport.model_validate(value)


def credential_ready(batch, key):
    transport = getattr(batch, "transport", None)
    if transport is None:
        return bool(key)
    try:
        transport.ready()
    except (OSError, ValueError):
        return False
    return True


def is_cache_first_binding(binding):
    from .model import is_cache_first_request

    return is_cache_first_request(binding["request"])


def context_payload(binding):
    """Build get_context payload. Cache-First returns native structured blocks with zero double-escaping."""
    request = binding["request"]
    if is_cache_first_binding(binding):
        parsed = json.loads(request["input"])
        return {
            "instructions": request["instructions"],
            "text": request["text"],
            "static": parsed["static"],
            "session": parsed["session"],
            "dynamic": parsed["dynamic"] | {"request_sha256": binding["request_sha256"]},
        }
    return {key: request[key] for key in ("instructions", "input", "text")}


class Gateway:
    """One immutable context and the same bounded fact catalogue as the API route."""

    def __init__(self, binding, audit_path):
        self.binding, self.path = binding, Path(audit_path)
        request = binding["request"]
        if digest(request) != binding["request_sha256"]:
            raise ValueError("CLI context digest differs")
        self.cache_first = is_cache_first_binding(binding)
        from .review_catalogue import catalogue_for

        self.catalog = catalogue_for(binding, request)
        payload = json.loads(request["input"])
        compact = self.catalog.brief()
        if self.cache_first:
            if (
                canonical(payload.get("static", {}).get("legend")) != canonical(compact["legend"])
                or canonical(payload.get("session")) != canonical(compact["session"])
                or canonical(payload.get("dynamic", {}).get("brief"))
                != canonical(compact["dynamic"])
            ):
                raise ValueError("CLI request differs from its original frozen catalogue")
            self.compact = True
        else:
            if canonical(payload["brief"]) not in (canonical(compact), canonical(binding["brief"])):
                raise ValueError("CLI request differs from its original frozen catalogue")
            self.compact = canonical(payload["brief"]) == canonical(compact)
        self.audit = {
            "protocol": "ict_playbook_cli_evidence_v1",
            "request_sha256": binding["request_sha256"],
            "context_reads": 0,
            "calls": [],
            "errors": [],
        }
        self.persist()

    def persist(self):
        from pa_agent.operations.runtime_state import _atomic_write_json

        _atomic_write_json(self.path, self.audit)

    def error(self, reason):
        self.audit["errors"].append(reason)
        self.persist()

    def context(self, request_sha256):
        if request_sha256 != self.binding["request_sha256"] or self.audit["context_reads"] >= 2:
            self.error("context_digest_or_attempt_limit")
            raise ValueError("CLI context request rejected")
        value = context_payload(self.binding)
        self.audit["context_reads"] += 1
        self.audit["calls"].append(
            {"tool": "get_context", "arguments": request_sha256, "output_sha256": digest(value)}
        )
        self.persist()
        return value

    def facts(self, name, arguments):
        try:
            if not self.audit["context_reads"] or not self.binding["request"].get("tools"):
                raise ValueError("context must be read before permitted facts")
            output = self.catalog.call(name, transport_json(arguments))
            if "error" in json.loads(output):
                raise ValueError("fact request was rejected")
        except (ValueError, KeyError, TypeError):
            self.error("fact_delivery_rejected")
            raise ValueError("CLI frozen fact request rejected") from None
        self.audit["calls"].append(
            {"tool": name, "arguments": arguments, "output_sha256": digest(output)}
        )
        self.persist()
        return output


def create_server(binding, audit_path):
    from mcp.server import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import CallToolResult, TextContent, ToolAnnotations
    from pydantic import StrictInt, StrictStr

    gateway = Gateway(binding, audit_path)

    class AuditedServer(MCPServer):
        async def call_tool(self, name, arguments, context=None):
            try:
                tools = {tool.name: tool for tool in await self.list_tools()}
                if (
                    name not in tools
                    or not isinstance(arguments, dict)
                    or not set(arguments) <= set(tools[name].input_schema.get("properties", {}))
                ):
                    raise ValueError("unexpected SDK call")
                return await super().call_tool(name, arguments, context)
            except Exception:  # noqa: BLE001 -- no source paths or private errors across MCP
                gateway.error("sdk_call_failed")
                raise ToolError("playbook_evidence_call_rejected") from None

    server = AuditedServer("ict_playbook")
    annotations = ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
    )

    if gateway.cache_first:

        @server.tool(annotations=annotations)
        def get_context(request_sha256: StrictStr) -> CallToolResult:
            """Read the complete frozen role contract, teaching, payload and output Schema."""
            value = gateway.context(request_sha256)
            return CallToolResult(
                content=[TextContent(type="text", text=ordered_transport_json(value))],
                structured_content=value,
            )

    else:

        @server.tool(annotations=annotations)
        def get_context(request_sha256: StrictStr) -> dict:
            """Read the complete frozen role contract, teaching, payload and output Schema."""
            return gateway.context(request_sha256)

    @server.tool(annotations=annotations)
    def read_facts(snapshot: StrictStr, market: StrictStr, ids: list[StrictStr]) -> str:
        """Read complete facts by snapshot-local F aliases, within the original six-call budget."""
        return gateway.facts("read_facts", {"snapshot": snapshot, "market": market, "ids": ids})

    @server.tool(annotations=annotations)
    def list_facts(
        snapshot: StrictStr,
        market: StrictStr,
        kind: StrictStr,
        frame: StrictStr,
        start: StrictInt,
        end: StrictInt,
    ) -> str:
        """List frozen known-time facts. No live fetch, prediction or strategy judgement."""
        return gateway.facts(
            "list_facts",
            {
                "snapshot": snapshot,
                "market": market,
                "kind": kind,
                "frame": frame,
                "start": start,
                "end": end,
            },
        )

    if "review_cases" in binding:

        @server.tool(annotations=annotations)
        def read_review_case(case_id: StrictStr, page: StrictInt) -> str:
            """Read an exact page of one original frozen outcome-research case."""
            return gateway.facts("read_review_case", {"case_id": case_id, "page": page})

    return server, gateway


def prepare_command(batch, binding, workspace):
    transport = batch.transport
    transport.ready()
    home = Path(transport.codex_home).resolve()
    tools = ["get_context"] + ([tool["name"] for tool in binding["request"].get("tools", [])])
    values = [
        'approval_policy="never"',
        'forced_login_method="chatgpt"',
        'cli_auth_credentials_store="file"',
        'web_search="disabled"',
        "project_root_markers=[]",
        "project_doc_max_bytes=0",
        "agents.enabled=false",
        'features.code_mode={enabled=true,excluded_tool_namespaces=["functions","clock"],direct_only_tool_namespaces=["mcp__ict_playbook"]}',
        "features.code_mode_host=true",
        "features.code_mode_only=true",
        f"mcp_servers.ict_playbook.command={json.dumps(sys.executable)}",
        "mcp_servers.ict_playbook.args="
        + json.dumps(
            [
                "-B",
                "-m",
                __name__,
                "--input",
                str(workspace / "input.json"),
                "--audit",
                str(workspace / "audit.json"),
            ]
        ),
        "mcp_servers.ict_playbook.required=true",
        "mcp_servers.ict_playbook.enabled=true",
        'mcp_servers.ict_playbook.default_tools_approval_mode="auto"',
        "mcp_servers.ict_playbook.enabled_tools=" + json.dumps(tools),
        "mcp_servers.ict_playbook.startup_timeout_sec=15",
        "mcp_servers.ict_playbook.tool_timeout_sec=15",
        "tool_output_token_limit=1052672",
    ]
    if batch.reasoning_effort != "provider_default":
        values.append("model_reasoning_effort=" + json.dumps(batch.reasoning_effort))
    for name in tools:
        values.append(f"mcp_servers.ict_playbook.tools.{name}.output_token_limit=1052672")
    for feature in (
        "shell_tool",
        "apps",
        "multi_agent",
        "multi_agent_v2",
        "memories",
        "hooks",
        "goals",
        "remote_plugin",
        "plugins",
        "tool_suggest",
        "shell_snapshot",
        "browser_use",
        "browser_use_external",
        "browser_use_full_cdp_access",
        "computer_use",
        "image_generation",
        "view_image",
        "workspace_dependencies",
        "sleep_tool",
        "skill_mcp_dependency_install",
    ):
        values.append(f"features.{feature}=false")
    skills = home / "skills/.system"
    system_skills = {"imagegen", "openai-docs", "review-agent", "skill-creator", "skill-installer"}
    if skills.exists():
        system_skills.update(path.name for path in skills.iterdir() if path.is_dir())
    values.append(
        "skills.config=["
        + ",".join(
            "{path=" + json.dumps(str(skills / name)) + ",enabled=false}"
            for name in sorted(system_skills)
        )
        + "]"
    )
    if is_cache_first_binding(binding):
        prompt = (
            "You are the single independent Zeussy ICT role for one frozen task. "
            "Read get_context completely using the task identity at the end of this prompt, "
            "then obey its full instructions and output Schema. Context and frozen facts "
            "from read_facts/list_facts are the only evidence. No outside tools or previous conversation.\n"
            "Task identity: " + binding["request_sha256"]
        )
    else:
        prompt = (
            "You are the single independent Zeussy ICT role for one frozen task. "
            "Read get_context(request_sha256=" + binding["request_sha256"] + ") completely, "
            "then obey its full instructions and output Schema. Context and frozen facts are "
            "the only evidence. No outside tools or previous conversation. Task identity: "
            + binding["request_sha256"]
        )
    command = [
        transport.binary,
        "exec",
        prompt,
        "--ignore-user-config",
        "--ignore-rules",
        "--ephemeral",
        "--strict-config",
        "--sandbox",
        "read-only",
        "--skip-git-repo-check",
        "--json",
        "--model",
        batch.model,
        "--cd",
        str(workspace),
        "--output-schema",
        str(workspace / "schema.json"),
        "--output-last-message",
        str(workspace / "output.json"),
    ]
    for value in values:
        command.extend(("--config", value))
    allowed = {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "TEMP",
        "TMP",
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
    }
    environment = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    environment.update(
        CODEX_HOME=str(home),
        PYTHONPATH=str(Path(__file__).resolve().parents[3]),
        PYTHONIOENCODING="utf-8",
        PYTHONDONTWRITEBYTECODE="1",
    )
    return command, environment


def client_receipt(item):
    """Bind the CLI's delivered text, not only the server's method invocation."""
    name, arguments = item.get("tool"), item.get("arguments")
    if (
        item.get("server") != "ict_playbook"
        or item.get("status") != "completed"
        or item.get("error") is not None
        or not isinstance(arguments, dict)
        or name not in ("get_context", "read_facts", "list_facts", "read_review_case")
    ):
        raise ValueError("CLI evidence call did not complete")
    content = item["result"]["content"]
    if (
        not isinstance(content, list)
        or len(content) != 1
        or content[0].get("type") != "text"
        or not isinstance(content[0].get("text"), str)
    ):
        raise ValueError("CLI evidence result must be a single text block")
    value = content[0]["text"]
    if name == "get_context":
        if set(arguments) != {"request_sha256"}:
            raise ValueError("CLI context arguments differ")
        arguments = arguments["request_sha256"]
        value = json.loads(value)
        structured = item["result"].get("structured_content")
        if not isinstance(value, dict) or (structured is not None and structured != value):
            raise ValueError("CLI context content differs")
    return {"tool": name, "arguments": arguments, "output_sha256": digest(value)}


def parse_events(stdout):
    usage = None
    cache = None
    completed = 0
    failed = False
    calls = {}
    announced = set()
    evidence_failed = False
    for line in stdout.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict) or not isinstance(row.get("type"), str):
            raise TypeError("invalid CLI event")
        if row["type"] in ("error", "turn.failed"):
            failed = True
        item = row.get("item")
        if isinstance(item, dict):
            kind = item.get("type", "")
            if (
                kind in ("command_execution", "file_change", "web_search", "image_view")
                or "collab" in kind
                or "subagent" in kind
            ):
                failed = True
            if kind == "mcp_tool_call":
                identity = item.get("id")
                if not isinstance(identity, str) or not identity or completed:
                    evidence_failed = True
                elif row["type"] == "item.started":
                    announced.add(identity)
                elif row["type"] == "item.completed":
                    if identity in calls:
                        evidence_failed = True
                    try:
                        calls[identity] = client_receipt(item)
                    except (KeyError, ValueError, TypeError, AttributeError):
                        evidence_failed = True
        if row["type"] == "turn.completed":
            completed += 1
            raw = row.get("usage")
            if isinstance(raw, dict) and all(
                type(raw.get(key)) is int and raw[key] > 0
                for key in ("input_tokens", "output_tokens")
            ):
                usage = {key: raw[key] for key in ("input_tokens", "output_tokens")}
                usage["total_tokens"] = sum(usage.values())
                cached = raw.get("cached_input_tokens")
                if type(cached) is int and 0 <= cached <= usage["input_tokens"]:
                    cache = {"cached_input_tokens": cached}
    if completed != 1:
        raise ValueError("CLI must report exactly one completed independent turn")
    return (
        usage,
        cache,
        failed,
        None if evidence_failed or not announced <= calls.keys() else list(calls.values()),
    )


def verify_audit(binding, path, *, client_calls):
    audit = path if isinstance(path, dict) else json.loads(path.read_bytes())
    if (
        not isinstance(audit, dict)
        or audit.get("request_sha256") != binding["request_sha256"]
        or audit.get("protocol") != "ict_playbook_cli_evidence_v1"
        or audit.get("errors") != []
        or type(audit.get("context_reads")) is not int
        or not 1 <= audit.get("context_reads", 0) <= 2
        or not isinstance(audit.get("calls"), list)
        or not isinstance(client_calls, list)
        or Counter(map(digest, audit["calls"])) != Counter(map(digest, client_calls))
    ):
        raise ValueError("CLI evidence delivery is incomplete")
    # Rebuild authority from the actual calls, rather than trusting an alias list.
    from .review_catalogue import catalogue_for

    catalog = catalogue_for(binding, binding["request"])
    catalog.brief()
    contexts = 0
    for row in audit["calls"]:
        if row["tool"] == "get_context":
            if row["arguments"] != binding["request_sha256"]:
                raise ValueError("context call digest differs")
            value = context_payload(binding)
            contexts += 1
        else:
            if (
                not contexts
                or not binding["request"].get("tools")
                or row["tool"] not in {tool["name"] for tool in binding["request"]["tools"]}
            ):
                raise ValueError("unpermitted CLI fact call")
            value = catalog.call(row["tool"], transport_json(row["arguments"]))
            if "error" in json.loads(value):
                raise ValueError("replayed fact call differs")
        if digest(value) != row["output_sha256"]:
            raise ValueError("CLI evidence output differs")
    if contexts != audit["context_reads"]:
        raise ValueError("CLI context receipt count differs")
    return catalog, audit


def cli_dialogue(
    batch,
    packet,
    request,
    *,
    workspace,
    deadline,
    now,
    process_runner=None,
    save_round=lambda *_: None,
    resolve_output=None,
):
    from .model import ModelResult

    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=False)
    binding = {"request": request, "request_sha256": digest(request), "brief": packet["brief"]}
    if "review_cases" in packet:
        binding["review_cases"] = packet["review_cases"]
        if "review_privacy" in packet:
            binding["review_privacy"] = packet["review_privacy"]
    (workspace / "input.json").write_text(transport_json(binding) + "\n", encoding="utf-8")
    (workspace / "schema.json").write_text(
        transport_json(request["text"]["format"]["schema"]) + "\n", encoding="utf-8"
    )
    save_round(0, "cli_input", {"request": request, "request_sha256": binding["request_sha256"]})
    try:
        command, environment = prepare_command(batch, binding, workspace)
    except (OSError, ValueError):
        return ModelResult(
            failure="cli_preflight_failed", audit={"request_sha256": binding["request_sha256"]}
        )
    remaining = min((deadline - now()) / 1000, batch.timeout_seconds)
    if remaining <= 0:
        return ModelResult(failure="expired_before_send")
    if process_runner is None:
        from pa_agent.agent_runtime.codex_worker import CodexCliWorker

        process_runner = CodexCliWorker._run_owned_process
    failure = None
    try:
        completed = process_runner(
            command,
            cwd=workspace,
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=remaining,
            check=False,
        )
        stdout, stderr = completed.stdout or "", completed.stderr or ""
        if completed.returncode:
            failure = "cli_process_failed"
    except subprocess.TimeoutExpired as exc:
        stdout, stderr = exc.stdout or "", exc.stderr or ""
        failure = "cli_timeout_outcome_unknown"
    except OSError:
        stdout, stderr = "", ""
        failure = "cli_process_start_failed"
    stdout = stdout.decode("utf-8", errors="replace") if isinstance(stdout, bytes) else stdout
    stderr = stderr.decode("utf-8", errors="replace") if isinstance(stderr, bytes) else stderr
    (workspace / "stdout.jsonl").write_text(stdout, encoding="utf-8")
    (workspace / "stderr.txt").write_text(stderr, encoding="utf-8")
    audit = {
        "transport": batch.transport.model_dump(),
        "request_sha256": binding["request_sha256"],
        "output_limit": "reported_only",
        "cache": None,
        "stdout_sha256": hashlib.sha256(stdout.encode()).hexdigest(),
    }
    usage = None
    client_calls = None
    try:
        usage, audit["cache"], event_failed, client_calls = parse_events(stdout)
        if event_failed:
            failure = failure or "cli_turn_failed"
    except (ValueError, KeyError, TypeError):
        failure = failure or "cli_event_format_failure"
    if usage is None:
        failure = failure or "usage_unavailable"
    raw = None
    original_raw = None
    if failure is None:
        try:
            catalogue, evidence = verify_audit(
                binding, workspace / "audit.json", client_calls=client_calls
            )
            audit["evidence"] = evidence
            audit["client_receipts"] = client_calls
            raw = json.loads((workspace / "output.json").read_bytes())
            if not isinstance(raw, dict):
                raise TypeError("CLI output must be an object")
            original_raw = raw
            if request.get("tools"):
                if resolve_output is not None:
                    raw = resolve_output(raw, catalogue)
                else:
                    parsed_input = json.loads(request["input"])
                    is_management = "management" in parsed_input or (
                        isinstance(parsed_input.get("dynamic"), dict)
                        and "management" in parsed_input["dynamic"]
                    )
                    raw = (
                        catalogue.resolve_management(raw)
                        if is_management
                        else catalogue.resolve(raw)
                    )
        except (OSError, ValueError, KeyError, TypeError):
            raw = None
            failure = "cli_evidence_incomplete"
    admission = None
    audit["original_raw"] = original_raw
    if usage:
        if usage["total_tokens"] > batch.max_reported_tokens:
            admission = "reported_token_limit"
        elif usage["output_tokens"] > batch.max_output_tokens:
            admission = "reported_output_token_limit"
    save_round(
        1,
        "cli_result",
        {
            "usage": usage,
            "failure": failure,
            "admission_failure": admission,
            "raw": raw,
            "audit": audit,
        },
    )
    return ModelResult(
        raw=raw, failure=failure, usage=usage, admission_failure=admission, audit=audit
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    args = parser.parse_args()
    server, _ = create_server(json.loads(args.input.read_bytes()), args.audit)
    server.run(transport="stdio")


if __name__ == "__main__":
    main()

"""Approved, one-shot Responses API transport for the isolated XYZ Paper host."""

import asyncio
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import httpx
from pydantic import Field, model_validator

from pa_agent.ai.provider_capabilities import project_strict_output_schema

from ..managed_wake import ManagedWakePolicy, ManagedWakeStore
from ..research_batch import state_identity
from ..research_budget import (
    HISTORY_SHA256,
    HistoryIntegrityError,
    ResearchHistory,
    missing_history_slots,
    verify_installed_history,
)
from . import first_paper
from .cli_transport import cli_dialogue, credential_ready, transport_for
from .compact import (
    CACHE_FIRST_PROTOCOL,
    MAX_PROVIDER_ROUNDS,
    TOOLS_PROTOCOLS,
    FrozenCatalogue,
    schemas,
    sort_nested,
)
from .compact import PROTOCOL as TOOLS_PROTOCOL
from .playbook_market import NY
from .playbook_paper import Script
from .reasoning import ReasonedContract, effort_for, request_options
from .runner import (
    canonical,
    clock,
    digest,
    ordered_transport_json,
    transport_json,
    validate_frozen_script,
)

API = "https://api.openai.com/v1/responses"
SHA = r"^[0-9a-f]{64}$"
PROTOCOL = "ict_xyz_responses_paper_v1"
MAX_INPUT_BYTES = 1_000_000
REQUEST_LIMIT_FIELDS = (
    "max_input_bytes",
    "max_output_tokens",
    "max_reported_tokens",
    "timeout_seconds",
)


class Batch(ReasonedContract):
    protocol: str
    approved_for_execution: bool = Field(strict=True)
    batch_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    state_sha256: str = Field(pattern=SHA)
    budget_root_sha256: str = Field(pattern=SHA)
    profile_sha256: str = Field(pattern=SHA)
    runtime_sha256: str = Field(pattern=SHA)
    history_sha256: str = Field(pattern=SHA)
    model: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,100}$")
    starts_ms: int = Field(ge=0, strict=True)
    ends_ms: int = Field(gt=0, strict=True)
    max_tasks: int = Field(ge=1, le=12, strict=True)
    max_input_bytes: int = Field(ge=1, le=MAX_INPUT_BYTES, strict=True)
    max_output_tokens: int = Field(ge=128, le=64000, strict=True)
    max_reported_tokens: int = Field(ge=128, le=800000, strict=True)
    timeout_seconds: int = Field(ge=1, le=120, strict=True)

    @model_validator(mode="after")
    def bounds(self):
        if (
            self.protocol not in (PROTOCOL, *TOOLS_PROTOCOLS)
            or self.history_sha256 != HISTORY_SHA256
            or not 0 < self.ends_ms - self.starts_ms <= 7 * 86_400_000
            or self.max_output_tokens > self.max_reported_tokens
            or (
                self.protocol == PROTOCOL
                and (
                    self.max_input_bytes > 250000
                    or self.max_reported_tokens > 100000
                    or self.max_output_tokens > 16000
                )
            )
        ):
            raise ValueError("invalid playbook batch scope")
        return self

    def matches_model_settings(self, settings):
        return (
            effort_for(settings) == self.reasoning_effort
            and transport_for(settings) == self.transport
            and settings.get("protocol", TOOLS_PROTOCOL) == self.protocol
            and all(
                settings.get(name) == getattr(self, name)
                for name in ("model", "max_output_tokens", "timeout_seconds")
            )
            and all(
                name not in settings or settings[name] == getattr(self, name)
                for name in ("max_input_bytes", "max_reported_tokens")
            )
        )


@dataclass(frozen=True)
class ModelResult:
    raw: dict | None = None
    failure: str | None = None
    usage: dict | None = None
    admission_failure: str | None = None
    audit: dict | None = None


def shared_capacity(db, day, history, *, management=False):
    if not verify_installed_history(db, history):
        raise HistoryIntegrityError("original research history is no longer installed")
    inherited = missing_history_slots(db, history=history)
    policy = ManagedWakePolicy()
    available = []
    for where, params, carryover in (
        ("", (), len(inherited)),
        (" WHERE day=?", (day,), sum(row["day"] == day for row in inherited)),
    ):
        total, opportunities = db.execute(
            "SELECT COUNT(*), COALESCE(SUM(CASE WHEN "
            "COALESCE(json_extract(payload,'$.scheduling_context.budget_kind'),'opportunity')"
            "='opportunity' THEN 1 ELSE 0 END),0) FROM ict_wake_job" + where,
            params,
        ).fetchone()
        ceiling = policy.max_daily_jobs if where else policy.max_total_jobs
        available.append(ceiling - total - carryover)
        if not management:
            available.append(ceiling - policy.management_reserve - opportunities - carryover)
    return max(0, min(available))


def request_for(batch, packet, *, output_format=None, additional=None):
    payload = {key: packet[key] for key in ("brief", "teaching", "wake", "deadline")}
    if "execution_context" in packet:
        payload["execution_context"] = packet["execution_context"]
    if "replan_context" in packet:
        payload["replan_context"] = packet["replan_context"]
        payload["replan_history"] = packet["replan_history"]
    if "management" in packet:
        payload["management"] = packet["management"]
        if "management_trigger" in packet:
            payload["management_trigger"] = packet["management_trigger"]
    if "confirmation" in packet:
        # Aliases for the current snapshot are resolved separately; this object
        # only communicates the frozen order values the confirmation may accept.
        payload["confirmation"] = {
            key: value
            for key, value in packet["confirmation"].items()
            if key not in ("snapshot", "refs", "structure_ref")
        }
        if "confirmation_trigger" in packet:
            payload["confirmation_trigger"] = packet["confirmation_trigger"]
    if additional is not None:
        payload.update(additional)
    if batch.protocol == CACHE_FIRST_PROTOCOL:
        return cache_first_request(
            batch,
            payload,
            packet["contract"],
            output_format=output_format,
        )
    if batch.protocol == TOOLS_PROTOCOL:
        return tool_request(
            batch,
            payload,
            packet["contract"],
            output_format=output_format,
        )
    return structured_request(
        batch,
        payload,
        packet["contract"],
        output_format=output_format,
    )


def is_cache_first_request(request):
    raw = request.get("input") if isinstance(request, dict) else None
    if not isinstance(raw, str):
        return False
    try:
        parsed = json.loads(raw)
    except ValueError:
        return False
    return (
        isinstance(parsed, dict)
        and isinstance(parsed.get("static"), dict)
        and parsed["static"].get("protocol") == CACHE_FIRST_PROTOCOL
    )


def cache_first_request(batch, payload, instructions, *, output_format=None):
    """Build a 3-block Cache-First request (static -> session -> dynamic) without top-level sort_keys."""
    from .management import ManagementDecision

    catalog = FrozenCatalogue(payload["brief"], cache_first=True)
    compact_view = catalog.brief()
    if output_format is None:
        output_format = (
            ("ict_position_management", ManagementDecision)
            if "management" in payload
            else ("ict_playbook_script", Script)
        )
    schema_name, schema = output_format
    teaching = payload.get("teaching")
    if isinstance(teaching, str):
        try:
            reading = json.loads(teaching)
        except ValueError:
            reading = None
        if (
            isinstance(reading, dict)
            and {"handbook", "application_units", "knowledge_manifest_sha256"} <= reading.keys()
        ):
            teaching = reading
    full_instructions = (
        instructions
        + "\nUse snapshot-local F aliases in refs and structure_ref. "
        "Use read_facts for complete provenance and list_facts for other frozen windows, "
        "secondary paired-market candidates, or O(N^2)/archived facts. "
        "An alias shown only as a parent is navigation until read."
    )
    dynamic_tail = {
        "brief": compact_view["dynamic"],
        "wake": payload["wake"],
        "deadline": payload["deadline"],
    }
    known_keys = {
        "brief",
        "teaching",
        "wake",
        "deadline",
        "execution_context",
        "replan_context",
        "replan_history",
        "management",
        "management_trigger",
        "confirmation",
        "confirmation_trigger",
    }
    for extra_key in (
        "execution_context",
        "replan_context",
        "replan_history",
        "management",
        "management_trigger",
        "confirmation",
        "confirmation_trigger",
    ):
        if extra_key in payload:
            dynamic_tail[extra_key] = sort_nested(payload[extra_key])
    for extra_key in sorted(set(payload) - known_keys):
        dynamic_tail[extra_key] = sort_nested(payload[extra_key])

    ordered_input = {
        "static": {
            "protocol": CACHE_FIRST_PROTOCOL,
            "schema_name": schema_name,
            "teaching": sort_nested(teaching),
            "legend": compact_view["legend"],
        },
        "session": compact_view["session"],
        "dynamic": dynamic_tail,
    }
    content = ordered_transport_json(ordered_input)
    if len(content.encode("utf-8")) > batch.max_input_bytes:
        raise ValueError("frozen input exceeds approved size")
    request = {
        **request_options(batch),
        "model": batch.model,
        "store": False,
        "truncation": "disabled",
        "tools": schemas(),
        "parallel_tool_calls": False,
        "include": ["reasoning.encrypted_content"],
        "max_output_tokens": batch.max_output_tokens,
        "instructions": full_instructions,
        "text": {
            "format": {
                "type": "json_schema",
                "name": schema_name,
                "strict": True,
                "schema": project_strict_output_schema(schema.model_json_schema()),
            }
        },
        "input": content,
    }
    if len(ordered_transport_json(request).encode("utf-8")) > batch.max_input_bytes:
        raise ValueError("complete model request exceeds approved size")
    return request


def tool_request(batch, payload, instructions, *, output_format=None):
    catalog = FrozenCatalogue(payload["brief"])
    request = structured_request(
        batch,
        payload | {"brief": catalog.brief()},
        instructions + "\nUse snapshot-local F aliases in refs and structure_ref. "
        "Use read_facts for complete provenance and list_facts for other frozen windows. "
        "An alias shown only as a parent is navigation until read.",
        output_format=output_format,
    )
    request.update(
        tools=schemas(), parallel_tool_calls=False, include=["reasoning.encrypted_content"]
    )
    if len(transport_json(request).encode()) > batch.max_input_bytes:
        raise ValueError("complete model request exceeds approved size")
    return request


def structured_request(batch, payload, instructions, *, output_format=None):
    from .management import ManagementDecision

    if output_format is None:
        output_format = (
            ("ict_position_management", ManagementDecision)
            if "management" in payload
            else ("ict_playbook_script", Script)
        )
    schema_name, schema = output_format
    teaching = payload.get("teaching")
    if isinstance(teaching, str):
        try:
            reading = json.loads(teaching)
        except ValueError:
            reading = None
        if (
            isinstance(reading, dict)
            and {"handbook", "application_units", "knowledge_manifest_sha256"} <= reading.keys()
        ):
            payload = payload | {"teaching": reading}
    content = transport_json(payload)
    if len(content.encode("utf-8")) > batch.max_input_bytes:
        raise ValueError("frozen input exceeds approved size")
    return {
        **request_options(batch),
        "model": batch.model,
        "store": False,
        "truncation": "disabled",
        "tools": [],
        "max_output_tokens": batch.max_output_tokens,
        "instructions": instructions,
        "input": content,
        "text": {
            "format": {
                "type": "json_schema",
                "name": schema_name,
                "strict": True,
                "schema": project_strict_output_schema(schema.model_json_schema()),
            }
        },
    }


def measured_usage(response):
    usage = response.get("usage")
    if (
        not isinstance(usage, dict)
        or any(
            type(usage.get(k)) is not int or usage[k] < 0
            for k in ("input_tokens", "output_tokens", "total_tokens")
        )
        or usage["total_tokens"] != usage["input_tokens"] + usage["output_tokens"]
    ):
        return None
    return {k: usage[k] for k in ("input_tokens", "output_tokens", "total_tokens")}


def measured_cache(response):
    """Cached input is an observed subset, never additional billable total tokens."""
    usage = measured_usage(response)
    if usage is None:
        return None
    details = response.get("usage", {}).get("input_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    return (
        cached
        if usage is not None and type(cached) is int and 0 <= cached <= usage["input_tokens"]
        else None
    )


def parse_response(response, batch):
    if not isinstance(response, dict):
        return ModelResult(failure="provider_response_format_failure", audit={"response": response})
    audit = {"cache": {"cached_input_tokens": measured_cache(response)}, "response": response}
    measured = measured_usage(response)
    if measured is None:
        return ModelResult(failure="usage_unavailable", audit=audit)
    if response.get("status") != "completed":
        return ModelResult(failure="provider_incomplete", usage=measured, audit=audit)
    output = response.get("output")
    if not isinstance(output, list) or any(not isinstance(item, dict) for item in output):
        return ModelResult(failure="provider_response_format_failure", usage=measured, audit=audit)
    messages = [item for item in output if item.get("type") != "reasoning"]
    if (
        len(messages) != 1
        or messages[0].get("type") != "message"
        or messages[0].get("role") != "assistant"
    ):
        return ModelResult(failure="unexpected_provider_output", usage=measured, audit=audit)
    parts = messages[0].get("content")
    if (
        not isinstance(parts, list)
        or len(parts) != 1
        or not isinstance(parts[0], dict)
        or parts[0].get("type") != "output_text"
    ):
        return ModelResult(failure="provider_refusal_or_nontext", usage=measured, audit=audit)
    try:
        value = json.loads(parts[0].get("text"))
        canonical(value)
    except (TypeError, ValueError):
        return ModelResult(failure="provider_response_format_failure", usage=measured, audit=audit)
    if not isinstance(value, dict):
        return ModelResult(failure="invalid_provider_script", usage=measured, audit=audit)
    stopped = (
        "reported_token_limit" if measured["total_tokens"] > batch.max_reported_tokens else None
    )
    return ModelResult(
        raw=value,
        usage=measured,
        admission_failure=stopped,
        audit=audit,
    )


def tool_input(content):
    return [{"role": "user", "content": content}]


def tool_dialogue(
    batch,
    packet,
    request,
    *,
    deadline,
    api_key,
    now,
    send,
    save_round=lambda *_: None,
    resolve_output=None,
    input_tokens=None,
):
    from .review_catalogue import catalogue_for

    catalog = catalogue_for(packet, request)
    catalog.brief()
    history = tool_input(request["input"])
    usage = dict.fromkeys(("input_tokens", "output_tokens", "total_tokens"), 0)
    responses, call_ids = [], set()
    caches = []
    deadline = min(deadline, now() + batch.timeout_seconds * 1000)

    def result(*, raw=None, failure=None, admission_failure=None, usage_known=True):
        return ModelResult(
            raw=raw,
            failure=failure,
            admission_failure=admission_failure,
            usage=usage if usage_known else None,
            audit={
                "snapshot": catalog.frozen["snapshot"],
                "initial_input_sha256": digest(request["input"]),
                "responses": responses,
                "tools": catalog.audit,
                "usage_observed": usage,
                "provider_rounds": len(responses),
                "cache": {
                    "cached_input_tokens": sum(value for value in caches if value is not None)
                    if caches and all(value is not None for value in caches)
                    else None,
                    "observed_subtotal": sum(value for value in caches if value is not None)
                    if any(value is not None for value in caches)
                    else None,
                    "unknown_rounds": sum(value is None for value in caches),
                },
                "authorized_aliases": {
                    catalog.aliases[key]: key for key in sorted(catalog.allowed)
                },
            },
        )

    for round_index in range(MAX_PROVIDER_ROUNDS):
        remaining = (deadline - now()) / 1000
        if remaining <= 0:
            return result(failure="tool_dialogue_deadline")
        allowance = batch.max_reported_tokens - usage["total_tokens"]
        if allowance < 128:
            return result(failure="tool_dialogue_token_budget")
        outgoing = request | {
            "input": history,
            "max_output_tokens": min(batch.max_output_tokens, allowance),
        }
        if round_index == MAX_PROVIDER_ROUNDS - 1:
            outgoing["tool_choice"] = "none"
        if len(transport_json(outgoing).encode()) > batch.max_input_bytes:
            return result(failure="tool_dialogue_input_budget")
        if input_tokens is not None:
            try:
                available_output = allowance - input_tokens(outgoing)
            except ValueError:
                return result(failure="offline_retrospective_tokenizer_unavailable")
            if available_output < 128:
                return result(failure="tool_dialogue_token_budget")
            outgoing["max_output_tokens"] = min(outgoing["max_output_tokens"], available_output)
        try:
            response = send(outgoing, remaining, api_key)
            canonical(response)
        except (OSError, httpx.HTTPError, ValueError, TypeError, KeyError):
            return result(failure="provider_transport_or_format_failure", usage_known=False)
        responses.append(response)
        caches.append(measured_cache(response) if isinstance(response, dict) else None)
        save_round(
            len(responses),
            "response",
            {
                "request_sha256": digest(outgoing),
                "response": response,
                "received": now(),
            },
        )
        if not isinstance(response, dict):
            return result(failure="provider_response_format_failure", usage_known=False)
        current_usage = measured_usage(response)
        if current_usage is None:
            return result(failure="usage_unavailable", usage_known=False)
        for key in usage:
            usage[key] += current_usage[key]
        if response.get("status") != "completed":
            return result(failure="provider_incomplete")
        output = response.get("output")
        if not isinstance(output, list) or any(not isinstance(row, dict) for row in output):
            return result(failure="provider_response_format_failure")
        calls = [row for row in output if row.get("type") == "function_call"]
        if not calls:
            try:
                final = parse_response(response, batch)
                if final.raw is None:
                    return result(failure=final.failure)
                if resolve_output is not None:
                    expanded = resolve_output(final.raw, catalog)
                else:
                    expanded = (
                        catalog.resolve_management(final.raw)
                        if "management" in packet
                        else catalog.resolve(final.raw)
                    )
            except (ValueError, KeyError, TypeError):
                return result(failure="invalid_decision_or_unread_reference")
            stopped = (
                "reported_token_limit"
                if usage["total_tokens"] > batch.max_reported_tokens
                else None
            )
            return result(raw=expanded, admission_failure=stopped)
        if any(row.get("type") not in ("reasoning", "function_call") for row in output):
            return result(failure="mixed_final_and_tool_response")
        if usage["total_tokens"] > batch.max_reported_tokens:
            return result(failure="reported_token_limit")
        history.extend(output)
        for call in calls:
            call_id = call.get("call_id")
            if not isinstance(call_id, str) or call_id in call_ids:
                return result(failure="duplicate_or_invalid_tool_call")
            call_ids.add(call_id)
            try:
                delivered = catalog.call(call["name"], call["arguments"])
            except (ValueError, KeyError, TypeError):
                return result(failure="tool_attempt_or_delivery_budget")
            history.append(
                {"type": "function_call_output", "call_id": call_id, "output": delivered}
            )
            save_round(len(responses), f"tool_{catalog.calls}", catalog.audit[-1])
    return result(failure="tool_dialogue_round_budget")


async def _send_response(request, timeout, api_key):
    async with (
        asyncio.timeout(timeout),
        httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as client,
        client.stream(
            "POST", API, json=request, headers={"Authorization": f"Bearer {api_key}"}
        ) as response,
    ):
        response.raise_for_status()
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > 2_000_000:
                raise ValueError("provider response too large")
    return json.loads(body)


def send_response(request, timeout, api_key):
    return asyncio.run(_send_response(request, timeout, api_key))


PAPER_ATTEMPT_UNKNOWN = "interrupted_paper_provider_outcome_unknown"


def settle_interrupted_paper(db, host, batch, *, now):
    """Resolve one stranded Paper claim while both original owner locks are held."""
    with closing(sqlite3.connect(host.path.resolve().as_uri() + "?mode=ro", uri=True)) as session:
        claim = session.execute(
            "SELECT id,packet,claimed FROM tasks WHERE state='claimed'"
        ).fetchone()
        last = session.execute("SELECT clock FROM host_state WHERE id=1").fetchone()
    if claim is None:
        return {"state": "no_pending_paper_claim"}
    task, raw_packet, host_claimed = claim
    packet = json.loads(raw_packet)
    if (
        digest(packet) != task
        or packet.get("version") != host.manifest["release"]
        or not packet["brief"]["asof"] <= host_claimed <= now
        or (last and now <= last[0])
    ):
        raise ValueError("original Paper claim identity or clock differs")

    failure = settle_provider_attempt(
        db, batch, task, packet, host_claimed, PAPER_ATTEMPT_UNKNOWN, now=now
    )
    if failure is None:
        return {"state": "provider_window_open", "task": task}
    # The provider store commits first so a second interruption can finish Host delivery.
    host.receive(task, delivered=now, failure=failure)
    return {"state": "paper_attempt_settled", "task": task, "failure": failure}


def settle_provider_attempt(db, batch, task, packet, host_claimed, unknown_failure, *, now):
    """Seal one owner-verified claim without replacing its budget debit or first result."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        registered = db.execute(
            "SELECT sha,body FROM ict_playbook_batch JOIN ict_playbook_batch_config USING(id) WHERE id=?",
            (batch.batch_id,),
        ).fetchone()
        if registered != (digest(batch.model_dump()), canonical(batch.model_dump())):
            raise ValueError("settlement requires the original registered batch")
        attempt = db.execute(
            "SELECT batch,claimed,result,finished FROM ict_playbook_attempt WHERE task=?", (task,)
        ).fetchone()
        debit = db.execute(
            "SELECT scope,day,payload,outcome FROM ict_wake_job WHERE id=?", (task,)
        ).fetchone()
        if attempt is None:
            if debit is not None:
                raise ValueError("owner claim has a debit without its provider attempt")
            return "interrupted_before_provider_claim"
        original_batch, provider_claimed, result, finished = attempt
        deadline = min(packet["deadline"], batch.ends_ms)
        if (
            original_batch != batch.batch_id
            or debit is None
            or debit[0] != batch.protocol
            or debit[1] != datetime.fromtimestamp(provider_claimed / 1000, NY).date().isoformat()
            or json.loads(debit[2]).get("reasons") != ["playbook_model_attempt"]
            or debit[3] != "playbook_budget_debit"
            or not max(host_claimed, batch.starts_ms) <= provider_claimed < deadline
            or provider_claimed > now
        ):
            raise ValueError("provider attempt and original model debit differ")
        if result is not None:
            if finished is None or not provider_claimed <= finished <= now:
                raise ValueError("original provider result clock differs")
            return (
                unknown_failure
                if json.loads(result).get("failure") == unknown_failure
                else "interrupted_before_host_delivery"
            )
        if now < min(deadline, provider_claimed + batch.timeout_seconds * 1000):
            return None
        sealed = ModelResult(failure=unknown_failure, audit={"usage_tail_unknown": True})
        db.execute(
            "UPDATE ict_playbook_attempt SET result=?,finished=? WHERE task=? AND result IS NULL",
            (canonical(sealed.__dict__), now, task),
        )
        db.execute(
            "UPDATE ict_playbook_batch SET stop_reason=COALESCE(stop_reason,?) WHERE id=?",
            (unknown_failure, original_batch),
        )
        return unknown_failure


class ApprovedModel:
    """Consume only the scope of an explicitly approved and registered batch."""

    def __init__(
        self, batch, state, budget_root, settings, api_key, *, now=clock, send=send_response
    ):
        self.batch, self.now, self.send, self.api_key = batch, now, send, api_key
        self.state = Path(state).resolve()
        self.root = Path(budget_root).resolve()
        self.path = self.root / "observations.sqlite"
        self.batch_sha = digest(batch.model_dump())
        self.first_paper = first_paper.DAY in settings
        if (
            not batch.approved_for_execution
            or not batch.matches_model_settings(settings.get("model_batch", {}))
            or not credential_ready(batch, api_key)
            or batch.state_sha256 != state_identity(state)
            or batch.budget_root_sha256 != state_identity(self.root)
            or batch.profile_sha256 != digest(settings)
            or batch.runtime_sha256 != runtime_identity()
            or not self.path.is_file()
        ):
            raise ValueError(
                "approved batch, original budget store or runtime identity is unavailable"
            )
        from .releases import Releases

        self.settings = json.loads(canonical(settings))
        if self.first_paper:
            from .supervisor import session_settings

            selected = session_settings(self.settings, self.settings[first_paper.DAY])
            if self.root.name != first_paper.ROOT or selected is None:
                raise ValueError("first Paper grant lacks its fixed verified session")
            manifest, opening = selected
            first_paper.validate_scope(self.settings, batch, opening, manifest["entry_until"])
            first_paper.check_marker(self.root.parent, self.batch_sha)
            with closing(self.connect()) as db:
                first_paper.require(db, self.batch_sha)
        elif self.root.name == first_paper.ROOT:
            raise ValueError("first Paper ledger cannot serve a regular batch")
        self.releases = Releases(self.root / "playbook-releases.sqlite", create=False)
        self.release = self.releases.require(self.settings)
        store = ManagedWakeStore(self.path, batch.protocol, ManagedWakePolicy())
        from .resources import history_bytes

        self.budget_history = ResearchHistory.from_bytes(history_bytes(self.settings))
        store.install_history(self.budget_history)
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS ict_playbook_batch (
                id TEXT PRIMARY KEY, sha TEXT NOT NULL, stop_reason TEXT
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS ict_playbook_attempt (
                task TEXT PRIMARY KEY, batch TEXT NOT NULL, claimed INTEGER NOT NULL,
                result TEXT, finished INTEGER
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS ict_playbook_round (
                task TEXT NOT NULL, ordinal INTEGER NOT NULL, stage TEXT NOT NULL, body TEXT NOT NULL,
                PRIMARY KEY(task,ordinal,stage)
            )""")
            db.execute(
                "CREATE TABLE IF NOT EXISTS ict_playbook_batch_config(id TEXT PRIMARY KEY,body TEXT NOT NULL)"
            )
            configuration = canonical(batch.model_dump())
            db.execute(
                "INSERT OR IGNORE INTO ict_playbook_batch_config VALUES (?,?)",
                (batch.batch_id, configuration),
            )
            if db.execute(
                "SELECT body FROM ict_playbook_batch_config WHERE id=?", (batch.batch_id,)
            ).fetchone() != (configuration,):
                raise ValueError("original playbook batch configuration differs")
            db.execute(
                "INSERT OR IGNORE INTO ict_playbook_batch VALUES (?, ?, NULL)",
                (batch.batch_id, self.batch_sha),
            )
            if (
                db.execute(
                    "SELECT sha FROM ict_playbook_batch WHERE id=?", (batch.batch_id,)
                ).fetchone()[0]
                != self.batch_sha
            ):
                raise ValueError("approved batch identity cannot be changed")

    def connect(self):
        return sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)

    def save_round(self, task, ordinal, stage, body):
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT INTO ict_playbook_round VALUES (?, ?, ?, ?)",
                (task, ordinal, stage, canonical(body)),
            )

    def recover(self, host):
        """Close a stranded host claim only when the original ledger can explain it."""
        task = host.claimed_task()
        if task is None:
            return
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT result FROM ict_playbook_attempt WHERE task=?", (task,)
            ).fetchone()
        if row is not None and row[0] is None:
            return
        # A provider result alone lacks the host's validated delivery and cost receipt.
        if row is None:
            failure = "interrupted_before_provider_claim"
        elif json.loads(row[0]).get("failure") == PAPER_ATTEMPT_UNKNOWN:
            failure = PAPER_ATTEMPT_UNKNOWN
        else:
            failure = "interrupted_before_host_delivery"
        host.receive(task, delivered=self.now(), failure=failure)

    def _claim(self, task, packet, *, review_limit=None):
        if reason := self.entry_gate():
            return None, reason
        if packet.get("version") != self.release.model_dump():
            return None, "task_release_identity_differs"
        slot = None
        if self.first_paper:
            slot = first_paper.slot_for(packet) if review_limit is None else None
            if slot is None:
                return None, "first_paper_task_outside_grant"
        now = self.now()
        b = self.batch
        management = review_limit is None and "management" in packet
        deadline = min(packet["deadline"], b.ends_ms)
        day = datetime.fromtimestamp(now / 1000, NY).date().isoformat()
        if review_limit is None and self.settings.get("retrospective_policy"):
            from .supervisor import session_settings

            session = session_settings(self.settings, day)
            if session is None:
                return None, "batch_or_task_outside_window"
            deadline = min(
                deadline, session[0]["flatten"], self.settings["cost_policy"]["valid_until"]
            )
        if not b.starts_ms <= now < deadline or now < packet["brief"]["asof"]:
            return None, "batch_or_task_outside_window"
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            state = db.execute(
                "SELECT stop_reason FROM ict_playbook_batch WHERE id=?", (b.batch_id,)
            ).fetchone()
            if state is None or state[0]:
                return None, "batch_stopped"
            if db.execute("SELECT 1 FROM ict_playbook_attempt WHERE result IS NULL").fetchone():
                return None, "prior_model_attempt_unresolved"
            if db.execute("SELECT 1 FROM ict_wake_job WHERE outcome IS NULL").fetchone():
                return None, "legacy_model_attempt_unresolved"
            if review_limit is not None:
                from .forward_review import daily_limit, review_usage

                if review_usage(db, day) + review_limit > daily_limit(self.settings):
                    return None, "retrospective_token_budget_exhausted"
            if db.execute("SELECT 1 FROM ict_playbook_attempt WHERE task=?", (task,)).fetchone():
                return None, "model_attempt_already_claimed"
            if (
                db.execute(
                    "SELECT COUNT(*) FROM ict_playbook_attempt WHERE batch=?", (b.batch_id,)
                ).fetchone()[0]
                >= b.max_tasks
            ):
                return None, "batch_budget_exhausted"
            try:
                available = shared_capacity(db, day, self.budget_history, management=management)
            except HistoryIntegrityError:
                return None, "original_research_history_inconsistent"
            if not available:
                return None, "shared_research_budget_exhausted"
            if slot is not None:
                first_paper.require(db, self.batch_sha)
                if reason := first_paper.reserve(db, slot, task):
                    return None, reason
            db.execute(
                "INSERT INTO ict_playbook_attempt VALUES (?, ?, ?, NULL, NULL)",
                (task, b.batch_id, now),
            )
            # Explicit cross-protocol debit. The immutable provider result has its own table.
            db.execute(
                "INSERT INTO ict_wake_job (id,scope,day,payload,outcome) VALUES (?,?,?,?,?)",
                (
                    task,
                    b.protocol,
                    day,
                    canonical(
                        {
                            "protocol": b.protocol,
                            "reasons": [
                                "playbook_model_attempt"
                                if review_limit is None
                                else "playbook_retrospective_attempt"
                            ],
                            "scheduling_context": {
                                "budget_kind": "management" if management else "opportunity"
                            },
                            **(
                                {"reserved_tokens": review_limit}
                                if review_limit is not None
                                else {}
                            ),
                        }
                    ),
                    "playbook_budget_debit",
                ),
            )
        return deadline, None

    def entry_gate(self):
        try:
            self.releases.require(self.settings)
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
            return "release_not_active"
        try:
            with closing(self.connect()) as db:
                row = db.execute(
                    "SELECT stop_reason FROM ict_playbook_batch WHERE id=?", (self.batch.batch_id,)
                ).fetchone()
        except (OSError, sqlite3.Error):
            return "batch_state_unavailable"
        if row is None:
            return "batch_state_unavailable"
        return "batch_stopped" if row[0] else None

    def public_status(self):
        """Current-batch reported usage only; unknown tails are never free calls."""
        with closing(self.connect()) as db:
            rows = db.execute(
                "SELECT a.claimed,a.finished,json_extract(a.result,'$.usage'),json_extract(a.result,'$.audit.usage_observed'),json_extract(w.payload,'$.scheduling_context.budget_kind') "
                "FROM ict_playbook_attempt a LEFT JOIN ict_wake_job w ON w.id=a.task WHERE a.batch=? ORDER BY a.claimed",
                (self.batch.batch_id,),
            ).fetchall()
            stopped = db.execute(
                "SELECT stop_reason FROM ict_playbook_batch WHERE id=?", (self.batch.batch_id,)
            ).fetchone()[0]
        total, known, unknown, incomplete = 0, 0, 0, 0
        for _claimed, _finished, raw, observed, _kind in rows:
            value = json.loads(raw) if raw else None
            if value is None:
                unknown += 1
                incomplete += 1
                value = json.loads(observed) if observed else None
            if value and type(value.get("total_tokens")) is int and value["total_tokens"] >= 0:
                total += value["total_tokens"]
                known += 1
            elif raw:
                unknown += 1
                incomplete += 1
        last = rows[-1] if rows else None
        return {
            "batch_id": self.batch.batch_id,
            "claimed": len(rows),
            "management": sum(row[4] == "management" for row in rows),
            "remaining": max(0, self.batch.max_tasks - len(rows)),
            "reported_total_tokens": total if known else None,
            "unknown_usage": unknown,
            "incomplete": incomplete,
            "stop_reason": stopped,
            "last_elapsed_ms": last[1] - last[0] if last and last[1] is not None else None,
        }

    def __call__(self, packet):
        task = digest(packet)
        try:
            request = request_for(self.batch, packet)
        except ValueError:
            return ModelResult(failure="frozen_input_over_limit")
        return self._execute(task, packet, request, self.batch)

    def _execute(self, task, packet, request, batch, *, output_schema=None, input_tokens=None):
        review = output_schema is not None
        deadline, reason = self._claim(
            task, packet, review_limit=batch.max_reported_tokens if review else None
        )
        if reason:
            return ModelResult(failure=reason)
        if review:
            deadline = min(deadline, self.now() + batch.timeout_seconds * 1000)

        def resolve_output(raw, _catalogue):
            return output_schema.model_validate(raw).model_dump()

        resolver = resolve_output if review else None
        started = self.now()
        remaining = (deadline - started) / 1000
        if remaining <= 0:
            result = ModelResult(failure="expired_before_send")
            called = False
        elif batch.transport is not None:
            result = cli_dialogue(
                batch,
                packet,
                request,
                workspace=self.root / "playbook-cli-runs" / task,
                deadline=deadline,
                now=self.now,
                save_round=lambda ordinal, stage, body: self.save_round(task, ordinal, stage, body),
                resolve_output=resolver,
            )
            called = None if result.usage is None else True
        elif batch.protocol in TOOLS_PROTOCOLS:
            result = tool_dialogue(
                batch,
                packet,
                request,
                deadline=deadline,
                api_key=self.api_key,
                now=self.now,
                send=self.send,
                save_round=lambda ordinal, stage, body: self.save_round(task, ordinal, stage, body),
                resolve_output=resolver,
                input_tokens=input_tokens,
            )
            called = None if result.usage is None else True
        else:
            try:
                response = self.send(request, min(remaining, batch.timeout_seconds), self.api_key)
            except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                result = ModelResult(failure="provider_transport_or_format_failure")
                called = None
            else:
                called = True
                try:
                    result = parse_response(response, batch)
                except (ValueError, KeyError, TypeError, AttributeError):
                    result = ModelResult(failure="provider_response_format_failure")
        finished = self.now()
        result = replace(
            result,
            audit=(result.audit or {})
            | {
                "request_sha256": digest(request),
                "backend": "codex_cli_v1" if self.batch.transport is not None else "responses_api",
            },
        )
        if result.raw is not None and (reason := self.entry_gate()):
            result = replace(result, admission_failure=reason)
        if result.raw is not None and not result.admission_failure:
            try:
                if review:
                    output_schema.model_validate(result.raw)
                    if result.usage and result.usage["output_tokens"] > batch.max_output_tokens:
                        result = replace(result, admission_failure="reported_output_token_limit")
                elif "management" in packet:
                    from .management import ManagementDecision, validate_decision

                    validate_decision(
                        ManagementDecision.model_validate(result.raw), packet, finished
                    )
                else:
                    from .scenarios import validate_entry_mode

                    script = Script.model_validate(result.raw)
                    validate_entry_mode(
                        script, packet["brief"], confirmation="confirmation" in packet
                    )
                    validate_frozen_script(script, packet["brief"], "xyz:XYZ100", finished)
            except ValueError:
                result = replace(
                    result,
                    admission_failure="invalid_review" if review else "invalid_or_late_script",
                )
            if finished >= deadline:
                result = replace(result, admission_failure="provider_reply_after_deadline")
        stop = result.failure or result.admission_failure
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "UPDATE ict_playbook_attempt SET result=?, finished=? WHERE task=?",
                (canonical(result.__dict__), finished, task),
            )
            db.execute(
                "UPDATE ict_wake_job SET receipt=? WHERE id=? AND outcome='playbook_budget_debit'",
                (
                    canonical(
                        {
                            "protocol": self.batch.protocol,
                            "result": {
                                "model_called": called,
                                "metrics": {
                                    "usage": result.usage or {},
                                    "usage_tail_unknown": result.usage is None,
                                    "end_to_end_ms": finished
                                    - (started if review else packet["brief"]["asof"]),
                                },
                            },
                        }
                    ),
                    task,
                ),
            )
            if stop:
                db.execute(
                    "UPDATE ict_playbook_batch SET stop_reason=? WHERE id=?",
                    (stop, self.batch.batch_id),
                )
        return result


def runtime_identity():
    root = Path(__file__).parent
    return digest({p.name: digest(p.read_bytes().hex()) for p in sorted(root.glob("*.py"))})

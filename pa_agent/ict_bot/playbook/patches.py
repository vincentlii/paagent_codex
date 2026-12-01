"""Recorded-answer regression proofs. No model calls, new strategy search or old-code execution."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .playbook_market import Bar
from .runner import canonical, digest, episode_brief, episode_identity, run_episode

RECENT_DAYS = 3


class SessionNotReady(ValueError):
    """The recorded session has not reached a terminal observation watermark."""


def read_session(path):
    from .host import Host

    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        profile = json.loads(db.execute("SELECT body FROM host_profile WHERE id=1").fetchone()[0])
        manifest = json.loads(db.execute("SELECT body FROM host_manifest WHERE id=1").fetchone()[0])
        state = db.execute("SELECT clock,report FROM host_state WHERE id=1").fetchone()
        tasks = [
            {
                "id": identity,
                "packet": json.loads(packet),
                "state": status,
                "envelope": json.loads(envelope) if envelope else None,
            }
            for identity, packet, status, envelope in db.execute(
                "SELECT id,packet,state,envelope FROM tasks ORDER BY id"
            )
        ]
        has_receipts = db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='receipts'"
        ).fetchone()
        receipts = (
            {key: json.loads(raw) for key, raw in db.execute("SELECT task,body FROM receipts")}
            if has_receipts
            else {}
        )
        for task in tasks:
            task["receipt"] = receipts.get(task["id"])
            if task["envelope"] and (
                task["receipt"] is None
                or task["receipt"]["delivered"] != task["envelope"]["delivered"]
            ):
                raise ValueError("patch capture needs the original provider receipt and delivery")
        if (
            state is None
            or state[0] < manifest["flatten"]
            or any(t["state"] in ("queued", "claimed") for t in tasks)
        ):
            raise SessionNotReady(
                "patch capture requires a finished session with no unresolved tasks"
            )
        report = json.loads(state[1])
        if report.get("recovery_required") or any(
            row["status"] in ("open", "pending", "unknown_path") for row in report["paper"]
        ):
            raise SessionNotReady("patch capture cannot ignore live or unknown exposure")
        data = {
            "day": path.stem.removeprefix("session-"),
            "profile": profile,
            "manifest": manifest,
            "until": state[0],
            "report": report,
            "tasks": tasks,
            "bars": [
                json.loads(row[0])
                for row in db.execute("SELECT body FROM observations ORDER BY id")
            ],
            "quotes": [
                json.loads(row[0]) for row in db.execute("SELECT body FROM quotes ORDER BY known")
            ],
            "economic_snapshots": [
                {"known": known, "value": json.loads(body)}
                for known, body in db.execute(
                    "SELECT known,body FROM economic_observations ORDER BY known"
                )
            ],
            "entry_controls": Host.entry_inputs(db),
        }
    if profile["identity"] != report["identity"] or any(
        task["id"] != digest(task["packet"]) for task in tasks
    ):
        raise ValueError("patch capture session or task identity differs")
    if any(t["envelope"] and t["envelope"]["delivered"] > data["until"] for t in tasks):
        raise ValueError("finish processing the original delivered answer before patch capture")
    return data


def source_sessions(state, parent):
    from .supervisor import approved_session_root

    root = approved_session_root(Path(state), parent)
    paths = sorted(root.glob("session-*.sqlite"))[-RECENT_DAYS:]
    if not paths:
        raise ValueError("patch proof needs original recent forward sessions")
    return [read_session(path) for path in paths]


def execution_manifest(session, manifest=None):
    return (manifest or session["manifest"]) | {
        key: session[key] for key in ("quotes", "economic_snapshots", "entry_controls", "until")
    }


def snapshots(bars, manifest, tasks, result):
    """Resolve every snapshot reference to its complete factual body, never erase unknown refs."""
    values = {}

    def add(frozen):
        if frozen["snapshot"] != digest(
            {key: value for key, value in frozen.items() if key != "snapshot"}
        ):
            raise ValueError("recorded snapshot digest differs")
        values[frozen["snapshot"]] = digest(
            {key: value for key, value in frozen.items() if key not in ("identity", "snapshot")}
        )

    for task in tasks:
        add(task["packet"]["brief"])
    for activation in result.get("activations", ()):
        add(activation["frozen"])
    wanted = set()

    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in ("snapshot", "origin_snapshot") and isinstance(item, str):
                    wanted.add(item)
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(result)
    pending = wanted - values.keys()
    if pending:
        times = {
            event[key] for event in result["events"] for key in ("at", "known") if key in event
        }
        for at in sorted(times):
            frozen = episode_brief(bars, manifest, at)
            if frozen["snapshot"] in pending:
                add(frozen)
        if wanted - values.keys():
            raise ValueError("patch proof has unresolved snapshot provenance")
    return values


def signature(result, snapshot_map):
    # Position IDs include the script snapshot, so an otherwise equivalent
    # runtime receives another opaque ID. Bind them to full factual states.
    identities = dict(snapshot_map)
    for event in result["events"]:
        context = event.get("context") if event["event"] == "management_required" else None
        if context:
            factual = {
                key: value for key, value in context.items() if key not in ("position", "revision")
            }
            identities.setdefault(context["position"], "<position:" + digest(factual) + ">")
            identities[context["revision"]] = "<revision:" + digest(factual) + ">"

    def normalize(value):
        if isinstance(value, str):
            return identities.get(value, value)
        if isinstance(value, list):
            return [normalize(item) for item in value]
        if isinstance(value, dict):
            return {
                key: normalize(item)
                for key, item in value.items()
                if not (key == "identity" and "markets" in value and "snapshot" in value)
            }
        return value

    for event in result["events"]:
        if event["event"] == "confirmation_required":
            identities[event["id"]] = (
                "<confirmation:"
                + digest(normalize({key: value for key, value in event.items() if key != "id"}))
                + ">"
            )
    return normalize(
        {
            "version": result["version"],
            "paper": result["paper"],
            "events": [
                {key: value for key, value in event.items() if key != "id"}
                for event in result["events"]
                if event["event"] != "path_outage"
            ],
            "activations": result.get("activations", []),
            "armed": result.get("armed", []),
            "risk": result.get("risk"),
            "entry_authority": result.get("entry_authority"),
            **(
                {"pending_confirmation": result["pending_confirmation"]}
                if "pending_confirmation" in result
                else {}
            ),
        }
    )


def capture(state, settings, parent, budget):
    from .model import runtime_identity
    from .supervisor import exclusive_host

    with exclusive_host(Path(state)):
        sessions = source_sessions(state, parent)
    recorded = []
    for session in sessions:
        manifest = execution_manifest(session)
        if (
            session["profile"]["identity"] != episode_identity(manifest)
            or session["manifest"].get("release") != settings["release"]
        ):
            raise ValueError(
                "capture must run on the original approved implementation and settings"
            )
        bars = [Bar(**row) for row in session["bars"]]
        for task in session["tasks"]:
            if task["envelope"] and canonical(
                revalidate(task, task["packet"]["brief"], session["manifest"])
            ) != canonical(task["envelope"]):
                raise ValueError("original raw answer does not reproduce its Host disposition")
        decisions = sorted(
            (task["envelope"] for task in session["tasks"] if task["envelope"]),
            key=lambda row: row["delivered"],
        )
        result = run_episode(bars, manifest, decisions)
        original = signature(
            session["report"], snapshots(bars, manifest, session["tasks"], session["report"])
        )
        repeated = signature(result, snapshots(bars, manifest, session["tasks"], result))
        if digest(original) != digest(repeated):
            raise ValueError("original recorded orders do not reproduce before the patch")
        recorded.append({"inputs": session, "signature": original})
        transport = transport_metadata(
            budget, state, settings, session["tasks"], runtime_sha=runtime_identity()
        )
        recorded[-1]["transport"] = transport
        recorded[-1]["model_views"] = model_views(session["tasks"], transport)
    if not any(
        event["event"] == "admitted" for row in recorded for event in row["signature"]["events"]
    ):
        raise ValueError("no-order-only sessions cannot prove execution equivalence")
    return {
        "protocol": "ict_patch_capture_v1",
        "parent": parent,
        "runtime": runtime_identity(),
        "state": str(Path(state).resolve()),
        "budget": str(Path(budget).resolve()),
        "settings_sha256": digest(settings),
        "recent_days": RECENT_DAYS,
        "sessions": recorded,
    }


@contextmanager
def source_guard(captured):
    from .supervisor import exclusive_host

    state = Path(captured["state"])
    with exclusive_host(state):
        current = source_sessions(state, captured["parent"])
        if digest(current) != digest([row["inputs"] for row in captured["sessions"]]):
            raise ValueError("recent recorded sessions changed after patch capture")
        for row in captured["sessions"]:
            if digest(
                transport_metadata(
                    captured["budget"],
                    captured["state"],
                    None,
                    row["inputs"]["tasks"],
                    profile_sha=captured["settings_sha256"],
                    runtime_sha=captured["runtime"],
                )
            ) != digest(row["transport"]):
                raise ValueError("original provider evidence changed after patch capture")
        yield


def source_unchanged(captured):
    with source_guard(captured):
        pass


def verify(captured, settings):
    from .releases import fingerprint
    from .supervisor import session_settings

    source_unchanged(captured)
    checks = []
    for row in captured["sessions"]:
        source = row["inputs"]
        manifest, opening = session_settings(settings, source["day"])
        manifest |= {
            key: source["manifest"][key]
            for key in ("risk_history", "risk_stop")
            if key in source["manifest"]
        }
        if opening != source["profile"]["opening"] or canonical(manifest) != canonical(
            source["manifest"]
        ):
            raise ValueError("patch changes frozen session, risk or execution configuration")
        manifest = execution_manifest(source, manifest)
        bars = [Bar(**item) for item in source["bars"]]
        tasks, decisions = [], []
        from .scenario_engine import Session

        session = Session(bars, manifest)
        for old in sorted(
            source["tasks"], key=lambda task: (task["packet"]["brief"]["asof"], task["id"])
        ):
            task = json.loads(canonical(old))
            original = task["packet"]["brief"]
            session.advance(original["asof"])
            # Host.claim reads the canonical JSON packet back from SQLite. Preserve
            # that boundary, including deterministic dictionary traversal in views.
            frozen = json.loads(canonical(episode_brief(bars, manifest, original["asof"])))
            if canonical(
                {k: v for k, v in original.items() if k not in ("identity", "snapshot")}
            ) != canonical({k: v for k, v in frozen.items() if k not in ("identity", "snapshot")}):
                raise ValueError("patch changes model-visible facts or their provenance")
            task["packet"]["brief"] = frozen
            if old["packet"].get("wake") == "afternoon_replan":
                from .host import replan_material

                task["packet"].update(
                    replan_material(session.report(original["asof"]), tasks, original["asof"])
                )
            bindings = rebind_management(old, task, session, source["report"])
            bindings.update(rebind_confirmation(old, task, session, source["report"]))
            bindings[original["snapshot"]] = frozen["snapshot"]
            if (
                task["receipt"] is not None
                and isinstance(task["receipt"]["raw"], dict)
                and task["receipt"]["raw"].get("snapshot") == original["snapshot"]
            ):
                task["receipt"]["raw"]["snapshot"] = frozen["snapshot"]
            if task["envelope"]:
                task["envelope"] = revalidate(task, frozen, manifest, bindings=bindings)
                decisions.append(task["envelope"])
                session.receive(task["envelope"])
            tasks.append(task)
        result = run_episode(bars, manifest, sorted(decisions, key=lambda item: item["delivered"]))
        if digest(model_views(tasks, row["transport"], original_tasks=source["tasks"])) != digest(
            row["model_views"]
        ):
            raise ValueError(
                "patch changes model instructions, schema, compact input or tool delivery"
            )
        actual = signature(result, snapshots(bars, manifest, tasks, result))
        if digest(actual) != digest(row["signature"]):
            raise ValueError("patch changes orders, gates, fills, management or accounting")
        checks.append(
            {
                "day": source["day"],
                "source_sha256": digest(source),
                "signature_sha256": digest(actual),
            }
        )
    return {
        "protocol": "ict_patch_equivalence_v1",
        "parent": captured["parent"],
        "candidate_fingerprint": fingerprint(settings),
        "capture_sha256": digest(captured),
        "checks": checks,
        "equivalent": True,
        "scope": "Recorded recent sessions only; manual code review and approval remain required.",
    }


def rebind_management(old, task, session, original_report):
    """Replace only opaque identities after exact causal state/event equality."""
    from .management import paper_context

    if "management" not in old["packet"]:
        return {}
    before = old["packet"]["management"]
    if session.trade is None or session.trade.status != "open":
        raise ValueError("patch changes the managed open position")
    after = paper_context(session.trade)
    if digest({k: v for k, v in before.items() if k not in ("position", "revision")}) != digest(
        {k: v for k, v in after.items() if k not in ("position", "revision")}
    ):
        raise ValueError("patch changes management position, stop, target or quantity")
    event = next(
        (
            event
            for event in original_report["events"]
            if event["id"] == old["packet"]["management_event"]
        ),
        None,
    )
    if (
        event is None
        or event["event"] != "management_required"
        or old["packet"]["wake"] != "manage:" + event["id"]
    ):
        raise ValueError("original management event provenance is unavailable")

    def same(item):
        return {k: v for k, v in item.items() if k not in ("id", "context")}

    current = [
        item
        for item in session.events
        if item["event"] == "management_required"
        and digest(same(item)) == digest(same(event))
        and digest(item["context"]) == digest(after)
    ]
    if (
        len(current) != 1
        or digest(old["packet"]["management_trigger"]) != digest(event["provenance"])
        or old["packet"]["deadline"] != event["deadline"]
    ):
        raise ValueError("patch changes management event, cause or deadline")
    task["packet"] |= {
        "management": after,
        "management_event": current[0]["id"],
        "wake": "manage:" + current[0]["id"],
    }
    return {before[key]: after[key] for key in ("position", "revision")}


def rebind_confirmation(old, task, session, original_report):
    if "confirmation_event" not in old["packet"]:
        return {}
    before = old["packet"]
    previous = next(
        (
            event
            for event in original_report["events"]
            if event["id"] == before["confirmation_event"]
        ),
        None,
    )
    pending = session.pending_confirmation
    if (
        previous is None
        or previous["event"] != "confirmation_required"
        or pending is None
        or before["wake"] != "confirm:" + previous["id"]
        or digest(before["confirmation"]) != digest(previous["expected"])
    ):
        raise ValueError("patch confirmation original event or pending state is unavailable")
    current = pending.event

    def factual(event):
        return event | {
            "id": "<event>",
            "expected": event["expected"] | {"snapshot": "<snapshot>"},
        }

    if digest(factual(previous)) != digest(factual(current)):
        raise ValueError("patch changes confirmation bound order, cause or original deadline")
    from .replay_confirmation import project_confirmation

    index = session.events.index(current)
    _, trigger = project_confirmation(
        current, session.events[index - 1], task["packet"]["brief"], None, session.markets[0]
    )
    if (
        digest(trigger) != digest(before["confirmation_trigger"])
        or not task["packet"]["brief"]["asof"] == current["known"]
        or not current["known"] < before["deadline"] <= current["deadline"]
    ):
        raise ValueError("patch changes confirmation trigger delivery or response window")
    task["packet"] |= {
        "confirmation_event": current["id"],
        "confirmation": current["expected"],
        "confirmation_trigger": trigger,
        "wake": "confirm:" + current["id"],
    }
    return {previous["id"]: current["id"]}


def revalidate(task, frozen, manifest, *, bindings=None):
    from .host import decision_envelope

    receipt = task["receipt"]
    raw = json.loads(canonical(receipt["raw"]))
    if isinstance(raw, dict) and raw.get("snapshot") == task["packet"]["brief"]["snapshot"]:
        raw["snapshot"] = frozen["snapshot"]
    # Rebuilt packets already carry the new snapshot. The raw receipt retains
    # its original one; bind only explicitly matched old/new identities.
    if isinstance(raw, dict):
        for key in ("snapshot", "position", "revision"):
            if isinstance(raw.get(key), str) and raw[key] in (bindings or {}):
                raw[key] = bindings[raw[key]]
    return decision_envelope(
        task["packet"] | {"brief": frozen},
        engine=manifest["engine"],
        raw=raw,
        failure=receipt["failure"],
        admission_failure=receipt["admission_failure"],
        delivered=receipt["delivered"],
    )


def transport_metadata(
    budget, state, settings, tasks, *, profile_sha=None, runtime_sha=None, renewed_batches=False
):
    from ..research_batch import state_identity

    result = {}
    with closing(
        sqlite3.connect(
            (Path(budget) / "observations.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        db.execute("BEGIN")
        if (
            not renewed_batches
            and db.execute("SELECT 1 FROM ict_playbook_attempt WHERE result IS NULL").fetchone()
        ):
            raise ValueError("patch capture cannot ignore unresolved provider calls")
        for task in tasks:
            receipt = task["receipt"]
            if receipt is None or receipt["raw"] is None:
                continue
            row = db.execute(
                "SELECT result,claimed,finished,ict_playbook_batch.sha,ict_playbook_batch_config.body FROM ict_playbook_attempt JOIN ict_playbook_batch ON ict_playbook_batch.id=ict_playbook_attempt.batch JOIN ict_playbook_batch_config ON ict_playbook_batch_config.id=ict_playbook_attempt.batch WHERE task=?",
                (task["id"],),
            ).fetchone()
            if row is None or row[0] is None:
                raise ValueError("patch needs original model result and frozen batch configuration")
            returned, configuration = json.loads(row[0]), json.loads(row[4])
            approved_settings = settings
            if renewed_batches and "batch_id" in settings["model_batch"]:
                approved_settings = settings | {
                    "model_batch": settings["model_batch"] | {"batch_id": configuration["batch_id"]}
                }
            if (
                canonical(returned["raw"]) != canonical(receipt["raw"])
                or digest(configuration) != row[3]
                or configuration["profile_sha256"] != (profile_sha or digest(approved_settings))
                or configuration["state_sha256"] != state_identity(Path(state))
                or configuration["budget_root_sha256"] != state_identity(Path(budget))
                or configuration["runtime_sha256"] != runtime_sha
                or not configuration["approved_for_execution"]
                or not configuration["starts_ms"] <= row[1] < configuration["ends_ms"]
                or not task["packet"]["brief"]["asof"] <= row[1] <= row[2] <= receipt["delivered"]
            ):
                raise ValueError("patch provider lineage differs from the original Host receipt")
            result[task["id"]] = {
                "batch": configuration,
                "result": returned,
                "claimed": row[1],
                "finished": row[2],
            }
    return result


def model_views(tasks, transport, *, original_tasks=None):
    from .model import TOOLS_PROTOCOL, Batch, request_for, tool_dialogue

    originals = {task["id"]: task for task in (original_tasks or tasks)}
    views = {}
    for task in tasks:
        if task["id"] not in transport:
            continue
        metadata = transport[task["id"]]
        batch = Batch.model_validate(metadata["batch"])
        original = originals[task["id"]]["packet"]["brief"]
        frozen = task["packet"]["brief"]
        source_snapshot = original["snapshot"]
        target_snapshot = frozen["snapshot"]
        replace_ids = {
            source_snapshot: "<snapshot>",
            target_snapshot: "<snapshot>",
            original["identity"]: "<episode>",
            frozen["identity"]: "<episode>",
        }
        before = originals[task["id"]]["packet"]
        if before.get("wake") == "afternoon_replan":
            for prior in tasks:
                if prior["packet"]["brief"]["asof"] >= frozen["asof"]:
                    continue
                source = originals[prior["id"]]["packet"]["brief"]
                target = prior["packet"]["brief"]
                reference = (
                    "<prior-snapshot:"
                    + digest(
                        {
                            key: value
                            for key, value in target.items()
                            if key not in ("identity", "snapshot")
                        }
                    )
                    + ">"
                )
                replace_ids[source["snapshot"]] = reference
                replace_ids[target["snapshot"]] = reference
        if "management" in before:
            for field in ("position", "revision"):
                replace_ids[before["management"][field]] = "<management-" + field + ">"
                replace_ids[task["packet"]["management"][field]] = "<management-" + field + ">"
            replace_ids[before["management_event"]] = "<management-event>"
            replace_ids[task["packet"]["management_event"]] = "<management-event>"
        if "confirmation_event" in before:
            replace_ids[before["confirmation_event"]] = "<confirmation-event>"
            replace_ids[task["packet"]["confirmation_event"]] = "<confirmation-event>"

        def normalize(value, replace_ids=replace_ids):
            encoded = canonical(value)
            for key, replacement in replace_ids.items():
                encoded = encoded.replace(key, replacement)
            return json.loads(encoded)

        request = request_for(batch, task["packet"])
        requests = []
        if batch.transport is not None:
            from .cli_transport import verify_audit
            from .compact import FrozenCatalogue

            audit = metadata["result"].get("audit") or {}
            original_request = request_for(batch, before)
            if (
                audit.get("transport") != batch.transport.model_dump()
                or audit.get("request_sha256") != digest(original_request)
                or not isinstance(audit.get("original_raw"), dict)
            ):
                raise ValueError(
                    "patch needs original CLI input, first answer and transport identity"
                )
            original_catalogue, evidence = verify_audit(
                {
                    "request": original_request,
                    "request_sha256": digest(original_request),
                    "brief": original,
                },
                audit.get("evidence", {}),
                client_calls=audit.get("client_receipts"),
            )
            first = audit["original_raw"]
            if batch.protocol == TOOLS_PROTOCOL:
                resolved = (
                    original_catalogue.resolve_management(first)
                    if "management" in before
                    else original_catalogue.resolve(first)
                )
                if canonical(resolved) != canonical(metadata["result"]["raw"]):
                    raise ValueError("original CLI answer or citation authority differs")
            current_catalogue = FrozenCatalogue(frozen)
            current_catalogue.brief()
            requests.append(normalize(request))
            for call in evidence["calls"]:
                if call["tool"] == "get_context":
                    delivered = {key: request[key] for key in ("instructions", "input", "text")}
                    requests.append(normalize({"tool": "get_context", "value": delivered}))
                else:
                    arguments = json.loads(canonical(call["arguments"]))
                    if arguments.get("snapshot") == source_snapshot:
                        arguments["snapshot"] = target_snapshot
                    delivered = current_catalogue.call(call["tool"], canonical(arguments))
                    requests.append(
                        normalize(
                            {"tool": call["tool"], "arguments": arguments, "output": delivered}
                        )
                    )
            replayed = json.loads(canonical(first))
            if replayed.get("snapshot") == source_snapshot:
                replayed["snapshot"] = target_snapshot
            if "management" in before:
                for field in ("position", "revision"):
                    if replayed.get(field) == before["management"][field]:
                        replayed[field] = task["packet"]["management"][field]
            if batch.protocol == TOOLS_PROTOCOL:
                replayed = (
                    current_catalogue.resolve_management(replayed)
                    if "management" in before
                    else current_catalogue.resolve(replayed)
                )
            if normalize(replayed) != normalize(task["receipt"]["raw"]):
                raise ValueError("patch changes the recorded CLI answer or citation authority")
        elif batch.protocol == TOOLS_PROTOCOL:
            responses = metadata["result"].get("audit", {}).get("responses")
            if not responses:
                raise ValueError("patch needs original tool responses")
            responses = iter(responses)

            def send(
                outgoing,
                *_,
                requests=requests,
                responses=responses,
                source_snapshot=source_snapshot,
                target_snapshot=target_snapshot,
                normalizer=normalize,
                original_packet=before,
                target_packet=task["packet"],
            ):
                requests.append(normalizer(outgoing))
                response = json.loads(canonical(next(responses)))
                for item in response.get("output", []):
                    if item.get("type") == "function_call":
                        arguments = json.loads(item["arguments"])
                        if arguments.get("snapshot") == source_snapshot:
                            arguments["snapshot"] = target_snapshot
                        item["arguments"] = canonical(arguments)
                    if item.get("type") == "message":
                        for content in item.get("content", []):
                            if content.get("type") == "output_text":
                                raw = json.loads(content["text"])
                                if raw.get("snapshot") == source_snapshot:
                                    raw["snapshot"] = target_snapshot
                                if "management" in original_packet:
                                    for field in ("position", "revision"):
                                        if raw.get(field) == original_packet["management"][field]:
                                            raw[field] = target_packet["management"][field]
                                content["text"] = canonical(raw)
                return response

            result = tool_dialogue(
                batch,
                task["packet"],
                request,
                deadline=task["packet"]["deadline"],
                api_key="offline-replay",
                now=lambda metadata=metadata: metadata["claimed"],
                send=send,
            )
            expected = json.loads(canonical(task["receipt"]["raw"]))
            expected["snapshot"] = target_snapshot
            if normalize(result.raw) != normalize(expected):
                raise ValueError("patch changes the recorded tool result or reference permissions")
        else:
            requests.append(normalize(request))
        views[task["id"]] = requests
    return views

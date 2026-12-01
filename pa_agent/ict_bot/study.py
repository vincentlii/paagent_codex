"""Offline ICT observation and full effective-knowledge inspection commands.

This entry point reserves research observations only. It has no model client,
exchange client or order submission path. A reserved observation must later be
reconciled by the independent runner; repeating it never calls a model.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from pa_agent.ict_bot import catalog as loader
from pa_agent.ict_bot.delivery import CURATED, DIRECT_TRANSPORTS, TRANSPORTS
from pa_agent.ict_bot.snapshot import Candle, build_packet
from pa_agent.ict_bot.wake import Observation, Session, WakePolicy, WakeResult

PROJECT = Path(__file__).resolve().parents[2]
CATALOG = PROJECT / "ict_bot/application/catalog.json"
SOURCE = PROJECT / "ict_bot/knowledge_base/releases/0.5.0-experience-and-claim-boundaries"
SOURCE_MANIFEST = "c1b10b8fa76270724c2a08c2d880ebc8c9a2ef2587337793754a6fbd9c82cfa6"


def runtime_digest():
    """Freeze the actual local ICT implementation, not only its model settings."""
    root = Path(__file__).resolve().parent
    members = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.glob("*.py"))
    }
    return hashlib.sha256(json.dumps(members, sort_keys=True).encode()).hexdigest()


def _module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError(f"unavailable module: {name}")
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def load_knowledge(catalog_path=CATALOG, source_root=SOURCE, *, include_reference=False):
    """Read the source-pinned complete baseline, including current corrections.

    Every Python reader, including nested archived readers, is hashed before
    importing any release code. The release validator then verifies all data
    members. Never execute a reader merely because its filename matches.
    """
    source_root = Path(source_root)
    raw = (source_root / "manifest.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_MANIFEST:
        raise ValueError("source manifest differs from pinned ICT knowledge")
    manifest = json.loads(raw)
    reader = source_root / "experience_tool.py"
    member = next((x for x in manifest["members"] if x["path"] == reader.name), None)
    if member is None or hashlib.sha256(reader.read_bytes()).hexdigest() != member["sha256"]:
        raise ValueError("knowledge reader identity differs from manifest")
    for member in manifest["members"]:
        if not member["path"].endswith(".py"):
            continue
        path = (source_root / member["path"]).resolve()
        if not path.is_relative_to(source_root.resolve()) or (
            hashlib.sha256(path.read_bytes()).hexdigest() != member["sha256"]
        ):
            raise ValueError("nested knowledge reader identity differs from manifest")
    catalog = loader.load_catalog(catalog_path, source_root=source_root)
    tool = _module(reader, "ict_frozen_experience_reader")
    knowledge = tool.model_read(source_root, profile_id="study_all")
    result = {
        "schema_version": "ict_study_knowledge_v1",
        "catalog": catalog,
        "catalog_sha256": hashlib.sha256(Path(catalog_path).read_bytes()).hexdigest(),
        "knowledge": knowledge,
        "runtime_ready": False,
        "trade_authorization": False,
        "note": "Full research reading baseline; production latency and quality are not validated.",
    }
    if include_reference:
        snapshot, parent = tool.parent(source_root)
        course, units, _ = parent.content(snapshot)
        roots = [identity for identity, row in units.items() if not row.get("research_branch")]
        cases = [row["id"] for row in parent.rows(course, "cases.jsonl")]
        reference = tool.model_read(
            source_root, profile_id="study_all", unit_ids=roots, case_ids=cases
        )
        if reference["research_branch_unit_ids"] or any(
            row["id"] == "ICT-C21" for row in reference["full_concepts"]
        ):
            raise ValueError("research-only branch entered the core reference closure")
        result["reference_knowledge"] = reference
    return result


def load_curated_knowledge(catalog_path=CATALOG, source_root=SOURCE):
    """Load the pinned new edition and explicit reviewed delivery inputs once."""
    from .application_knowledge import RELEASE, ApplicationKnowledge
    from .audit_scope import load_audit_scope
    from .curated import CuratedKnowledge
    from .discovery import build_index
    from .support import SupportScope

    application = Path(catalog_path).parent
    curated = CuratedKnowledge.load(
        Path(source_root).parent / "0.6.1-curated-teaching-research", source_root=source_root
    )
    support = SupportScope.load(application / "support_scope.json")
    catalog_bytes = Path(catalog_path).read_bytes()
    if (
        hashlib.sha256(catalog_bytes).hexdigest()
        != json.loads(support.freeze())["legacy_catalog_sha256"]
    ):
        raise ValueError("curated catalog identity differs")
    audit_bytes = (application / "audit_scope.json").read_bytes()
    terms_bytes = (application / "discovery_terms.json").read_bytes()
    state = curated.freeze()
    load_audit_scope(audit_bytes, state)
    build_index(state, terms_bytes)
    applied = ApplicationKnowledge.load(Path(source_root).parent / RELEASE, curated_state=state)
    return {
        "schema_version": "ict_curated_study_knowledge_v1",
        "curated": curated,
        "support": support,
        "catalog": json.loads(catalog_bytes),
        "catalog_sha256": hashlib.sha256(catalog_bytes).hexdigest(),
        "catalog_bytes": catalog_bytes,
        "audit_scope_bytes": audit_bytes,
        "discovery_terms_bytes": terms_bytes,
        "application_knowledge": applied,
    }


def inspect_input(
    payload,
    *,
    state_path,
    catalog_path=CATALOG,
    source_root=SOURCE,
    knowledge_bundle=None,
    knowledge_delivery="full_research_v1",
    evidence_transport="code_mode_pages_v1",
    wake_policy=None,
    execution_state_status=None,
    reserve=True,
):
    if type(reserve) is not bool:
        raise ValueError("explicit observation reserve flag required")
    fields = {
        "schema_version",
        "cutoff_ms",
        "frozen_at_ms",
        "session",
        "required_windows",
        "bars",
        "profile",
    }
    enriched = payload.get("schema_version") == "ict_study_input_v2"
    if enriched:
        fields |= {"market_context", "data_profile"}
    if set(payload) != fields or payload["schema_version"] not in (
        "ict_study_input_v1",
        "ict_study_input_v2",
    ):
        raise ValueError("unknown study input version or fields")
    if enriched:
        from .market_context import DATA_PROFILE, PROFILE_WINDOWS, validate_context

        if (
            knowledge_delivery != CURATED
            or payload["data_profile"] != DATA_PROFILE
            or payload["required_windows"] != PROFILE_WINDOWS
        ):
            raise ValueError("structured market profile differs from its frozen data scope")
        observations = validate_context(
            payload["market_context"], frozen_at_ms=payload["frozen_at_ms"]
        )["observations"]
        if {(r.get("symbol"), r.get("endpoint")) for r in observations} != {
            (symbol, endpoint)
            for symbol in PROFILE_WINDOWS
            for endpoint in ("instruments", "ticker", "funding-rate")
        }:
            raise ValueError("structured market profile lacks its public instrument context")
    profile = payload["profile"]
    expected = {
        "bot_id": "zeussy_ict",
        "model": "gpt-6-luna",
        "effort": "xhigh",
        "mode": "offline_observation",
        "market_applicability_verified": False,
    }
    if profile != expected:
        raise ValueError("unsupported read-only study profile")
    knowledge = (
        knowledge_bundle
        if knowledge_bundle is not None
        else (
            load_curated_knowledge(catalog_path, source_root)
            if knowledge_delivery == CURATED
            else load_knowledge(catalog_path, source_root)
        )
    )
    from pa_agent.ict_bot.delivery import POLICIES

    if knowledge_delivery not in (*POLICIES, CURATED):
        raise ValueError("unknown knowledge delivery identity")
    from pa_agent.ict_bot.delivery import LAYERED

    if evidence_transport not in TRANSPORTS or (
        evidence_transport in DIRECT_TRANSPORTS and knowledge_delivery not in (LAYERED, CURATED)
    ):
        raise ValueError("unsupported study evidence transport")
    manifest_sha = SOURCE_MANIFEST
    from .managed_wake import ManagedWakePolicy, wake_store

    policy = wake_policy or (ManagedWakePolicy() if knowledge_delivery == CURATED else WakePolicy())
    scheduling_identity = (
        {"scheduling_policy": asdict(policy)} if isinstance(policy, ManagedWakePolicy) else {}
    )
    if knowledge_delivery == CURATED:
        from .curated import EDITION_MANIFEST

        if (
            knowledge.get("schema_version") != "ict_curated_study_knowledge_v1"
            or knowledge["curated"].manifest_sha256 != EDITION_MANIFEST
            or evidence_transport != "direct_mcp_batches_v1"
        ):
            raise ValueError("curated observation requires its verified bundle and transport")
        manifest_sha = EDITION_MANIFEST
    transport_identity = (
        {}
        if evidence_transport == "code_mode_pages_v1"
        else {"evidence_transport": evidence_transport}
    )
    applied_identity = (
        {"application_manifest_sha256": knowledge["application_knowledge"].manifest_sha256}
        if knowledge.get("application_knowledge") is not None else {}
    )
    profile_bytes = json.dumps(
        {
            "profile": profile,
            "knowledge_delivery": knowledge_delivery,
            **applied_identity,
            **transport_identity,
            **scheduling_identity,
            **({"data_profile": payload["data_profile"]} if enriched else {}),
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    profile_digest = hashlib.sha256(profile_bytes).hexdigest()
    runtime_sha256 = runtime_digest()
    candles = [Candle.from_dict(row) for row in payload["bars"]]
    session = Session(**payload["session"]) if payload["session"] is not None else None
    packet = build_packet(
        cutoff_ms=payload["cutoff_ms"],
        frozen_at_ms=payload["frozen_at_ms"],
        bars=candles,
        required_windows=payload["required_windows"],
        knowledge_digest=manifest_sha,
        profile_digest=profile_digest,
        # Research safety policy: unfilled entries never outlive this explicit
        # session. This does not force an already-open position to close.
        entry_hard_expiry_ms=(
            session.close_ms if session and session.close_ms > payload["frozen_at_ms"] else None
        ),
        market_context=payload["market_context"] if enriched else None,
    )
    value = packet.to_dict()
    wake = WakeResult("unavailable_input")
    scope = hashlib.sha256(
        json.dumps(
            {
                "bot_id": "zeussy_ict",
                "profile": profile_digest,
                "knowledge": manifest_sha,
                "catalog": knowledge["catalog_sha256"],
                "runtime": runtime_sha256,
                "knowledge_delivery": knowledge_delivery,
                "required_windows": payload["required_windows"],
                **transport_identity,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    scheduling_context = None
    if value["data_ready"] and not reserve:
        wake=WakeResult("not_reserved")
        packet_digest=packet.digest
    elif value["data_ready"]:
        bar = next(
            row
            for row in value["facts"]
            if row["symbol"] == "US100-USDT-SWAP"
            and row["timeframe"] == "5m"
            and row["close_ms"] == value["cutoff_ms"]
        )
        store = wake_store(Path(state_path), scope, policy)
        wake = store.observe(
            session,
            Observation(
                bar["symbol"],
                value["cutoff_ms"],
                value["frozen_at_ms"],
                Decimal(bar["low"]),
                Decimal(bar["high"]),
                Decimal(bar["close"]),
            ),
            frozen_context={
                "packet": value,
                "packet_digest": packet.digest,
                "catalog_sha256": knowledge["catalog_sha256"],
                "knowledge_manifest_sha256": manifest_sha,
                **applied_identity,
                "runtime_sha256": runtime_sha256,
                "knowledge_delivery": knowledge_delivery,
                **transport_identity,
                **scheduling_identity,
                **(
                    {"execution_state_status": execution_state_status}
                    if scheduling_identity
                    else {}
                ),
            },
        )
        if wake.job_id:
            scheduling_context = store.job(wake.job_id).get("scheduling_context")
        else:
            scheduling_context = None
        if wake.status == "duplicate" and wake.job_id:
            original = store.job(wake.job_id)["frozen_context"]
            value = original["packet"]
            packet_digest = original["packet_digest"]
        else:
            packet_digest = packet.digest
    else:
        packet_digest = packet.digest
    return {
        "schema_version": "ict_offline_observation_result_v1",
        "packet": value,
        "packet_digest": packet_digest,
        "scope": scope,
        "knowledge_manifest_sha256": manifest_sha,
        **applied_identity,
        "catalog_sha256": knowledge["catalog_sha256"],
        "runtime_sha256": runtime_sha256,
        "wake": asdict(wake),
        "knowledge_delivery": knowledge_delivery,
        **transport_identity,
        **scheduling_identity,
        **(
            {"scheduling_context": scheduling_context}
            if value["data_ready"] and scheduling_context is not None
            else {}
        ),
        "model_called": False,
        "exchange_execution_enabled": False,
        "runtime_ready": False,
        "catalog_summary": {
            "candidate_families": len(knowledge["catalog"]["models"]),
            "scenario_branches": len(knowledge["catalog"]["scenarios"]),
            "management_intents": len(knowledge["catalog"]["management_actions"]),
            "source_cases": len(knowledge["catalog"]["case_assignments"]),
            "unresolved_claims": len(knowledge["catalog"]["claim_links"]),
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=("knowledge", "observe", "simulate", "collect", "curated")
    )
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--publish-status", action="store_true")
    parser.add_argument("--edition", type=Path)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--unit")
    selection.add_argument("--case")
    selection.add_argument("--condition")
    selection.add_argument("--concept")
    args = parser.parse_args(argv)
    if args.command == "curated":
        from pa_agent.ict_bot.curated import CuratedKnowledge

        if args.edition is None:
            parser.error("curated requires explicit --edition")
        frozen = CuratedKnowledge.load(args.edition, source_root=args.source)
        result = {
            "release_id": "0.6.1-curated-teaching-research",
            "knowledge_manifest_sha256": frozen.manifest_sha256,
            "reading": frozen.read(
                unit_id=args.unit,
                case_id=args.case,
                condition_id=args.condition,
                concept_id=args.concept,
            ),
            "model_called": False,
            "exchange_execution_enabled": False,
            "runtime_ready": False,
        }
    elif args.command == "knowledge":
        knowledge = load_knowledge(args.catalog, args.source)
        result = {
            "schema_version": knowledge["schema_version"],
            "catalog_sha256": knowledge["catalog_sha256"],
            "source_manifest_sha256": SOURCE_MANIFEST,
            "effective_units": len(knowledge["knowledge"]["effective_units"]),
            "experience_cards": len(knowledge["knowledge"]["full_experiences"]),
            "claim_boundaries": len(knowledge["knowledge"]["claim_boundaries"]),
            "reading_bytes": len(json.dumps(knowledge, ensure_ascii=False).encode()),
            "runtime_ready": False,
        }
    elif args.command == "simulate":
        from pa_agent.ict_bot.replay import replay

        if args.input is None:
            parser.error("simulate requires --input")
        result = replay(json.loads(args.input.read_text(encoding="utf-8")))
    elif args.command == "collect":
        from pa_agent.ict_bot.market import OkxStudySource

        if args.input is None:
            parser.error("collect requires --input with explicit required_windows")
        request = json.loads(args.input.read_text(encoding="utf-8"))
        if set(request) != {"required_windows"}:
            parser.error("collect input only accepts required_windows")
        source = OkxStudySource()
        try:
            result = source.collect(request["required_windows"])
        finally:
            source.disconnect()
    else:
        if args.input is None or args.state is None:
            parser.error("observe requires --input and an ICT-only --state path")
        result = inspect_input(
            json.loads(args.input.read_text(encoding="utf-8")),
            state_path=args.state,
            catalog_path=args.catalog,
            source_root=args.source,
        )
        if args.publish_status:
            from pa_agent.config.paths import resolve_runtime_paths
            from pa_agent.ict_bot.presentation import publish_observation

            publish_observation(resolve_runtime_paths(), result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()

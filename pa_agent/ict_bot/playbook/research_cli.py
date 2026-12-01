"""Offline command entry point for registered playbook studies."""

import argparse
import json
import os
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path

from .baselines import Baselines
from .diagnostics import DiagnosticPlan, Diagnostics
from .replay_model import ReplayBatch, ReplayModel
from .replay_source import ReplayArchive, ReplaySource, read_replay_store
from .research import PRIMARY_REPLAY_CASE, Assessment, Case, ReplayStudies, Study, Teaching
from .runner import canonical, digest


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def run_replay_model(args, study, root, parser):
    recovery = args.operation == "close-unknown-replay-call"
    with ExitStack() as resources:
        sources = None
        if not recovery and (args.store is not None or args.manifest is not None):
            if args.store is None or args.manifest is None:
                parser.error("provide both replay store and frozen manifest for intraday events")
            frozen_manifest = read(args.manifest)
            archive = None

            @lru_cache(maxsize=1)
            def sources(episode):
                nonlocal archive
                if args.execute and args.all and archive is None:
                    archive = resources.enter_context(
                        ReplayArchive(args.store, study.profile["data_sha256"])
                    )
                return ReplaySource(study, archive or args.store, frozen_manifest, episode)

        model = ReplayModel(
            study,
            root,
            ReplayBatch.model_validate(read(args.batch)),
            recovery_only=recovery,
            sources=sources,
        )
        if recovery:
            return model.close_unknown(args.case_id)

        result = model.preflight()
        if not args.execute:
            return result
        credential = os.environ.get("ICT_PLAYBOOK_REPLAY_OPENAI_API_KEY")
        attempts = []
        while True:
            step = model.run_next(credential)
            attempts.append(step)
            if not args.all or step["state"] != "timely_decision":
                return result | {"attempts": attempts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "database", help="forward database path, or 'historical' for the replay registry"
    )
    parser.add_argument("profile", type=Path)
    commands = parser.add_subparsers(dest="operation", required=True)
    register = commands.add_parser("register")
    for name in ("case", "brief", "teaching"):
        register.add_argument(name, type=Path)
    for name in ("packet", "attempt", "review", "outcome"):
        command = commands.add_parser(name)
        command.add_argument("case_id")
        if name != "packet":
            command.add_argument("input", type=Path)
        if name == "attempt":
            command.add_argument("--store", type=Path)
            command.add_argument("--manifest", type=Path)
    commands.add_parser("review-packet").add_argument("case_id")
    export = commands.add_parser("decisions")
    export.add_argument("episode")
    commands.add_parser("coverage")
    comparison = commands.add_parser("comparison")
    comparison.add_argument("store", type=Path)
    comparison.add_argument("manifest", type=Path)
    cross = commands.add_parser("compare-forward")
    cross.add_argument("store", type=Path)
    cross.add_argument("manifest", type=Path)
    cross.add_argument("operator", type=Path)
    postmortem = commands.add_parser("postmortem")
    for name in ("store", "manifest"):
        postmortem.add_argument(name, type=Path)
    postmortem.add_argument("episode")
    commands.add_parser("authorize-holdout")
    control = commands.add_parser("baseline-register")
    control.add_argument("--seed")
    model = commands.add_parser("replay-model")
    model.add_argument("batch", type=Path)
    model.add_argument("--execute", action="store_true")
    model.add_argument("--all", action="store_true")
    model.add_argument("--store", type=Path)
    model.add_argument("--manifest", type=Path)
    close = commands.add_parser("close-unknown-replay-call")
    close.add_argument("batch", type=Path)
    close.add_argument("case_id")
    review_model = commands.add_parser("review-model")
    review_model.add_argument("plan", type=Path)
    review_model.add_argument("--execute", action="store_true")
    review_model.add_argument("--all", action="store_true")
    review_model.add_argument("--store", type=Path)
    review_model.add_argument("--manifest", type=Path)
    close_review = commands.add_parser("close-unknown-review")
    close_review.add_argument("plan", type=Path)
    close_review.add_argument("case_id")
    commands.add_parser("review-drafts").add_argument("plan", type=Path)
    for name in ("diagnostics", "diagnostic-report", "diagnostic-stop", "close-unknown-diagnostic"):
        command = commands.add_parser(name)
        command.add_argument("plan", type=Path)
        if name == "diagnostics":
            command.add_argument("--register", action="store_true")
            command.add_argument("--execute", action="store_true")
            command.add_argument("--all", action="store_true")
        if name == "close-unknown-diagnostic":
            command.add_argument("case_id")
            command.add_argument("role", choices=("consistency_2", "consistency_3", "recall"))
    for name in (
        "replay-fingerprints",
        "register-replay",
        "run-replay",
        "baseline-run",
        "next-management",
        "next-intraday",
    ):
        command = commands.add_parser(name)
        command.add_argument("store", type=Path)
        command.add_argument("manifest", type=Path)
        if name == "replay-fingerprints":
            command.add_argument("--check-paths", action="store_true")
        else:
            command.add_argument("episode")
        if name in ("register-replay", "next-management", "next-intraday"):
            command.add_argument("teaching", type=Path)
    args = parser.parse_args()
    if args.operation == "replay-fingerprints":
        if args.database != "historical":
            parser.error("replay requires the historical registry")
        manifest = read(args.manifest)
        result = {"replay_manifest_sha256": digest(manifest)}
        if args.check_paths:
            from .replay_comparison import replay_data_preflight

            fingerprint, paths = replay_data_preflight(args.store, manifest)
            result |= {"data_sha256": fingerprint, "execution_paths": paths}
        else:
            result["data_sha256"] = read_replay_store(args.store)[0]
        print(canonical(result))
        if args.check_paths and result["execution_paths"]["state"] != "complete":
            raise SystemExit(2)
        return
    profile = read(args.profile)
    diagnostic_command = args.operation in (
        "diagnostics",
        "diagnostic-report",
        "diagnostic-stop",
        "close-unknown-diagnostic",
    )
    model_command = (
        args.operation in ("replay-model", "close-unknown-replay-call") or diagnostic_command
    )
    process_command = args.operation in ("review-model", "close-unknown-review", "review-drafts")
    existing_study = (
        model_command
        or process_command
        or args.operation in ("comparison", "compare-forward", "postmortem")
    )
    if existing_study and args.database != "historical":
        parser.error("this replay command requires the historical registry")
    if args.database == "historical":
        from pa_agent.config.paths import resolve_runtime_paths

        root = resolve_runtime_paths().runtime_status_path.parent / "ict-playbook-replay"
        registry = ReplayStudies(root, create=not existing_study)
        if args.operation == "authorize-holdout":
            registry.authorize_holdout(profile)
            print(canonical({"holdout": "reserved"}))
            return
        study = registry.open(profile, existing_only=existing_study)
    else:
        if args.operation == "authorize-holdout":
            parser.error("holdout authorization requires the historical registry")
        study = Study(Path(args.database), profile)
    if process_command:
        from .process_reviews import PostmortemReviewPlan, ProcessReviewPlan, ProcessReviews

        raw_plan = read(args.plan)
        postmortem = raw_plan.get("protocol") == "ict_postmortem_review_v1"
        plan_type = PostmortemReviewPlan if postmortem else ProcessReviewPlan
        source = None
        if args.operation == "review-model":
            if postmortem:
                if args.store is None or args.manifest is None:
                    parser.error("postmortem review requires --store and --manifest")
                source = (args.store, read(args.manifest))
            elif args.store is not None or args.manifest is not None:
                parser.error("process review reads the original frozen cases from the study")
        if args.operation == "review-drafts" and not postmortem:
            parser.error("review-drafts requires a postmortem review plan")

        reviewer = ProcessReviews(
            study,
            root,
            plan_type.model_validate(raw_plan),
            source=source,
            recovery_only=args.operation != "review-model",
        )
        if args.operation == "close-unknown-review":
            reviewer.close_unknown(args.case_id)
            result = {"state": "unknown_process_review_closed"}
        elif args.operation == "review-drafts":
            result = reviewer.drafts()
        else:
            result = reviewer.preflight()
            if args.execute:
                attempts = []
                while True:
                    step = reviewer.run_next(os.environ.get("ICT_PLAYBOOK_REPLAY_OPENAI_API_KEY"))
                    attempts.append(step)
                    if not args.all or step["state"] not in (
                        "process_assessed",
                        "hypotheses_drafted",
                    ):
                        break
                result |= {"attempts": attempts}
    elif diagnostic_command:
        diagnostic = Diagnostics(
            study,
            root,
            DiagnosticPlan.model_validate(read(args.plan)),
            recovery_only=args.operation != "diagnostics",
        )
        if args.operation == "diagnostic-report":
            result = diagnostic.report()
        elif args.operation == "diagnostic-stop":
            diagnostic.stop()
            result = {"state": "unstarted_diagnostics_stopped"}
        elif args.operation == "close-unknown-diagnostic":
            diagnostic.close_unknown(args.case_id, args.role)
            result = {"state": "unknown_diagnostic_closed"}
        else:
            result = diagnostic.preflight()
            if args.register:
                diagnostic.register()
                result = result | {"registered": True}
            if args.execute:
                attempts = []
                while True:
                    step = diagnostic.run_next(os.environ.get("ICT_PLAYBOOK_REPLAY_OPENAI_API_KEY"))
                    attempts.append(step)
                    if not args.all or step["state"] != "valid":
                        break
                result = result | {"attempts": attempts, "diagnostic_finding": diagnostic.report()}
    elif model_command:
        result = run_replay_model(args, study, root, parser)
    elif args.operation == "baseline-register":
        from contextlib import closing

        with closing(study.connect(readonly=True)) as db:
            case_ids = [
                row[0]
                for row in db.execute(
                    f"SELECT id FROM cases WHERE {PRIMARY_REPLAY_CASE} ORDER BY asof"
                )
            ]
        result = Baselines(study).register(case_ids, seed=args.seed)
    elif args.operation in (
        "register-replay",
        "run-replay",
        "baseline-run",
        "next-management",
        "next-intraday",
    ):
        source = ReplaySource(study, args.store, read(args.manifest), args.episode)
        if args.operation == "register-replay":
            result = {
                "case_ids": source.register(
                    Teaching.read(args.teaching, profile["teaching_sha256"])
                )
            }
        elif args.operation in ("next-management", "next-intraday"):
            result = source.next_management(
                Teaching.read(args.teaching, profile["teaching_sha256"])
            )
        elif args.operation == "baseline-run":
            result = Baselines(study).run(source)
        else:
            result = source.run()
    elif args.operation == "register":
        response = read(args.brief)
        case = Case.model_validate(read(args.case))
        teaching = Teaching.read(args.teaching, profile["teaching_sha256"])
        result = {
            "case_id": study.register(case, response["brief"], teaching, response["contract"])
        }
    elif args.operation == "packet":
        result = study.packet(args.case_id)
    elif args.operation == "review-packet":
        result = study.review_packet(args.case_id)
    elif args.operation == "decisions":
        if study.replay_split is not None:
            parser.error("historical decisions are consumed by the verified replay engine")
        result = study.decisions(args.episode)
    elif args.operation == "coverage":
        result = study.coverage()
    elif args.operation == "comparison":
        from .replay_comparison import comparison

        result = comparison(study, args.store, read(args.manifest))
    elif args.operation == "compare-forward":
        from .forward_comparison import cross_comparison
        from .operator import bindings, original_budget_root
        from .resources import load_settings

        _, state, _ = bindings(args.operator)
        settings = load_settings(args.operator / "bound-profile.json")
        result = cross_comparison(
            study, args.store, read(args.manifest), state, settings, original_budget_root()
        )
    elif args.operation == "postmortem":
        from .postmortem import historical_postmortem

        result = historical_postmortem(study, args.store, read(args.manifest), args.episode)
        result |= {"postmortem_sha256": digest(result)}
    else:
        value = read(args.input)
        if args.operation == "attempt":
            source = None
            if args.store is not None or args.manifest is not None:
                if args.store is None or args.manifest is None or args.database != "historical":
                    parser.error("historical attempt source requires both --store and --manifest")
                from contextlib import closing

                with closing(study.connect(readonly=True)) as db:
                    episode = study._packet(db, args.case_id)["case"]["episode"]
                source = ReplaySource(study, args.store, read(args.manifest), episode)
            study.record_attempt(args.case_id, source=source, **value)
        elif args.operation == "review":
            study.review(args.case_id, Assessment.model_validate(value))
        else:
            study.record_outcome(args.case_id, value)
        result = {"recorded": args.operation, "case_id": args.case_id}
    print(canonical(result))


if __name__ == "__main__":
    main()

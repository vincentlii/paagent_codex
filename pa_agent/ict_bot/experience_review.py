"""Immutable local review packages; never promote candidates into runtime knowledge."""

import hashlib
import json
from pathlib import Path

from pa_agent.ict_bot.paging import canonical
from pa_agent.ict_bot.reference import read_reference


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _validate(candidate, bank, source_root):
    if (
        candidate.get("schema_version") != "ict_conditional_experience_candidate_v1"
        or candidate.get("source_manifest_sha256") != bank["manifest_sha256"]
    ):
        raise ValueError("review candidate source identity differs")
    for flag in ("runtime_ready", "trade_authorization", "candidate_changes_published_coverage"):
        if candidate.get(flag) is not False:
            raise ValueError("review material cannot promote runtime or published coverage")
    closure = read_reference(
        bank,
        unit_ids=candidate.get("additional_context_unit_ids", []),
        case_ids=[candidate["source_case_id"]],
    )
    case = closure["original_source_cases"][0]
    if _hash(canonical(case)) != candidate["source_case_sha256"]:
        raise ValueError("review source case differs")
    units = {r["id"]: r for r in bank["effective_units"]}
    required = candidate["requires_unit_ids"]
    if len(required) != len(set(required)) or {r["id"] for r in closure["effective_units"]} != set(
        required
    ):
        raise ValueError("review candidate source dependencies differ")
    if set(candidate["source_unit_sha256"]) != set(required) or any(
        identity not in units
        or candidate["source_unit_sha256"][identity] != units[identity]["effective_content_sha256"]
        for identity in required
    ):
        raise ValueError("review source unit hashes differ")
    review = candidate["source_review"]
    members = [
        *review["actual_viewed_frames"],
        {
            "library_path": review["subtitle_index_library_path"],
            "sha256": review["subtitle_index_sha256"],
        },
    ]
    root = Path(source_root).resolve()
    for member in members:
        path = (root / member["library_path"]).resolve()
        if not path.is_relative_to(root) or _hash(path.read_bytes()) != member["sha256"]:
            raise ValueError("review evidence path or hash differs")
    return closure


def build_review_package(incoming, destination, *, bank, source_root):
    """Verify all before any write; a new output directory must not already exist."""
    destination = Path(destination)
    if destination.exists():
        raise ValueError("review package already exists; never overwrite a prior review")
    entries = []
    payloads = {}
    ids = set()
    cases = set()
    for path in sorted(Path(incoming).glob("*_candidate.json")):
        if path.stat().st_size > 1_000_000:
            raise ValueError("review candidate exceeds size bound")
        raw = path.read_bytes()
        candidate = json.loads(raw)
        _validate(candidate, bank, source_root)
        if candidate["id"] in ids or candidate["source_case_id"] in cases:
            raise ValueError("duplicate review identity or source case")
        ids.add(candidate["id"])
        cases.add(candidate["source_case_id"])
        entries.append(
            {
                "path": path.name,
                "sha256": _hash(raw),
                "case_id": candidate["source_case_id"],
                "candidate_id": candidate["id"],
            }
        )
        payloads[path.name] = raw
    if not entries or sum(len(v) for v in payloads.values()) > 8_000_000:
        raise ValueError("review package empty or exceeds bound")
    manifest = {
        "schema_version": "ict_experience_review_package_v1",
        "source_manifest_sha256": bank["manifest_sha256"],
        "status": "review_candidates_not_released_knowledge",
        "runtime_ready": False,
        "published_coverage_changed": False,
        "entries": entries,
    }
    destination.mkdir(parents=True, exist_ok=False)
    for name, raw in payloads.items():
        (destination / name).write_bytes(raw)
    data = canonical(manifest)
    (destination / "manifest.json").write_bytes(data)
    (destination / "manifest.sha256").write_text(_hash(data) + "\n", encoding="ascii")
    return manifest


def read_review_case(package, case_id, *, bank, source_root, payloads=None):
    package = Path(package).resolve()

    def read_bytes(name):
        return (package / name).read_bytes() if payloads is None else payloads[name]

    raw = read_bytes("manifest.json")
    if _hash(raw) != read_bytes("manifest.sha256").decode("ascii").strip():
        raise ValueError("review package manifest differs")
    manifest = json.loads(raw)
    if (
        manifest["schema_version"] != "ict_experience_review_package_v1"
        or manifest["source_manifest_sha256"] != bank["manifest_sha256"]
        or manifest["runtime_ready"] is not False
        or manifest["published_coverage_changed"] is not False
    ):
        raise ValueError("review package source or permission differs")
    row = next((r for r in manifest["entries"] if r["case_id"] == case_id), None)
    if row is None:
        raise ValueError("case outside review package")
    path = (package / row["path"]).resolve()
    if not path.is_relative_to(package):
        raise ValueError("review member outside package")
    raw = read_bytes(row["path"])
    if _hash(raw) != row["sha256"]:
        raise ValueError("review package member differs")
    candidate = json.loads(raw)
    if candidate["source_case_id"] != case_id or candidate["id"] != row["candidate_id"]:
        raise ValueError("review member identity differs")
    return {
        **_validate(candidate, bank, source_root),
        "schema_version": "ict_review_case_read_v1",
        "candidate": candidate,
        "runtime_ready": False,
        "runtime_loaded": False,
        "note": "Review material only, not author-certified rules, causal market replay or an approved knowledge release.",
    }

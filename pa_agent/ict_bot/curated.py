"""Pinned curated teaching data for explicit research reading; no model or order access."""

import copy
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from pa_agent.ict_bot.experience_review import read_review_case
from pa_agent.ict_bot.paging import canonical
from pa_agent.ict_bot.reference import read_reference


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _require(value, message):
    if not value:
        raise ValueError(message)


def _path(root, name):
    relative = Path(name)
    path = (root / relative).resolve()
    _require(
        not relative.is_absolute() and ".." not in relative.parts and path.is_relative_to(root),
        "edition path outside root",
    )
    return path


def _merge(bank, roots=(), cases=()):
    groups = {
        k: {}
        for k in (
            "effective_units",
            "original_source_cases",
            "current_ambiguity_decisions",
            "claim_boundaries",
            "reading_update_provenance",
        )
    }
    for key, identities in (("unit_ids", roots), ("case_ids", cases)):
        for identity in dict.fromkeys(identities):
            packet = read_reference(bank, **{key: [identity]})
            for group, values in groups.items():
                values.update({r["id"]: r for r in packet[group]})
    return {k: [v[i] for i in sorted(v)] for k, v in groups.items()}


def _section(text, identity):
    match = re.search(
        r"^## " + re.escape(identity) + r"\uff1a.*?(?=^## |\Z)", text, re.MULTILINE | re.DOTALL
    )
    _require(match is not None, "edition condition body missing")
    return match.group()


def _load_validated(root, source_root):
    root, source_root = Path(root).resolve(), Path(source_root).resolve()
    raw = _path(root, "manifest.json").read_bytes()
    _require(
        _sha(raw) == _path(root, "manifest.sha256").read_text().strip(),
        "edition manifest hash differs",
    )
    manifest = json.loads(raw)
    _require(
        manifest["schema_version"] == "ict_curated_teaching_edition_v1"
        and manifest["runtime_ready"] is False
        and manifest["trade_authorization"] is False,
        "edition authority differs",
    )
    names = [r["path"] for r in manifest["members"]]
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    _require(
        len(names) == len(set(names))
        and set(names) | {"manifest.json", "manifest.sha256"} == actual,
        "edition members differ",
    )
    payloads = {}
    for row in manifest["members"]:
        data = _path(root, row["path"]).read_bytes()
        _require(
            len(data) == row["bytes"] and _sha(data) == row["sha256"], "edition member hash differs"
        )
        payloads[row["path"]] = data

    def read_json(name):
        return json.loads(payloads[name])

    bank = read_json("source_bank.json")
    identity = read_json("source_identity.json")
    _require(
        identity["parent_manifest_sha256"]
        == bank["manifest_sha256"]
        == _sha(_path(source_root, "manifest.json").read_bytes()),
        "edition parent manifest differs",
    )
    _require(
        identity["source_bank_sha256"] == _sha(payloads["source_bank.json"])
        and bank["manifest_sha256"] == manifest["source_manifest_sha256"],
        "edition source bank differs",
    )
    _require(
        {c["id"]: c["status"] for c in bank["claim_boundaries"]} == identity["claim_statuses"],
        "edition unresolved claim statuses differ",
    )

    review = read_json("case_candidates/manifest.json")
    candidates = {}
    for row in review["entries"]:
        packet = read_review_case(
            root / "case_candidates",
            row["case_id"],
            bank=bank,
            source_root=source_root,
            payloads={
                k.removeprefix("case_candidates/"): v
                for k, v in payloads.items()
                if k.startswith("case_candidates/")
            },
        )
        candidates[row["case_id"]] = packet["candidate"]
    original = {c["id"] for c in bank["full_cases"]}
    published = {cid for c in bank["full_experiences"] for cid in c["case_ids"]}
    _require(set(candidates) | published == original, "edition source case coverage differs")
    evidence = read_json("review_evidence.json")
    rows = {r["case_id"]: r for r in evidence["rows"]}
    _require(
        len(rows) == len(evidence["rows"]) and rows.keys() == candidates.keys(),
        "edition professional review coverage differs",
    )
    for row in review["entries"]:
        proof = rows[row["case_id"]]
        _require(
            proof["candidate_sha256"] == row["sha256"] and proof["report_paths"],
            "edition candidate review identity differs",
        )
        for name in proof["report_paths"]:
            _require(
                row["sha256"] in payloads[name].decode("utf8"),
                "edition review report lacks current candidate hash",
            )

    text = (
        payloads["UNIFIED_CONDITIONS.md"].decode("utf8").replace("\r\n", "\n").replace("\r", "\n")
    )
    index = read_json("unified_condition_index.json")
    _require(
        index["document_sha256"] == _sha(payloads["UNIFIED_CONDITIONS.md"]),
        "edition unified document differs",
    )
    conditions = {r["id"]: r for r in index["rows"]}
    _require(len(conditions) == len(index["rows"]), "edition condition identities repeat")
    headings = re.findall(r"^## (UK\d+)\uff1a", text, re.MULTILINE)
    _require(
        bool(headings)
        and len(headings) == len(set(headings))
        and set(headings) == conditions.keys(),
        "edition condition heading coverage differs",
    )
    for row in conditions.values():
        _require(
            _sha(_section(text, row["id"]).encode()) == row["body_utf8_sha256"],
            "edition condition body hash differs",
        )
        closure = _merge(bank, row["source_unit_roots"], row["source_case_ids"])
        if "source_unit_closure_ids" in row:
            _require(
                {u["id"] for u in closure["effective_units"]}
                == set(row["source_unit_closure_ids"]),
                "edition condition source closure differs",
            )
            _require(
                {u["id"]: u["effective_content_sha256"] for u in closure["effective_units"]}
                == row["source_unit_content_sha256"],
                "edition condition source hashes differ",
            )
        for key, group in (
            ("original_source_closure_audit_ids", "current_ambiguity_decisions"),
            ("original_source_closure_claim_ids", "claim_boundaries"),
        ):
            if key in row:
                _require(
                    set(row[key]) == {r["id"] for r in closure[group]},
                    "edition condition boundary scope differs",
                )

    corrections = read_json("editorial_corrections.json")["rows"]
    units = {u["id"]: u for u in bank["effective_units"]}
    changed = set()
    for correction in corrections:
        unit = units[correction["unit_id"]]
        field = correction["field"]
        _require(
            (unit["id"], field) not in changed
            and field in {"title", "body", "conditions", "limits", "misuse"},
            "edition correction field repeats or exceeds authority",
        )
        changed.add((unit["id"], field))
        _require(
            correction["status"] == "professionally_reviewed_pending_new_release_field_validation"
            and correction["source_rewritten"] is False,
            "edition correction lacks professional scope review",
        )
        _require(
            correction["current_effective_content_sha256"] == unit["effective_content_sha256"]
            and correction["prior_value_sha256"] == _sha(canonical(unit[field])),
            "edition correction parent differs",
        )
        _require(
            type(correction["proposed_value"]) is type(unit[field])
            and bool(correction["proposed_value"]),
            "edition correction value type differs",
        )
        _require(bool(correction["evidence"]), "edition correction evidence missing")
        for member in correction["evidence"]:
            _require(
                _sha(_path(source_root, member["library_path"]).read_bytes()) == member["sha256"],
                "edition correction evidence differs",
            )
    return manifest, bank, candidates, conditions, corrections, text


def validate_edition(root, *, source_root):
    manifest, bank, candidates, conditions, corrections, _ = _load_validated(root, source_root)
    return {
        "release_id": manifest["release_id"],
        "source_units": len(bank["effective_units"]),
        "source_cases": len(bank["full_cases"]),
        "case_candidates": len(candidates),
        "unified_conditions": len(conditions),
        "editorial_corrections": len(corrections),
        "unresolved_claims": len(bank["claim_boundaries"]),
        "runtime_ready": False,
        "trade_authorization": False,
    }


def read_edition(
    root, *, source_root, case_id=None, condition_id=None, unit_id=None, concept_id=None
):
    """Read complete selected teaching, including candidate extra context and boundaries."""
    _require(
        sum(v is not None for v in (case_id, condition_id, unit_id, concept_id)) == 1,
        "select exactly one edition object",
    )
    validated = _load_validated(root, source_root)
    return _read_validated(
        validated,
        _sha((Path(root) / "manifest.json").read_bytes()),
        case_id=case_id,
        condition_id=condition_id,
        unit_id=unit_id,
        concept_id=concept_id,
    )


def _read_validated(
    validated, manifest_sha256, *, case_id=None, condition_id=None, unit_id=None, concept_id=None
):
    _require(
        sum(v is not None for v in (case_id, condition_id, unit_id, concept_id)) == 1,
        "select exactly one edition object",
    )
    manifest, bank, candidates, conditions, corrections, text = validated
    roots, cases = [], []
    selected_concepts = {}
    if case_id is not None:
        cases = [case_id]
    elif unit_id is not None:
        roots = [unit_id]
    elif concept_id is not None:
        concepts = {r["id"]: r for r in bank.get("full_concepts", [])}
        visiting = set()

        def visit(identity):
            _require(identity in concepts and identity != "ICT-C21", "concept outside edition")
            _require(identity not in visiting, "cyclic concept dependency")
            if identity in selected_concepts:
                return
            visiting.add(identity)
            for dependency in concepts[identity]["requires"]:
                visit(dependency)
            visiting.remove(identity)
            selected_concepts[identity] = concepts[identity]
            roots.extend(concepts[identity]["knowledge_ids"])
            roots.extend(concepts[identity].get("public_supplement_ids", []))

        visit(concept_id)
    else:
        _require(condition_id in conditions, "condition outside edition")
        row = conditions[condition_id]
        roots, cases = list(row["source_unit_roots"]), list(row["source_case_ids"])
    experiences = [c for c in bank["full_experiences"] if set(c["case_ids"]) & set(cases)]
    roots.extend(u for c in experiences for u in c["unit_ids"])
    cases = list(dict.fromkeys([*cases, *(cid for c in experiences for cid in c["case_ids"])]))
    selected = [candidates[c] for c in cases if c in candidates]
    roots.extend(u for c in selected for u in c.get("additional_context_unit_ids", []))
    packet = _merge(bank, roots, cases)
    current = copy.deepcopy(packet["effective_units"])
    relevant = [c for c in corrections if c["unit_id"] in {u["id"] for u in current}]
    for unit in current:
        edits = [c for c in relevant if c["unit_id"] == unit["id"]]
        if edits:
            unit["parent_effective_content_sha256"] = unit.pop("effective_content_sha256")
            unit["editorial_correction_ids"] = [c["id"] for c in edits]
            for edit in edits:
                unit[edit["field"]] = copy.deepcopy(edit["proposed_value"])
            unit["effective_content_sha256"] = _sha(canonical(unit))
    packet.update(
        schema_version="ict_curated_teaching_read_v1",
        release_id=manifest["release_id"],
        manifest_sha256=manifest_sha256,
        current_reading_units=current,
        editorial_corrections=relevant,
        case_candidates=selected,
        published_experiences=experiences,
        runtime_ready=False,
        trade_authorization=False,
        reading_policy="Use current_reading_units for this edition; effective_units are unchanged parent audit records. Teaching outcomes are not current-market facts or causal trade evidence.",
    )
    if case_id in candidates:
        packet["candidate"] = candidates[case_id]
    if concept_id is not None:
        packet["full_concepts"] = list(selected_concepts.values())
        packet["concept_content_loaded"] = True
    if condition_id is not None:
        packet["condition_text"] = _section(text, condition_id)
        packet["condition_metadata"] = copy.deepcopy(conditions[condition_id])
        packet["concept_content_loaded"] = False
        packet["concept_lookup"] = {
            "path": "source_bank.json",
            "group": "full_concepts",
            "reading_policy": "Concept IDs are discovery only. Explicit concept study must read the full record and recursive requires, then its knowledge_ids with current source audits. This condition read does not certify those concepts were read.",
        }
    return packet


EDITION_MANIFEST = "9cd7c01f315413b0071a03bd1ddc2e52064e4ddafd49c4e0f919bf4dbd5049db"
PARENT_MANIFEST = "c1b10b8fa76270724c2a08c2d880ebc8c9a2ef2587337793754a6fbd9c82cfa6"


@dataclass(frozen=True)
class CuratedKnowledge:
    """Immutable verified in-memory teaching. File paths are never consulted by read."""

    manifest_sha256: str
    _canonical_data: str

    @classmethod
    def load(
        cls,
        root,
        *,
        source_root,
        expected_manifest_sha256=EDITION_MANIFEST,
        expected_source_manifest_sha256=PARENT_MANIFEST,
    ):
        root, source_root = Path(root).resolve(), Path(source_root).resolve()
        raw = (root / "manifest.json").read_bytes()
        if (
            _sha(raw) != expected_manifest_sha256
            or _sha((source_root / "manifest.json").read_bytes()) != expected_source_manifest_sha256
        ):
            raise ValueError("curated knowledge differs from pinned edition or parent")
        validated = _load_validated(root, source_root)
        if _sha((root / "manifest.json").read_bytes()) != expected_manifest_sha256:
            raise ValueError("curated edition changed during loading")
        return cls(expected_manifest_sha256, canonical(validated).decode("utf8"))

    def freeze(self):
        """Host transport state, not model evidence or an already-read receipt."""
        return {
            "schema_version": "ict_curated_knowledge_state_v1",
            "manifest_sha256": self.manifest_sha256,
            "validated": json.loads(self._canonical_data),
        }

    @classmethod
    def from_frozen(
        cls,
        value,
        *,
        expected_sha256,
        expected_manifest_sha256=EDITION_MANIFEST,
        expected_source_manifest_sha256=PARENT_MANIFEST,
    ):
        """Restore only state bound by the Host's verified frozen-job digest."""
        raw = canonical(value)
        _require(_sha(raw) == expected_sha256, "frozen curated state identity differs")
        data = json.loads(raw)
        _require(
            data["schema_version"] == "ict_curated_knowledge_state_v1"
            and data["manifest_sha256"] == expected_manifest_sha256
            and len(data["validated"]) == 6
            and data["validated"][0]["source_manifest_sha256"]
            == data["validated"][1]["manifest_sha256"]
            == expected_source_manifest_sha256,
            "frozen curated state source identity differs",
        )
        return cls(expected_manifest_sha256, canonical(data["validated"]).decode("utf8"))

    def read(self, *, case_id=None, condition_id=None, unit_id=None, concept_id=None):
        return _read_validated(
            json.loads(self._canonical_data),
            self.manifest_sha256,
            case_id=case_id,
            condition_id=condition_id,
            unit_id=unit_id,
            concept_id=concept_id,
        )

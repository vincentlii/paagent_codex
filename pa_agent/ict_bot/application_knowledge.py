"""Pinned, self-contained ICT application teaching; source archives stay independent."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from .curated import EDITION_MANIFEST
from .paging import canonical

RELEASE = "0.7.0-applied-knowledge"
SOURCE_SCOPE = "ict_applied_0.7.0"
MANIFEST_SHA256 = "28cfb3ced2a6e15affdea80a62d0c33951df41293c2eae3337bd906168ead229"
CONTENT_SHA256 = "1f482a7f8ccc99bb2bd2778a8f4d7a0096998a93d098e8b91fa9da7a63f80150"
RELEASE_V08 = "0.8.0-applied-knowledge"
SOURCE_SCOPE_V08 = "ict_applied_0.8.0"
MANIFEST_SHA256_V08 = "2455c7756c9c88d059b116cff121a33357a64f4e3cf4a6d2a3b31fa4d1579c9a"
CONTENT_SHA256_V08 = "a5db609cc714f879e92ea0e6761532a97296567d27477e65f46754f54cba188b"
PINNED_RELEASES = {
    RELEASE: {
        "source_scope": SOURCE_SCOPE,
        "manifest_sha256": MANIFEST_SHA256,
        "content_sha256": CONTENT_SHA256,
    },
    RELEASE_V08: {
        "source_scope": SOURCE_SCOPE_V08,
        "manifest_sha256": MANIFEST_SHA256_V08,
        "content_sha256": CONTENT_SHA256_V08,
    },
}
CONTENT_FIELDS = (
    "definition",
    "prerequisites",
    "confirmation",
    "counterevidence",
    "invalidation",
    "management",
    "no_chart_requirements",
    "code_responsibility",
    "llm_responsibility",
    "excluded_inferences",
)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _validate(data, curated_state):
    bank = curated_state["validated"][1]
    release_id = data.get("release_id")
    if (
        data["schema_version"] != "ict_applied_knowledge_v1"
        or release_id not in PINNED_RELEASES
        or data["base_manifest_sha256"] != curated_state["manifest_sha256"]
        or data["base_manifest_sha256"] != EDITION_MANIFEST
        or data["runtime_ready"] is not False
        or data["trade_authorization"] is not False
    ):
        raise ValueError("application knowledge scope differs")
    if release_id == RELEASE_V08 and (
        data.get("supersedes") != RELEASE
        or data.get("supersedes_manifest_sha256") != MANIFEST_SHA256
    ):
        raise ValueError("0.8.0 application knowledge must explicitly supersede pinned 0.7.0")
    units = {r["id"]: r for r in data["units"]}
    sources = {r["id"]: r for r in data["sources"]}
    claims = {r["id"]: r for r in bank["claim_boundaries"]}
    dispositions = {r["claim_id"]: r for r in data["claim_dispositions"]}
    cases = {r["id"] for r in bank["full_cases"]}
    gaps = {r["case_id"]: r for r in data["gap_dispositions"]}
    source_units = {r["id"]: r for r in bank["effective_units"]}
    if (
        not units
        or len(units) != len(data["units"])
        or len(sources) != len(data["sources"])
        or set(dispositions) != set(claims)
        or len(dispositions) != len(data["claim_dispositions"])
        or len(gaps) != len(data["gap_dispositions"])
        or set(gaps) != {"AF09-C07", "AF09-C08", "AF09-C09", "AF09-C10", "AF10-C05"}
    ):
        raise ValueError("application coverage differs")
    for source in sources.values():
        if not all(source.get(k) for k in ("title", "access_scope", "locator", "limitations")):
            raise ValueError("application source provenance missing")
    for row in units.values():
        if (
            not row["id"].startswith("AK")
            or not row.get("title")
            or row["authority"] not in {"researcher_synthesis", "mathematical_derivation"}
            or row["author_original_rule"] is not False
            or any(not row.get(k) for k in CONTENT_FIELDS)
            or not set(row["requires"]) <= units.keys()
            or not set(row["source_unit_ids"]) <= source_units.keys()
            or not row["source_refs"]
            or any(
                r["source_id"] not in sources or not r.get("locator") for r in row["source_refs"]
            )
        ):
            raise ValueError("application teaching is incomplete or outside scope")
        for ref in row["source_refs"]:
            if ref["source_id"] == "KB061" and (
                ref["locator"] not in source_units
                or ref["effective_record_sha256"] != _sha(canonical(source_units[ref["locator"]]))
            ):
                raise ValueError("application source unit record differs")
    links = data["application_links"]
    if len({r["object_id"] for r in links}) != len(links) or any(
        not r["application_unit_ids"] or not set(r["application_unit_ids"]) <= units.keys()
        for r in links
    ):
        raise ValueError("application navigation links differ")
    for identity, row in dispositions.items():
        if (
            row["source_claim_sha256"] != _sha(canonical(claims[identity]))
            or row["source_status"] != claims[identity]["status"]
            or row["source_evidence_closed"] is not False
            or not row.get("application_resolution")
            or not row.get("cannot_infer")
            or not row["application_unit_ids"]
            or not set(row["application_unit_ids"]) <= units.keys()
        ):
            raise ValueError("application claim disposition differs from source")
    for identity, row in gaps.items():
        if (
            identity not in cases
            or row["historical_narration_recovered"] is not False
            or row["causal_trade_evidence"] is not False
            or not row.get("application_resolution")
            or not set(row["application_unit_ids"]) <= units.keys()
            or not row["application_unit_ids"]
        ):
            raise ValueError("application gap disposition invents historical evidence")
    visiting, done = set(), set()

    def visit(identity):
        if identity in visiting:
            raise ValueError("cyclic application prerequisite")
        if identity in done:
            return
        visiting.add(identity)
        for dependency in units[identity]["requires"]:
            visit(dependency)
        visiting.remove(identity)
        done.add(identity)

    for identity in units:
        visit(identity)


@dataclass(frozen=True)
class ApplicationKnowledge:
    manifest_sha256: str
    _json: str
    release_id: str = RELEASE
    source_scope: str = SOURCE_SCOPE

    @classmethod
    def load(
        cls,
        root,
        *,
        curated_state,
        expected_manifest_sha256=None,
        release_id=None,
    ):
        root = Path(root)
        target_release = release_id
        if target_release is None:
            target_release = root.name if root.name in PINNED_RELEASES else RELEASE
        if target_release not in PINNED_RELEASES:
            raise ValueError("unsupported application release")
        pinned = PINNED_RELEASES[target_release]
        expected = (
            pinned["manifest_sha256"]
            if expected_manifest_sha256 is None
            else expected_manifest_sha256
        )
        raw = (root / "manifest.json").read_bytes()
        if _sha(raw) != expected:
            raise ValueError("application manifest differs from pinned release")
        manifest = json.loads(raw)
        if (
            manifest["schema_version"] != "ict_applied_manifest_v1"
            or manifest["release_id"] != target_release
            or manifest["base_manifest_sha256"] != EDITION_MANIFEST
            or manifest["runtime_ready"] is not False
            or manifest["trade_authorization"] is not False
        ):
            raise ValueError("application manifest authority differs")
        names = [r["path"] for r in manifest["members"]]
        if len(names) != len(set(names)) or set(names) != {"knowledge.json", "README.md"}:
            raise ValueError("application release members differ")
        if {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()} != set(
            names
        ) | {
            "manifest.json",
            "manifest.sha256",
        }:
            raise ValueError("application release contains unregistered files")
        payloads = {}
        for row in manifest["members"]:
            content = (root / row["path"]).read_bytes()
            if len(content) != row["bytes"] or _sha(content) != row["sha256"]:
                raise ValueError("application member identity differs")
            payloads[row["path"]] = content
        if (root / "manifest.sha256").read_text().strip() != expected:
            raise ValueError("application manifest sidecar differs")
        data = json.loads(payloads["knowledge.json"])
        if data.get("release_id") != target_release:
            raise ValueError("application knowledge release_id differs from manifest")
        if _sha(canonical(data)) != manifest["canonical_content_sha256"]:
            raise ValueError("application canonical content identity differs")
        _validate(data, curated_state)
        return cls(
            expected,
            canonical(data).decode("utf8"),
            release_id=target_release,
            source_scope=pinned["source_scope"],
        )

    def freeze(self):
        return {
            "schema_version": "ict_applied_state_v1",
            "manifest_sha256": self.manifest_sha256,
            "knowledge": json.loads(self._json),
        }

    @classmethod
    def from_frozen(cls, value, *, curated_state):
        if value.get("schema_version") != "ict_applied_state_v1":
            raise ValueError("frozen application identity differs")
        release_id = value.get("knowledge", {}).get("release_id", RELEASE)
        pinned = PINNED_RELEASES.get(release_id)
        if (
            pinned is None
            or value["manifest_sha256"] != pinned["manifest_sha256"]
            or _sha(canonical(value["knowledge"])) != pinned["content_sha256"]
        ):
            raise ValueError("frozen application identity differs")
        _validate(value["knowledge"], curated_state)
        return cls(
            value["manifest_sha256"],
            canonical(value["knowledge"]).decode("utf8"),
            release_id=release_id,
            source_scope=pinned["source_scope"],
        )

    def framework(self):
        data = json.loads(self._json)
        return {
            "schema_version": "ict_applied_framework_v1",
            "manifest_sha256": self.manifest_sha256,
            "source_scope": self.source_scope,
            "overview": data["overview"],
            "units": [
                {k: r[k] for k in ("id", "title", "requires", "topics")} for r in data["units"]
            ],
            "application_links": data["application_links"],
            "claim_navigation": [
                {k: r[k] for k in ("claim_id", "application_unit_ids")}
                for r in data["claim_dispositions"]
            ],
            "gap_dispositions": [
                {
                    k: r[k]
                    for k in (
                        "case_id",
                        "application_unit_ids",
                        "historical_narration_recovered",
                        "causal_trade_evidence",
                    )
                }
                for r in data["gap_dispositions"]
            ],
            "policy": "Application synthesis is independent teaching, not restoration of ambiguous author speech. Read complete application units and recursive prerequisites; indexes grant no citations. Original source limits remain. Full archives are for optional source investigation, not mandatory video viewing.",
        }

    def read(self, identity):
        data = json.loads(self._json)
        units = {r["id"]: r for r in data["units"]}
        gaps = {r["case_id"]: r for r in data["gap_dispositions"]}
        selected = {}

        def visit(key):
            if key not in units:
                raise ValueError("application object outside frozen scope")
            if key in selected:
                return
            for dependency in units[key]["requires"]:
                visit(dependency)
            selected[key] = units[key]

        for root in gaps[identity]["application_unit_ids"] if identity in gaps else [identity]:
            visit(root)
        claims = [
            r
            for r in data["claim_dispositions"]
            if set(r["application_unit_ids"]) & selected.keys()
        ]
        refs = {r["source_id"] for u in selected.values() for r in u["source_refs"]}
        refs.update(r["source_id"] for c in claims for r in c.get("source_refs", []))
        if identity in gaps:
            refs.update(r["source_id"] for r in gaps[identity].get("source_refs", []))
        return {
            "schema_version": "ict_applied_read_v1",
            "manifest_sha256": self.manifest_sha256,
            "application_units": list(selected.values()),
            "gap_dispositions": [gaps[identity]] if identity in gaps else [],
            "claim_dispositions": claims,
            "sources": [r for r in data["sources"] if r["id"] in refs],
            "policy": "These complete units are researcher synthesis/derivation. source_unit_ids and source_refs are provenance navigation only, not proof that original units, cases, audio or charts were read. No historical claim is closed and no source citation is granted.",
        }

    def search(self, query, *, limit=20, offset=0):
        if (
            not isinstance(query, str)
            or not 1 <= len(query) <= 80
            or not query.strip()
            or type(limit) is not int
            or not 1 <= limit <= 20
            or type(offset) is not int
            or not 0 <= offset <= 10000
        ):
            raise ValueError("application discovery requires a bounded query")
        needle = query.casefold()
        matches = []
        data = json.loads(self._json)
        documents = data["units"] + [
            {"id": r["case_id"], "title": r["case_id"] + " 独立条件例 (非历史复原)", "topics": []}
            for r in data["gap_dispositions"]
        ]
        for row in documents:
            text = " ".join([row["id"], row["title"], *row["topics"]]).casefold()
            if needle in text:
                matches.append({"kind": "application", "id": row["id"], "title": row["title"]})
        return {
            "source_scope": self.source_scope,
            "matches": matches[offset : offset + limit],
            "total": len(matches),
            "next_offset": offset + limit if offset + limit < len(matches) else None,
            "knowledge_content_loaded": False,
        }


def main():
    import argparse

    from .curated import CuratedKnowledge

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--edition", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--unit")
    args = parser.parse_args()
    base = CuratedKnowledge.load(args.edition, source_root=args.source)
    knowledge = ApplicationKnowledge.load(args.release, curated_state=base.freeze())
    print(
        json.dumps(
            knowledge.read(args.unit) if args.unit else knowledge.framework(), ensure_ascii=False
        )
    )


if __name__ == "__main__":
    main()

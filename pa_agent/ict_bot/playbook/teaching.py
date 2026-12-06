"""Frozen teaching for New York morning research (0.7.0 legacy + 0.8.0 runtime)."""

from pathlib import Path

from ..application_knowledge import (
    CONTENT_FIELDS,
    RELEASE_V08,
    ApplicationKnowledge,
)
from ..curated import CuratedKnowledge
from ..study import CATALOG, SOURCE, load_curated_knowledge
from .runner import transport_json

UNITS = tuple(f"AK{index:02}" for index in range(1, 18))
UNITS_V08 = tuple(f"AK{index:02}" for index in range(1, 21))
RUNTIME_TEACHING_PROTOCOL = "applied_knowledge_0.8.0"
RUNTIME_TEACHING_MAX_TOKENS = 18_000
RUNTIME_UNIT_FIELDS = ("id", "title", "requires", *CONTENT_FIELDS)
RUNTIME_POLICY = (
    "Runtime applied teaching (0.8.0): researcher synthesis covering PB-REV-AM and PB-CONT-AM, "
    "CISD/IFVG/displacement MSS confirmation, and post-TP1 structural management. "
    "Offline 62 claim dispositions and source provenance remain pinned in manifest.json; "
    "no original audio/chart citation is granted here."
)


def load_teaching(*, catalog_path=None, source_root=None):
    catalog_path = CATALOG if catalog_path is None else catalog_path
    source_root = SOURCE if source_root is None else source_root
    release = load_curated_knowledge(catalog_path, source_root)["application_knowledge"]
    selected = {"application_units": {}, "claim_dispositions": {}, "sources": {}}
    for unit in UNITS:
        reading = release.read(unit)
        for group, key in (
            ("application_units", "id"),
            ("claim_dispositions", "claim_id"),
            ("sources", "id"),
        ):
            selected[group].update((row[key], row) for row in reading[group])
    return transport_json(
        {
            "scope": "P0 纽约上午观察与反转研究",
            "handbook": (catalog_path.parent / "PLAYBOOK_HANDBOOK.md").read_text(encoding="utf-8"),
            "knowledge_manifest_sha256": release.manifest_sha256,
            "policy": reading["policy"],
            **{group: list(items.values()) for group, items in selected.items()},
        }
    )


def _compact_runtime_unit(row):
    return {field: row[field] for field in RUNTIME_UNIT_FIELDS}


def load_runtime_teaching(
    assets=None,
    *,
    catalog_path=None,
    source_root=None,
    release_id=RELEASE_V08,
):
    """Load compact, deterministic runtime teaching (<= 18k tokens) without offline provenance noise."""
    if assets is not None:
        root = Path(assets).resolve()
        catalog_path = root / "application/catalog.json"
        source_root = root / "knowledge_base/releases/0.5.0-experience-and-claim-boundaries"
    else:
        catalog_path = CATALOG if catalog_path is None else Path(catalog_path)
        source_root = SOURCE if source_root is None else Path(source_root)
    releases_root = Path(source_root).parent
    curated = CuratedKnowledge.load(
        releases_root / "0.6.1-curated-teaching-research", source_root=source_root
    )
    release = ApplicationKnowledge.load(
        releases_root / release_id,
        curated_state=curated.freeze(),
        release_id=release_id,
    )
    units_to_read = UNITS_V08 if release_id == RELEASE_V08 else UNITS
    selected = {}
    for unit in units_to_read:
        reading = release.read(unit)
        for row in reading["application_units"]:
            selected[row["id"]] = _compact_runtime_unit(row)
    ordered_units = [selected[key] for key in sorted(selected)]
    return transport_json(
        {
            "protocol": RUNTIME_TEACHING_PROTOCOL,
            "release_id": release.release_id,
            "knowledge_manifest_sha256": release.manifest_sha256,
            "scope": "纽约早盘双核反转与顺势延续实战教学 (PB-REV-AM / PB-CONT-AM)",
            "policy": RUNTIME_POLICY,
            "handbook": (Path(catalog_path).parent / "PLAYBOOK_HANDBOOK.md").read_text(
                encoding="utf-8"
            ),
            "application_units": ordered_units,
        }
    )

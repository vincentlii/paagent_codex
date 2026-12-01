"""Frozen teaching for the P0 New York morning research scope."""

from ..study import CATALOG, SOURCE, load_curated_knowledge
from .runner import transport_json

UNITS = tuple(f"AK{index:02}" for index in range(1, 18))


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

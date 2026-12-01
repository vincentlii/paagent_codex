"""Check active ICT documentation and preserved historical evidence, without writes."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "ict_bot/archive/documentation_20261102"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def archive_path(value):
    path = (ARCHIVE / value).resolve()
    if not path.is_relative_to(ARCHIVE):
        raise ValueError("archive path escapes its root")
    return path


def check(*, preservation=False):
    errors = []
    manifest = json.loads((ARCHIVE / "manifest.json").read_bytes())
    snapshots = {row["original_path"]: row for row in manifest["files"]}
    for row in snapshots.values():
        path = archive_path(row["snapshot_path"])
        if not path.is_file() or digest(path) != row["sha256"]:
            errors.append("archive identity differs: " + row["original_path"])
    old_audit = manifest["original_audit"]
    audit_path = archive_path(snapshots[old_audit]["snapshot_path"])
    if digest(ROOT / old_audit) != snapshots[old_audit]["sha256"]:
        errors.append("original historical audit was rewritten")
    for row in json.loads(audit_path.read_bytes())["requirements"]:
        for proof in row["evidence"]:
            frozen = snapshots.get(proof["path"])
            if frozen is None or frozen["sha256"] != proof["sha256"]:
                errors.append("historical evidence is missing: " + proof["path"])
    if preservation:
        for name, expected in manifest["protected_original_files"].items():
            path = ROOT / name
            if not path.is_file() or digest(path) != expected:
                errors.append("protected original differs: " + name)
    retired = manifest["retired_active_paths"]
    for old, replacement in retired.items():
        if (ROOT / old).exists():
            errors.append("retired active file reappeared: " + old)
        if not (ROOT / replacement).is_file():
            errors.append("replacement is missing: " + replacement)
    active = set((ROOT / "ict_bot").glob("*.md"))
    active.update((ROOT / "ict_bot/application").glob("*.md"))
    active.discard(ROOT / "ict_bot/application/verification.md")  # dated evidence
    for folder in ("pa_agent/ict_bot", "ict_bot/application/generated", "ict_bot/archive"):
        active.update((ROOT / folder).glob("*.md"))
    active.update(
        ROOT / name
        for name in (
            "ict_bot/knowledge_base/README.md",
            "ict_bot/knowledge_base/AGENTS.md",
            "ict_bot/archive/documentation_20261102/README.md",
        )
    )
    links = 0
    for path in sorted(active):
        text = path.read_text(encoding="utf-8-sig")
        for target in re.findall(r"\[[^\]]*\]\(([^)\n]+)\)", text):
            target = target.strip().strip("<>")
            if urlsplit(target).scheme or target.startswith("#"):
                continue
            relative = unquote(target.split("#", 1)[0])
            if not relative:
                continue
            links += 1
            destination = (path.parent / relative).resolve()
            if not destination.exists():
                errors.append(f"broken link: {path.relative_to(ROOT)} -> {target}")
            if (
                destination.is_relative_to(ROOT)
                and destination.relative_to(ROOT).as_posix() in retired
            ):
                errors.append(f"retired link: {path.relative_to(ROOT)} -> {target}")
    module_path = ROOT / "ict_bot/application/build_catalog.py"
    spec = importlib.util.spec_from_file_location("ict_documentation_catalog", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    catalog_path = ROOT / "ict_bot/application/catalog.json"
    support = json.loads((catalog_path.parent / "support_scope.json").read_bytes())
    if digest(catalog_path) != support["legacy_catalog_sha256"]:
        errors.append("fixed catalogue/support binding differs")
    generated = module.render_documents(json.loads(catalog_path.read_bytes()))
    for name, text in generated.items():
        path = catalog_path.parent / name
        if not path.is_file() or path.read_bytes() != text.encode("utf-8"):
            errors.append("generated documentation drift: " + name)
    return {
        "active_documents": len(active),
        "local_links_checked": links,
        "archived_files": len(snapshots),
        "generated_views": len(generated),
        "protected_originals_checked": len(manifest["protected_original_files"])
        if preservation
        else 0,
        "errors": errors,
        "state_written": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preservation",
        action="store_true",
        help="Also verify all originals against this documentation-migration baseline",
    )
    result = check(preservation=parser.parse_args(argv).preservation)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return bool(result["errors"])


if __name__ == "__main__":
    raise SystemExit(main())

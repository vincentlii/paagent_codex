"""Explicit external assets for installed ICT runtimes; no checkout path mutation."""

import hashlib
import json
import os
import shutil
from pathlib import Path, PurePosixPath

from .runner import transport_json

RELEASES = (
    "0.5.0-experience-and-claim-boundaries",
    "0.6.1-curated-teaching-research",
    "0.7.0-applied-knowledge",
    "0.8.0-applied-knowledge",
)
APPLICATION = (
    "catalog.json",
    "support_scope.json",
    "audit_scope.json",
    "discovery_terms.json",
    "PLAYBOOK_HANDBOOK.md",
    "research_history.json",
)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def fsroot(value):
    """Preserve original archive filenames beyond Windows' legacy path limit."""
    path = Path(value).resolve()
    name = str(path)
    if os.name == "nt" and not name.startswith("\\\\?\\"):
        return Path("\\\\?\\UNC\\" + name[2:] if name.startswith("\\\\") else "\\\\?\\" + name)
    return path


def member_path(root, name):
    relative = PurePosixPath(name)
    path = (root / name).resolve()
    if (
        not name
        or relative.is_absolute()
        or ".." in relative.parts
        or "\\" in name
        or ":" in name
        or not path.is_relative_to(root.resolve())
    ):
        raise ValueError("asset member path exceeds its root")
    return path


def source_paths(root):
    root = fsroot(root)
    return root / "application/catalog.json", root / "knowledge_base/releases" / RELEASES[0]


def build_assets(destination, *, source=None):
    from . import teaching

    source = fsroot(source if source is not None else teaching.CATALOG.parent.parent)
    destination = fsroot(destination)
    if destination.exists():
        raise ValueError("asset destination already exists")
    protected = [
        source / "application",
        *(source / "knowledge_base/releases" / release for release in RELEASES),
    ]
    if any(destination.is_relative_to(path.resolve()) for path in protected):
        raise ValueError("asset destination cannot be inside a source release")
    catalog, parent = source_paths(source)
    text = teaching.load_teaching(catalog_path=catalog, source_root=parent)
    runtime_text = teaching.load_runtime_teaching(catalog_path=catalog, source_root=parent)
    names = ["application/" + name for name in APPLICATION]
    for release in RELEASES:
        directory = source / "knowledge_base/releases" / release
        names.extend(
            path.relative_to(source).as_posix()
            for path in sorted(directory.rglob("*"))
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
        )
    members = []
    for name in names:
        path = member_path(source, name)
        if path.is_symlink():
            raise ValueError("asset source must contain ordinary immutable files")
        raw = path.read_bytes()
        members.append({"path": name, "bytes": len(raw), "sha256": sha(raw)})
    manifest = {
        "protocol": "ict_playbook_assets_v1",
        "teaching_sha256": sha(text.encode()),
        "knowledge_manifest_sha256": json.loads(text)["knowledge_manifest_sha256"],
        "runtime_teaching_sha256": sha(runtime_text.encode()),
        "runtime_knowledge_manifest_sha256": json.loads(runtime_text)["knowledge_manifest_sha256"],
        "members": sorted(members, key=lambda row: row["path"]),
    }
    destination.mkdir(parents=True)
    for member in manifest["members"]:
        target = member_path(destination, member["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(member_path(source, member["path"]), target)
    # A partial copy has no valid manifest and can never be treated as ready.
    (destination / "manifest.json").write_text(transport_json(manifest) + "\n", encoding="utf8")
    return verify_assets(destination)


def verify_assets(root, *, expected=None):
    from ..research_budget import ResearchHistory
    from .teaching import load_runtime_teaching, load_teaching

    root = fsroot(root)
    raw = (root / "manifest.json").read_bytes()
    if expected is not None and sha(raw) != expected:
        raise ValueError("asset manifest identity differs")
    manifest = json.loads(raw)
    if manifest.get("protocol") != "ict_playbook_assets_v1":
        raise ValueError("asset protocol differs")
    names = []
    for member in manifest["members"]:
        path = member_path(root, member["path"])
        content = path.read_bytes()
        if path.is_symlink() or len(content) != member["bytes"] or sha(content) != member["sha256"]:
            raise ValueError("asset member hash differs")
        names.append(member["path"])
    actual = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
    if len(names) != len(set(names)) or set(names) | {"manifest.json"} != actual:
        raise ValueError("asset member set differs")
    catalog, source = source_paths(root)
    text = load_teaching(catalog_path=catalog, source_root=source)
    if (
        sha(text.encode()) != manifest["teaching_sha256"]
        or json.loads(text)["knowledge_manifest_sha256"] != manifest["knowledge_manifest_sha256"]
    ):
        raise ValueError("asset teaching identity differs")
    if "runtime_teaching_sha256" in manifest:
        runtime_text = load_runtime_teaching(catalog_path=catalog, source_root=source)
        if (
            sha(runtime_text.encode()) != manifest["runtime_teaching_sha256"]
            or json.loads(runtime_text)["knowledge_manifest_sha256"]
            != manifest["runtime_knowledge_manifest_sha256"]
        ):
            raise ValueError("asset runtime teaching identity differs")
    ResearchHistory.from_bytes((root / "application/research_history.json").read_bytes())
    return manifest | {"manifest_sha256": sha(raw)}


def load_settings(path):
    from .teaching import RUNTIME_TEACHING_PROTOCOL, load_runtime_teaching, load_teaching

    path = Path(path).resolve()
    settings = json.loads(path.read_bytes())
    use_runtime = settings.get("teaching_protocol") == RUNTIME_TEACHING_PROTOCOL
    if "assets" in settings:
        spec = settings["assets"]
        if set(spec) != {"root", "manifest_sha256"}:
            raise ValueError("explicit asset root and manifest identity are required")
        root = (path.parent / spec["root"]).resolve()
        verify_assets(root, expected=spec["manifest_sha256"])
        catalog, source = source_paths(root)
        text = (
            load_runtime_teaching(catalog_path=catalog, source_root=source)
            if use_runtime
            else load_teaching(catalog_path=catalog, source_root=source)
        )
        if "teaching" in settings and settings["teaching"] != text:
            raise ValueError("profile teaching differs from its verified assets")
        settings["assets"] = spec | {"root": str(root)}
        settings["teaching"] = text
    elif "teaching" not in settings:
        settings["teaching"] = load_runtime_teaching() if use_runtime else load_teaching()
    return settings


def history_bytes(settings):
    if "assets" in settings:
        spec = settings["assets"]
        root = Path(spec["root"])
        verify_assets(root, expected=spec["manifest_sha256"])
        return (root / "application/research_history.json").read_bytes()
    from ..study import CATALOG

    return (CATALOG.parent / "research_history.json").read_bytes()

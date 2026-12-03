"""Check active ICT documentation, Obsidian vault, and preserved historical evidence, without writes."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import subprocess
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE_REL = Path("ict_bot/archive/documentation_20261102")

VAULT_CARDS = (
    "00_HOME_MOC.md",
    "01_RULES_AND_INVARIANTS.md",
    "02_ROADMAP_AND_PROGRESS.md",
    "03_OPERATOR_RUNBOOK.md",
    "04_ISSUES_AND_FIX_LOG.md",
    "05_AGENT_HANDOFF.md",
)
VAULT_REQUIRED_FIELDS = (
    "doc_id",
    "doc_type",
    "title",
    "status",
    "owner_scope",
    "owner_track",
    "updated",
    "last_verified_at",
    "verified_commit",
)
LEGACY_READONLY_CONTRACTS = (
    "ict_bot/application/CURATED_TRANSPORT.md",
    "ict_bot/application/CURATED_DECISION.md",
    "ict_bot/application/PAPER_ROUTE.md",
    "ict_bot/application/MANAGED_SCHEDULING.md",
)
OBSIDIAN_REQUIRED_SETTINGS = {
    "useMarkdownLinks": True,
    "newLinkFormat": "relative",
    "attachmentFolderPath": "vault/assets",
}

FENCE = re.compile(r"^[ \t]{0,3}([~]{3,}|[`]{3,})(.*)$")
INLINE_CODE = re.compile(r"`[^`\n]+`")
WIKILINK = re.compile(r"\[\[[^\]\n]+\]\]")
MARKDOWN_LINK = re.compile(
    r"\[[^\]]*\]\(\s*(?:<([^>\n]+)>|([^)\n]+?))(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'))?\s*\)"
)
CREDENTIAL = re.compile(
    r"(?<![\w-])sk-[A-Za-z0-9]{20,}\b|BEGIN [^-\r\n]*PRIVATE KEY"
    r"""|(?im:^\s*(?:[-*]\s+)?["'`]?(?:api[_-]?key|passphrase|secret)["'`]?\s*[:=]\s*["']?[^\s<{$]["'\w./+=-]{5,})"""
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def archive_path(archive_root: Path, value: str) -> Path:
    path = (archive_root / value).resolve()
    if not path.is_relative_to(archive_root):
        raise ValueError("archive path escapes its root")
    return path


def parse_frontmatter(text: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}
    result: dict[str, str] = {}
    for line in lines[1:end_idx]:
        match = re.fullmatch(r"([a-z_]+):\s*(.*)", line.strip())
        if match:
            result[match[1]] = match[2].strip().strip("\"'")
    return result


def iter_non_fenced_lines(text: str):
    fence = ""
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE.match(line)
        if fence:
            if match and match[1].startswith(fence) and not match[2].strip():
                fence = ""
        elif match:
            fence = match[1]
        else:
            yield number, line


def check_ict_track_paths(branch: str, paths: list[str]) -> list[str]:
    """Return changed paths that violate ICT track path isolation on ict/* branches."""
    if not branch.startswith("ict/"):
        return []
    violations = []
    for name in paths:
        path = PurePosixPath(name.replace("\\", "/"))
        allowed = (
            path.parts[:1] == ("ict_bot",)
            or path.parts[:2] == ("pa_agent", "ict_bot")
            or (path.parts[:1] == ("tests",) and path.name.startswith("test_ict_"))
        )
        if not allowed:
            violations.append(name)
    return violations


def _check_git_ict_boundary(root: Path) -> list[str]:
    if not (root / ".git").exists():
        return []

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    branch = git("branch", "--show-current")
    if branch.returncode:
        return []
    name = branch.stdout.strip()
    if not name.startswith("ict/"):
        return []
    if git("show-ref", "--quiet", "--verify", "refs/heads/main").returncode != 0:
        return []
    comparisons = (
        git("diff", "--name-only", "-z", "main...HEAD"),
        git("diff", "--name-only", "-z", "HEAD"),
        git("ls-files", "--others", "--exclude-standard", "-z"),
    )
    if any(result.returncode for result in comparisons):
        return ["could not inspect ICT branch paths"]
    paths = sorted({p for res in comparisons for p in res.stdout.split("\0") if p})
    return [f"ict track path violation: {p}" for p in check_ict_track_paths(name, paths)]


def _check_obsidian_config(root: Path) -> tuple[bool, list[str]]:
    errors: list[str] = []
    app_path = root / "ict_bot/.obsidian/app.json"
    try:
        actual = json.loads(app_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        actual = None
    for key, expected in OBSIDIAN_REQUIRED_SETTINGS.items():
        if not isinstance(actual, dict) or actual.get(key) != expected:
            errors.append(f"ict_bot/.obsidian/app.json: missing or invalid {key}")

    graph_path = root / "ict_bot/.obsidian/graph.json"
    try:
        graph = json.loads(graph_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        graph = None
    if not isinstance(graph, dict):
        errors.append("ict_bot/.obsidian/graph.json: missing or invalid JSON object")
    return (not errors), errors


def _check_vault_and_legacy(root: Path) -> tuple[list[Path], list[str]]:
    errors: list[str] = []
    vault_dir = root / "ict_bot/vault"
    expected_cards = [vault_dir / name for name in VAULT_CARDS]
    extra_cards = sorted(set(vault_dir.glob("*.md")) - set(expected_cards)) if vault_dir.is_dir() else []
    for extra in extra_cards:
        errors.append(f"unexpected vault card: {extra.relative_to(root).as_posix()}")

    seen_ids: set[str] = set()
    existing_cards: list[Path] = []
    for card in expected_cards:
        rel = card.relative_to(root).as_posix()
        if not card.is_file():
            errors.append(f"missing vault card: {rel}")
            continue
        existing_cards.append(card)
        text = card.read_text(encoding="utf-8-sig")
        meta = parse_frontmatter(text)
        for field in VAULT_REQUIRED_FIELDS:
            if not meta.get(field):
                errors.append(f"vault frontmatter missing {field}: {rel}")
        if meta.get("status") != "active":
            errors.append(f"vault card requires status=active: {rel}")
        if meta.get("owner_scope") != "ict" or meta.get("owner_track") != "ict":
            errors.append(f"vault card requires owner_scope=ict and owner_track=ict: {rel}")
        doc_id = meta.get("doc_id")
        if doc_id:
            if doc_id in seen_ids:
                errors.append(f"duplicate vault doc_id {doc_id}: {rel}")
            seen_ids.add(doc_id)
        if card.name == "05_AGENT_HANDOFF.md" and len(text.splitlines()) > 120:
            errors.append(f"handoff card exceeds 120 lines: {rel}")
        if CREDENTIAL.search(text):
            errors.append(f"possible credential in vault card: {rel}")

    for rel in LEGACY_READONLY_CONTRACTS:
        path = root / rel
        if not path.is_file():
            errors.append(f"missing legacy contract: {rel}")
            continue
        meta = parse_frontmatter(path.read_text(encoding="utf-8-sig"))
        if meta.get("status") != "legacy_readonly":
            errors.append(f"legacy contract requires status=legacy_readonly: {rel}")

    return existing_cards, errors


def check(
    *,
    preservation: bool = False,
    root: Path | None = None,
    originals_root: Path | None = None,
    check_git_track: bool = True,
):
    base = (root or ROOT).resolve()
    orig_base = originals_root.resolve() if originals_root is not None else None
    archive_root = (base / ARCHIVE_REL).resolve()

    errors: list[str] = []
    manifest = json.loads((archive_root / "manifest.json").read_bytes())
    snapshots = {row["original_path"]: row for row in manifest["files"]}
    for row in snapshots.values():
        path = archive_path(archive_root, row["snapshot_path"])
        if not path.is_file() or digest(path) != row["sha256"]:
            errors.append("archive identity differs: " + row["original_path"])
    old_audit = manifest["original_audit"]
    audit_path = archive_path(archive_root, snapshots[old_audit]["snapshot_path"])
    old_audit_live = base / old_audit
    if not old_audit_live.is_file() or digest(old_audit_live) != snapshots[old_audit]["sha256"]:
        errors.append("original historical audit was rewritten")
    for row in json.loads(audit_path.read_bytes())["requirements"]:
        for proof in row["evidence"]:
            frozen = snapshots.get(proof["path"])
            if frozen is None or frozen["sha256"] != proof["sha256"]:
                errors.append("historical evidence is missing: " + proof["path"])

    protected_checked = 0
    if preservation:
        for name, expected in manifest["protected_original_files"].items():
            protected_checked += 1
            path = base / name
            if path.is_file():
                if digest(path) != expected:
                    errors.append("protected original differs: " + name)
            elif orig_base is not None and (orig_base / name).is_file():
                if digest(orig_base / name) != expected:
                    errors.append("protected original differs: " + name)
            else:
                errors.append("protected original differs: " + name)

    retired = manifest["retired_active_paths"]
    for old, replacement in retired.items():
        if (base / old).exists():
            errors.append("retired active file reappeared: " + old)
        if not (base / replacement).is_file():
            errors.append("replacement is missing: " + replacement)

    obsidian_ok, obsidian_errors = _check_obsidian_config(base)
    errors.extend(obsidian_errors)

    vault_cards, vault_errors = _check_vault_and_legacy(base)
    errors.extend(vault_errors)

    active: set[Path] = set((base / "ict_bot").glob("*.md"))
    active.update((base / "ict_bot/application").glob("*.md"))
    active.discard(base / "ict_bot/application/verification.md")  # dated evidence
    active.update(vault_cards)
    for folder in ("pa_agent/ict_bot", "ict_bot/application/generated", "ict_bot/archive"):
        folder_path = base / folder
        if folder_path.is_dir():
            active.update(folder_path.glob("*.md"))
    for name in (
        "ict_bot/knowledge_base/README.md",
        "ict_bot/knowledge_base/AGENTS.md",
        "ict_bot/archive/documentation_20261102/README.md",
    ):
        candidate = base / name
        if candidate.is_file():
            active.add(candidate)

    links = 0
    wikilink_violations = 0
    for path in sorted(active):
        rel_doc = path.relative_to(base).as_posix()
        text = path.read_text(encoding="utf-8-sig")
        for lineno, line in iter_non_fenced_lines(text):
            cleaned = INLINE_CODE.sub("", line)
            if WIKILINK.search(cleaned):
                wikilink_violations += 1
                errors.append(f"wikilink forbidden: {rel_doc}:{lineno}")
            for match in MARKDOWN_LINK.finditer(cleaned):
                target = (match[1] or match[2]).strip()
                if urlsplit(target).scheme or target.startswith("#"):
                    continue
                relative = unquote(target.split("#", 1)[0])
                if not relative:
                    continue
                links += 1
                destination = (path.parent / relative).resolve()
                if not destination.is_relative_to(base) or not destination.exists():
                    errors.append(f"broken link: {rel_doc} -> {target}")
                elif destination.relative_to(base).as_posix() in retired:
                    errors.append(f"retired link: {rel_doc} -> {target}")

    module_path = base / "ict_bot/application/build_catalog.py"
    spec = importlib.util.spec_from_file_location("ict_documentation_catalog", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    catalog_path = base / "ict_bot/application/catalog.json"
    support = json.loads((catalog_path.parent / "support_scope.json").read_bytes())
    if digest(catalog_path) != support["legacy_catalog_sha256"]:
        errors.append("fixed catalogue/support binding differs")
    generated = module.render_documents(json.loads(catalog_path.read_bytes()))
    for name, text in generated.items():
        path = catalog_path.parent / name
        if not path.is_file() or path.read_bytes() != text.encode("utf-8"):
            errors.append("generated documentation drift: " + name)

    track_violations = _check_git_ict_boundary(base) if check_git_track else []
    errors.extend(track_violations)

    return {
        "active_documents": len(active),
        "vault_cards_checked": len(vault_cards),
        "legacy_contracts_checked": len(LEGACY_READONLY_CONTRACTS),
        "obsidian_config_ok": obsidian_ok,
        "local_links_checked": links,
        "wikilink_violations": wikilink_violations,
        "track_path_violations": len(track_violations),
        "archived_files": len(snapshots),
        "generated_views": len(generated),
        "protected_originals_checked": protected_checked,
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
    parser.add_argument(
        "--originals-root",
        type=Path,
        default=None,
        help="Optional root containing gitignored local historical originals for --preservation",
    )
    parser.add_argument(
        "--no-track-check",
        action="store_true",
        help="Skip ICT Git branch path isolation check",
    )
    args = parser.parse_args(argv)
    result = check(
        preservation=args.preservation,
        originals_root=args.originals_root,
        check_git_track=not args.no_track_check,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())

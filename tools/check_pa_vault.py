"""Check the PA Obsidian vault and branch path boundaries without extra dependencies."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
CARD_NAMES = (
    "00_HOME_MOC.md",
    "01_RULES_AND_INVARIANTS.md",
    "02_ROADMAP_AND_PROGRESS.md",
    "03_OPERATOR_RUNBOOK.md",
    "04_ISSUES_AND_FIX_LOG.md",
    "05_AGENT_HANDOFF.md",
)
CARD_FIELDS = ("doc_id", "title", "status", "owner_track", "last_verified_at", "verified_commit")
LINK = re.compile(r"\]\(\s*(?:<([^>\n]+)>|((?:\\.|[^\s()\\])+))"
                  r"""(?:[ \t]+(?:"[^"\n]*"|'[^'\n]*'))?[ \t]*\)""")
FENCE = re.compile(r"^[ \t]{0,3}([~]{3,}|[\x60]{3,})(.*)$")
WIKILINK = re.compile(r"\[\[[^\]\n]+\]\]")
CREDENTIAL = re.compile(
    r"(?<![\w-])sk-[A-Za-z0-9]{20,}\b|BEGIN [^-\r\n]*PRIVATE KEY"
    r"""|(?im:^\s*(?:[-*]\s+)?["'\x60]?(?:api[_-]?key|passphrase|secret)["'\x60]?\s*[:=]\s*["']?[^\s<{\x24]["'\w./+=-]{5,})"""
)


def check_track_paths(branch: str, paths: list[str]) -> list[str]:
    """Return changed paths that belong to ICT or shared dependencies on a PA branch."""
    if not branch.startswith(("pa/", "hotfix/pa-")):
        return []
    violations = []
    for name in paths:
        path = PurePosixPath(name.replace("\\", "/"))
        if (
            path.parts[:1] == ("ict_bot",)
            or path.parts[:2] == ("pa_agent", "ict_bot")
            or (path.parts[:1] == ("tests",) and path.name.startswith("test_ict_"))
            or path.as_posix() in {"pyproject.toml", "uv.lock"}
        ):
            violations.append(name)
    return violations


def _frontmatter(text: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return {}
    result = {}
    for line in lines[1:lines.index("---", 1)]:
        match = re.fullmatch(r"([a-z_]+):\s*(.*)", line)
        if match:
            result[match[1]] = match[2].strip().strip("\"'")
    return result


def _markdown_lines(text: str):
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


def _navigation_issues(root: Path, path: Path, text: str) -> list[str]:
    relative = path.relative_to(root).as_posix()
    issues = []
    for number, line in _markdown_lines(text):
        if WIKILINK.search(line):
            issues.append(f"{relative}:{number}: wikilink; use a relative Markdown link")
        for match in LINK.finditer(line):
            raw = re.sub(r"\\([() ])", r"\1", match[1] or match[2])
            target = urlsplit(raw)
            if target.scheme or target.netloc or not target.path:
                continue
            path_text = unquote(target.path)
            local_target = (path.parent / path_text).resolve()
            if not local_target.is_relative_to(root) or not local_target.exists():
                issues.append(f"{relative}:{number}: missing relative target {path_text}")
    return issues


def _tracked_boundary(root: Path) -> list[str]:
    if not (root / ".git").exists():
        return []

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, encoding="utf-8", check=False,
        )

    branch = git("branch", "--show-current")
    if branch.returncode:
        return ["could not read current Git branch"]
    name = branch.stdout.strip()
    if not name.startswith(("pa/", "hotfix/pa-")):
        return []
    if git("show-ref", "--quiet", "--verify", "refs/heads/main").returncode == 1:
        return []
    comparisons = (
        git("diff", "--name-only", "-z", "main...HEAD"),
        git("diff", "--name-only", "-z", "HEAD"),
        git("ls-files", "--others", "--exclude-standard", "-z"),
    )
    if any(result.returncode for result in comparisons):
        return ["could not inspect PA branch paths"]
    paths = sorted({path for result in comparisons for path in result.stdout.split("\0") if path})
    return [f"{path}: PA branch path violation" for path in check_track_paths(name, paths)]


def check_vault(root: Path) -> list[str]:
    root = root.resolve()
    vault = root / "docs/vault"
    errors = []
    config = root / "docs/.obsidian/app.json"
    settings = {"useMarkdownLinks": True, "newLinkFormat": "relative",
                "showUnsupportedFiles": True, "strictLineBreaks": False,
                "attachmentFolderPath": "assets"}
    try:
        actual = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        actual = None
    for name, value in settings.items():
        if not isinstance(actual, dict) or actual.get(name) != value:
            errors.append(f"docs/.obsidian/app.json: invalid or missing {name}")
    lead_files = [
        root / name for name in ("AGENTS.md", "README.md", "docs/knowledge/README.md",
                                 "docs/quality/README.md")
    ]
    active_cards = [vault / name for name in CARD_NAMES]
    extra_cards = set(vault.glob("*.md")) - set(active_cards)
    errors.extend(f"{card.relative_to(root).as_posix()}: unexpected active card"
                  for card in sorted(extra_cards))
    ids: set[str] = set()
    for path in (*lead_files, *active_cards, *sorted(extra_cards)):
        rel = path.relative_to(root).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            errors.append(f"{rel}: required Markdown missing or unreadable")
            continue
        errors.extend(_navigation_issues(root, path, text))
        if path.parent != vault:
            continue
        metadata = _frontmatter(text)
        for field in CARD_FIELDS:
            if not metadata.get(field):
                errors.append(f"{rel}: missing frontmatter {field}")
        if metadata.get("status") != "active" or metadata.get("owner_track") != "pa":
            errors.append(f"{rel}: requires status: active and owner_track: pa")
        if doc_id := metadata.get("doc_id"):
            if doc_id in ids:
                errors.append(f"{rel}: duplicate frontmatter doc_id")
            ids.add(doc_id)
        if path.name == CARD_NAMES[-1] and len(text.splitlines()) > 120:
            errors.append(f"{rel}: handoff exceeds 120 lines")
        if CREDENTIAL.search(text):
            errors.append(f"{rel}: possible credential")
    archive = root / "docs/99_Archive"
    archived_notes = sorted(archive.rglob("*.md"))
    if not archived_notes:
        errors.append("docs/99_Archive: missing archive notes")
    for path in archived_notes:
        if _frontmatter(path.read_text(encoding="utf-8")).get("status") != "archived":
            errors.append(f"{path.relative_to(root).as_posix()}: archive requires status: archived")
    return errors + _tracked_boundary(root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, default=ROOT, nargs="?")
    errors = check_vault(parser.parse_args(argv).root)
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())

"""Validate KB provenance, references, counts, hashes and exact ZIP membership."""
from __future__ import annotations

import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path


class ValidationError(ValueError):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValidationError(message)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_rows(path: Path) -> list[dict]:
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        require(bool(line.strip()), f"blank JSONL record: {path.name}:{n}")
        row = json.loads(line)
        require(isinstance(row, dict), f"non-object record: {path.name}:{n}")
        rows.append(row)
    ids = [r["id"] for r in rows]
    require(len(ids) == len(set(ids)), f"duplicate id in {path.name}")
    return rows


def validate(root: Path, check_zip: bool = True) -> dict:
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    require(root.name == manifest["release_id"], "release directory identity mismatch")
    require(manifest["schema_version"] == "zeussy_kb_pilot_v1", "unknown schema version")
    require(manifest["decision_ready"] is False and manifest["core_teaching_complete"] is False,
            "pilot cannot claim complete teaching or decision readiness")
    members = manifest["members"]
    names = [r["path"] for r in members]
    require(len(names) == len(set(names)), "duplicate manifest member")
    require(all(Path(n).name == n and "/" not in n and "\\" not in n for n in names), "unsafe member path")
    require(set(names) | {"manifest.json"} == {p.name for p in root.iterdir()}, "unlisted or missing file")
    for member in members:
        data = (root / member["path"]).read_bytes()
        require(len(data) == member["bytes"], "member size mismatch: " + member["path"])
        require(sha(data) == member["sha256"], "member hash mismatch: " + member["path"])
        text = data.decode("utf-8")
        require("\ufffd" not in text, "replacement character: " + member["path"])
        require(not re.search(r"turn\d+(?:search|view|fetch)\d+|[\ue200-\ue202]", text), "nonportable citation")
    collections = {n: load_rows(root / (n + ".jsonl")) for n in ["sources", "knowledge", "cases", "media"]}
    sources = {r["id"]: r for r in collections["sources"]}
    knowledge = {r["id"]: r for r in collections["knowledge"]}
    media = {r["id"]: r for r in collections["media"]}
    for source in sources.values():
        require(source["url"].startswith("https://"), "source without portable URL")
        for member in source.get("members", []):
            require(member["source_id"] in sources, "unknown playlist member")
        if source["kind"] == "official_video":
            require(source["body_status"] == "metadata_only" and source["eligible_for_teaching"] is False,
                    "unread video promoted to teaching")
    for group in ["knowledge", "cases"]:
        for row in collections[group]:
            require(bool(row["source_refs"]), "missing provenance: " + row["id"])
            for ref in row["source_refs"]:
                require(ref["source_id"] in sources, "unknown source: " + row["id"])
                source = sources[ref["source_id"]]
                require(source["eligible_for_teaching"] is True, "unread source used as teaching")
                require(ref["post_id"] in {a["post_id"] for a in source.get("anchors", [])},
                        "unknown paragraph: " + row["id"])
    for row in collections["media"]:
        require(bool(re.fullmatch(r"[0-9a-f]{64}", row["sha256"])), "bad media hash")
        require(row["redistributed"] is False, "raw media unexpectedly distributed")
        for sid in row["source_ids"]:
            require(sid in sources, "unknown media source")
            require(set(row["post_ids"]) <= {a["post_id"] for a in sources[sid].get("anchors", [])},
                    "media paragraph outside source")
    for case in collections["cases"]:
        require(case["media_id"] in media, "unknown case media")
        illustration = media[case["media_id"]]
        require(illustration["role"] == "historical_chart_illustration", "cover or diagram used as chart case")
        require(all(ref["source_id"] in illustration["source_ids"] and ref["post_id"] in illustration["post_ids"]
                    for ref in case["source_refs"]), "case/media provenance mismatch")
        require(case["replay_ready"] is False and case["actual_fills_verified"] is False,
                "retrospective illustration promoted to verified trade")
        require(all(case[x] is None for x in ["entry", "stop", "target", "market_known_at", "annotation_known_at"]),
                "unknown trade or causal time was invented")
        for kid in case["knowledge_ids"]:
            require(kid in knowledge, "unknown case knowledge")
    inv = json.loads((root / "course_catalog.json").read_text(encoding="utf-8"))
    vids = {r["video_id"] for r in inv["videos"]}
    require(len(vids) == len(inv["videos"]), "duplicate official video")
    require(all(v["channel_id"] == inv["channel_id"] for v in inv["videos"]), "channel mismatch")
    for playlist in inv["playlists"]:
        require(playlist["video_count_observed"] == len(playlist["videos"]), "playlist count mismatch")
        require(all(v["video_id"] in vids for v in playlist["videos"]), "missing catalog video")
    counts = {n:len(r) for n,r in collections.items()}
    counts.update(official_videos=len(vids), official_playlists=len(inv["playlists"]),
                  archive_threads_read=sum(s["body_status"] == "archive_text_read" for s in sources.values()),
                  transcripts_acquired=0, complete_teaching_models=0, replay_ready_cases=0)
    require(counts == manifest["counts"], "declared counts differ from actual records")
    if check_zip:
        package = root.parent / (root.name + ".zip")
        expected = {root.name + "/" + n for n in names + ["manifest.json"]}
        with zipfile.ZipFile(package) as archive:
            require(len(archive.namelist()) == len(set(archive.namelist())), "duplicate ZIP member")
            require(set(archive.namelist()) == expected, "ZIP member set differs from whitelist")
            require(archive.testzip() is None, "ZIP CRC failure")
            for name in expected:
                require(archive.read(name) == (root / name.split("/", 1)[1]).read_bytes(), "ZIP byte mismatch")
        checksum = package.with_suffix(package.suffix + ".sha256").read_text(encoding="ascii").split()[0]
        require(checksum == sha(package.read_bytes()), "ZIP checksum mismatch")
    return {"valid":True, "release_id":manifest["release_id"], "decision_ready":False,
            "counts":counts, "zip_verified":check_zip}


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 2, "usage: validate.py RELEASE_DIRECTORY")
        print(json.dumps(validate(Path(sys.argv[1]).resolve()), ensure_ascii=True))
    except (ValidationError, OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        print(json.dumps({"valid":False, "error":str(error)}, ensure_ascii=True))
        raise SystemExit(1)

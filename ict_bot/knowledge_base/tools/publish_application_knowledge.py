"""Publish reviewed application teaching without editing previous releases."""

# ruff: noqa: RUF001 -- generated Chinese teaching uses Chinese punctuation.

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

from pa_agent.ict_bot.application_knowledge import (
    CONTENT_FIELDS,
    RELEASE,
    ApplicationKnowledge,
)
from pa_agent.ict_bot.curated import EDITION_MANIFEST, CuratedKnowledge
from pa_agent.ict_bot.paging import canonical


def render_readme(data):
    release_id = data.get("release_id", RELEASE)
    version_tag = release_id.split("-", 1)[0]
    supersedes_line = (
        f"本版独立发行并声明取代 `{data['supersedes']}`（历史 `0.5.0–0.7.0` 发行目录保持零字节改写）。"
        if data.get("supersedes")
        else "本版是经过审阅的研究者综合与精确数学补充；依赖固定0.6.1与0.5来源档案。"
    )
    lines = [
        f"# ICT应用知识补充版{version_tag}",
        "",
        f"{supersedes_line}来源证据未决与应用解释分开记账，不伪造作者原话或历史成交。",
        "",
        "运行按需读完整AK单元及其必要AK依赖，不逐次回看视频/原文。若需要原始来源核查，使用source_refs/source_navigation；这些指针本身不授原文引用。",
        "",
        "runtime_ready=false；trade_authorization=false。工程读取通过不等于专业能力、性能或收益验证。",
        "",
        "机器正文与全部身份见[knowledge.json](knowledge.json)、[manifest](manifest.json)。本手册由同份JSON生成，禁止单独编辑。",
        "",
        "## 组织与用途",
        "",
        *data["overview"],
        "",
        "## 知识目录",
        "",
        "| ID | 主题 | 必要AK依赖 |",
        "|---|---|---|",
    ]
    for row in data["units"]:
        lines.append(f'| {row["id"]} | {row["title"]} | {", ".join(row["requires"]) or "无"} |')
    lines.extend(["", "## 模型、场景与管理导航", "",
                  "以下只帮助发现适用知识，不是每笔必读、必过条件。", "",
                  "| 原目录对象 | 应用知识 |", "|---|---|"])
    for row in data["application_links"]:
        lines.append(f'| {row["object_id"]} | {", ".join(row["application_unit_ids"])} |')
    labels = dict(
        zip(
            CONTENT_FIELDS,
            (
                "定义与作用",
                "适用前提",
                "确认与正向使用",
                "反证与不参与",
                "失效",
                "管理",
                "无图事实需要",
                "代码职责",
                "LLM职责",
                "禁止推断",
            ),
            strict=True,
        )
    )
    for row in data["units"]:
        lines.extend(["", f'## {row["id"]}：{row["title"]}', "", f'身份：{row["authority"]}。'])
        for key in CONTENT_FIELDS:
            value = row[key]
            lines.extend(["", f"### {labels[key]}", ""])
            lines.extend(["- " + x for x in value] if isinstance(value, list) else [value])
        if row.get("reasoning_example"):
            lines.extend(["", "### 研究者构造的条件例", "", row["reasoning_example"]["text"]])
        lines.extend(
            ["", "来源导航（不等于原文已读）：" + "、".join(row["source_unit_ids"]) + "。"]
        )
    lines.extend(
        [
            "",
            "## 62项未决的应用处置",
            "",
            "全部原source_status及source_claim_sha256保留，source_evidence_closed=false。下表说明如何使用已知关系，不宣称未知原句已恢复。",
            "",
            "| 原主张 | 应用解释 | 对应知识 |",
            "|---|---|---|",
        ]
    )
    for row in data["claim_dispositions"]:
        resolution = row["application_resolution"]
        if isinstance(resolution, list):
            resolution = "；".join(resolution)
        lines.append(
            f'| {row["claim_id"]} | {resolution.replace("|", " / ")} | {", ".join(row["application_unit_ids"])} |'
        )
    lines.extend(["", "## 五处缺证与独立机制例", ""])
    for row in data["gap_dispositions"]:
        example = row["constructed_example"]
        lines.extend([f'### {row["case_id"]}', "", row["application_resolution"], "",
                      "这是研究者构造的条件例，不是旧交易复原。已给定：", ""])
        lines.extend("- " + value for value in example["as_of_information"])
        lines.extend(["", "分支与新信息：", ""])
        lines.extend("- " + value for value in example["competing_paths_and_updates"])
        lines.extend(["", "限制：" + example["excluded_inference"], ""])
    lines.extend(["## 来源与实际读取范围", ""])
    for source in data["sources"]:
        label = f'[{source["title"]}]({source["url"]})' if source.get("url") else source["title"]
        lines.extend(
            [f'- {source["id"]}：{label}；{source["access_scope"]}；限制：{source["limitations"]}']
        )
    return ("\n".join(lines) + "\n").encode("utf8")


def publish(reviewed, output, *, curated):
    output = Path(output)
    archive = output.parent / (output.name + ".zip")
    if output.exists() or archive.exists():
        raise ValueError("application release already exists; use a new version")
    # Validate all content before creating an immutable release directory.
    from pa_agent.ict_bot.application_knowledge import _validate

    _validate(reviewed, curated.freeze())
    readme = render_readme(reviewed)
    output.mkdir()
    (output / "knowledge.json").write_bytes(
        (json.dumps(reviewed, ensure_ascii=False, indent=2) + "\n").encode("utf8")
    )
    (output / "README.md").write_bytes(readme)
    members = []
    for path in sorted(output.iterdir()):
        raw = path.read_bytes()
        members.append(
            {"path": path.name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        )
    release_id = reviewed.get("release_id", RELEASE)
    manifest = {
        "schema_version": "ict_applied_manifest_v1",
        "release_id": release_id,
        "base_manifest_sha256": EDITION_MANIFEST,
        **({"supersedes": reviewed["supersedes"]} if reviewed.get("supersedes") else {}),
        **(
            {"supersedes_manifest_sha256": reviewed["supersedes_manifest_sha256"]}
            if reviewed.get("supersedes_manifest_sha256")
            else {}
        ),
        "canonical_content_sha256": hashlib.sha256(canonical(reviewed)).hexdigest(),
        "runtime_ready": False,
        "trade_authorization": False,
        "members": members,
    }
    raw = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf8")
    digest = hashlib.sha256(raw).hexdigest()
    (output / "manifest.json").write_bytes(raw)
    (output / "manifest.sha256").write_text(digest + "\n", encoding="ascii")
    ApplicationKnowledge.load(
        output,
        curated_state=curated.freeze(),
        expected_manifest_sha256=digest,
        release_id=release_id,
    )
    zip_date = (2026, 12, 7, 0, 0, 0) if release_id != RELEASE else (2026, 11, 2, 0, 0, 0)
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as handle:
        for path in sorted(output.iterdir()):
            info = zipfile.ZipInfo(output.name + "/" + path.name, date_time=zip_date)
            info.compress_type = zipfile.ZIP_DEFLATED
            handle.writestr(info, path.read_bytes())
    with zipfile.ZipFile(archive) as handle:
        for path in output.iterdir():
            if handle.read(output.name + "/" + path.name) != path.read_bytes():
                raise ValueError("application archive roundtrip differs")
    archive.with_name(archive.name + ".sha256").write_text(
        hashlib.sha256(archive.read_bytes()).hexdigest() + "\n", encoding="ascii"
    )
    return {
        "manifest_sha256": digest,
        "canonical_content_sha256": manifest["canonical_content_sha256"],
        "units": len(reviewed["units"]),
        "claims": len(reviewed["claim_dispositions"]),
        "gaps": len(reviewed["gap_dispositions"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--edition", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = publish(
        json.loads(args.input.read_bytes()),
        args.output,
        curated=CuratedKnowledge.load(args.edition, source_root=args.source),
    )
    print(json.dumps(result))


if __name__ == "__main__":
    main()

"""Assemble a local wheel, frozen dependencies and complete ICT assets; never install or run."""

# ruff: noqa: RUF001 -- generated Chinese installation instructions retain native punctuation

import argparse
import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path

from pa_agent.ict_bot.playbook.forward_review import TOKENIZER_CACHE_KEY, TOKENIZER_SHA256
from pa_agent.ict_bot.playbook.resources import build_assets, fsroot, verify_assets


def build(destination, wheel, requirements, lock, *, tokenizer, source=None):
    destination = fsroot(destination)
    wheel, requirements, lock = (Path(path).resolve() for path in (wheel, requirements, lock))
    if destination.exists() or destination.with_suffix(".zip").exists():
        raise ValueError("bundle output already exists; preserve the original artifact")
    if (
        wheel.suffix != ".whl"
        or not wheel.is_file()
        or not requirements.is_file()
        or not lock.is_file()
    ):
        raise ValueError("existing wheel, exported requirements and original lock are required")
    text = requirements.read_text(encoding="utf8")
    if "--hash=sha256:" not in text or "hyperliquid-python-sdk==0.24.0" not in text:
        raise ValueError("bundle requires hashed dependencies including the frozen execution SDK")
    if re.search(r"(?m)^mcp==2\.1\.1(?:\s|$)", text) is None:
        raise ValueError("bundle requires the frozen MCP dependency for CLI delivery")
    vocabulary = Path(tokenizer).read_bytes()
    if hashlib.sha256(vocabulary).hexdigest() != TOKENIZER_SHA256:
        raise ValueError("bundle requires the verified o200k_base vocabulary")
    destination.mkdir(parents=True)
    assets = build_assets(destination / "assets", source=source)
    (destination / "tokenizer").mkdir()
    (destination / "tokenizer" / TOKENIZER_CACHE_KEY).write_bytes(vocabulary)
    for path, name in (
        (wheel, wheel.name),
        (requirements, "requirements.lock.txt"),
        (lock, "uv.lock"),
    ):
        shutil.copyfile(path, destination / name)
    files = {
        "install.ps1": """param([Parameter(Mandatory=$true)][string]$Environment, [string]$Python = "python")
$ErrorActionPreference = "Stop"
& $Python -B (Join-Path $PSScriptRoot "verify_bundle.py") $PSScriptRoot
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
if (Test-Path -LiteralPath $Environment) { throw "Choose a new environment; existing state must be preserved" }
& $Python -m venv $Environment
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$IctPython = Join-Path $Environment "Scripts/python.exe"
& $IctPython -m pip install --require-hashes -r (Join-Path $PSScriptRoot "requirements.lock.txt")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$IctWheel = @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter "*.whl")
if ($IctWheel.Count -ne 1) { throw "Expected exactly one wheel" }
& $IctPython -m pip install --no-deps $IctWheel[0].FullName
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $IctPython -B -m pa_agent.ict_bot.playbook.operator verify-assets (Join-Path $PSScriptRoot "assets")
exit $LASTEXITCODE
""",
        "install.sh": """#!/bin/sh
set -eu
if [ "$#" -ne 1 ]; then echo "Usage: sh install.sh NEW_ENVIRONMENT" >&2; exit 2; fi
ICT_BUNDLE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
"${PYTHON:-python3}" -B "$ICT_BUNDLE/verify_bundle.py" "$ICT_BUNDLE"
if [ -e "$1" ]; then echo "Choose a new environment; existing state is preserved" >&2; exit 2; fi
"${PYTHON:-python3}" -m venv "$1"
"$1/bin/python" -m pip install --require-hashes -r "$ICT_BUNDLE/requirements.lock.txt"
set -- "$1" "$ICT_BUNDLE"/*.whl
if [ "$#" -ne 2 ]; then echo "Expected one wheel" >&2; exit 2; fi
"$1/bin/python" -m pip install --no-deps "$2"
"$1/bin/python" -B -m pa_agent.ict_bot.playbook.operator verify-assets "$ICT_BUNDLE/assets"
""",
        "verify_bundle.py": '''"""Verify archive bytes before installation; no network, credentials or order access."""
import hashlib,json,os,sys
from pathlib import Path,PurePosixPath
root=Path(sys.argv[1]).resolve()
if os.name=="nt" and not str(root).startswith("\\\\\\\\?\\\\"):
    name=str(root)
    root=Path("\\\\\\\\?\\\\UNC\\\\"+name[2:] if name.startswith("\\\\\\\\") else "\\\\\\\\?\\\\"+name)
manifest=json.loads((root/"bundle-manifest.json").read_bytes())
assert manifest["protocol"]=="ict_playbook_install_bundle_v1"
names=set()
for row in manifest["members"]:
    name=row["path"]
    relative=PurePosixPath(name)
    path=(root/name).resolve()
    if relative.is_absolute() or ".." in relative.parts or "\\\\" in name or ":" in name or not path.is_relative_to(root):
        raise ValueError("bundle path exceeds root")
    content=path.read_bytes()
    if name in names or len(content)!=row["bytes"] or hashlib.sha256(content).hexdigest()!=row["sha256"]:
        raise ValueError("bundle member identity differs: "+name)
    names.add(name)
actual={path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
if names|{"bundle-manifest.json"}!=actual:
    raise ValueError("bundle contains unregistered files")
print(json.dumps({"verified_files":len(names),"model_enabled":False,"exchange_enabled":False}))
''',
        "使用说明.md": """# 独立 ICT 本地安装资料

本包含完整指定知识资源、Python wheel、原 uv.lock、带哈希的依赖清单和盘后复盘的固定词表。旧批次使用原固定预算库。获批的首轮 Paper 使用一次性独立额度，保留旧历史。

使用 Python 3.11 或更新的兼容环境。Windows 运行 `install.ps1 -Environment <新虚拟环境目录>`；Linux 运行 `sh install.sh <新虚拟环境目录>`。安装脚本校验资料并在新环境安装，依赖安装需要网络。平台验收结果由对应安装包摘要的验收记录提供。

安装后用新环境的 python 执行：

```
python -B -m pa_agent.ict_bot.playbook.operator init <操作目录> <本包/assets> --equity <Paper假设资金> --day YYYY-MM-DD
python -B -m pa_agent.ict_bot.playbook.operator doctor <操作目录>
```

日期须属于已核实的 2026 日历。操作目录生成中文说明和公共观察脚本；费用仍未知时可观察，不调用模型。模型、推理档位、费用政策、时窗及风险须复核，之后 prepare-paper 只生成未批准候选。配置应在最终安装位置生成；批准后移动资产、状态目录或改变源码会使原身份失效，不能暗改旧文件。

按已批准的一次性首轮方案准备时，初始化另加 `--first-paper --transport <Codex CLI配置>`。这只准备一个纽约上午的 Luna xhigh 两个任务席位。审批后才能运行，开盘与必要确认各最多一次，盘后从原记录人工核对。使用持续运行模式管理已有模拟仓位至结束。

盘后复盘启动环境需将 `TIKTOKEN_CACHE_DIR` 指向本包解压后的 `tokenizer` 绝对目录。词表纳入包摘要和运行时校验，可直接离线使用。

原知识中的缺证/未决和历史首答/失败不改写。本包不包含另购 CME 行情，不认证模型专业能力、实际费用、延迟、收益或真实场所生命周期。Codex CLI 使用隔离目录下的登录文件，Responses API 使用 ICT_PLAYBOOK_OPENAI_API_KEY 环境变量。账户 signer 使用独立批准文件和专属环境变量。
""",
    }
    for name, content in files.items():
        (destination / name).write_text(content, encoding="utf8", newline="\n")
    members = []
    for path in sorted(destination.rglob("*")):
        if path.is_file():
            raw = path.read_bytes()
            members.append(
                {
                    "path": path.relative_to(destination).as_posix(),
                    "bytes": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                }
            )
    manifest = {
        "protocol": "ict_playbook_install_bundle_v1",
        "assets_manifest_sha256": assets["manifest_sha256"],
        "members": members,
        "model_enabled": False,
        "exchange_enabled": False,
    }
    (destination / "bundle-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    verify_assets(destination / "assets", expected=assets["manifest_sha256"])
    archive = destination.with_suffix(".zip")
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as output:
        for path in sorted(destination.rglob("*")):
            if path.is_file():
                output.write(path, path.relative_to(destination).as_posix())
    return {
        "archive": str(archive),
        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "files": len(members) + 1,
        "asset_files": len(assets["members"]),
        "model_enabled": False,
        "exchange_enabled": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("requirements", type=Path)
    parser.add_argument("lock", type=Path)
    parser.add_argument("--tokenizer", type=Path, required=True)
    parser.add_argument("--source", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            build(
                args.destination,
                args.wheel,
                args.requirements,
                args.lock,
                tokenizer=args.tokenizer,
                source=args.source,
            ),
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()

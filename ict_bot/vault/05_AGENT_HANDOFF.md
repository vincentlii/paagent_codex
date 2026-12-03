---
doc_id: ict-handoff
doc_type: handoff
title: 跨 Agent / 团队交接协议板
status: active
owner_scope: ict
owner_track: ict
updated: 2026-12-03
last_verified_at: 2026-12-03
verified_commit: 9670476
---

# 跨 Agent / 团队交接协议板

> 新会话或跨 Agent（Gemini ↔ GPT-6.2 Sol）接手 ICT 任务前，必须先读本板，保障 **5 分钟零上下文丢失冷启动**。本板保持精炼（`<= 120` 行），每次 Phase 提交收口或暂停任务前必须更新。

## 1. 当前活跃 Worktree、分支与基线 Commit

- **ICT 专属工作树**：`D:/new_paagent_ict`
- **当前集成线分支**：`ict/v0.8-dev`（每个 Phase 从该集成线拉出独立短分支 `ict/phase<N>-<slug>`，验收全绿后合回 `ict/v0.8-dev` 并删除短分支）
- **最近同步 `main` 基线**：`9670476`（含共享路由 `4d0481a` 与精细化 `.gitignore`；Phase 0 收口验收通过后将同步合回 `main`）
- **保护与远端状态**：保全标签 `archive/pre-branch-cleanup-20261203`（锚定 `8f9ef10`）；默认 `origin` = `vincentlii/paagent_codex.git`，只读 `upstream` = `rosemarycox5334-debug/PA_Agent.git`（push `DISABLED`）
- **三常驻物理 Worktree**：`D:/new_paagent_codex_vnext`（`main`） · `D:/new_paagent_pa`（`pa/v1-forward-dev`，PA 线已独立推进至 N3，绝不触碰） · `D:/new_paagent_ict`（`ict/v0.8-dev`）

## 2. 最近完成 Phase 与门禁实测摘要

- **刚完成阶段**：**Phase 0（双项目分支/3-Worktree 治理与单一事实源 Obsidian Vault 落地）**
  - 清退过期只读 Worktree（`analyze_paagent_trading_bot`）及 8 个已合入僵尸/旧主分支，主工作树切回常绿 `main`；
  - 精细化 `.gitignore` 与 `ict_bot/.gitattributes`（锁定 `-text` 防 CRLF 破坏哈希），原字节无损纳管 173 份 `ict_bot/archive/`、`research/` 与活跃文档引用的轻量级验收摘要（总计 1.55 MB，0 大 `.zip`）；
  - 初始化 `ict_bot/.obsidian/{app,graph}.json`、6 张核心枢纽/交接卡与 4 份退休旧 `curated` 契约 `legacy_readonly` 标记；
  - 升级 [check_documentation.py](../tools/check_documentation.py) 同步校验 Vault Frontmatter、禁 Wikilinks、零断链、`.obsidian/app.json` 与 ICT 轨道路径边界，新增 [test_ict_documentation_and_vault.py](../../tests/unit/test_ict_documentation_and_vault.py)。
- **门禁基线**：`build_catalog --docs-only`、`check_documentation.py`（干净工作树 0 错误）、`check_documentation.py --preservation`（主工作树 3,082 项历史原件 0 错误）、ICT 全部单元测试、状态机 Fuzz、PA 既有回归与 `ruff` 均在 Phase 0 收口验证（以最新提交记录与完成报告为准）。

## 3. 下一棒启动必读清单（`<= 5` 篇）

1. [05 Agent 交接协议板](05_AGENT_HANDOFF.md)（本页：核对 Worktree、分支与下一步指令）
2. [01 核心规则与双项目不变量](01_RULES_AND_INVARIANTS.md)（核对 PA/ICT 隔离红线、代码 vs LLM 边界与风控锁）
3. [02 路线图与唯一实时进度看板](02_ROADMAP_AND_PROGRESS.md)（核对七维口径与 Phase 1 目标）
4. [04 问题追踪与修复台账](04_ISSUES_AND_FIX_LOG.md)（重点看 Phase 1 对应的 `T1`、`T2`、`T3`、`T4`、`DEF-04` 日历项）
5. 本阶段专项权威契约：[知识制作规范](../KNOWLEDGE_PLAN.md) 与 [剧本契约](../application/PLAYBOOK_P0.md)

## 4. 严禁触碰的 PA 路径与只读/冻结目录

- **严禁触碰 PA/VPA 与共享锁**：除 `ict_bot/**`、`pa_agent/ict_bot/**`、`tests/unit/test_ict_*.py` 外，ICT 分支严禁改动 PA 生产代码、`docs/`、`prompt_engineering/`、`pyproject.toml`、`uv.lock` 或 `D:/new_paagent_pa`；保留 Dashboard `/ict` 路由。
- **严禁改写历史只读原件**：`ict_bot/archive/`、`ict_bot/research/`、`ict_bot/work/`、`ict_bot/knowledge_base/releases/0.5.0*`–`0.7.0*`、`ict_bot/application/catalog.json`、`support_scope.json` 必须保持零字节改写，且禁止执行归档目录旧脚本。

## 5. 尚未验证边界与已知待决问题

- 远端 `git push` 需用户明确确认后执行（本地提交不等于已推送远端）。
- 真实模型前向调用、三臂对照、回忆探针与样本外净期望 R 仍为 `0` 样本；一次性首轮 Paper（`0/2` 额度）暂缓至 Phase 1–5 核心排雷后启动。
- 2027 年 Trade.xyz / CME 场所日历、Frank369 公开英文一手讲义补证、`0.8.0` 实战精炼教学载荷及上下文 `45k–60k tokens` 瘦身均待后续 Phase 实作验收。
- 环境边界（`OBS-CI-01`）：旧 `curated` 路线 `test_ict_preflight.py` 中 4 项测试强依赖主工作树仓外 94.69 MB 历史 7 槽证明，在主工作树 5/5 全绿，在干净 Worktree 中需显式排除或于主工作树全量核验；Windows 运行 `pytest` 时建议传短 `--basetemp` 防超 260 字符 `MAX_PATH`。

## 6. 下一步精确起步指令（Phase 1）

```powershell
# 1. 确认位于 ICT 专属工作树且 ict/v0.8-dev 干净
Set-Location D:/new_paagent_ict
git status --short --branch
git checkout -b ict/phase1-kb-v08-and-calendar ict/v0.8-dev

# 2. 先跑基线门禁确认起点全绿
D:/new_paagent_codex_vnext/.venv/Scripts/python.exe -B ict_bot/tools/check_documentation.py
```

随后按完整实施蓝图 **Phase 1（Layer 1 + Layer 2）** 推进：自主补证公开英文 Zeussy 一手讲义并独立发行 `0.8.0-applied-knowledge`、实装 `load_runtime_teaching`（`<= 18k tokens`）、内置 2026–2027 跨年核验日历、剔除周末内部假候选、新增 `NWOG/NDOG` 提取与 `VenueSpec` 费率哨兵；通过全部单测与文档门禁后更新 `02` / `04` / `05` 枢纽卡并独立提交。

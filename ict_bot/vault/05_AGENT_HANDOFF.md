---
doc_id: ict-handoff
doc_type: handoff
title: 跨 Agent / 团队交接协议板
status: active
owner_scope: ict
owner_track: ict
updated: 2026-12-07
last_verified_at: 2026-12-07
verified_commit: 7c959f5
---

# 跨 Agent / 团队交接协议板

> 新会话或跨 Agent（Gemini ↔ GPT-6.2 Sol）接手 ICT 任务前，必须先读本板，保障 **5 分钟零上下文丢失冷启动**。本板保持精炼（`<= 120` 行），每次 Phase 提交收口或暂停任务前必须更新。

## 1. 当前活跃 Worktree、分支与基线 Commit

- **ICT 专属工作树**：`D:/new_paagent_ict`
- **当前集成线分支**：`ict/v0.8-dev`（每个 Phase 从该集成线拉出独立短分支 `ict/phase<N>-<slug>`，验收全绿后合回 `ict/v0.8-dev` 并删除短分支）
- **最新 Phase 2 实现基线**：`7c959f5`（随本交接卡更新一并合回 `ict/v0.8-dev`；已达 Phase 2 里程碑，待用户确认是否同步合回 `main` 与推送远端）
- **最近同步 `main` 基线**：`9670476`（含共享路由 `4d0481a` 与精细化 `.gitignore`）
- **保护与远端状态**：保全标签 `archive/pre-branch-cleanup-20261203`（锚定 `8f9ef10`）；默认 `origin` = `vincentlii/paagent_codex.git`，只读 `upstream` = `rosemarycox5334-debug/PA_Agent.git`（push `DISABLED`）
- **三常驻物理 Worktree**：`D:/new_paagent_codex_vnext`（`main`） · `D:/new_paagent_pa`（`pa/*`，PA 线独立推进，绝不触碰） · `D:/new_paagent_ict`（`ict/v0.8-dev`）

## 2. 最近完成 Phase 与门禁实测摘要

- **刚完成阶段**：**Phase 2（Cache-First 无损上下文与双后端提速，闭环 `DEF-03`，Commit `7c959f5`）**
  - 新增显式协议 `ict_xyz_responses_tools_v3`（[compact.py](../../pa_agent/ict_bot/playbook/compact.py) · [model.py](../../pa_agent/ict_bot/playbook/model.py)）与 Brief Profile `cache_first_v3`（[measurements.py](../../pa_agent/ict_bot/playbook/measurements.py) · [runner.py](../../pa_agent/ict_bot/playbook/runner.py)），历史 `0.7.0` / `v1` / `v2` 100% 向前兼容；
  - 实装 `ordered_transport_json` 三段式确定性顺序（`static → session → dynamic`），`session` 块锚定纽约 `07:00 ET` 并优先固定前段 `F` 别名，CLI Prompt 与 `get_context` 将动态 `request_sha256` 移至末尾；
  - 改造 [cli_transport.py](../../pa_agent/ict_bot/playbook/cli_transport.py) `get_context` 返回原生结构化紧凑 `CallToolResult`，彻底消除 MCP 双重 JSON 转义（`\"` 由 `23,478` 归 **`0`**）；
  - 主市场 `xyz:XYZ100` 合并为单一 `active_candidates` 紧凑表（剔除 $O(N^2)$ `gap_overlap`/`low_high_low_close_over`/`high_low_high_close_under` 与陈旧已穿透 HTF 项转按需工具），真实价格/OHLC/CE 零损，无量纲比值统一量化至 `Decimal("0.0001")`；
  - 配对市场 `xyz:SP500` 首屏聚焦保留 `bars`/`levels`/`opens`/`structure_context` + 同步 `paired_extremes_digest`，次要明细在 `codex_cli_v1`（MCP）与 `responses_api`（Function Calling）双后端对等支持 `list_facts`/`read_facts` 与引用授信；
  - **实测基准**（28 日全尺寸双市场早盘快照，`o200k_base`）：MCP `200,971 → 45,965 tokens`（**-77.1%**）、API `172,915 → 46,151 tokens`（**-73.3%**）、跨日静态前缀 SHA-256 100% 一致、同日 `08:45`/`09:35` 共享前缀命中 **`62.3%`（API）/ `65.1%`（MCP）**。
- **门禁实测全绿**：全量 ICT 单元测试（88 份，含 [test_ict_context_budget_and_cache.py](../../tests/unit/test_ict_context_budget_and_cache.py) 5/5）100% 通过、1,000 组状态机 Fuzz `complete: true`、`check_documentation.py --preservation --originals-root D:/new_paagent_codex_vnext`（3,082 项原件 0 错误）与 `ruff` 零警告。

## 3. 下一棒启动必读清单（`<= 5` 篇）

1. [05 Agent 交接协议板](05_AGENT_HANDOFF.md)（本页：核对 Worktree、分支与 Phase 3 指令）
2. [01 核心规则与双项目不变量](01_RULES_AND_INVARIANTS.md)（核对 PA/ICT 隔离红线、代码 vs LLM 边界与新协议冻结纪律）
3. [02 路线图与唯一实时进度看板](02_ROADMAP_AND_PROGRESS.md)（核对七维口径与 Phase 3 目标 KPI）
4. [04 问题追踪与修复台账](04_ISSUES_AND_FIX_LOG.md)（重点看 Phase 3 对应的 `T1`/`T2`/`DEF-01`/`DEF-02`/`DEF-05`）
5. 本阶段专项权威契约：[双核 v3 操作手册](../application/PLAYBOOK_HANDBOOK.md) 与 [0.8.0 发行手册](../knowledge_base/releases/0.8.0-applied-knowledge/README.md)

## 4. 严禁触碰的 PA 路径与只读/冻结目录

- **严禁触碰 PA/VPA 与共享锁**：除 `ict_bot/**`、`pa_agent/ict_bot/**`、`tests/unit/test_ict_*.py` 外，ICT 分支严禁改动 PA 生产代码、`docs/`、`prompt_engineering/`、`pyproject.toml`、`uv.lock` 或 `D:/new_paagent_pa`；保留 Dashboard `/ict` 路由。
- **严禁改写历史只读原件**：`ict_bot/archive/`、`ict_bot/research/`、`ict_bot/work/`、`ict_bot/knowledge_base/releases/0.5.0*`–`0.8.0*`、`ict_bot/application/catalog.json`、`support_scope.json` 必须保持零字节改写，且禁止执行归档目录旧脚本。

## 5. 尚未验证边界与已知待决问题

- 远端 `git push` 与 Phase 2 里程碑同步合回 `main` 需用户明确确认后执行。
- 真实模型前向调用、三臂对照、回忆探针与样本外净期望 R 仍为 `0` 样本；一次性首轮 Paper（`0/2` 额度）暂缓至 Phase 3–5 核心排雷后启动。
- 双核 DSL/CISD/IFVG/SMT 修复与 1-Shot 自修复（`T1`/`T2`/`DEF-01`/`DEF-02`/`DEF-05`）、双锚点 `WatchSpec`（`DEF-04`）及成本/P2 预挂止盈（`DEF-06`/`DEF-07`）待 Phase 3–5 依次落地。
- 环境边界（`OBS-CI-01`）：旧 `curated` 路线 `test_ict_preflight.py` 依赖主工作树仓外 94.69 MB 历史证明，在干净 Worktree 跑单测需 `-k "not test_ict_preflight"` 并传短 `--basetemp D:/tmp_pytest`。

## 6. 下一步精确起步指令（Phase 3：双核 DSL、SMT 因果修复与 1-Shot 自修复）

```powershell
# 1. 确认位于 ICT 专属工作树且 ict/v0.8-dev 干净
Set-Location D:/new_paagent_ict
git status --short --branch
git checkout -b ict/phase3-dsl-smt-repair ict/v0.8-dev

# 2. 先跑基线门禁确认起点全绿
D:/new_paagent_codex_vnext/.venv/Scripts/python.exe -B ict_bot/tools/check_documentation.py --preservation --originals-root D:/new_paagent_codex_vnext
```

随后按完整实施蓝图 **Phase 3（Layer 5 / `T1`、`T2`、`DEF-01`、`DEF-02`、`DEF-05`）** 推进（通过显式新协议 `morning_dual_core_v3` 启用，保持旧 `PB-REV-AM` / `v2` 100% 向前兼容）：
1. **修复 `arm_start` 推理延迟竞态（`DEF-01`）**（`scenarios.py`、`runner.py`）：准入校验改为 `asof <= arm_start < arm_end <= expires and delivered < arm_end`，求值继续严格按 `max(arm_start, delivered 下一分钟)` 因果截断；
2. **修复 `met` SMT 35 分钟硬顶与过期失效漏判（`DEF-02`）**（`scenarios.py`）：支持区间起止 4-ID 引用 `[anchor_primary, anchor_paired, start_5m, end_5m]`，并强制遍历守住侧直至 `asof` 全程未破位且无缺分钟/换月断层；
3. **扩展双核 `PB-CONT-AM` 与三大确认原语（`T1`/`T2`）**（`scenarios.py`、`measurements.py`、`scenario_engine.py`）：`setup_ref` 支持 `Literal["PB-REV-AM", "PB-CONT-AM"]` 各自五步因果覆盖；新增 `close_beyond_cisd`（连续同向交付忽略零实体十字星）、`ifvg_inversion` 与带 `min_body_to_range` 位移过滤的 `close_beyond_swing`；
4. **同快照最多 1 次 AST 自修复与任务级故障隔离（`DEF-05`）**（`model.py`、`cli_transport.py`）：剩余 deadline `>= 20s` 时仅回喂精确校验错误执行最多 1 次同快照修复；单任务拒收记 `task_validation_rejected` 轮空，与系统级 Batch 熔断彻底解耦；
5. 新增注入式 AST 自修复、延迟竞态、SMT 区间/失效与双核原语回归测试，跑通全量单测、1,000 组 Fuzz、`check_documentation.py --preservation` 与 `ruff`，更新 `02` / `04` / `05` 枢纽卡并合回 `ict/v0.8-dev`。

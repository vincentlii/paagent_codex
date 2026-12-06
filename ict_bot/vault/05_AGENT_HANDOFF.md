---
doc_id: ict-handoff
doc_type: handoff
title: 跨 Agent / 团队交接协议板
status: active
owner_scope: ict
owner_track: ict
updated: 2026-12-07
last_verified_at: 2026-12-07
verified_commit: 3b711e9
---

# 跨 Agent / 团队交接协议板

> 新会话或跨 Agent（Gemini ↔ GPT-6.2 Sol）接手 ICT 任务前，必须先读本板，保障 **5 分钟零上下文丢失冷启动**。本板保持精炼（`<= 120` 行），每次 Phase 提交收口或暂停任务前必须更新。

## 1. 当前活跃 Worktree、分支与基线 Commit

- **ICT 专属工作树**：`D:/new_paagent_ict`
- **当前集成线分支**：`ict/v0.8-dev`（每个 Phase 从该集成线拉出独立短分支 `ict/phase<N>-<slug>`，验收全绿后合回 `ict/v0.8-dev` 并删除短分支）
- **最新 Phase 1 实现基线**：`3b711e9`（即将随本交接卡更新一并合回 `ict/v0.8-dev`；Phase 2 里程碑验收通过后同步合回 `main`）
- **最近同步 `main` 基线**：`9670476`（含共享路由 `4d0481a` 与精细化 `.gitignore`）
- **保护与远端状态**：保全标签 `archive/pre-branch-cleanup-20261203`（锚定 `8f9ef10`）；默认 `origin` = `vincentlii/paagent_codex.git`，只读 `upstream` = `rosemarycox5334-debug/PA_Agent.git`（push `DISABLED`）
- **三常驻物理 Worktree**：`D:/new_paagent_codex_vnext`（`main`） · `D:/new_paagent_pa`（`pa/*`，PA 线独立推进，绝不触碰） · `D:/new_paagent_ict`（`ict/v0.8-dev`）

## 2. 最近完成 Phase 与门禁实测摘要

- **刚完成阶段**：**Phase 1（`0.8.0` 实战知识库与 2026–2027 跨年日历地基，Commit `3b711e9`）**
  - 联网核验 Frank369 公开英文资料，独立发行 [0.8.0-applied-knowledge](../knowledge_base/releases/0.8.0-applied-knowledge/README.md)（20 AK 含 `AK18`/`AK19`/`AK20`，62 离线处置与 5 独立机制例保留，`manifest_sha256: 2455c775...`，`0.5.0–0.7.0` 原件零改动）；
  - 升级双核 v3 [操作手册](../application/PLAYBOOK_HANDBOOK.md) 并实装 `load_runtime_teaching`（[teaching.py](../../pa_agent/ict_bot/playbook/teaching.py) + [resources.py](../../pa_agent/ict_bot/playbook/resources.py)），实测运行态教学载荷降至 **`15,924` `o200k_base` tokens**（严格 `<= 18,000`，较 0.7.0 `50,804` 降 68.7%）；
  - 解除 `year == 2026` 硬锁，内置 2026–2027 NYSE & CME/trade.xyz 核验日历、半日市规则与 `operator doctor` 14 天到期预警（[calendar.py](../../pa_agent/ict_bot/calendar.py) · [playbook/calendar.py](../../pa_agent/ict_bot/playbook/calendar.py) · [operator.py](../../pa_agent/ict_bot/playbook/operator.py)）；
  - 剥离周末与每日 17:00–18:00 维护内部假候选（`pricing_sessions_v2` 全剥离非外部候选），提取精确 50% `CE` 的 `NWOG/NDOG`（[time_map.py](../../pa_agent/ict_bot/playbook/time_map.py)），抽离 `VenueSpec`、HIP-3 费率漂移哨兵、`select_execution_market` 与零小时资金费 `CMEFuturesVenueAdapter`（[playbook_market.py](../../pa_agent/ict_bot/playbook/playbook_market.py) · [cost.py](../../pa_agent/ict_bot/playbook/cost.py)）。
- **门禁实测全绿**：全量 ICT 单元测试（含 [test_ict_phase1_kb_and_calendar.py](../../tests/unit/test_ict_phase1_kb_and_calendar.py) 11/11）100% 通过、1,000 组状态机 Fuzz `complete: true`、`check_documentation.py --preservation --originals-root D:/new_paagent_codex_vnext`（3,082 项原件 0 错误）与 `ruff` 零警告。

## 3. 下一棒启动必读清单（`<= 5` 篇）

1. [05 Agent 交接协议板](05_AGENT_HANDOFF.md)（本页：核对 Worktree、分支与 Phase 2 指令）
2. [01 核心规则与双项目不变量](01_RULES_AND_INVARIANTS.md)（核对 PA/ICT 隔离红线、代码 vs LLM 边界与新协议冻结纪律）
3. [02 路线图与唯一实时进度看板](02_ROADMAP_AND_PROGRESS.md)（核对七维口径与 Phase 2 目标 KPI）
4. [04 问题追踪与修复台账](04_ISSUES_AND_FIX_LOG.md)（重点看 Phase 2 对应的 `DEF-03`）
5. 本阶段专项权威契约：[剧本契约](../application/PLAYBOOK_P0.md) 与请求容量基线 [测量报告](../work/playbook_request_size_20261201/README.md)

## 4. 严禁触碰的 PA 路径与只读/冻结目录

- **严禁触碰 PA/VPA 与共享锁**：除 `ict_bot/**`、`pa_agent/ict_bot/**`、`tests/unit/test_ict_*.py` 外，ICT 分支严禁改动 PA 生产代码、`docs/`、`prompt_engineering/`、`pyproject.toml`、`uv.lock` 或 `D:/new_paagent_pa`；保留 Dashboard `/ict` 路由。
- **严禁改写历史只读原件**：`ict_bot/archive/`、`ict_bot/research/`、`ict_bot/work/`、`ict_bot/knowledge_base/releases/0.5.0*`–`0.8.0*`、`ict_bot/application/catalog.json`、`support_scope.json` 必须保持零字节改写，且禁止执行归档目录旧脚本。

## 5. 尚未验证边界与已知待决问题

- 远端 `git push` 需用户明确确认后执行（本地提交不等于已推送远端）。
- 真实模型前向调用、三臂对照、回忆探针与样本外净期望 R 仍为 `0` 样本；一次性首轮 Paper（`0/2` 额度）暂缓至 Phase 2–5 核心排雷后启动。
- 首屏总载荷瘦身至 `45k–60k tokens` 与 Prefix Cache `>= 50%` 命中（`DEF-03`）、双核 DSL/CISD/IFVG/SMT 修复与 1-Shot 自修复（`T1`/`T2`/`DEF-01`/`DEF-02`/`DEF-05`）、双锚点 `WatchSpec`（`DEF-04`）及成本/P2 预挂止盈（`DEF-06`/`DEF-07`）待 Phase 2–5 依次落地。
- 环境边界（`OBS-CI-01`）：旧 `curated` 路线 `test_ict_preflight.py` 依赖主工作树仓外 94.69 MB 历史证明，在干净 Worktree 跑单测需 `-k "not test_ict_preflight"` 并传短 `--basetemp D:/tmp_pytest`。

## 6. 下一步精确起步指令（Phase 2：Cache-First 无损上下文与双后端提速）

```powershell
# 1. 确认位于 ICT 专属工作树且 ict/v0.8-dev 干净
Set-Location D:/new_paagent_ict
git status --short --branch
git checkout -b ict/phase2-cache-first-context ict/v0.8-dev

# 2. 先跑基线门禁确认起点全绿
D:/new_paagent_codex_vnext/.venv/Scripts/python.exe -B ict_bot/tools/check_documentation.py --preservation --originals-root D:/new_paagent_codex_vnext
```

随后按完整实施蓝图 **Phase 2（Layer 3 / `DEF-03`）** 推进：
1. **Cache-First 静态前缀字节序固定**（`model.py`、`runner.py`、`cli_transport.py`）：`System Instructions + Strict Schema + load_runtime_teaching (0.8.0)` 置顶且跨唤醒字节级恒定，将动态 `request_sha256`/快照置于末尾；
2. **消除 MCP 双重 JSON 转义**（`cli_transport.py`）：直接交付原生结构化无转义载荷，消除 `\"` 膨胀；
3. **无损单表与精度分层**（`compact.py`、`measurements.py`）：合并 `candidates` 与 `candidate_details` 聚焦活跃未失效 PD Arrays；真实价格保持精确 `Decimal`，无量纲比值限 4 位小数（`0.0001`）；
4. **`SP500` 首屏聚焦与双后端工具对等**（`compact.py`、`model.py`、`cli_transport.py`）：保留 `SP500` 核心 K 线/levels/opens/`paired_extremes_digest`，次级组合转 `list_facts`/`read_facts` 按需查询；
5. 新增 `tests/unit/test_ict_context_budget_and_cache.py` 断言首轮总输入 **`45k–60k tokens`**、跨唤醒静态前缀 SHA-256 恒定且核心价格精度零损；全部门禁全绿后更新 `02` / `04` / `05` 枢纽卡，合回 `ict/v0.8-dev` 并按里程碑准备同步 `main`。

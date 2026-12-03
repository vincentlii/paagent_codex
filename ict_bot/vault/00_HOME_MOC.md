---
doc_id: ict-home
doc_type: hub_moc
title: Zeussy ICT Bot 知识库总入口 (MOC)
status: active
owner_scope: ict
owner_track: ict
updated: 2026-12-03
last_verified_at: 2026-12-03
verified_commit: 9670476
---

# Zeussy ICT Bot 知识库总入口 (MOC)

> 直接用 Obsidian 打开 [`ict_bot/`](../) 作为单一事实源 Vault（零复制、零双轨漂移）。全库强制标准 Markdown 相对链接并禁用非标准 Wikilinks，与 GitHub、IDE 及 [文档门禁](../tools/check_documentation.py) 100% 互通。

## 1. 项目定位与当前生效版本指纹

独立 Zeussy ICT 交易机器人与 PA/VPA 主项目共仓但**角色、知识、状态库、账本与执行权限完全隔离**。系统采用“**单一逻辑 ICT LLM 低频声明条件剧本 + 程序 1m/5m 因果确定性监控触发、成本风控与保护对账**”的协作架构，运行态严格无图、无外部 SMC 事后标签、无多 Agent 辩论。

| 维度 | 当前生效指纹（Phase 0 基线） | 演进目标（`ict/v0.8-dev`） | 权威入口 |
| :--- | :--- | :--- | :--- |
| **知识发行链** | `0.7.0-applied-knowledge`（17 AK / 62 处置）+ `0.6.1`（661 单元 / 13 UK）+ `0.5.0` 父版 | `0.8.0-applied-knowledge`（双核实战精炼，剥离离线考据） | [知识库入口](../knowledge_base/README.md) · [制作规范](../KNOWLEDGE_PLAN.md) |
| **交易剧本协议** | `morning_reversal_v2`（`PB-REV-AM v2` 早盘扫损反转） | `morning_dual_core_v3`（`PB-REV-AM` + `PB-CONT-AM` + CISD/IFVG） | [操作手册](../application/PLAYBOOK_HANDBOOK.md) · [剧本契约](../application/PLAYBOOK_P0.md) |
| **市场与成本模型** | Hyperliquid `xyz:XYZ100` 主交易 + `xyz:SP500` 配对；`expected_p035_v1`（`p=0.35`, `0.1R`） | 2026–2027 跨年日历 + `VenueSpec` 费率哨兵 + `expected_maker_v2` | [市场范围](../application/MARKET_DATA_SCOPE.md) · [指标与准备](../application/METRICS_AND_READINESS.md) |
| **执行与运行域** | 仅主网公共行情 + 本地 Paper；P2 原生接口已实现未启用；旧 OKX `curated` 模型入口已退休 | 主网录制 L2 仿真 + 预挂 `reduceOnly` Maker TP + 受控微仓金丝雀 | [当前架构](../ARCHITECTURE.md) · [运行说明](../../pa_agent/ict_bot/README.md) |

## 2. 按场景最短直达入口

| 当前目的 | 必读枢纽卡 | 深层权威依据 |
| :--- | :--- | :--- |
| **换 Agent / 冷启动接手** | [05 Agent 交接协议板](05_AGENT_HANDOFF.md) | [01 规则与不变量](01_RULES_AND_INVARIANTS.md) → [02 进度看板](02_ROADMAP_AND_PROGRESS.md) |
| **核对红线与分支边界** | [01 核心规则与双项目不变量](01_RULES_AND_INVARIANTS.md) | [共享双项目约定](../../AGENTS.md) · [ICT 开发指引](../AGENTS.md) · [架构](../ARCHITECTURE.md) |
| **查当前阶段进度与阻塞** | [02 路线图与实时进度看板](02_ROADMAP_AND_PROGRESS.md) | [历史/细项实施计划](../IMPLEMENTATION_PLAN.md) · [文档维护规范](../DOCUMENTATION.md) |
| **搭建环境、预检与排障** | [03 运维与全生命周期 SOP](03_OPERATOR_RUNBOOK.md) | [运行说明](../../pa_agent/ict_bot/README.md) · [剧本与安装契约](../application/PLAYBOOK_P0.md) |
| **查已知缺陷与回归状态** | [04 问题追踪与修复台账](04_ISSUES_AND_FIX_LOG.md) | [文档门禁工具](../tools/check_documentation.py) · [状态机 Fuzz](../tools/fuzz_playbook_state.py) |
| **审阅知识、契约与历史证据** | [应用契约导航](../application/README.md) | [历史归档与迁移映射](../archive/README.md) · [模型目录](../application/MODEL_CATALOG.md) |

## 3. 双层目录与 3-Worktree 物理拓扑速查

```mermaid
flowchart TB
  subgraph WT["3-Worktree 物理隔离拓扑"]
    W_MAIN["D:/new_paagent_codex_vnext (main: 常绿发布底座 / 合并 / Tag / Wheel)"]
    W_PA["D:/new_paagent_pa (pa/* & hotfix/pa-*: PA/VPA 专属开发)"]
    W_ICT["D:/new_paagent_ict (ict/v0.8-dev & ict/phase<N>-*: ICT 专属开发)"]
  end

  subgraph ICT_LAYERS["ICT 双层目录结构"]
    L_DOC["ict_bot/ (Vault 枢纽 / 知识发行 / 应用契约 / 离线核验工具 / 只读归档)"]
    L_SRC["pa_agent/ict_bot/ (可执行源码: playbook 主线 + 退休 curated 兼容层)"]
    L_TST["tests/unit/test_ict_*.py (ICT 专项单元与门禁回归)"]
  end

  W_ICT --> L_DOC
  W_ICT --> L_SRC
  W_ICT --> L_TST
```

| 路径 | 职责归属 | 维护策略 |
| :--- | :--- | :--- |
| [ict_bot/vault/](.) | 6 张高频活跃枢纽/交接卡（唯一职责分工） | 随 Phase 与规则变化同步维护 |
| [ict_bot/application/](../application/README.md) | Playbook 活跃契约（`PLAYBOOK_P0.md`、`PLAYBOOK_HANDBOOK.md`）与生成视图 | 活跃契约可维护；4 份旧 `curated` 契约降级为 `legacy_readonly`；生成视图仅由 `build_catalog.py --docs-only` 生成 |
| [ict_bot/knowledge_base/](../knowledge_base/README.md) | 不可变知识发行包（`0.5.0` / `0.6.1` / `0.7.0`）与 `0.8.0` 升级目标 | 既有发行零改写；修订必须走新发行 |
| [ict_bot/archive/](../archive/README.md) · [ict_bot/research/](../research/llm_operating_model.md) | 历史原字节快照、迁移 manifest 与早期调研报告 | 严格只读溯源，零字节改写，不运行归档代码 |
| [pa_agent/ict_bot/](../../pa_agent/ict_bot/README.md) | `playbook/` 活跃引擎与顶层退休 `curated` 兼容恢复模块 | 仅在 `D:/new_paagent_ict` 的 `ict/*` 分支迭代 |
| [tests/unit/](../../tests/unit/)（`test_ict_*.py`） | ICT 单元测试与文档/Vault 门禁测试 | 每个 Phase 强制 TDD 并独立验证通过 |

## 4. 系统核心架构总览

```mermaid
flowchart LR
  D["P0 公共行情/日历/中性几何 (runner / time_map / measurements)"] --> C["紧凑目录与教学加载 (compact / teaching)"]
  C --> M["P1 单一 ICT LLM (Responses API / 隔离 Codex CLI)"]
  M --> V["宿主 Schema / 因果 / SMT / 失效校验 (scenarios / host)"]
  V --> E["确定性剧本引擎与成本/风险闸门 (scenario_engine / cost / risk)"]
  E --> P["Paper 本地模拟账本 (增量断点恢复)"]
  E --> X["P2 原生执行接口 (未启用实盘，待 L2 仿真与授权)"]
```

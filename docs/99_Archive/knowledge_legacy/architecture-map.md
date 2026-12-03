---
status: archived
lifecycle: active
capability: integrated-forward-candidate
verification_scope: local
最后核验: 2026-11-06（集成候选；未发布）
核验提交: 工作区，具体证据见forward_candidate_acceptance_20261106
权威来源:
  - CONTEXT.md
  - docs/architecture/ADR-0001-analysis-authority.md
  - docs/architecture/ADR-0023-vps-observability-and-control-plane.md
  - docs/architecture/ADR-0024-codex-analysis-backend.md
---

# 架构图谱

本页是组件与决策入口，不定义字段级契约。当前行为以所链接的源码、[CONTEXT.md](../../../CONTEXT.md) 和 [ADR](../../architecture) 为准。

独立Zeussy ICT的公共行情→冻结知识/事实→单ICT判断→唯一ICT物化/Paper资格→journal保护→同看板链路见[当前ICT架构](../../../ict_bot/ARCHITECTURE.md)。它不经过Brooks Router或冒用PA/VPA身份；[当前进度](../../../ict_bot/IMPLEMENTATION_PLAN.md)和[文档维护规则](../../../ict_bot/DOCUMENTATION.md)另有唯一入口，本图以下PA/VPA结构保持自身范围。

旧Qt桌面端于2026-10-21按用户授权本地退役，见[清理与恢复](../../quality/desktop_retirement_20261021.md)。
当前入口为Headless与网页Dashboard；下方旧Paper/研究图示的权限仍须对照后续ADR及当前状态。

2026-10-10 本地运行增补复用既有 Profile、Headless、调度和 Paper Coordinator：
白名单品种/并发/倾向只在 idle 应用，退订分析与持仓观察分离；会话保留由空闲
spool Worker 管理，不进入模型执行链。黄金背景由 Host 冻结并进入原 Publisher/
VPA provenance，不增加策略模块或 Gate。见 [运行升级](../../quality/v1_operations_upgrade_20261010.md)
和 [ADR-0023](../../architecture/ADR-0023-vps-observability-and-control-plane.md) 的同日增补。

## 总览

交易总览另见 [只读统计口径](../../quality/trader_dashboard_20261010.md)：
`Headless → operations/trading.py → status JSON → /api/trading → trading_page.py`。
它不接入模型或交易执行；列表有界、全历史计数不截断。正式账户/版本隔离，
未知路径和价格不补造。当前仅本地实现，不代表 VPS 页面已更新。

```mermaid
flowchart TD
    HEAD[Linux Headless] --> SCHED[Bounded multi-asset scheduler]
    SCHED --> REQ
    DATA[Market data adapter] --> IDENT[Resolved instrument identity]
    REQ --> IDENT
    IDENT --> SNAP[Same-source frozen Snapshot Bundle]
    DATA --> SNAP
    SNAP --> FACTS[Deterministic quality + Evidence Context]
    FACTS --> BACKEND[AnalysisRoleBackend]
    BACKEND -->|Direct or Codex| S1[PA Stage 1 Draft v2]
    S1 --> M1[Materialize + validate + Gate]
    M1 -->|proceed| ROUTER[唯一 Brooks Router]
    M1 -->|stop| RECORD[Records + audit]
    ROUTER --> HANDOFF[compile_pa_handoff]
    HANDOFF --> VPA[VPA Evidence Analyst]
    VPA --> REPORT[Accepted 前置报告]
    REPORT --> S2[联合 Stage 2 Draft]
    ROUTER --> S2
    S2 --> M2[唯一 materializer + Validator + execution disposition]
    M2 --> RECORD
    M2 --> INTENT[冻结 Demo Intent v2 或 trigger v3]
    INTENT --> WORKER[独立 Worker / 每计划数量账]
    WORKER --> EXCHANGE[Demo 条件单和普通子单 / 市价SL 限价TP]
    EXCHANGE --> FACTLEDGER[实际成交 fills / bills]
    FACTLEDGER --> REVIEW[只读前向复盘 / 净R与未知 / 原始p]
    REVIEW --> PROJ
    RECORD --> SQLITE[SQLite projection]
    RECORD --> PAPER[Paper counterfactual / reporting]
    RECORD -. frozen sample .-> AABB[Independent A/A/B/B research]
    AABB --> JOINT[Bounded Joint B-arm patch]
    JOINT --> RSTORE[Research artifacts and statistics]
    HEAD --> PROJ[Sanitized runtime projection]
    DASH[VPS Dashboard] -->|desired state/backend| CTRL[Control file]
    CTRL --> HEAD
    PROJ --> DASH
    SYSTEMD[systemd] --> HEAD
    SYSTEMD --> DASH
```

图示为显式联合候选链，当前证据见[v1实施账本](../../quality/pa_vpa_v1_implementation.md)。普通PA/off共用price-only步骤，旧Shadow和研究soft由`orchestrator/legacy/vpa_roles.py`处理。虚线为独立研究消费。实际成交与反事实分开，同期基差无可比数据时保持未知。

## 组件职责

| 组件 | 主要实现 | 拥有的职责 | 不拥有的职责 |
| --- | --- | --- | --- |
| Headless 入口 | [`pa_agent/headless.py`](../../../pa_agent/headless.py) | 配置预检、数据 probe、无人值守启动、信号处理 | 不导入 Qt，不管理 Dashboard 页面逻辑 |
| 数据适配与身份 | [`pa_agent/data/`](../../../pa_agent/data) | provider/venue/symbol、合约规格、主周期/HTF、volume provenance | 不判断趋势、Setup 或 Wyckoff 事件 |
| Snapshot | [`snapshot_bundle.py`](../../../pa_agent/data/snapshot_bundle.py)、[`snapshot_identity.py`](../../../pa_agent/data/snapshot_identity.py) | 同源冻结输入和稳定身份 | 不在排队或分析中静默刷新行情 |
| 确定性 Evidence | [`fact_catalog.py`](../../../pa_agent/ai/fact_catalog.py)、[`market_features.py`](../../../pa_agent/ai/market_features.py)、[`vpa_measurements.py`](../../../pa_agent/ai/vpa_measurements.py) | OHLCV、窗口、比较量、指标和可引用事实 | 不把数值模式命名为 PA/VPA 结构 |
| Prompt 与知识装配 | [`prompt_assembler.py`](../../../pa_agent/ai/prompt_assembler.py)、[`pa_theory.py`](../../../pa_agent/ai/pa_theory.py)、[`vpa_context_profile.py`](../../../pa_agent/ai/vpa_context_profile.py) | 按 PA Context 注入 Brooks/VPA 知识和 Provider Contract | 不建立第二个 Strategy Router |
| Analysis Backend | [`analysis_role_backend.py`](../../../pa_agent/ai/analysis_role_backend.py)、[`monitoring/production.py`](../../../pa_agent/monitoring/production.py) | 通过同一 role interface 执行 Direct/Codex；Backend mode 冻结进 task/cohort，Factory 只按冻结值构建 | 不拥有 Snapshot、Router、materializer、Risk、持久化或交易权限；未配置 Codex 不得静默降级 |
| Frozen Agent Runtime | [`agent_runtime/`](../../../pa_agent/agent_runtime) | 绑定 role、attempt、Snapshot cutoff、schema、facts、knowledge、AGENTS/skill、runtime 与预算，并原子发布只读 Job | Evidence 只读取 Job 内冻结资源；篡改、越界和超预算 fail closed |
| Codex CLI Worker | [`codex_worker.py`](../../../pa_agent/agent_runtime/codex_worker.py)、[`evidence_mcp.py`](../../../pa_agent/agent_runtime/evidence_mcp.py) | 不同 Snapshot 独立；PA Stage 1 首稿保留受控 session，Stage 2 通过冻结 parent/thread identity resume；VPA/Joint/repair ephemeral；校验 JSON 与 Evidence audit 后发布 outbox | Provider Draft Schema 仍由 PA Validator 判定；禁用 shell、Web 与跨 Snapshot/session 越权；Stage 1 repair 后不得 resume |
| Backend 冷回退 | [`backend_fallback.py`](../../../pa_agent/orchestrator/backend_fallback.py)、[`codex_analysis_backend.py`](../../../pa_agent/ai/codex_analysis_backend.py) | availability 故障丢弃 Codex 可见输出并从 Stage 1 重跑完整 Direct PA 链；持久化前记录 provenance | 不因 Schema、事实、权限、Job identity 或专业判断失败回退；不混用两条链的角色结果 |
| PA 编排 | [`two_stage.py`](../../../pa_agent/orchestrator/two_stage.py)、`diagnosis_steps.py`、`decision_steps.py` | 调度冻结诊断、Router及VPA/联合决策，使用显式阶段输入和已验证诊断 | 不用 normalizer 猜测专业结论 |
| PA调用与终态记录 | [`pa_role_call.py`](../../../pa_agent/orchestrator/pa_role_call.py)、[`stage_records.py`](../../../pa_agent/orchestrator/stage_records.py) | 绑定单阶段传输/流式/repair、调用账本及已有字段的取消/失败/成功记录，保存走原Host入口 | 不接管Setup、物化器或角色validator |
| PA materializer/validator | [`pa_provider_contracts.py`](../../../pa_agent/ai/pa_provider_contracts.py)、[`json_validator.py`](../../../pa_agent/ai/json_validator.py) | 静态 trace、Gate、方程、明确事实/权限/安全校验 | 不因自由文本专业措辞差异硬拒绝 |
| PA 交接 | [`pa_handoff.py`](../../../pa_agent/ai/pa_handoff.py) | 复制已验证 PA 语义并补订单数学、身份、已引用窗口数值位置 | 不补 Setup、位置标签、方向或结论 |
| VPA Analyst | [`role_contracts.py`](../../../pa_agent/ai/role_contracts.py)、[`role_validator.py`](../../../pa_agent/ai/role_validator.py) | 独立支持/挑战/信息不足的量价报告 | 不改变 PA Gate、方向、价格或胜率 |
| Joint 研究 | [`pa_agent/experiments/`](../../../pa_agent/experiments) | 冻结 A1/A2/B1/B2、cohort、租约、配对统计和有界 patch | 不进入正式 Headless 或 `pa-official` 结果 |
| 执行与 Paper | [`execution_policy.py`](../../../pa_agent/ai/execution_policy.py)、[`pa_agent/execution/`](../../../pa_agent/execution) | candidate 外的执行资格、Paper ledger、报告 | 不修改模型原始 candidate；反事实不冒充真实成交 |
| Records/audit | [`pa_agent/records/`](../../../pa_agent/records)、[`monitoring/audit.py`](../../../pa_agent/monitoring/audit.py) | 完整分析、审计、投影、回放和质量统计 | 不把运行投影当成权威原始记录 |
| 多资产运行时 | [`pa_agent/monitoring/`](../../../pa_agent/monitoring) | 同资产 FIFO、全局有界并发、独立 client/orchestrator、恢复 | 不共享可变模型会话或跨资产复用身份 |
| Operation projection | [`pa_agent/operations/`](../../../pa_agent/operations) | 脱敏 runtime status 和 desired control state | 不承载交易分析 authority |
| Dashboard | [`dashboard.py`](../../../pa_agent/dashboard.py)、[`dashboard_page.py`](../../../pa_agent/dashboard_page.py) | loopback Web UI、Basic token、状态读取、暂停/恢复与三值 Backend 请求 | 不修改 model/reasoning/Prompt/Skill/知识/Risk，不读内部 DB、配置、Provider key，不启动/停止 systemd service |

## 数据面与控制面

**数据面**从行情身份开始，经 Snapshot、PA/VPA、records、Paper 和研究 artifact。它包含敏感配置、完整分析证据和交易候选，归 Headless 用户与 `PA_AGENT_HOME` 所有。

**控制面**只包含 Headless 发布到 operation directory 的脱敏状态，以及 Dashboard 写入的
`running/paused` desired state 与 ADR-0024 限定的 `deepseek_only/auto/codex_only` desired backend：

- `generation` 表示最新控制请求；`applied_control_generation` 表示 Headless 已应用的版本。
- “已写入暂停”不等于“已经生效”，Dashboard 必须比较 desired/applied generation 与 runtime state。
- 暂停只阻止新任务；进行中的冻结分析安全完成，不被 Dashboard 中断或重判。
- Backend 切换先阻止新 Snapshot，等待 scheduler 全局 idle；mode 写入新 task 与 cohort，已排队任务不重标。
- 未配置 Codex 时 `auto/codex_only` 不推进 applied generation；`deepseek_only` 始终是逃生路径。
- systemd 管理进程启动、停止和重启。Dashboard 不是进程管理器。
- Dashboard 绑定 `127.0.0.1`/`localhost`，推荐经 SSH tunnel 访问。

详见 [ADR-0023](../../architecture/ADR-0023-vps-observability-and-control-plane.md)。
Codex Backend 的隔离、完整链 fallback 和 backend A/A/B/B 见
[ADR-0024](../../architecture/ADR-0024-codex-analysis-backend.md)。

## 失败边界

| 边界 | 处理原则 |
| --- | --- |
| 数据身份、时序、关键 OHLC 无效 | `unavailable_input`，不调用模型或产生订单 |
| PA Provider 不可用 | `unavailable_provider`，保留诊断和有界重试语义 |
| PA Draft 一次定向修复后仍无效 | `invalid_model_output`，不产生可执行订单 |
| VPA Shadow 失败 | 保留有效 PA，固定记录 `completed_with_warnings` 与失败角色 |
| Joint B 臂失败 | `degraded_pa_only`，研究臂保留 PA baseline，不污染正式结果 |
| 持久化失败 | 不记“幽灵成功”，成功去重历史只接收完整落盘分析 |
| Dashboard/控制文件无效 | Headless fail-closed 暂停新任务，保留明确 `control_error` |
| 未分类内部错误 | `internal_error`，保留可诊断上下文，不伪装为 Provider 错误 |

## ADR 导航

| 主题 | ADR |
| --- | --- |
| 分析 authority、Provider 校验、PA/VPA/Joint 角色 | [0001](../../architecture/ADR-0001-analysis-authority.md)、[0002](../../architecture/ADR-0002-provider-validation-boundary.md)、[0003](../../architecture/ADR-0003-pa-vpa-joint-roles.md) |
| Context Prompt、A/A/B/B、运行时 | [0004](../../architecture/ADR-0004-context-sliced-prompts.md)、[0005](../../architecture/ADR-0005-offline-pa-vpa-aabb.md)、[0006](../../architecture/ADR-0006-bounded-multi-asset-runtime.md)、[0007](../../architecture/ADR-0007-linux-headless-runtime.md) |
| Record、Shadow/Joint、instrument/data/Paper | [0008](../../architecture/ADR-0008-canonical-record-and-validation-boundaries.md) 至 [0015](../../architecture/ADR-0015-runtime-recovery-and-frozen-execution-facts.md) |
| Reasoning、事实/执行、Evidence、风险/VPA | [0016](../../architecture/ADR-0016-role-based-reasoning-profiles.md) 至 [0020](../../architecture/ADR-0020-contextual-risk-probability-and-vpa-seasonality.md) |
| 持续研究、发布资源、VPS 控制面、Codex Backend | [0021](../../architecture/ADR-0021-continuous-paired-joint-research.md)、[0022](../../architecture/ADR-0022-runtime-resource-and-release-reproducibility.md)、[0023](../../architecture/ADR-0023-vps-observability-and-control-plane.md)、[0024](../../architecture/ADR-0024-codex-analysis-backend.md) |
| 显式联合、因果快照、完整上下文 | [0025](../../architecture/ADR-0025-joint-stage2-pipeline.md)、[0026](../../architecture/ADR-0026-causal-snapshot-and-experience.md)、[0027](../../architecture/ADR-0027-bounded-codex-context.md) |
| 冻结执行、v1集成候选、可选固定RR | [0028](../../architecture/ADR-0028-frozen-trade-execution-context.md)、[0029](../../architecture/ADR-0029-integrated-forward-candidate.md)、[0030](../../architecture/ADR-0030-selectable-fixed-risk-reward.md) |

继续阅读：[分析链路](analysis-pipeline.md) · [原则与边界](principles-and-boundaries.md) · [当前状态](current-status.md)

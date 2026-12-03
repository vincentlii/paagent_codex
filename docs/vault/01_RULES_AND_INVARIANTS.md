---
doc_id: pa-invariants
title: 规则与不变量
status: active
owner_track: pa
last_verified_at: 2026-12-03
verified_commit: 4d0481a
---

# 规则与不变量

## 权限与契约

| 所有者 | 边界 |
| --- | --- |
| Host 程序 | 事实、时点和真实来源、Snapshot、引用、Schema、唯一 Brooks Router、订单数学、执行安全和记录 |
| PA 角色 | 背景、周期、Always In、Setup、位置、结构失效、信号、候选与未校准的先验 |
| 独立 VPA | Background、Location、Effort/Result、Comparison、Acceptance 与 Follow-through。先给出因果 Evidence，再给解释。经唯一的 PA handoff 获得授权上下文 |
| Codex 与 Direct | 同一 Provider Draft 权限。唯一的 PA Provider 物化器生成 canonical trace、Gate、方程与 terminal。跨快照独立，PA 仅可在同快照已验证首稿后续接。VPA、联合与修复独立 |

普通 PA 两阶段保持 price-only。旧 off 保持原链路无 VPA，旧 Shadow 的正式结果仍为 PA-only，旧 Joint Arbiter 属隔离 A/A/B/B。显式前置联合链使用自身 Stage 2 Draft 与未校准先验，保持唯一 Router。可用性回退完整重跑指定 Direct 链。Schema、事实、权限、预算及专业校验失败按原边界保留。

第一条 Runtime Prompt 只交付身份、角色与证据索引。按同一 digest-bound 只读 MCP 完整交付所有 HTF、窗口、必读教材原文、案例及反证。修复对原 Draft 及 pointer 源数组身份定位。Runtime 用户只能读取本角色授权证据。新协议进入新 Frozen Job 和 cohort，历史任务及结果保留原身份。

## 校验、方程与执行

| 处理 | 证据 |
| --- | --- |
| Hard Reject | 不可解析 JSON、冻结事实冲突、权限越界、不可能时序或非法几何 |
| Normalize + audit | 唯一无语义的表示转换、确定性排序、静态物化 |
| Warning | 专业措辞或存在多个合理解释的判断 |

结构 SL 归交易员判断，TP2 可空，TP1 按已承诺的结构或冻结目标模式。原候选及主观概率保留，执行读有效处置。冻结净 RR 计算费用与真实 tick，突破用最坏 stop-limit 允许价。AST 守卫限制把未校准概率用于外部门槛。历史未知费用不补零。真实成交、人工核验、闭盘回放和研究账户独立；顺序不明或缺证保持 ambiguous/unknown。

混合退出与突破需要按品种、下单方式、保护方式分别有现场验收，ACK 或触发后必须对账以确认成交，partial 优先保护，unknown 保持原订单身份。维护先暂停并排空，SIGTERM 后持锁照管存量，确认新鲜完整对账、空仓空单后退出。

## 修改与审阅

| 改动 | 先读并核对 |
| --- | --- |
| Runtime、看板、调度、部署 | [North Star](../99_Archive/knowledge_legacy/codex-analysis-north-star.md)、[ADR-0024](../architecture/ADR-0024-codex-analysis-backend.md)、[ADR-0029](../architecture/ADR-0029-integrated-forward-candidate.md)；涉及的 Host/Worker 与控制测试 |
| PA/VPA、Provider、题材或联合 | [领域上下文](../../CONTEXT.md)、[VPA 集成](../wyckoff_vpa_integration.md)、[ADR-0025](../architecture/ADR-0025-joint-stage2-pipeline.md)；唯一交接、校验、角色和金标准测试 |
| 前向报表、回放与费用 | [数据因果 ADR](../architecture/ADR-0026-causal-snapshot-and-experience.md)、[冻结执行上下文](../architecture/ADR-0028-frozen-trade-execution-context.md)、[观察接口](../quality/forward_observation_usage.md)；既有 report、counterfactual 和数据库回归 |
| 发布和兼容 | [质量契约](../quality/acceptance.md)、[机器阈值](../../config/quality_contract.toml)、[运维手册](03_OPERATOR_RUNBOOK.md) 与 [专项索引](../99_Archive/knowledge_legacy/task-entry-reference.md) |

在 [共享轨道约定](../../AGENTS.md) 规定的工作树开发。PA 禁改 ICT 源码、测试与文档及共享锁文件，保留看板 /ict。本轮执行层与交易教材冻结。多资产只收冻结 Snapshot，同资产 FIFO 单飞，全局有界，client 独立。Headless 无 Qt，运行态在 PA_AGENT_HOME，prompt_dir 统一注入。

PA 自检检查 Brooks 语义、合法等待、唯一结构判断与 Router；VPA 自检检查 Evidence 优先、反证和角色无扩权；量化架构自检检查因果、身份、回放、失败安全、历史兼容和测试。三视角均通过才提交。涉及已停用历史或新约定的兼容边界继续查 [专项索引](../99_Archive/knowledge_legacy/task-entry-reference.md)。

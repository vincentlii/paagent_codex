---
doc_id: pa-home
title: PA Agent 知识库
status: active
owner_track: pa
last_verified_at: 2026-12-03
verified_commit: 4d0481a
---

# PA Agent 知识库

本 Vault 的入口是 [接力板](05_AGENT_HANDOFF.md)。随后读 [规则](01_RULES_AND_INVARIANTS.md) 和 [进度](02_ROADMAP_AND_PROGRESS.md)。日常操作见 [运维手册](03_OPERATOR_RUNBOOK.md)，异常按 [问题总账](04_ISSUES_AND_FIX_LOG.md) 查证。用 Obsidian 打开 [docs/](../) 并使用标准相对 Markdown 链接。

PA Agent 在同一冻结行情上用 Brooks Price Action 判断市场与候选，Wyckoff VPA 解释独立量价证据。完整现行职责由 [领域上下文](../../CONTEXT.md)、[VPA 集成规范](../wyckoff_vpa_integration.md)、[ADR-0001 至 ADR-0030](../architecture/) 和 [v1 契约](../99_Archive/实施指南简化_v1_frozen.md) 定义。

~~~mermaid
flowchart LR
    F["Host 冻结同源 1h / 4h / 1d"] --> PA["PA Stage 1 诊断"]
    PA --> R["Host 校验与 Brooks Router"]
    R --> V["独立 VPA Evidence Analyst"]
    R --> J["联合 Stage 2"]
    V --> J
    J --> H["Host 唯一物化、校验及有效处置"]
    H --> O["记录、只读观察及独立 Demo 执行"]
~~~

| 代码入口 | 职责 |
| --- | --- |
| [data](../../pa_agent/data/) / [monitoring](../../pa_agent/monitoring/) | 同源闭盘、因果量能、冻结任务、调度及恢复 |
| [ai](../../pa_agent/ai/) / [orchestrator](../../pa_agent/orchestrator/) | 角色契约、Router、物化、校验与分析编排 |
| [agent_runtime](../../pa_agent/agent_runtime/) | Codex 任务和证据契约、独立角色会话、Spool 服务 |
| [records](../../pa_agent/records/) / [operations](../../pa_agent/operations/) | 正式记录、控制与前向归因投影 |
| [execution](../../pa_agent/execution/) | Demo 幂等、订单身份、保护、对账与排空 |
| [experiments](../../pa_agent/experiments/) | 隔离的研究四臂和回放 |

[prompt_engineering](../../prompt_engineering/) 是随 wheel 安装的运行时教材与契约。本轮保持原字节。 [Runtime assets](../../pa_agent/agent_runtime/assets/) 按发布冻结。旧知识笔记、计划及原 v1 台账均有 [归档映射](../99_Archive/README.md)，正式审计回执在 [quality](../quality/README.md)。

# Zeussy ICT bot

独立ICT策略与PA/VPA共仓库、共看板，单一ICT LLM负责专业判断，代码负责因果事实、唤醒、数学和保护。运行使用结构化数据及完整知识，不依赖图表。本目录 `ict_bot/` 可直接作为单一事实源 Obsidian Vault 打开（使用标准相对 Markdown 链接，禁用非标准 Wikilinks）。

所有人类维护者与 Agent 接手任务的首读入口为 [Vault 总入口 (MOC)](vault/00_HOME_MOC.md) 与 [Agent 交接协议板](vault/05_AGENT_HANDOFF.md)。当前优化演进进度见 [实时进度看板](vault/02_ROADMAP_AND_PROGRESS.md)，既有 P0–P2 工程底座细项证据统一见 [实施计划](IMPLEMENTATION_PLAN.md)。新路线采用 XYZ100/SP500 和 15m 结构，现有本地入口见 [剧本与 Paper 契约](application/PLAYBOOK_P0.md)。OKX curated 链的本地工程记录适用于其绑定版本。

## Vault 枢纽与按任务阅读

| 目的 | 入口 |
|---|---|
| Vault 总地图与版本指纹 | [00 Vault 总入口 (MOC)](vault/00_HOME_MOC.md) |
| 换 Agent / 冷启动接手 | [05 跨 Agent 交接协议板](vault/05_AGENT_HANDOFF.md) |
| 红线、权限与 3-Worktree 分支规则 | [01 核心规则与双项目不变量](vault/01_RULES_AND_INVARIANTS.md) |
| Phase 0–6 实时进度与七维口径 | [02 路线图与进度看板](vault/02_ROADMAP_AND_PROGRESS.md) · [P0–P2 实施计划](IMPLEMENTATION_PLAN.md) |
| 环境搭建、预检、复盘与排空 SOP | [03 运维手册](vault/03_OPERATOR_RUNBOOK.md) · [原运行说明](../pa_agent/ict_bot/README.md) |
| 审阅缺陷与修复回归追踪 | [04 问题追踪与修复台账](vault/04_ISSUES_AND_FIX_LOG.md) |
| 理解组件、数据流和权限 | [当前架构](ARCHITECTURE.md) |
| 更新、合并或归档文档 | [文档维护规则](DOCUMENTATION.md) |
| 继续制作/补证知识 | [知识制作规范](KNOWLEDGE_PLAN.md) → [当前知识与版本](knowledge_base/README.md) |
| 修改知识/事实/判断/执行/管理 | [应用契约导航](application/README.md) |
| 新路线的本地操作 | [剧本与 Paper 契约](application/PLAYBOOK_P0.md) |
| 回查原设计、首次失败与验收 | [历史索引与迁移映射](archive/README.md) |

知识来源、当前阅读与软件应用分别保留。XYZ100/SP500 的同步测量由新路线提供，配对适用性仍需验证。历史原文、版本、失败和预算继续支撑原记录审计。PA 辅助 ICT 提案与本独立 bot 分属不同范围。

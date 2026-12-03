# 双项目开发约定

回复和长期文档优先使用中文。先确认当前 Git 分支及工作树，保留既有改动，按下表读取任务契约与涉及的源码、测试和 ADR。

| 轨道 | 常驻工作树 | 修改入口与归属 |
| --- | --- | --- |
| `main` | `D:/new_paagent_codex_vnext` | 接收受控合并、标签和发布构建。PA 与 ICT 双轨非实盘验收通过后合入。 |
| `pa/*`、`hotfix/pa-*` | `D:/new_paagent_pa` | PA/VPA、Runtime、Demo、部署。先读 `docs/vault/05_AGENT_HANDOFF.md` 和 `docs/vault/01_RULES_AND_INVARIANTS.md`，再查 [PA 知识库入口](docs/knowledge/README.md) 与权威来源。切换前的检出从知识库入口起步。 |
| `ict/*` | `D:/new_paagent_ict` | 独立 Zeussy ICT。先读 `ict_bot/vault/05_AGENT_HANDOFF.md`。尚未建立时依次读 [ICT 开发约定](ict_bot/AGENTS.md)、[实施计划](ict_bot/IMPLEMENTATION_PLAN.md) 和 [文档规范](ict_bot/DOCUMENTATION.md)。 |
| `shared/*` | 主工作树临时分支 | 根 `AGENTS.md`、`README.md`、`.gitignore`、`pyproject.toml`、`uv.lock` 与共享治理技能。双轨回归后合入，再同步 PA 和 ICT 工作树。 |

- `pa/*` 保留 `ict_bot/**`、`pa_agent/ict_bot/**`、`tests/**/test_ict_*` 和共享依赖锁，保留 Dashboard 的 `/ict` 路由。独立 ICT 只改其对应路径，PA+ICT 辅助研究另按 PA 契约。
- PA 先读 [变更护栏](.agents/skills/paagent-change-guardrails/SKILL.md) 与 [知识库入口](docs/knowledge/README.md)。PA/VPA 融合按 [领域上下文](CONTEXT.md)、[VPA 集成规范](docs/wyckoff_vpa_integration.md) 和 [集成候选 ADR](docs/architecture/ADR-0029-integrated-forward-candidate.md) 复核。
- 程序拥有确定性事实、时间/来源、引用、Schema、订单数学及执行安全。交易背景、周期、Setup、位置、结构失效、信号与量价解释归 LLM。Brooks Router 唯一，`pa_provider_contracts.py` 是唯一 Draft v2 物化器。
- 普通 PA 保持 price-only，VPA 只通过 `compile_pa_handoff(...)` 接收 PA。显式前置联合 Stage 2、旧 off/shadow/soft 和隔离研究各守原协议。修复比较 Draft 对 Draft，保留原数组身份与 pointer 权限。
- Codex 只产 Draft。首次 Prompt 只交付身份、角色与 Evidence 索引，全部窗口、HTF、必读教材原文和案例由摘要绑定的只读 MCP 交付。跨快照使用独立会话，PA 仅在同快照且 Host 验证首稿后续接，VPA、Joint 与 repair 独立。
- Runtime 用户只读授权证据。完整 Direct 回退仅处理 availability。新协议冻结到新任务/cohort，历史 Frozen Job、intent、订单、hash 与结果保留。失败、缺证、未知与柱内歧义分开报告。
- 结构 SL 由 LLM 决定，TP2 可空，原始概率未校准。执行只读有效处置，未知费用保持未知。混合退出和 stop-limit 使用独立现场证据与冻结政策。ACK 与触发分别对账，partial 优先保护，unknown 保留原幂等身份。
- 暂停新入场并排空后再维护。SIGTERM 后仍持锁管理原计划直至新鲜完整对账、空仓空单。新协议未排空时保留兼容 reader。
- 多资产只排冻结 Snapshot，同资产 FIFO 单飞，全局有界，每任务独立 client。Headless 保持无 Qt，状态写入 `PA_AGENT_HOME`，`prompt_dir` 由依赖注入统一。
- 每个实现阶段按 [质量验收](docs/quality/acceptance.md) 和 [机器阈值](config/quality_contract.toml) 完成 TDD、PA/VPA/架构三重自检、相关离线回归、知识进度和独立提交。发布用 `uv.lock`，核验 Windows/Linux 非实盘、关键静态与 wheel 资源。

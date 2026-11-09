# AGENTS

- 回复与长期文档优先中文。工作前读 `.agents/skills/paagent-change-guardrails/SKILL.md`、`docs/knowledge/README.md`，按改动类型读 `docs/knowledge/task-entry-reference.md` 的适用专项契约及其源码、测试、ADR；索引不替代原始证据。
- 当前PA/VPA以根 `实施指南简化.md` 的v1契约及 `docs/architecture/ADR-0029-integrated-forward-candidate.md` 为实施范围。旧 `docs/superpowers/plans/2026-11-06-pa-vpa-forward-release.md` 与C1–C6仅为旧候选证据。每阶段核对简化v1、完整指南与审查报告，逐问题记录实现、后置、三角色判断、验证和偏离，未归属后置的缺口必须本轮闭环。
- Codex Backend、Dashboard、Runtime、Skills和部署先读 `docs/knowledge/codex-analysis-north-star.md`；改PA/VPA融合先读 `CONTEXT.md`、`docs/wyckoff_vpa_integration.md` 及相关ADR。长期不变量优先，历史状态不能覆盖新授权。
- 独立Zeussy ICT先读 `ict_bot/AGENTS.md`、`ict_bot/IMPLEMENTATION_PLAN.md`、`ict_bot/DOCUMENTATION.md`，采用ICT专业＋软件工程审阅；它与PA+ICT辅助研究分属不同范围，不据一方状态否定或扩大另一方权限。用户已有ICT改动必须保留。
- 程序拥有确定性事实、引用范围、Schema、订单数学和执行安全；LLM拥有背景、周期、Setup、位置、结构失效、信号与量价解释。Brooks Router唯一，`pa_provider_contracts.py`是唯一Draft v2物化器；normalizer不得补市场语义或价格。
- 普通PA Stage1/2保持price-only；VPA独立解释Evidence，唯一交接为 `compile_pa_handoff(...)`。显式 `analysis_pipeline_v1:pa_vpa_joint` 是VPA前置联合Stage2；旧off/shadow/soft与研究Arbiter隔离，不互相替代或静默降级。
- 新协议显式冻结入新任务/cohort；旧Frozen Job、intent、订单、hash、历史结果不迁移不重写。off不泄漏VPA；修复比较Draft对Draft，pointer权限和原数组身份不得扩大。
- Codex只产生Draft；首次Prompt仅身份/角色/Evidence索引，其余经digest-bound只读MCP完整交付。保留全窗口、全部HTF、mandatory知识原文/案例/反证；不可为省token摘要或省略。跨快照独立会话，PA续接仅Host验证首稿且同快照；VPA/Joint/repair独立。
- Runtime只读用户不得读生产DB/凭据、写源码或交易状态。availability fallback只可重跑完整Direct链；Schema/事实/权限/预算失败不触发回退。身份、来源与cutoff必须真实且因果，失败/缺失/未知不能计成功或零收益。
- 结构SL由LLM判断，不以固定tick/ATR/比例替代或凑RR；TP2可空不影响TP1；原始p未经校准。佣金与执行价格只进入execution_disposition，消费者使用effective语义；未知费用不补零。
- 新前向政策：市价SL/限价TP、净RR、stop-limit、真实tick与最坏价均按冻结政策执行；mixed-exit/trigger独立现场验收，不能复用旧证书。ACK/触发不等成交，partial先保护，unknown不补发，退出数量只归属本计划。
- 维护先暂停并排空；SIGTERM只停止新入场，Worker持续持锁管理原计划直至新鲜完整对账且空仓空单。正常TTL/partial/禁入仍生效；不直接停服留下可成交无人管理的订单；新协议reader未排空前不可回退。
- 实际成交、人工核验、闭盘OHLC反事实、研究账户及simulation version分开；柱内顺序不明、缺失、冲突保持unknown/ambiguous。历史已消费OHLC按ADR-0012审计隔离，不加容差、不改历史结果。
- 多资产只排冻结Snapshot，同资产FIFO单飞、并发和队列有界、每任务独立client；任务绑定source/venue/symbol/timeframe/snapshot/cohort。Headless不导入Qt，可写状态仅PA_AGENT_HOME；prompt_dir依赖注入必须统一。
- 发布依赖uv.lock；非琐碎改动保留原PA、off/shadow、研究、HTF、订单数学与records/audit必要回归。最终Windows/Linux not-live、静态与wheel资源验收按 `docs/quality/acceptance.md` 和 `config/quality_contract.toml`；测试通过不等于发布或收益改善。
- 保留用户无关修改，不擅删活跃状态或有调用者代码；清理本次临时产物。完成前同步知识库、阶段核对和未验证边界，每个实现Phase独立提交，仅纳入本任务文件。
- Qt线程保持强引用、协作取消、延迟销毁，业务信号不覆盖QThread.finished，禁止terminate运行线程。冻结分析暂停刷新；DeepSeek参数使用其原生语义。

# ICT 历史文档与证据

本目录和各日期work/research只提供原时点证据；当前结构看[架构](../ARCHITECTURE.md)，当前进度只看[总计划](../IMPLEMENTATION_PLAN.md)，维护职责看[文档规范](../DOCUMENTATION.md)。原提案里的待实现/旧参数不能覆盖当前源码。

## 文档迁移

[2026-11-02迁移说明](documentation_20261102/README.md)及[原路径/快照/hash映射](documentation_20261102/manifest.json)保存整理前原字节，并完整保留旧需求audit的引用闭包。原验收不回写；验证该audit时在snapshot下按原仓库相对路径解析。

旧报告引用已退休路径时，使用manifest中的original_path定位snapshot_path；replacement_path只导航到当前说明，不能用于验证旧hash。快照是证据，不是自包含安装包；内部相对链接仍按original_path解释，未收录原始素材从未移动的原路径读取。不得运行快照中的旧代码或生成器。

## 未移动的历史资料

- [原LLM模式研究](../research/llm_operating_model.md)、[原平台源码核查](../research/paagent_reuse_audit.md)：日期设计依据，当前结论已提取到架构。
- [GitHub源码研究](../research/github_ict_projects_20261029.md)、[性能与前向路线审视](../research/performance_and_forward_review_20261030.md)：方案来源与取舍，不是当前完成清单。
- [原实施过程](../work/implementation_20261028/PROGRESS.md)、[原逐步收口](../work/pre_forward_20261101/README.md)、[旧分层传输诊断](../work/layered_delivery_20261029/REVIEW.md)：保留首次答案、失败、指标和恢复事实。
- [0.6.1编辑工作集](../knowledge_base/work/knowledge_system_20261030/README.md)、[接入前应用审阅](../knowledge_base/work/application_acceptance_20261031/README.md)：当时字段/来源与用途审阅，不当另一份可变教材或当前进度。

知识发行、原字幕/图像、历史7槽proof、Job/run/audit/result和应用固定JSON均保留原路径与字节。日期报告及固定包不为消除旧状态句而改写；活动入口负责说明其范围。

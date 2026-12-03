# Zeussy ICT bot

当前独立ICT知识与代码主链已有本地工程实现：0.6.1知识、无图事实与完整读取、v2判断交接、低频唤醒/管理、本地Paper、历史额度/显式批次和只读预检。工程接入不等目标模型专业、性能或交易效果通过；没有启动新真实模型批次、交易账户或发布。

最新顺序和未完成事项见[总计划](IMPLEMENTATION_PLAN.md)、[前向前收口](work/pre_forward_20261101/README.md)、[批次与预检](application/RESEARCH_BATCH_AND_PREFLIGHT.md)及[指标与准备状态](application/METRICS_AND_READINESS.md)。候选批次未批准，旧日期诊断与失败不回写。

知识按来源档案、统一条件、机器人应用分层，运行不依赖图表。661单元/178案例已有处理和当前应用审阅，5缺正文、62未决及无原始OHLC/cutoff限制保留。最新知识是[0.6.1研究版](knowledge_base/releases/0.6.1-curated-teaching-research/README.md)，父版0.5保留完整依赖；不是所有知识已成为可自动交易策略。

目标是在 PA Agent 同一仓库、同一网页看板中增加一个独立 ICT bot。ICT 自己判断背景、DOL/POI、Setup 与结构计划；代码负责可信行情、事实、校验与执行。现有 PA/VPA 链继续保持自身理论和权限。

## 阅读顺序

1. [项目规划与说明](PROJECT_PLAN.md)：推荐结构、完整流程、平台复用、阶段交付与验收。
2. [知识库制作计划](KNOWLEDGE_PLAN.md)：下一步如何收集、核验、加工、交付项目中立的宙斯 ICT 知识库。
3. [平台复用核查](research/paagent_reuse_audit.md)：当前源码中的实际能力与耦合点。
4. [代码与 LLM 运行模式研究](research/llm_operating_model.md)：方案比较、工程依据与验证设计。
5. [宙斯来源核查](research/zeussy_source_audit.md)：已核实入口、资料版本、可访问范围与缺口。
6. [知识库当前进度](knowledge_base/README.md)与[条件经验与主张边界知识库](knowledge_base/releases/0.5.0-experience-and-claim-boundaries/README.md)：来源档案、统一主题、机器人研究应用；20核心概念与独立369分支、完整源主张、修订/歧义与离线读取；[第一集历史样板](knowledge_base/samples/af01-orderflow-v1/README.md)保持原版。

本轮采用：**一个ICT决策角色，同源闭盘多周期输入，程序持续更新事实，事件触发+定期全景复查唤醒LLM。** 5分钟是事实/截止粒度，不是每棒调用；对照只比较成本可承受的调度方案。本期只读与本地模拟，不接Demo/实盘；后续共享执行设计保留独立适配与账户互斥边界。

根目录 `ict_bot/` 放规划、研究及独立知识材料；[应用目录](application/README.md)整理2个候选模型家族、16场景分支、7项管理意图、178案例与62未决项。运行基础位于 `pa_agent/ict_bot/`，知识发行版保留原字节。用户提供的两份研究摘要只作参考，不冒充原始教材。

运行命令、模块职责与恢复限制见[代码说明](../pa_agent/ict_bot/README.md)。当前范围是只读及本地模拟，不向交易所下单。

共享改动仅为 Dashboard 增加 `/ict`、`/api/ict` 与入口链接；PA 分析/交易代码、运行设置、账本和既有工作区改动未由本任务修改。完成同一个历史行情的4次版本化模型传递诊断，首次成功和失败全部保留；未下单、未部署、未 commit。运行与发布状态仍以 [当前状态](../docs/knowledge/current-status.md) 及其验收来源为准。

规划文档已完成交叉核查。最新主题版另有[覆盖与未决项](knowledge_base/releases/0.5.0-experience-and-claim-boundaries/QUALITY.md)及[离线验收记录](knowledge_base/work/experience_refinement_20261028/verification.md)；文档和数据检查不能证明模型理解、运行可用或成本后盈利。

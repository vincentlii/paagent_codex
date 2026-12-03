# ICT bot 开发与审阅指引

所有人类维护者与 Agent 接手独立 ICT 任务时，必须优先从 Obsidian 单一事实源枢纽 [Vault 总入口](vault/00_HOME_MOC.md) 与 [Agent 交接协议板](vault/05_AGENT_HANDOFF.md) 冷启动，再核对 [规则与双项目不变量](vault/01_RULES_AND_INVARIANTS.md)、[实时进度看板](vault/02_ROADMAP_AND_PROGRESS.md)、[运维手册](vault/03_OPERATOR_RUNBOOK.md) 与 [问题台账](vault/04_ISSUES_AND_FIX_LOG.md)。随后依次读取 [实施计划](IMPLEMENTATION_PLAN.md)、[文档维护规范](DOCUMENTATION.md) 和本次涉及的 `application/` 契约，再读源码与原始证据。架构以 [架构说明](ARCHITECTURE.md) 为当前入口，日期 work 报告只在本次取证需要时读取。旧日期记录仅证明原版本，不能覆盖当前状态。

ICT 轨道开发固定在专属工作树 `D:/new_paagent_ict`（集成线 `ict/v0.8-dev` 与短分支 `ict/phase<N>-<slug>`），严禁触碰 PA/VPA 生产代码、`docs/`、`prompt_engineering/` 或共享依赖锁文件。

## 固定约定

- 本对话采用ICT专业审阅＋软件工程审阅，不要求PA/VPA代审；这是专家视角检查，不冒充真人资质认证。最多一个subagent，且只负责明确的独立审阅任务。
- 独立ICT角色、知识、状态与执行语义；不伪造PA Setup/trace/概率，不复用VPA研究身份，不改变共享PA/VPA权限。原有其他工作区变更不得覆盖。
- 单一逻辑ICT LLM拥有背景、尺度、DOL/POI、竞争路径、确认/失效、结构止损及管理判断。程序只拥有确定性事实、因果时间、引用、Schema、数学、唤醒和执行安全；不用形态分数或外部SMC标签代替判断。
- 运行只用结构化事实和知识，无截图/OCR/图像回退。离线知识制作保留原图/原音。5m是确认截止和事实刷新粒度，不是每棒LLM调用；不新增每棒对照或历史策略收益回测。
- 当前仅公共行情＋本地Paper，无交易所发单/账户、部署、自动commit或新增付费批次授权。工程通过不等于模型专业、性能或收益验收。
- 原始素材、知识原文、旧发行、首次答案/失败/审计、预算和已提交计划保留；不为清理或升级重写原hash、伪补原音/OHLC/cutoff、删除失败或清空额度。

## 当前契约入口

| 修改范围 | 必读 |
|---|---|
| XYZ100/SP500的P0–P2新主路径 | `application/PLAYBOOK_P0.md`、`application/PLAYBOOK_HANDBOOK.md`；下方旧curated契约按实际复用/恢复范围读取 |
| 批次、历史预算、真实模型启动、预检和停止 | `application/RESEARCH_BATCH_AND_PREFLIGHT.md` |
| 当前知识、对象审计、发现和引用 | `application/SUPPORT_SCOPE.md`、`application/CURATED_TRANSPORT.md`、`knowledge_base/work/application_acceptance_20261031/README.md` |
| 无图事实、市场数据与时点 | `application/EXACT_FACTS.md`、`application/MARKET_DATA_SCOPE.md` |
| 判断、Host及恢复 | `application/CURATED_DECISION.md`、`application/MANAGED_SCHEDULING.md` |
| 本地Paper资格、保护与展示 | `application/PAPER_ROUTE.md` |
| 指标、安装和整体验收 | `application/METRICS_AND_READINESS.md` |
| 外部项目借鉴与原取舍 | `research/github_ict_projects_20261029.md`、`research/performance_and_forward_review_20261030.md` |

## 不变量

- 来源固定0.6.1＋父版0.5，完整来源闭包、13UK、20概念、178案例用途及5缺证/62未决保留；当前新curated任务另绑定0.7应用补充版的17AK、62应用处置和5独立条件例。应用解释不关闭源审计，不因搜索为空扩作者范围。导航/hash/未读页不授知识引用。
- 运行可应用完整读取的AK及必要AK闭包，不要求逐次读原视频/原文；只授AK引用，source_navigation不授旧unit/case/claim引用。显式查询旧源对象时仍读完整旧前提/修订/审计。应用manifest、Profile/Job和结果身份分别冻结，旧任务不补装新知识；后续更新读`KNOWLEDGE_PLAN.md`。
- 新curated v2显式冻结知识/代码/事实/交付/调度/执行身份；旧Job不迁移。按实际成功读取全页授引用，SDK拒绝和失败计预算，不补调查结果或市场wait。
- 历史7个占额、原20总限、日及全批管理预留保留。真实启动须已登记批次、原未决任务、固定state/runs及一次启动登记；不换目录/scope洗掉消耗，不自动重跑。
- 用户单独批准一次首轮 Paper。固定一个核实的纽约上午，Luna xhigh 开盘及必要确认各最多一次。原账本继续按原政策，首轮额外授权不可用于续批、管理调用、历史研究或 P2。
- 稳定知识、原时点旧观点和当前事实分开。同任务完整值复用不能授新引用，不跨快照续接未受控会话。未知来源/费用/用量不补零。
- 暂停新入场或批次结束时旧保护/对账继续；管理资源耗尽明确降级。receipt恢复不能重新安装已拒计划，不覆盖其他活跃或不确定状态。
- 本地标准比例、OHLC触价与毛R不等交易所张数、成交或净收益。Demo adapter、账户互斥、部分成交及外部保护另行完成和启用。
- 每步只做直接相关必要验证，源码变化时不要并行跑依赖runtime_digest的检查。清理自己的测试/构建/缓存，保留正式来源和审计；权限拒绝逐路径记录。
- 新的长期有效知识或能力状态必须同步本目录计划/契约；如修改共享模块，再按根AGENTS扩大相关回归。主规范和当前源码优先于本摘要。

- 文档角色、合并/删除、生成器、旧hash快照和更新触发必须遵守`DOCUMENTATION.md`；当前进度只写总计划，活动导航不再强制读旧PROJECT_PLAN/阶段PROGRESS。归档只读，不执行归档代码。

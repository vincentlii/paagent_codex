# Zeussy ICT知识库

更新：2026-10-30。最新本地研究版为 **0.6.1统一条件与全案例研究版**：661源单元、20概念、178例处理记录、166份来源范围复核候选及13组跨课条件。5例仅完成证据边界处理，62项原主张未决；不宣称原音完整、全网穷尽或机器人可交易。运行器默认仍使用固定0.5来源，新版尚未接入运行。

2026-10-31已完成[接入前知识应用审阅](work/application_acceptance_20261031/README.md)：全661当前教学字段、13UK/20概念及现有审计/主张限制复读，逐单元输入/职责/缺口和13道首次构造题留档。[应用说明](work/application_acceptance_20261031/APPLICATION_NOTES.md)明确哪些知识可供解释、哪些依赖数据或执行支持。该审阅不将0.6.1升级为交易运行版本，源缺口和市场效果仍分别保留。

2026-10-30整理工作：用户要求先完善全库，新增[全库整理入口](work/knowledge_system_20261030/README.md)及[按交易问题组织的阅读说明](work/knowledge_system_20261030/TRADE_REASONING.md)。完整源正文不变，补齐全661单元发现、20概念递归前提、178案例与62争议的关系；新增管理/风险候选仍属审阅材料。全库完成状态和剩余工作见该入口，当前发行及其162/62统计不回写。

## 主要入口

- [0.6.1版说明与读取命令](releases/0.6.1-curated-teaching-research/README.md)、[统一条件](releases/0.6.1-curated-teaching-research/UNIFIED_CONDITIONS.md)、[场景组合](releases/0.6.1-curated-teaching-research/SCENARIO_USE.md)。
- [0.6.1完整文字/结构化知识ZIP](releases/0.6.1-curated-teaching-research.zip)、[SHA-256](releases/0.6.1-curated-teaching-research.zip.sha256)、[本轮校验](work/knowledge_system_20261030/edition_validation.json)。原图/字幕审计仍需父版来源档案，ZIP不复制视频或图片。
- [三层版说明](releases/0.5.0-experience-and-claim-boundaries/README.md)
- [条件经验与反例](releases/0.5.0-experience-and-claim-boundaries/experience/EXPERIENCES.md)、[62项已知/未知主张](releases/0.5.0-experience-and-claim-boundaries/ambiguity/CLAIM_BOUNDARIES.md)、[案例加工状态](releases/0.5.0-experience-and-claim-boundaries/experience/CASE_COVERAGE.md)。
- [统一知识体系](releases/0.4.0-three-layer-research/unified/KNOWLEDGE_SYSTEM.md)：10领域、20核心概念＋独立369研究分支。
- [机器人应用层](releases/0.5.0-experience-and-claim-boundaries/APPLICATION.md)：背景/计划/管理/核心学习的研究读取清单、数据需求及代码/LLM分工。
- [逐项歧义和修订](releases/0.4.0-three-layer-research/unified/AMBIGUITIES.md)、[质量与未完成边界](releases/0.5.0-experience-and-claim-boundaries/QUALITY.md)、[视频来源正文状态](releases/0.4.0-three-layer-research/source_archive/SOURCE_COVERAGE.md)。
- [最新完整ZIP](releases/0.5.0-experience-and-claim-boundaries.zip)、[SHA-256](releases/0.5.0-experience-and-claim-boundaries.zip.sha256)、[本轮验收](work/experience_refinement_20261028/verification.md)。ZIP不含原视频或全部联网HTML缓存。

## 0.5父版能力与历史验收

14条条件经验对应16个原教学案例，全部178案例登记加工状态；其余162例尚未精炼。62项未决逐项拆出已知/未知、影响字段和精确取证任务，本轮新增关闭0。默认effective_units合成已有27份修订，避免只取旧原文漏纠错；原记录不改。

两位独立Agent完成14道无未来构造题首次开卷试读。主审按28关键点确认27明确覆盖、1项未完整表达；未重答洗结果，不是生产模型/视觉/收益验收。详情见本轮验收。

## 实际覆盖

| 层次 | 当前内容 | 仍需区分 |
|---|---|---|
| 来源档案 | AF/AP30课，18,810条中文cue，641原课单元、178教学案例、375原证据帧 | 本地译制课及选帧，不认证官方原片等价/原音 |
| 联网增补 | 26来源记录、22文字主张；102个官方视频条目联合清单 | 10项公开/存档正文读到，16项元数据/不可得；其余视频正文不能从目录推导 |
| 定点补证 | 101张新入版证据帧；另保存1,032条用户英文ASR | ASR语义对应，不共用转载时间轴，不认证发音 |
| 统一知识 | 10模块、20核心概念＋C21研究分支；27份独立阅读修订/补证 | 369默认应用排除；新增来源不按年份自动取代旧方法 |
| 歧义审计 | 旧197项全部逐项核对，另3项文字差异，共200条有去向 | 28项仍缺原话、19项部分补证、15项源内冲突；技术时间/覆盖/证据边界另外分类，不当理论错误率 |
| 机器人应用 | 4研究profile、数据需求、判断归属、相关歧义/修订与完整前提递送 | 不是交易运行模块，尚无真实模型/视觉/行情/收益验收 |

原文、研究者综合与应用选择分开。风险与结构失效、目标空间共同参与计划，不在检索形态之后机械附加。代码只处理同源可复算事实与安全，专业解释仍归LLM；当前离线工具不生成市场判断或订单。

## 读取与继续制作

```text
python ict_bot/knowledge_base/releases/0.5.0-experience-and-claim-boundaries/experience_tool.py validate
python ict_bot/knowledge_base/releases/0.5.0-experience-and-claim-boundaries/experience_tool.py model-read --profile planning
python ict_bot/knowledge_base/releases/0.5.0-experience-and-claim-boundaries/experience_tool.py read --experience EXP11
```

完整概念/源主张及显式前提、相关歧义和reading_updates随读；案例先给索引，显式请求才读完整过程，图片索引不等于已看图。目标运行模型理解、视觉和生产读取范围尚未验证，不能从JSON变小宣称提速或质量提高。

后续先读本目录AGENTS、[制作计划6.1/6.2](../KNOWLEDGE_PLAN.md)及当前版质量说明。按统一主题补出处、条件、例外与冲突；不退回按集追加摘要，不用通用ICT常识闭合作者歧义。用户负责字幕导出，未经新要求不请求字幕接口或操作插件。

## 历史版本

- [0.4.0三层版](releases/0.4.0-three-layer-research/README.md)及[ZIP](releases/0.4.0-three-layer-research.zip)，原字节归档至新版本source_snapshot。

- [0.3.0原30课主题版](releases/0.3.0-ict-domain-knowledge/README.md)及[ZIP](releases/0.3.0-ict-domain-knowledge.zip)：原字节归档至当前来源层，原发行不回写。
- [Foundations15课版](releases/0.2.0-foundations-local/README.md)及[ZIP](releases/0.2.0-foundations-local.zip)。
- [第一集样板](samples/af01-orderflow-v1/README.md)及[ZIP](samples/af01-orderflow-v1.zip)。
- [公开文字历史版](releases/0.1.0-public-text/README.md)及[ZIP](releases/0.1.0-public-text.zip)：4线程/11受限主张/17媒体，与新记录保留来源关系，不叠加成独立交易样本。

各版只用自身Schema的校验器。工作区保存实际审阅和访问证据，不整包当知识教材分发；旧版本、原文件与PA/VPA运行配置保持不变。

# Zeussy ICT 知识库

当前最新实战应用知识补充版是[0.8.0手册](releases/0.8.0-applied-knowledge/README.md)（独立发行，取代[0.7.0手册](releases/0.7.0-applied-knowledge/README.md)，零改写旧发行），基础研究正文保持[0.6.1](releases/0.6.1-curated-teaching-research/README.md)及完整[0.5来源父版](releases/0.5.0-experience-and-claim-boundaries/README.md)。新curated v2本地任务同时绑定应用版与基础来源；旧reader/旧任务保留原义。知识接入不等真实前向、专业/性能或收益验收。

本页只维护知识版本、覆盖和导航。制作/补证流程见[知识规范](../KNOWLEDGE_PLAN.md)，bot当前状态看[唯一总计划](../IMPLEMENTATION_PLAN.md)，更新/归档规则看[文档规范](../DOCUMENTATION.md)。

## 当前覆盖与限制

| 内容 | 当前范围 | 限制 |
|---|---|---|
| 应用补充版0.8 | 20个自足AK（含顺势延续AK18、CISD/IFVG/MSS AK19、TP1后结构管理AK20）、62项应用处置留存离线manifest、5个独立机制例、Frank369公开英文来源索引；运行态通过`load_runtime_teaching`精炼至`<= 18k tokens` | 研究者综合与公开源核验，不宣称原片逐字音频已读或收益验证；`0.5.0–0.7.0`原字节零改动 |
| 应用补充版0.7 | 17个自足AK、17个条件例、62项应用处置、5个独立机制例、25项目录导航；关联103个旧单元及13UK | 历史不可变基线，零字节保留供旧Frozen Job兼容核验 |
| 核心单元与概念 | 661核心单元、20概念，保留完整前提/反例/修订与审计 | 369/C21独立研究分支不进入核心；ID/索引不等正文已读 |
| 案例与条件 | 178例处理记录，166候选与旧经验覆盖；13UK跨课条件 | 5例只界定缺正文；全部178例缺可验证原OHLC/cutoff，不是因果交易样本 |
| 歧义与纠错 | 200审计、27阅读修订及两项精确字段修订；62未决 | 28缺原话、19部分、15源内冲突，不能用通用ICT常识或状态清零解决 |
| 来源载体 | Foundations/Precision共30课译制视频/字幕及关键帧，另有公开文字/目录/定点补证 | 不认证官方原片/原音等价；发现目录不等已读其他教学全文 |
| 应用审阅 | 全661当前字段、13UK/20概念及限制复读，13道构造题首答留档 | 不是目标运行模型从真实OHLC识别能力、长期性能或交易优势证据 |

0.5的14经验/16例、162未精炼是父版历史口径；0.6.1另有逐例处理和用途，不能将旧排程当当前未处理数量，也不能将178处理记录称为178份完整可交易经验。

## 阅读入口

- [统一条件UK正文](releases/0.6.1-curated-teaching-research/UNIFIED_CONDITIONS.md)、[场景与管理组合](releases/0.6.1-curated-teaching-research/SCENARIO_USE.md)、[未决用途](releases/0.6.1-curated-teaching-research/UNRESOLVED_USE.md)。
- [0.6.1文字/结构化目录](releases/0.6.1-curated-teaching-research/README.md)（本地打包产物 `releases/0.6.1-curated-teaching-research.zip` 由 `.gitignore` 排除）及[SHA](releases/0.6.1-curated-teaching-research.zip.sha256)；图像/字幕来源审计仍需父版，不复制视频。
- [0.5完整父版目录](releases/0.5.0-experience-and-claim-boundaries/README.md)（本地打包产物 `releases/0.5.0-experience-and-claim-boundaries.zip` 由 `.gitignore` 排除）、[SHA](releases/0.5.0-experience-and-claim-boundaries.zip.sha256)、[经验原文](releases/0.5.0-experience-and-claim-boundaries/experience/EXPERIENCES.md)、[主张边界](releases/0.5.0-experience-and-claim-boundaries/ambiguity/CLAIM_BOUNDARIES.md)。
- [当前支持范围](../application/SUPPORT_SCOPE.md)、[自动生成案例用途](../application/generated/CASE_COVERAGE.md)及[应用契约](../application/README.md)。导航不替代完整来源。

## 读取与增补

```powershell
.venv/Scripts/python.exe -B -m pa_agent.ict_bot.study curated --edition ict_bot/knowledge_base/releases/0.6.1-curated-teaching-research --source ict_bot/knowledge_base/releases/0.5.0-experience-and-claim-boundaries --condition UK01
```

这是已固定版本的只读检查，不领取模型任务。读取当前字段和完整依赖；不能只读概念名/源ID或用短综合替代原前提。原始、修订与研究者解释分层，父版和现有发行不改字节。

新增来源按[制作规范](../KNOWLEDGE_PLAN.md)进入新工作集、回源/审校、形成新发行；再单独接入运行协议。优先实际缺证和当前论点依赖，无法得到的保持unknown；无新证据不伪造原音、OHLC或事前时间。

新增补证：[第9、10集英文自动字幕审阅](work/english_af09_af10_20261102/README.md)已接收两份原件并完整阅读1951条字幕，定位5例及7项主张的英文证据。对应执行片段以音乐标记/歌词为主，不能认定补回完整旁白；原词、双图日期和音画仍待核。尚未形成新发行，当前5缺证、62未决及运行知识身份不变。

后续不再依赖用户供料，项目自主寻找公开证据；[自主补全评估](../research/autonomous_knowledge_completion_20261102.md)区分作者补证、概念综合及仍不可恢复的历史细节，具体工序以制作规范为准。

本轮已将该路线落实为0.7应用版。机器人可按需读完整AK及必要AK依赖；原材料用于离线追溯，不要求每次回看。62项均有可用机制、依赖条件、禁止推断及对应AK，原62来源状态仍保留；5例由独立条件例说明机制，原缺证案例不升级。机器正文见[knowledge.json](releases/0.7.0-applied-knowledge/knowledge.json)与[应用版目录](releases/0.7.0-applied-knowledge/README.md)（本地打包产物 `releases/0.7.0-applied-knowledge.zip` 由 `.gitignore` 排除）及[SHA](releases/0.7.0-applied-knowledge.zip.sha256)；该补充包不包含基础来源或视频。过程和验证见[本轮完成记录](work/autonomous_completion_20261102/README.md)。

## 历史与证据

[0.6.1制作工作集](work/knowledge_system_20261030/README.md)、[应用验收原记录](work/application_acceptance_20261031/README.md)和各日期审阅保留原样，它们是当时证据，不是另一份当前待办。

[字幕导出清单](SUBTITLE_EXPORT.md)、[第一集样板](samples/af01-orderflow-v1/README.md)和旧版本均保留来源范围。不同载体时间轴、ASR/译文与原音分开，不能把教学事后展示作为当时可知事实。历史文档定位与迁移见[归档索引](../archive/README.md)。

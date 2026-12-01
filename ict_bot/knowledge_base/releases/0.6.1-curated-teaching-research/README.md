# 宙斯 ICT：统一条件与全案例研究知识版

版本：`0.6.1-curated-teaching-research`，2026-10-30。用途：离线知识研究与后续机器人接入准备。最新本地研究版不自动替换交易运行器使用的0.5版。

本版围绕交易问题组织知识：背景与尺度、目标与位置、时间与确认、反证与失效、风险、管理、复入及记录。视频分集继续用于回源，不作为运行分析流程。

补充版0.6.1在0.6.0基础上新增可独立回查的原单元和完整阅读修订，纠正0.6.0说明中将当前正文/修订索引称为完整原稿的表述。0.6.0原字节保留；当前阅读语义、166候选、13条件及62未决均不变。`audit/`只用于原稿核查，不能覆盖`current_reading_units`。

## 内容与状态

| 内容 | 数量与用途 |
|---|---|
| 来源正文 | 661个当前有效单元、20个核心概念；当前有效正文、原案例及修订索引见`source_bank.json`；661条原单元和27份完整阅读修订另存`audit/` |
| 来源案例 | 178例均有处理记录；旧版14条经验覆盖16例，新166份候选与其中4例重叠 |
| 新条件候选 | 166份已完成限定来源的ICT专业复核；背景、顺序、确认、反例、管理及未知分别保存 |
| 缺失内容 | 上述166份中5份仅完成证据边界处理，不能算完整交易经验，也未恢复缺失旁白 |
| 统一条件 | UK01—UK13，以交易问题组织，保留跨课联系和不能合并的变体 |
| 场景与管理 | 16个场景分支、7种管理意图，仍属组合条件与覆盖导航；两个模型家族不变 |
| 未决主张 | 62项：28缺原话、19部分确认、15源内冲突，逐项保留具体用途、禁推和补证要求 |
| 新阅读修订 | 仅修订AF09-K14与AP15-K05的`conditions`，分别防止误认范围两端、混同POI与DOL |

完整处理清单见`completion_audit.json`，统一正文见[UNIFIED_CONDITIONS.md](UNIFIED_CONDITIONS.md)，组合方式见[SCENARIO_USE.md](SCENARIO_USE.md)，未决用途见[UNRESOLVED_USE.md](UNRESOLVED_USE.md)。完整源单元仍可通过`source_topic_index.json`发现；13节综合覆盖的是共性条件，不能冒充全部661条正文的替代品。

## 读取与验证

在项目根运行：

```text
python -B -m ict_bot.knowledge_base.tools.curated_edition validate --edition ict_bot/knowledge_base/releases/0.6.1-curated-teaching-research --source ict_bot/knowledge_base/releases/0.5.0-experience-and-claim-boundaries
python -B -m ict_bot.knowledge_base.tools.curated_edition read --edition ict_bot/knowledge_base/releases/0.6.1-curated-teaching-research --source ict_bot/knowledge_base/releases/0.5.0-experience-and-claim-boundaries --condition UK04
python -B -m ict_bot.knowledge_base.tools.curated_edition read --edition ict_bot/knowledge_base/releases/0.6.1-curated-teaching-research --source ict_bot/knowledge_base/releases/0.5.0-experience-and-claim-boundaries --case AP15-C01
```

读取指定案例或条件时，同行交付完整源单元前提、候选补充背景、当前审计、受影响未决和阅读修订；旧经验也带自身完整源依赖。`current_reading_units`是本版当前阅读结果；`effective_units`保留父版原记录作审计。两项编辑修订先核父字段和证据hash，再仅作用于当前阅读结果；不改原始来源或旧版。

条件读取另返回完整导航元数据。`source_concept_ids`只表示可继续研究的概念，`concept_content_loaded=false`；不能把ID当作读过正文。显式研究概念时，从`source_bank.json`的`full_concepts`读取该概念及递归`requires`，再按`knowledge_ids`读取完整来源和当前审计，不自动将所有关联内容作为每笔交易硬前提。

这是离线完整性工具，会校验整版资料和父版证据；不是已优化的运行MCP，不以其耗时或字节证明模型性能。原图只用于离线审计，常规机器人无图接入仍按N3—N5实施。

## 证据与使用边界

父版来源manifest、正文库hash、两项字段修订、逐候选hash及审阅报告均被绑定。`review_receipts/`按原字节保存审阅记录，原记录中的相对引用仍属于原审阅目录；原始位置见`review_evidence.json`。模型复核是ICT专业视角审阅，不是作者认证或真人资质证明。

本版包含完整文字与结构化教学记录，不复制原视频或图片文件。验证图像/字幕原字节需要同时保留父版0.5来源档案；父版可从项目原目录定位。图片索引和SHA不代表读取者已看图。

缺少原始OHLC、事前cutoff、标注可知时间或真实执行记录的案例，继续保留unknown/null；后续展示不能成为事前信号、胜率或收益标签。15秒确认、1分钟管理、加仓等知识忠实保留，机器人支持范围须在应用层另验，不能静默近似成5分钟动作。

本版`runtime_ready=false`、`trade_authorization=false`。知识有来源不等于交易模型已理解、成本达标或能盈利。下一阶段是版本化运行交付、判断交接与低频唤醒改造，再进行当前行情前向观察；不新增策略回测、每棒LLM对照或自动交易权限。

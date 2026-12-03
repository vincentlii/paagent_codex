---
doc_type: legacy_contract
status: legacy_readonly
owner_scope: ict
updated: 2026-12-03
---

# 来源知识与应用补充的冻结和传输

本页维护当前curated研究链的交付契约，合并旧交付设计与发现说明。具体进度统一见[总计划](../IMPLEMENTATION_PLAN.md)，旧方案/阶段验收见[归档索引](../archive/README.md)。

## 新协议

`pa_agent.ict_bot.curated_session`使用`curated_knowledge_research_v1`及`ict_curated_frozen_job_v1`。纯传输任务mode保持`curated_delivery_engineering_only`；第6步新增显式v2决策研究mode与runner适配，见`CURATED_DECISION.md`。工程传输任务不能直接启动模型，默认旧协议及旧Frozen Job保持原义。本轮未启动付费模型或外部执行。

Host显式调用`freeze_curated_job`，传入固定0.6.1的`CuratedKnowledge`、固定支持清单、原catalog精确`catalog_bytes`、绑定该知识身份且ready的PricePacket、带原时点的旧观点及模拟状态。catalog原字节必须匹配支持清单固定hash。知识整版加载校验后冻结，重开依据任务digest/state hash，不再读取或修改原始来源。support中的pending状态是编译时的准备快照；当前v2决策与Host/runner已接入，不改固定JSON或把本地接入升级成前向runtime_ready。

新`load_curated_knowledge`另外要求0.7应用补充版，经`ApplicationKnowledge`验证固定manifest/content SHA、103个源单元关联、62个原claim身份、17AK依赖及5例独立身份。Host显式传入`application_knowledge`；应用身份进入Profile、Frozen Job和结果。原PricePacket/`knowledge_manifest_sha256`仍明确表示0.6.1基础来源，另有`application_manifest_sha256`，不把两者混作同一个版本。旧无应用state的任务不会自动补装0.7。

冻结内容深拷贝，写盘后重新读取；Gateway入口复核整任务digest并持有独立副本。不得借修改原previous/simulation/job对象改变已冻结递送内容。恢复保留审计及已消耗证据额度，不启动、重跑模型或清零次数。

## 必读与按需

必读：原始价格包、原时点观点、本地模拟状态、20概念/13UK/62主张边界的完整框架，以及当前模型/场景/管理和数据支持说明。它们是观察与应用组织，不替代具体方案的完整来源闭包。来源索引可按需读取。

第5步首项已接入：`claim_scope_links`用既有无损字段投影保留原目录所有62条主张关联；重复的精确同字段从必读62边界还原，独有模型/案例关系、状态、source hash和使用政策继续完整交付。冻结时逐字段往返验证，角色说明完整还原方法；不是把hash当已读或删掉独有限制。原完整catalog另存可按需分页，旧覆盖口径仍按历史说明解释。此项离线优化不证明实际token改善。

具体unit/case/condition/concept由单一ICT角色选择；代码不先分行情类型。读取保留当前教学字段、递归前提、补充上下文、候选/旧经验、原案例、当前审计、修订与未决。concept支持递归概念及其源知识闭包；概念导航不当正文已读。

每份内容使用完整UTF-8分页和整值/页hash；每次1—8页，实际SDK序列化响应不超过60000字节。全页读完才授该对象实际返回的知识/概念/UK/经验/案例/主张ID；支持清单、索引、部分页和失败请求不授知识引用。已读5缺证候选只表示读到其边界，不变成完整交易经验。

0.7任务另有必读`application_framework`：完整应用组织、AK目录、25项目录导航和62/5处置导航。AK正文及其必要AK依赖按需完整读取，含确认/反证/失效/管理、对应主张的应用处置和来源级别。读完整AK可直接应用其自足解释，无需逐次阅读视频或原文；只授实际返回的AK引用。source_navigation不授旧源unit/case/claim引用；需要引用原教学时，仍显式读取旧对象及完整闭包。此区别是用户授权的应用提炼，不声称新AK逐字等于全部661来源。

## 工具与权限

新server仅注册5个只读工具：`get_manifest`、`get_resource_pages`、`get_reference_index`、`get_teaching_pages`、`get_fact_pages`。没有get_image、文件路径、网络行情、下单或模型启动工具。

- teaching kind：`unit/case/condition/concept`，或`support:units/cases/claims/conditions/concepts/models/scenarios/management`；支持项仍只是导航。
- 新应用版另支持`application`：对象为`AK01`—`AK17`或五个缺证case ID。后者返回独立机制例及所需AK，不能认证或授予原case引用。
- fact kind：`interval`对应精确时间区间；`anchor`对应fact_id/field；`window`复用指定fact_ids及可选level的原测量；`relation`复用左右窗口；`local_interval`只转换带offset的民用边界。所有结果绑定原packet_digest，不读快照后行情。
- 失败只保存受控码及请求hash；预算或技术停止不变专业wait/HOLD。新版server在SDK函数入参校验前包住请求，未知工具、额外字段、严格类型错误及输出转换失败均有失败审计；无法规范序列化的请求只保存随机请求ID派生摘要，明确`request_digest_kind=unencodable_request_id`，不伪装原参数hash。JSON传输解析发生在`call_tool`之前的损坏消息不在本边界内。

同一Gateway中已读取对象按身份缓存，完整页权限可由审计恢复。证据预算是有界的审计页/请求数与字节，不是LLM调用次数或后续日预算；新入场/管理额度由[调度契约](MANAGED_SCHEDULING.md)和[批次契约](RESEARCH_BATCH_AND_PREFLIGHT.md)拥有；去重、对象审计和双语发现已显式接入，实际token改善仍须前向记录。

第5步对象审计已显式接入：Host可提供固定`audit_scope_bytes`，新任务冻结`audit_delivery`与完整map/hash。29条明确对象限制按完整依赖匹配，171条通用/不明确限制保持整课；5缺证强制继承所属课全部审计。未提供时保持原整课行为。映射表、核对和限制见`../work/pre_forward_20261101/AUDIT_SCOPE_REVIEW.md`；原始知识、状态、两ED与全部修订关系不变。

## 验证边界

原传输35项、后续投影/对象审计/发现/SDK检查分别保留原阶段证据，见[历史索引](../archive/README.md)。当前35模块安装见[最终安装记录](../work/pre_forward_20261101/batch_final_install_verification.json)。完整本地重组/SDK成功不证明客户端最终收到、模型理解、召回质量或日用成本；不累加不同阶段检查作独立行情样本。

## 稳定知识、旧观点、当前事实与同任务复用

Host可显式冻结`context_delivery=scoped_context_v1`。每份资源标记`current_facts/stable_knowledge/prior_opinion/execution_state`及内容身份；旧观点原cutoff、交付时点、内容完整保留，缺失时点保持unknown，未来观点拒绝。执行状态记录冻结时观察时间，不据此宣称状态新鲜。默认旧内容表达不迁移，所有新任务仍完整读取本任务必读资源，不跨任务继承已读状态。

资源或来源读取可选传`known_value_sha256`，仅当调用者明确持有该完整内容，且本任务同一对象/整值全部分页已有成功交付回执，才返回短复用确认。复用不授新引用；遗忘、截断或需要复核时省略hash即可重新读取全文。这里避免重复交付，不把相同hash当理解证明，不宣称重叠对象任意字段都已去重。

SDK先落页回执，成功完成输出转换后再落`sdk_success`；只有成功请求的页可用于引用及必读完成。失败页保留并计预算，不授权限。回执写入失败则不返回成功，恢复不清额度。预算包含每页及成功/失败审计记录，256不是模型调用次数或256次工具调用保证。成功输出转换仍不证明客户端最终接收或模型理解，实际前向效果和日用成本须后续记录。

## 三层与旧协议边界

来源档案保留原文、字幕、图像、案例、歧义和版本；统一知识按交易依赖组织完整条件/前提/反例；应用层仅提供导航和软件契约。行情事实、教学出处和模型意见不混为一类。

旧full/teaching/structured/no_chart协议及其单大包、58页/108页诊断属于历史，不能当当前curated的大Profile页数或预算；旧任务仍按原身份读取/恢复，真实新调用只走已登记curated批次。历史高成本和截断/来源错误保留在[旧交付设计](../archive/documentation_20261102/snapshot/ict_bot/application/DELIVERY_DESIGN.md)及[首次诊断](../work/layered_delivery_20261029/REVIEW.md)，不重跑洗结果。

原raw_json_v1任务证据额度固定256；当前完整Profile使用lossless_price_table_v1，预算为max(256, 2×全部必读页数＋2＋128)，包含页/SDK记录且留有界调查事件；max_bytes也随实际资源冻结。它们是审计事件/字节额度，不是模型调用次数。原Packet完整保存，表格必须无损复原全部字段；来源查询仍返回原事实。详见[市场范围](MARKET_DATA_SCOPE.md)。

## 中英文发现

2026-11-01。30组已审导航词绑定0.6.1的完整概念hash；源词表为`discovery_terms.json`，专业说明见`../work/pre_forward_20261101/DISCOVERY_TERMS_REVIEW.md`。这是发现层，不是新的教材或ICT信号分类器。

`pa_agent.ict_bot.discovery.build_index`仅使用已验证的冻结知识state及固定词表字节。索引覆盖当前单元字段（含两ED）、原案例、新候选、旧经验正文/反例/限制、20概念和13UK。旧过期字段不覆盖当前字段；来源定位元数据不冒充条件正文。

Host只有在新`freeze_curated_job`显式传入`discovery_terms_bytes`时启用`reviewed_bilingual_lexical_v1`，词表和重建后的索引身份随任务冻结。未传入的默认仍为原字面标题模式。索引重开不读源文件、不访问其他作者或研究分支。

查询仅限`zeussy_core_0.6.1`，支持NFKC/casefold、ASCII词边界、当前语义字段的词项匹配及单跳导航关联。CSD/MSS/SMR不经共享概念传递合并，CB/RECB等未决缩写不自动展开。词组可包含相关但不同义的词；每个匹配理由携带导航组ID及非定义等价说明，不把排序当行情质量。

结果只给kind、精确ID、标题和有界匹配理由，明确`knowledge_content_loaded=false`；可通过offset遍历全部匹配。空结果不扩大来源。模型仍须用完整知识读取工具取得前提、反例、修订与审计；索引命中不授引用，也不选择市场模型。


索引正确和本地发现检查不证明目标模型真实召回率，未读完整条件/前提/反例仍不得引用。

0.7应用发现使用显式`source_scope=ict_applied_0.7.0`，仅在该任务冻结应用版时可用。按ID、标题及中英文topic导航，返回`kind=application`及精确ID；五个独立条件例也可查。词项是发现关联，不是术语等价或行情分类。旧默认`zeussy_core_0.6.1`的含义、词表和scope不改；空结果不会自动跨作者扩域。

# 0.6.1新版知识冻结与证据传输

2026-11-01。对应前向前第4步的工程交付；N4成本优化、第5步交付优化和N5决策/运行器接通尚未完成。

## 新协议

`pa_agent.ict_bot.curated_session`使用`curated_knowledge_research_v1`及`ict_curated_frozen_job_v1`。纯传输任务mode保持`curated_delivery_engineering_only`；第6步新增显式v2决策研究mode与runner适配，见`CURATED_DECISION.md`。工程传输任务不能直接启动模型，默认旧协议及旧Frozen Job保持原义。本轮未启动付费模型或外部执行。

Host显式调用`freeze_curated_job`，传入固定0.6.1的`CuratedKnowledge`、固定支持清单、原catalog精确`catalog_bytes`、绑定该知识身份且ready的PricePacket、带原时点的旧观点及模拟状态。catalog原字节必须匹配支持清单固定hash。知识整版加载校验后冻结，重开依据任务digest/state hash，不再读取或修改原始来源。support中的pending状态是编译时的接入准备状态；本阶段已实现证据冻结，决策/运行器适配仍未通过，不把它升级成runtime_ready。

冻结内容深拷贝，写盘后重新读取；Gateway入口复核整任务digest并持有独立副本。不得借修改原previous/simulation/job对象改变已冻结递送内容。恢复保留审计及已消耗证据额度，不启动、重跑模型或清零次数。

## 必读与按需

必读：原始价格包、原时点观点、本地模拟状态、20概念/13UK/62主张边界的完整框架，以及当前模型/场景/管理和数据支持说明。它们是观察与应用组织，不替代具体方案的完整来源闭包。来源索引可按需读取。

第5步首项已接入：`claim_scope_links`用既有无损字段投影保留原目录所有62条主张关联；重复的精确同字段从必读62边界还原，独有模型/案例关系、状态、source hash和使用政策继续完整交付。冻结时逐字段往返验证，角色说明完整还原方法；不是把hash当已读或删掉独有限制。原完整catalog另存可按需分页，旧覆盖口径仍按历史说明解释。此项离线优化不证明实际token改善。

具体unit/case/condition/concept由单一ICT角色选择；代码不先分行情类型。读取保留当前教学字段、递归前提、补充上下文、候选/旧经验、原案例、当前审计、修订与未决。concept支持递归概念及其源知识闭包；概念导航不当正文已读。

每份内容使用完整UTF-8分页和整值/页hash；每次1—8页，实际SDK序列化响应不超过60000字节。全页读完才授该对象实际返回的知识/概念/UK/经验/案例/主张ID；支持清单、索引、部分页和失败请求不授知识引用。已读5缺证候选只表示读到其边界，不变成完整交易经验。

## 工具与权限

新server仅注册5个只读工具：`get_manifest`、`get_resource_pages`、`get_reference_index`、`get_teaching_pages`、`get_fact_pages`。没有get_image、文件路径、网络行情、下单或模型启动工具。

- teaching kind：`unit/case/condition/concept`，或`support:units/cases/claims/conditions/concepts/models/scenarios/management`；支持项仍只是导航。
- fact kind：`interval`对应精确时间区间；`anchor`对应fact_id/field；`window`复用指定fact_ids及可选level的原测量；`relation`复用左右窗口；`local_interval`只转换带offset的民用边界。所有结果绑定原packet_digest，不读快照后行情。
- 失败只保存受控码及请求hash；预算或技术停止不变专业wait/HOLD。新版server在SDK函数入参校验前包住请求，未知工具、额外字段、严格类型错误及输出转换失败均有失败审计；无法规范序列化的请求只保存随机请求ID派生摘要，明确`request_digest_kind=unencodable_request_id`，不伪装原参数hash。JSON传输解析发生在`call_tool`之前的损坏消息不在本边界内。

同一Gateway中已读取对象按身份缓存，完整页权限可由审计恢复。证据预算是有界的审计页/请求数与字节，不是LLM调用次数或后续日预算；新入场/管理预算仍待N6。框架与来源的进一步无损去重、审计映射及双语发现按第5步实现，不能把离线体积当实际token改善。

第5步对象审计已显式接入：Host可提供固定`audit_scope_bytes`，新任务冻结`audit_delivery`与完整map/hash。29条明确对象限制按完整依赖匹配，171条通用/不明确限制保持整课；5缺证强制继承所属课全部审计。未提供时保持原整课行为。映射表、核对和限制见`../work/pre_forward_20261101/AUDIT_SCOPE_REVIEW.md`；原始知识、状态、两ED与全部修订关系不变。

## 验证边界

本轮35项直接相关检查通过，含冻结重开、全必读重组、部分页不授引用、当前案例/候选/未决、support无权限、事实身份、原子审计恢复、冻结别名回归及真实SDK工具注册/只读annotations。未运行策略回测、交易模型、交易所Demo或部署；未证明实际模型理解、性能或交易效果。新模块安装包验收留至本地整体验收，不重复每个局部阶段构建。

主张投影接入后追加12项直接相关检查通过（新任务5项＋既有投影7项），含所有主张字段精确还原及原目录可读；没有重复无关全量回归。

## 第5步：显式输入分层与同任务复用

Host可显式冻结`context_delivery=scoped_context_v1`。每份资源标记`current_facts/stable_knowledge/prior_opinion/execution_state`及内容身份；旧观点原cutoff、交付时点、内容完整保留，缺失时点保持unknown，未来观点拒绝。执行状态记录冻结时观察时间，不据此宣称状态新鲜。默认旧内容表达不迁移，所有新任务仍完整读取本任务必读资源，不跨任务继承已读状态。

资源或来源读取可选传`known_value_sha256`，仅当调用者明确持有该完整内容，且本任务同一对象/整值全部分页已有成功交付回执，才返回短复用确认。复用不授新引用；遗忘、截断或需要复核时省略hash即可重新读取全文。这里避免重复交付，不把相同hash当理解证明，不宣称重叠对象任意字段都已去重。

SDK先落页回执，成功完成输出转换后再落`sdk_success`；只有成功请求的页可用于引用及必读完成。失败页保留并计预算，不授权限。回执写入失败则不返回成功，恢复不清额度。预算包含每页及成功/失败审计记录，256不是模型调用次数或256次工具调用保证。成功输出转换仍不证明客户端最终接收或模型理解，实际前向效果和日用成本须后续记录。

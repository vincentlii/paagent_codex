---
doc_type: legacy_contract
status: legacy_readonly
owner_scope: ict
updated: 2026-12-03
---

# 当前知识到ICT决策的交接

2026-11-01。对应前向前第6步的本地工程链。新版为显式`ict_decision_draft_v2`，旧Draft/任务不迁移；当前仍`runtime_ready=false`，没有交易所下单权限。

## 决策表达

保留背景、主要/竞争路径、等待条件、失效与上下文观点；新增`handoff`：交易尺度，目标/位置/结构锚点，逐项论点引用，未满足条件，信息缺口，风险，管理理由，下一观察及复查期限。只填当前有依据的部分，不要求16场景并列填表。

锚点使用原fact ID与OHLC字段，Host解析原价和known_at；区间用边界锚点并解释关系。用途及结构意义属于LLM，Host不据此认证DOL/POI/CSD/SMT。缺失锚点可留空并说明缺口，不由代码补选重要高低点。

逐项论点引用必须位于Draft聚合引用内；源单元、概念、UK、经验、案例、主张只接受本任务全页成功回执。非abstain至少有一项关键论点同时关联事实与已读教学。合法引用只证明来源范围，不证明论点正确；不逐词审查专业结论、不建立机械评分。

## 执行与连续观点

新旧ICT决策共用`decision._materialize_decision`，仍只有一个本地订单/watch/管理物化器。新入场同时核模型已读的冻结状态与提交时当前状态；管理先匹配冻结计划/revision，再核当前状态。调用方未提供当前状态不能提出入场或管理，不把未知当空仓。

原Draft不改价、不补结构SL或胜率。v2结果另存原`source_cutoff_ms`、实际交付时间、任务digest及解析锚点；下次观点保留原时点，不重标为事实。`review_by_ms`已由调度采用模型期限与Host状态上界的较早者；稳定触区重臂、一次性状态通知与管理预留已接入，详见[调度契约](MANAGED_SCHEDULING.md)。工程验证不证明实际频率或管理质量。

## 显式运行接入

`study.load_curated_knowledge`固定加载0.6.1、support、原catalog、对象审计及双语词项，并要求0.7应用补充版。`inspect_input`将应用manifest纳入Profile和观察身份；基础来源hash仍明确保留。Host显式选择`curated_knowledge_research_v1`才走新链；原默认和旧冻结内容保留。

完整AK及必要AK闭包可直接作为论点的`knowledge_ids`依据，无需同时声称读过旧原文。来源指针、构造例ID及发现结果不授旧源引用。Host仍检查本任务成功全页回执；结果另记`application_manifest_sha256`及原Job digest，无需模型自行声明新的知识身份。新增应用知识没有扩大下单、管理命令、预算或频率权限。

新任务同时冻结`decision_protocol=ict_decision_draft_v2`、`context_delivery=scoped_context_v1`与`mode=curated_decision_research_only`。纯传输任务仍为engineering_only，runner拒绝直接启动。新runner候选超时至多120秒且受更早expiry限制；只启用manifest、资源分页、发现、教学分页与事实分页5个工具，无图像回退或委派。

Host从原Frozen Job及原审计重新验证必读与引用，不信模型响应自报的已读ID。成功回执先持久化，再安装watch和应用本地命令；写入中断后按原交付时间恢复，不重跑模型、不重标cutoff。已有保护推进独立于模型。

选择新协议的只读观察示例（不调用模型）：

```powershell
.venv/Scripts/python.exe -B -m pa_agent.ict_bot.service --windows ict_bot/examples/forward_windows.json --knowledge-delivery curated_knowledge_research_v1 --evidence-transport direct_mcp_batches_v1 --once
```

真实调用另需显式--run-model、ICT专属隔离home及已批准--batch-plan。当前批次/状态目录/源码/知识身份与原任务必须一致，runs固定，真正spawn前重新核对最早期限；原任务仅一次启动。旧协议不新增真实调用。参见[批次与预检](RESEARCH_BATCH_AND_PREFLIGHT.md)。

本地Paper前工程准备已完成；目标模型知识应用、实际调用/延迟/token、连续管理及交易表现仍未由当前前向验收，不能由本地替身通过推导。具体状态只维护在[总计划](../IMPLEMENTATION_PLAN.md)。

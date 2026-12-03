# 当前知识到ICT决策的交接

2026-11-01。对应前向前第6步的本地工程链。新版为显式`ict_decision_draft_v2`，旧Draft/任务不迁移；当前仍`runtime_ready=false`，没有交易所下单权限。

## 决策表达

保留背景、主要/竞争路径、等待条件、失效与上下文观点；新增`handoff`：交易尺度，目标/位置/结构锚点，逐项论点引用，未满足条件，信息缺口，风险，管理理由，下一观察及复查期限。只填当前有依据的部分，不要求16场景并列填表。

锚点使用原fact ID与OHLC字段，Host解析原价和known_at；区间用边界锚点并解释关系。用途及结构意义属于LLM，Host不据此认证DOL/POI/CSD/SMT。缺失锚点可留空并说明缺口，不由代码补选重要高低点。

逐项论点引用必须位于Draft聚合引用内；源单元、概念、UK、经验、案例、主张只接受本任务全页成功回执。非abstain至少有一项关键论点同时关联事实与已读教学。合法引用只证明来源范围，不证明论点正确；不逐词审查专业结论、不建立机械评分。

## 执行与连续观点

新旧ICT决策共用`decision._materialize_decision`，仍只有一个本地订单/watch/管理物化器。新入场同时核模型已读的冻结状态与提交时当前状态；管理先匹配冻结计划/revision，再核当前状态。调用方未提供当前状态不能提出入场或管理，不把未知当空仓。

原Draft不改价、不补结构SL或胜率。v2结果另存原`source_cutoff_ms`、实际交付时间、任务digest及解析锚点；下次观点保留原时点，不重标为事实。`review_by_ms`目前完成未来时点检查；调度落实及上界、触区重臂、状态事件和分预算属于第7步，尚未验收。

## 显式运行接入

`study.load_curated_knowledge`固定加载0.6.1、support、原catalog、对象审计及双语词项。`inspect_input`用新知识身份冻结事实和观察scope。Host显式选择`curated_knowledge_research_v1`才走新链；原默认和旧冻结行为保留。

新任务同时冻结`decision_protocol=ict_decision_draft_v2`、`context_delivery=scoped_context_v1`与`mode=curated_decision_research_only`。纯传输任务仍为engineering_only，runner拒绝直接启动。新runner候选超时至多120秒且受更早expiry限制；只启用manifest、资源分页、发现、教学分页与事实分页5个工具，无图像回退或委派。

Host从原Frozen Job及原审计重新验证必读与引用，不信模型响应自报的已读ID。成功回执先持久化，再安装watch和应用本地命令；写入中断后按原交付时间恢复，不重跑模型、不重标cutoff。已有保护推进独立于模型。

选择新协议的只读观察示例（不调用模型）：

```powershell
.venv/Scripts/python.exe -B -m pa_agent.ict_bot.service --windows ict_bot/examples/public_windows.json --knowledge-delivery curated_knowledge_research_v1 --evidence-transport direct_mcp_batches_v1 --once
```

上述是接口说明，本轮未运行公共采集或账户。真实模型仍需另行显式`--run-model`和隔离home；本阶段没有启动。必要工程检查、低频管理、市场/费用和前向准备尚未整体完成，不以本地替身通过证明性能或交易效果。

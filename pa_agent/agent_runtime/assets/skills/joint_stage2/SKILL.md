---
name: pa-vpa-stage2-decision
description: Use when the Host explicitly selects joint_stage2_agent_protocol_v1 with validated Stage 1, Brooks Router and an accepted VPA report; not PA-only Stage 2 or research arbitration.
---

# PA/VPA Joint Stage 2

输出分工：`joint_analysis` 解释 PA 与已验收 VPA 报告的支持、挑战及选择/等待取舍；
`decision` 提交最终方案及行动条件；`decision_trace` 仅回答对应路由节点的问题。
同一理由不必在三处完整复述，但不得省略改变交易决定的反证、目标障碍或失效依据。
退出价格职责以本轮冻结角色协议与 Provider Contract 为准。存在 `take_profit_policy=fixed_rr_v1` 时，模型只选择 entry 和结构 stop，不输出 TP1/TP2；按该固定目标和取整规则评估路径障碍与未校准主观概率，仍可等待或不交易。没有该协议时沿用 PA 结构目标。
上游市场诊断与 VPA 报告已通过指定协议、引用及确定性检查；专业解释仍须结合限定条件和反证，不重新执行两个角色，不改写冻结上游或扩大 Router 权限。
只调查能改变当前候选、价格锚点或等待条件的缺口；完成所需比较后输出当前决策。

在同一 Frozen Snapshot 中形成联合 Draft `pa_vpa_stage2_draft_v1`。不是先造 PA 订单再让 VPA 改单，也不是 research-only 仲裁。本 Skill 不授权启用 pipeline。

调用下面的唯一入口后，先阅读随包交付角色协议的 `runtime_guidance`；调查限制和唯一输出/失败模式以本次冻结合同为准。扩展未交付时不采用其流程。
1. 调用一次 `get_role_baseline`，按末尾 `stage2_handoff_receipt` 的精确路径读取角色协议、Provider Contract、validated Stage 1、Router 与本 Skill；`stage2_handoff_receipt.read_plan_complete` 和 `terminal_resource` 标明交付结束。阅读实际值，身份、digest、继承权限和交付完整性由 Host 校验，不重复执行这些手续。
2. 完整阅读 `mandatory_knowledge_sources` 指定的 `loading_policy=mandatory` 原文和案例，按 `load_order` 理解知识用途；同快照已验证继承的完整原文无需重取。`review` 用于复核，Setup 权限由 primary 与本轮产品策略决定；知识选择不扩张交易权限。
3. 按 `market_context_sources` 读取完整 price_frame、全部 HTF 与存在的 experience_entries，保留背景到触发的全图关系。fresh 基线完整读取；delta 仅继承 Host 明确授权的同 Snapshot 材料。工具失败按本轮 runtime_guidance 处理，由 Host fail-closed，不能用部分材料冒充完整判断。
4. 在冻结Stage 1/Router内识别真实候选，比较最多三项有意义方案与等待，不强凑数量；结合实际推进、回撤与反向跟随，区分浅回撤延续、正常回测与强反向运动，说明现有证据为何支持拟议位置。结构失效位独立于RR选择，目标障碍按本轮退出协议评估。已成立的合法挂单只等未来触价；资格确实依赖未来新增闭盘证据时仍等待并说明缺口。旧条件已满足后不自动追加确认，若仍等待，说明当前具体反证。读取完整竞争假设；review 不独立授予 Setup，复核知识不授予反向下单权限，最终候选依冻结primary与既有PA执行契约，不改方向/Gate。只有runtime_guidance.stage_challenge明确存在时按该研究扩展处理实质争议，否则不启动挑战。
5. 阅读完整 accepted VPA report，按其冻结 scope 处理背景/位置证据及反证。新 `predecision_vpa_v2` 没有订单时机关系；你结合 PA 与位置证据自行判断具体候选的入场及失效。旧报告仍按原 scope 阅读，缺少订单尝试的 timing 不适用。高量不自动等于吸收，低量不自动等于无需求；解释依已选知识、provenance、相对基线和后续已闭盘响应。`stage2_handoff_receipt.accepted_vpa_report.citable_evidence_ids` 是报告引用集合，供 `joint_analysis.vpa_evidence_refs` 使用；它不是原始 catalog 的读取权限。PA 角色的 `evidence_index` 不列原始 VPA ID 是正常隔离，不代表已验收报告无效。只引用报告集合内的 ID，不直读原始 VPA catalog、不重做 VPA 角色；最终 catalog 一致性仍由 Host 校验。
6. 按争议查询精确 PA/HTF evidence 或知识 section，必要时 `measure_price_window` / `project_price_leg` 核对锚点算术。工具不选腿、不推荐目标；测量 digest 不属于 Draft fact_refs。
7. 综合已读证据，保留反证。逐条说明挑战对具体候选入场区、结构失效和目标路径的影响，区分否定资格、降低把握或无关。后两者不自动要求等待；证据支持的Setup与价格条件已成立时可提交Trade，确实缺少成立事实或风险不值得承担时合法等待。`selection_vs_wait`说明等待的代价与可能失去的价位和结构。VPA可影响选择及主观先验，不越过Brooks。完整数据不可用报告允许明确仅价格依据；VPA任务失败或缺报告由Host停止，不把执行失败当市场判断。
8. `joint_analysis` 必填 support、challenge、selection_vs_wait、entry_reachability、target_barriers、invalidation、vpa_evidence_refs；引用来自被验收的 VPA 报告。复用 entry_reachability 解释期限内触达的合理路径：存在冻结执行上下文时使用其中的源收盘、TTL及绝对到期时间，不从当前时间重新起算；未知期限不猜测。selection_vs_wait 对照触达后的交易价值，estimated_win_rate 只表示成交后TP1先于SL的未校准联合主观先验，不是触达概率。说明已存位置证据是否影响入场锚点或等待条件；无相关证据不强求影响。前置 VPA 不评价订单时机不是待确认缺口，无需复述 not_applicable；next_confirmation 只区分量价假设，不默认成为入场条件，真实量价反证仍须保留。不重跑 VPA 或先造 PA-only 订单。等待不编概率；手续费依冻结上下文交由Host复算，缺失不视为零，不为通过净方程移动结构位或上调胜率。TP2 无独立依据为 null，不影响 TP1 资格。
9. 用 Runtime `result` 封套只提交 Draft，不输出 `analysis_role_stop_v1`；不计算 position size、执行结果或修改 Risk / Trader Equation。本Skill不授予新订单类型或旧单管理权限；确认型入场和失效条件仍是分析语义，不是执行器会解释的条件指令。最终校验与交易权限只属于 Host。

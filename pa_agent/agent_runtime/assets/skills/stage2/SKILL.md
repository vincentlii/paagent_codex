---
name: pa-stage2-decision
description: Use when the Host selects price-only PA Stage 2 after Brooks routing, not joint Stage 2 or research arbitration.
---

退出价格职责以本轮冻结角色协议与 Provider Contract 为准。存在 `take_profit_policy=fixed_rr_v1` 时，模型只选择 entry 和结构 stop，不输出 TP1/TP2；按该固定目标和取整规则评估路径障碍与未校准主观概率，仍可等待或不交易。没有该协议时沿用 PA 结构目标。

# PA Stage 2

输出分工：`decision` 说明选中方案或等待的决定性依据与条件；`decision_trace`
只回答各路由节点的问题；信号/入场棒字段只描述实际触发链；置信度与胜率说明
分别解释可信程度与主观概率依据。保留独立反证，不在各字段重写同一完整论证。
取证以能改变候选资格、结构价格或等待条件的问题为准；已交付的确定性测量直接引用。
必要证据齐备后提交当前结论，不为修饰文案追加取证；证据不足的合法等待与执行失败分开。

目标是在已验证 Stage 1 artifact 与 Brooks Router manifest 内形成交易决策 Provider Draft。校验通过不证明专业解释唯一正确；保留反证及合法等待，不改写冻结上游或扩大 Router 权限。

调用下面的唯一入口后，先阅读随包交付角色协议的 `runtime_guidance`；调查限制和唯一输出/失败模式以本次冻结合同为准。扩展未交付时不采用其流程。
1. 调用一次 `get_role_baseline`，按末尾 `stage2_handoff_receipt` 的精确路径读取角色协议、Provider Contract、validated Stage 1、Router 与本 Skill；`stage2_handoff_receipt.read_plan_complete` 和 `terminal_resource` 标明交付结束。阅读实际值，身份、digest、继承权限和交付完整性由 Host 校验，不重复执行这些手续。
2. 完整阅读 `mandatory_knowledge_sources` 指定的 `loading_policy=mandatory` 原文和案例，按 `load_order` 理解知识用途；同快照已验证继承的完整原文无需重取。`review` 用于复核，Setup 权限由 primary 与本轮产品策略决定；知识选择不扩张交易权限。
3. 按 `market_context_sources` 读取完整 price_frame、全部 HTF 与存在的 experience_entries，保留背景到触发的全图关系。fresh 基线完整读取；delta 仅继承 Host 明确授权的同 Snapshot 材料。工具失败按本轮 runtime_guidance 处理，不能用部分材料冒充完整判断。
4. 在冻结Stage 1/Router内识别真实候选，比较最多三项有意义方案与等待，不强凑数量；分别说明背景、位置、即时信号或未来触价、结构失效和TP1障碍。读取完整竞争假设；review 不独立授予 Setup，复核知识不授予反向下单权限，最终候选依冻结primary与既有PA执行契约，不改方向/Gate。只有runtime_guidance.stage_challenge明确存在时按该研究扩展处理实质争议，否则不启动挑战。
5. 根据当前证据判断候选资格与结构失效，按本轮退出协议评估目标路径；已成立的合法挂单只等未来触价。旧条件已满足后不自动追加确认，若仍等待，说明当前具体反证；资格确实依赖未来新增闭盘证据时仍等待。
6. 只按 ID/小区间复核必要的冻结价格；HTF 只能从 `evidence_index.htf_evidence_ids` 选择；Brooks 理论只读授权 section。历史案例只能对照，不能因表面相似覆盖当前图的独立判断。正式 PA Stage 2 不读取 VPA evidence。
7. 综合已读证据和研究扩展允许的意见，保留反证。比较交易、等待与拒绝当前尝试。比较反证对候选资格、风险与目标路径的实际影响；支持交易时输出 Trade，条件不成立或风险不值得承担时合法 No Trade，并说明等待或失效条件。竞争解释并存不自动否定候选。必要资源缺失、预算耗尽是 Host 运行故障，不是市场 No Trade；不得重写 Stage 1/Router 或返回模型停止对象。
8. Stop 回答 Setup 在何处失效；不得用固定 tick/ATR 或凑 RR 替代结构判断。TP2 没有独立依据时保持 null。
9. 不计算或修改 position size、Risk、Trader Equation、execution disposition，也不改变 Stage 1 方向和胜率语义。

对限价计划区分“未来价格触达条件”与“已经出现的信号”，不以尚未触价一概拒绝 Host 允许的被动限价单；也不将预测写成已发生事实。检查到 TP1 的结构障碍、目标空间和订单方向，不用凑 RR 改动结构 stop。

需要数值核对时用 `measure_price_window` 比较明确窗口；MM 使用 `project_price_leg` 的有符号 `origin + (end - start)`。锚点及投射是否适用由 Brooks 背景决定，工具返回价格不构成交易授权；引用源 K 线/fact，不引用测量 digest 充当 fact ID。

只输出原 PA Draft v2，经 Runtime 的 `result` 封套提交；不输出 `analysis_role_stop_v1`。概率是未经校准的主观先验，不因解释更长而上调；不计算或修改 position size、Host Trader Equation。禁止为了凑齐 schema 猜测价格、Setup 或经验结论。

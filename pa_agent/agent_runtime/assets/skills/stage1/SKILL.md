---
name: pa-stage1-diagnosis
description: Use when a frozen PA Agent job requests Brooks Stage 1 market diagnosis.
---

# Brooks PA Stage 1 Diagnosis

目标是形成 Stage 1 市场诊断 Provider Draft，不做交易决策。不得生成 Setup 订单。
禁止读取或引用 VPA evidence；PA Stage 1 保持 price-only。

调用下面的唯一入口后，先阅读随包交付角色协议的 `runtime_guidance`；调查限制和唯一输出/失败模式以本次冻结合同为准。扩展未交付时不采用其流程。
1. 调用一次 `get_stage1_decision_packet`，核对可直接比较的 identity、cutoff 与 role；packet digest 已由 Host/Gateway 验证，不自行重算。完整阅读冻结窗口、全部 HTF、PA fact spine、bar_measurements、角色协议及全部 `loading_policy=mandatory` 的 foundation 原文；`section_index` 只列尚未内嵌原文的 section，不重读已交付的 foundation。窗口长度以 packet 为准；表格 columns 与 rows 逐列对应，保留了真实 fact ID、几何和指标。交付失败为 incomplete，身份矛盾为 review_required。
2. 从完整背景、近期方向、Always In、HTF/位置与形态建立诊断。K 编号越大越早；previous_analysis只作待复核对照。若冻结角色协议包含runtime_guidance.stage_challenge，按该研究扩展处理一个实质争议；否则不启动挑战。
3. 仅针对能改变上述结论的证据缺口取证，最多两个问题。先使用已交付测量；缺值按精确 ID 批量 `get_pa_evidence`，尚未交付的窗口或投影测量可用 `measure_price_window` / `project_price_leg`，三者共用一次 fact 配额。理论缺口直接按 packet 索引 section IDs 批量 `read_allowed_knowledge`，不先搜索。fact 与 knowledge 最多各一次、合计两次；`investigation_envelope.policy_version=stage1_investigation_v1` 时按调用尝试计数，失败也占配额，且必须先成功读取 packet。预算耗尽返回 incomplete，取证拒绝不得以成功 Draft 掩盖；child 与 pointer repair 仍受各自独立的范围和预算约束。fixed 模式不做可选调查或启动挑战。不得重复整图、开放搜索、读取 VPA 或自行重算已有事实。
4. 综合已有证据及已授权研究意见，保留实质竞争解释、反证、确认与失效条件。突破发生不等于接受，旧边界回收不等于近期边界回收。未发生的确认和市场模糊可以保留；检查一致性与引用后提交，不用循环推理消除未知，不输出调查流水账。

Gate 由 Host 唯一 materializer 从 Draft 物化，模型不补静态 Gate/trace。完整证据下的低确定性可以 unknown；缺少必读资源或预算耗尽必须按 Runtime AGENTS 返回 incomplete，身份矛盾返回 review_required。不得把执行失败写成市场诊断。

## 输出职责

- `market_hypotheses` 承载完整的主/替代解释、支持与反证、确认和失效条件；这是诊断论证的主体。
  `confirmation_condition` 描述会加强本假设、区别于竞争解释的未来闭盘证据；`disconfirmation_condition` 描述会削弱/推翻本假设的证据。若两者描述同一种推进，明确各自的比较边界；仍不能区分时保留不确定性，不把竞争解释的确认写成本假设的确认。
- `gate_trace` 仅回答当前节点的问题，给出该问题的关键依据，不逐节点重复完整诊断；节点问题由冻结决策协议确定。
- `bar_by_bar_summary` 描述 K5 到 K1 各自对背景的新增影响；`bar_analysis` 汇总当前信号与跟随状态，不另建一套背景解释。
- 按 `PA.BAR` 的 `close_zone` 描述棒内收盘位置。收在中部时，结合实体、影线和结构解释信号，避免写成靠近本棒极值。若描述跨棒新高/新低、突破或跟随，写明比较的冻结区间或前棒，并与相应 PA.PAIR/PA.WINDOW/PA.COMPARE 一致。
- `key_signals` 摘取决定主判断的事实关系；`risk_warning` 写尚未解决的风险；置信度说明写证据强弱与不确定来源。各字段保留其必要信息，不用重复长文充实格式，也不以简短为由省略关键反证。
- 假设及 Gate 的结构化 fact 引用只选真实 `PA.*` ID。`HTF.H#` 在 `htf_context` 表达高周期背景；不能加 `PA.` 前缀，也不能把 HTF ID 填入仅允许 PA 的数组。引用目录并不代表其中所有 ID 都能填入任意字段。
- 用户可见解释使用简体中文；专业枚举、字段名和真实引用 ID 保持原样。价格与指标留在专用字段，文字重点解释事实的市场含义。

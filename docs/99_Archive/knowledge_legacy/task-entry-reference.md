---
status: archived
---

# 专项任务入口与历史契约索引

本页由2026-11-06根AGENTS迁入，按改动类型读取适用项。路径一律相对仓库根。
历史验证与发布状态只证明对应版本；当前集成候选先读ADR-0029和阶段基线。
以下保留迁入时的具体约束，避免浓缩丢失故障恢复边界。


- 独立Zeussy ICT bot文档/实现先读 `ict_bot/AGENTS.md`、`ict_bot/IMPLEMENTATION_PLAN.md` 和 `ict_bot/DOCUMENTATION.md`；本对话该独立bot采用ICT专业＋软件工程审阅。下方PA+ICT辅助研究是另一范围，不能据其旧提案状态否定独立本地Paper链，也不能据独立bot扩大PA/VPA权限。

- 修改维护退出或空HTF恢复前读 `docs/quality/engineering_handoff_release_20261026.md`：新None入口在冻结前统一为{}，旧损坏hash不重写；SIGTERM只停止新入场，Worker持续持锁管理已提交计划至新鲜完整对账且空仓空单才退出，正常TTL/partial/显式禁入仍有效。systemd无强制停止超时，维护须先暂停并排空，不直接停服留下可成交但无管理的挂单；硬件断电/强杀不在保证内。实际发布与模型/收益证据分别报告。

- 修改新Demo任务TTL/费率/佣金后资格前读 `docs/architecture/ADR-0028-frozen-trade-execution-context.md` 与 `docs/quality/trader_entry_execution_acceptance_20261025.md`：`trade_execution_context_v1`仅Stage 2读取，Host任务/cohort绑定、canonical市场hash不变；唯一materializer保留原候选/结构SL/p及毛方程，既有execution_disposition另算佣金后资格，未知费用不补零，滑点/资金费未覆盖。旧无marker任务/订单不升级，费率失效或上升只拒新不撤旧、不影响已有保护；本地验收不等于发布或收益改善。

- 评估或实现 ICT 辅助前读 `docs/quality/pa_ict_auxiliary_feasibility_20261012.md`：该 PA+ICT 辅助方案当前只有研究提案，没有该辅助 pipeline/角色或发布授权。PA 与唯一 Router 保持主干；ICT 主要重解释已有价格证据，不当作独立量价确认。FVG/摆动身份须保留可知时间，OHLC 不证明机构扫单；现有 VPA 实验身份不得复用于 ICT。

- 排查新自然运行的支撑位 repair 或 `trade` 无 Paper 挂单前读 `docs/quality/v1_runtime_failure_paper_audit_20261012.md`：canonical 排序下标须映回原 Draft；授权数组项删除及 survivor 编辑按原索引权限匹配，不投影成重复项。用户已授权 ADR-0012 的历史冲突隔离：跨账户无潜在活跃依赖才审计隔离旧 OHLC，accepted 版本排除隔离 reason，延迟新订单不得回放隔离棒；不加价格容差、不改历史结果。修复 `227e197` 已发布 VPS；自然轮询隔离旧冲突通过，完整新模型链待观察。含隔离审计的现库禁止直接回退旧 Paper reader。

- 修改教材示例、PA/Joint Prompt 契约或 Stage 1 调查限制前读 `docs/quality/knowledge_prompt_investigation_20261012.md`：时间、tick 和价格参照必须注明适用范围，章节 ID 与案例保持完整；Provider Draft 不要求 canonical-only 字段，显式 Joint 使用自身角色与未校准先验。新冻结 `stage1_investigation_v1` 先成功读取完整 Packet，再允许最多一次事实、一次知识调查，所有尝试计数；Gateway 与 Worker 共同校验，旧 Frozen Job 不迁移。报告分别记录本地验收与固定提交 VPS 发布；Runtime 资产更新前须确认 Host 和 Worker 队列清空且无恢复阻塞，不跨版本续接旧会话。发布不证明模型质量提高。

- 排查 Provider 定向修复或 VPA 冻结身份停止前读 `docs/quality/v1_contract_failure_repair_20261011.md`：canonical required 路径必须保留父级与数组下标；只在 Provider Schema 已允许完整目标且原 Draft 确实缺少容器时授权该缺失容器，不能扩大到 null、错误类型或 canonical-only 字段。PA 价格 hash 与 VPA OHLCV/来源 hash 不直接比较；新 Job 由既有完整 catalog 校验绑定同一 frame，并在模型投影中明确作用域。旧 Job、原 catalog、历史失败和交易规则不改写。

- V1 大量运行失败排障先读 `docs/quality/v1_failure_root_cause_audit_20261010.md`：三品种 CLI/MCP 的线程也计入 TasksMax；callback completed 不等于分析成功。只传递已有 canonical 错误和可信 Worker 原因，不保存原始 stderr/认证细节，不改历史回执、不开启 incomplete 自动重跑。容量修复与自然三品种验收分别报告。

- 修改交易总览或交易统计前读 `docs/quality/trader_dashboard_20261010.md`：Dashboard 只读 Host JSON，不读数据库、不调用模型。唯一任务、模型意图、Paper 处置与入场分别计数；正式联合账户及 v3 收益隔离，未知与不确定不计零。复盘只复述 canonical 内容，订单推进落后时参考浮盈亏保持未知。本地实现与验收不等于 VPS 已发布。

- 修改 V1 会话保留、黄金背景、品种/并发/倾向控制前读 `docs/quality/v1_operations_upgrade_20261010.md`：默认仍为单黄金/并发 1，只有白名单品种可选；新增默认 Profile 字段不得改变旧指纹。停用品种的正式 Paper 活跃订单仍须观察，清理只在 Worker idle 删除超过 14 天的专属会话；不删除 auth、原始记录或恢复任务，不添加位置距离 Gate。本地验收不等于 VPS 已发布。

- V1 Headless、Fast 控制或发布排障先读 `docs/quality/v1_health_audit_20261009.md` 和 `docs/knowledge/current-status.md` 最新条目：全量 A 单 Agent 联合链已获有界 VPS Paper 授权，但历史快速失败尚不能归因 Fast。失败必须保留可信 Worker 分类、实际延迟和未知用量；运行服务停止后才能覆盖安装包，Linux CLI 私有进程组必须清理。下方阶段报告的“未部署／no-go”属于当时证据，不撤销本次有限 Paper 授权。

- 修改或验收联合 Stage 2 分层知识研究前读 `docs/quality/layered_stage2_knowledge_research_20261008.md`：它只属于预注册的 `knowledge_delivery` 研究对照；正式 Codex、Direct、旧 Frozen Job 仍全量必读，离线字节投影不得冒充模型提速或质量非劣。

- Codex 单 Agent 联合分析本地发布或 Stage 9—11 工作先读 `docs/quality/codex_joint_local_release_audit_20261008.md`，尤其是末尾的补充验收。冻结任务持久化、已开始结果对账及一次真实 `gpt-6-luna/xhigh` 联合链已在本地验证；性能目标未过，质量只含单次观察，Linux/VPS 恢复和持续 Paper 仍未验收。本地通过测试不等于上线许可。

- 子 Agent 修复与复验先读 `docs/quality/subagent_complementary_repair_20260928.md`、`docs/quality/subagent_complementary_pilot_20260928.md`，再读下方旧 pilot 报告：精确资源契约、单次启动、批量交付、续接用量增量、引用绑定分类和提前互补分工已离线修复。新真实 cohort 因隔离 CLI 限流完整链 0/4；历史负面结果与 missing 不改写，不宣称提速或生产可用。

- 真实 Stage 内子 Agent 验收与后续提效先读 `docs/quality/stage1_subagent_market_pilot_20260928.md`：旧同快照 Stage 1 四份 Draft 对照平均 B 比 A 慢 17.9%，只有一次成功收集 child；整链 3 完整/1 缺失。B2 参数拒绝与中断均保留，禁止重跑洗掉。旧 pilot 暴露的 HTF resource 字段、PA resume usage 重计、正常 VPA auto-binding 指标漂移已按上方新报告修复；旧报告是历史证据，不是当前未修复清单。保持完整知识与交易校验；新 cohort 未证明性能达标或 VPS 可用。

- 当前真实运行排障先读 `docs/quality/runtime_chain_audit_20260914.md`：阶段 8 尚未通过完整模型链路验收，先贯通再进入阶段 9。短初始 Prompt 不等于低总 token；复用旧 Draft 的分段诊断不等于 fresh 完整运行。完整价格几何/事实 ID、修复反馈均必须无损交付。

- 真实 Codex 实验或 MCP/Schema 适配前读 `docs/quality/phase7_luna_pilot_20260913.md`：真实 SDK 必须发布只读 annotations；受控权限/预算拒绝用 ToolError，未知异常不得泄露。输出 generation projection 不能替代本地原始 Schema。旧过期 Job 不改 expiry；新代码复核重新登记，失败结果保留。

- 修改性能指标或 Prompt 渲染前读 `docs/quality/phase8_metrics_acceptance.md`。使用版本化 actual/estimated/unknown 指标与 coverage；旧零值不能证明实际用量。Codex 跳过 Direct 渲染但完整 mandatory 资源仍须读取；未知成本不估作免费，重叠耗时不得相加。

- 修改盲评、研究 assignment 或调查增量实验前读 `docs/quality/phase7_research_acceptance.md`。阶段 7 本地 Host adapter、fixed/agentic 权限、完整冻结资源与 Paper 绑定已实现；真实研究尚未完成，不得宣称交易效果或上线验收。旧阶段 7 实验的 `gpt-5.6-luna/max` 是历史身份；新单 Agent 候选固定 `gpt-6-luna/xhigh` 并须新 cohort，默认只预检，真实调用须显式执行；不得把历史回放倒填成前向 Paper，失败/缺失不得以重跑洗掉。

- 修改持久化、Paper 或 Headless 执行前读 `docs/quality/phase6_delivery_paper_acceptance.md`：新 pipeline 必须有 Host 持久交付时间与固定下一收盘 expiry；Paper 激活不得倒填，柱内/缺失窗口不确定不能计零。v3 与旧账本分层，TP2 不进入新版执行；回退不能让旧 Broker 接管 v3 活跃订单。

- 修改联合编排、重试、历史或停止状态前读 `docs/quality/phase5_joint_pipeline_acceptance.md`。显式 `analysis_pipeline_v1:pa_vpa_joint` 已在原 two_stage 内接入 VPA 前置与联合 Stage 2；默认未开启、未部署。下文 off/shadow/研究 Joint 限制继续适用于旧协议，不能用于删除新版已授权链路。新版仍只有一个物化器；停止不生成订单；联合历史不得伪装为 Stage 1 的 price-only 依据；availability 回退须保留整条指定 pipeline。

- 修改 Runtime、Skills、MCP、Worker 或联合编排前读 `docs/quality/phase4_runtime_acceptance.md`：联合 Stage 2 是 stage2 的显式 Skill 变体，不是研究仲裁；result 封套不替代唯一物化器；预算停止不得转成 No Trade 或 availability fallback；测量 digest 不是 catalog fact ID。真实 SDK/CLI/Linux 验证尚未完成，不得声称联合链路已启用。

- 修改 PA/VPA 知识与召回前读 `docs/quality/phase3_knowledge_acceptance.md`：原文 knowledge 锚点禁止重新编号；案例和反证不得摘要替代；理论/产品禁令/Host Draft 协议分层，章节及别名必须随 Frozen Job 冻结。
- 修改 Codex Stage 内子 Agent 或实验条件前读 `docs/quality/stage_subagent_research_plan.md`。当前仅新冻结 `host_stage_challenge_v1` 可在显式 research Worker 中执行：Host 独立子进程、同 Job 有限只读取证、父子预算/审计分离，子角色不得获得父端点或替父产 Draft。原生 CLI 机制已否决，旧原生非 off Job 拒绝。2026-09-27 本地真实合成父子传输通过；市场质量/性能 A/A/B/B、Linux/VPS 与生产晋级尚未验收。保持 Direct、父 mandatory 和原交易主链；不能把合成39.5秒当行情提速证据。

- 本轮联合分析升级必须先读 `docs/quality/joint_agent_implementation_plan.md`；其中明确区分新模式目标与尚未改变的旧运行协议，未接入验收不得宣称已实现。
- 修改闭盘数据、经验或实验回放前必须读 `docs/architecture/ADR-0026-causal-snapshot-and-experience.md`：过期的未确认响应不能重标闭盘；Stage 2 经验必须有冻结池、同源身份和已知时间。

- 上线前最终实施范围、三角色审计证据与未验证边界见 `docs/quality/pre_release_final_audit_20260813.md`。

- 回应与生成文件优先使用中文；代码、API、错误信息、产品名保留英文。
- 修改、调试、优化、审查或部署本项目前，必须读取并遵循 `.agents/skills/paagent-change-guardrails/SKILL.md`。
- 非琐碎任务开始时先读取 `docs/knowledge/README.md`，再按任务读取相关主题笔记及其权威来源；若任务改变架构、能力状态、验证范围、可复用根因、排障路径或弃用状态，完成前必须同步知识库。知识摘要不能替代本次涉及的源码、测试、`CONTEXT.md`、ADR 或质量契约。
- 进行任何 Codex Backend、Dashboard、Runtime rules、Skills 或部署工作前，必须阅读 [Codex Analysis North Star](codex-analysis-north-star.md)，并以其中的长期 authority、Frozen Snapshot 与证据边界为准。
- Codex Frozen Job v4 的首次 Prompt 只能携带身份、角色与 Evidence 索引；完整角色 Context、HTF、上游 Artifact、经验、Measurements、K 线和知识必须作为 digest-bound 资源经只读 MCP 读取，不得重新拼回单次大 Prompt。首版必须先满足 semantic parity：Stage 1/2 完整读取 price-only frame、全部 HTF、PromptAssembler 阶段协议及 PA/Router 选择的 mandatory 知识切片后，才可按需调查争议 Evidence；未经过 matched replay/盲评证明非劣的模块不得为压缩 Token 而省略、摘要或截断。
- 修改 PA / Wyckoff VPA 融合链路或运行时前，先阅读 `CONTEXT.md`、`docs/wyckoff_vpa_integration.md` 与 `docs/architecture/ADR-0001` 至 `ADR-0024`。
- PA provider 使用 Draft v2：模型输出市场假设、证据引用、交易候选与意图；`pa_provider_contracts.py` 唯一负责物化静态 trace 元数据、Gate、Stage 1 冻结字段、Trader Equation 与 terminal。不得另建平行 materializer，重试保护必须比较 Draft 与 Draft。
- 每个实现 Phase 必须按 `docs/quality/acceptance.md` 完成测试、临时文件清理和独立提交；机器阈值以 `config/quality_contract.toml` 为准。
- VPA 必须保持开关化：以 `resolve_vpa_mode(...) == "off"` 为准，VPA prompt、测量块及历史 `vpa_*` / `wyckoff_*` 字段不得进入原 PA 链路。
- 程序只拥有可确定、可复算、无歧义的事实测量、Schema、引用范围、订单数学和执行安全；趋势、周期、Setup、位置、信号质量及 Wyckoff 解释属于 LLM。
- PA 到 VPA/Joint 的唯一交接入口是 `compile_pa_handoff(...)`；它只复制已验证 PA 语义并生成订单数学、身份及 PA 已引用窗口的数值位置，不得补 Setup、位置标签或交易结论。合法限价单/市价单不得因可选 `entry_rule` 为空而丢失 candidate；TP2 是可选研究扩展，无独立结构依据时必须保持 null，且不得影响 TP1 执行资格。
- `stage1_normalizer.py`、`stage2_normalizer.py` 与 `trace_normalize.py` 只能做字段白名单、容器复制和无语义记号规范化，不得补结论、改价或创造节点。唯一的审计元数据例外是：当 `reason` 明确引用快照内 K 线时，程序可将已有 `bar_range` 扩展为覆盖这些引用的最小包络；不得据此新增事实、修正引用、补全缺失范围或改变任何市场结论。
- Brooks Router 只读取已验证的 Stage 1 枚举与 pattern keys，不得从自由文本或程序指标推断策略。
- 旧 `vpa_mode` 正式链路只有 `off` 与 `shadow`：两者正式结果均为 price-only PA Stage 2；Shadow VPA 失败只记 warning。新版显式 `analysis_pipeline_v1:pa_vpa_joint` 是另一条 opt-in 链路：Stage 1→Validator→Router→独立 VPA→联合 Stage 2→Validator/Risk；不得用旧模式禁令删除它，也不得静默把它切成 Shadow。
- 普通 PA Stage 1/Stage 2 必须保持 price-only；VPA 只经独立 Evidence Analyst 进入。旧 Joint Decision Arbiter 仅存在于隔离的 A/A/B/B 研究 B 臂，只输出有界 `decision_patch`，不得复制完整 Stage 2、订单价格、胜率、PA trace 或预测；它不是新版联合 Stage 2。
- 生产不得采用旧 Joint Arbiter 或 `soft` 决策。旧配置请求 `soft` 时必须显式记录 requested=`soft`、effective=`shadow`；只有研究 executor 可授权 effective=`soft`。VPA 独立角色和旧 Shadow/研究补丁均不得创建 Setup、翻转方向或修改 PA Stage 2 的 `estimated_win_rate`。新版联合 Stage 2 可在已验证 PA/Router 边界内综合已验收 VPA 报告，独立给出自身未校准主观先验；它不得机械加减 PA-only 先验、让 VPA 单独定义概率或改变上游字段。
- VPA observation 的 `bar_range` 由程序根据 evidence ID 生成。解释字段不得复写 OHLC/volume/RVOL 等数值或声明无明确窗口的新高/新低；基础事实只能引用程序目录。
- VPA 知识模块只教 Background、Location、Effort/Result、序列比较与 acceptance/rejection，不得包含 Joint action enum 或执行补丁语义。窗口 seasonality 只能聚合同一窗口每根棒各自的严格因果精确时槽基线；覆盖不完整时保持 unavailable，不得外推或成为 Gate。
- VPA 解释中明确出现的 `K#` 若能唯一映射到单棒 evidence，程序可写入独立 `auto_bound_evidence_ids` 并进入结构化审计；不得修改模型声明的 `evidence_ids`，也不得把常规自动绑定算作模型 normalization 或独立量价信息。已被窗口 evidence 覆盖时不得重复补，未知或歧义引用仍是 hard error。旧后置协议没有 PA Entry Attempt 时，`entry_timing_relation` 仍由程序收敛为 `insufficient_data`。新显式前置 `predecision_vpa_v2` 不含订单 timing 字段，Host 写 `entry_timing_applicability=not_applicable`，真实量价不足与反证保留；新旧任务不迁移。修改前读 `docs/quality/runtime_reliability_vpa_remediation_20261021.md` 与 ADR-0025 的2026-10-22增补，区分本地实现、模型质量和发布证据。
- 相邻窗口净推进方向与 HTF 点位相对当前 K1.close 的上/下方属于程序事实。程序只校验明确的同向/反向、窗口方向标签和空间词矛盾，不据此命名 leg、磁力位、支撑阻力、Test 或 Absorption。
- VPA `sequence_claim` 倒序是 hard error；证据窗口重叠时只删除该 claim 并记录 normalization + warning，保留 observation 与 PA 正式结果。
- §9.0P 计划型限价只由程序校验 entry 相对 K1.close 的正确一侧；不得因 K1 影线历史触价、推测 tick size 或自由文本而自动判失效、改价或改单。
- `analysis_outcomes` 只保存人工核验的真实执行结果；`counterfactual_outcomes` 只保存闭盘 OHLC 对计划的反事实回放。两者不得混为真实 PnL、胜率或训练标签。Stage 2 模型候选不可由程序改写；订单数学与置信度只写入 `execution_disposition`，执行层必须使用其中的 effective 语义。
- Stage 2 的 stop 由 LLM 根据当前 Setup 的结构失效判断；信号棒、摆动或边界极点只是候选锚点。程序只核对价格几何、真实 tick、风险尺度和执行安全，不用固定跳数、ATR 倍数或区间比例替代结构判断。教材频率只作定性先验，未经同品种、周期、数据源和执行协议校准时不得复制为 `estimated_win_rate`。
- PA/VPA 增量只能用当前离线 `pa_vpa_aabb_v2` 四臂协议估计：模型调用前登记 A1/A2/B1/B2，使用同一冻结输入、四个独立客户端及 ABBA/BAAB 顺序，并同时报告 ITT、per-protocol、A/A 与 B/B 分歧。生产 Shadow 不得自称 A/B；每条 record 的反事实只回放自己的正式订单。挂单柱内触发后同柱触及退出价、同 K 同触止损与目标、无法确定顺序的突破成交必须保留为 unsupported/ambiguous；开盘已成交的订单可在同柱按保守止损优先回放。已影响执行的同 timestamp OHLC 冲突的新价格版本仍拒绝；按 ADR-0012 的 2026-10-12 用户授权，跨账户无潜在活跃依赖时可保留旧价并隔离审计新冲突，独立新棒继续，延迟新单不得回放隔离棒；Paper 未消费价格及 volume/amount 修订按 ADR-0012 保留原值、新值和观察时间，旧冻结结果不得倒灌，原始分析不改写。原始快照滚出窗口时停止推进，不得猜测成交路径。Paper v1/v2 统计必须按 simulation version 分离。
- A/A/B/B 统计以 `market_snapshot_hash` 为独立样本，以 `cohort_id` 隔离 Provider/settings/源码/Prompt 版本；重复臂、重跑和同一行情的跨版本复核不得重复计样，质量门禁不得混合 cohort。
- 持续 A/A/B/B 是独立研究进程，只消费可重放的生产 Shadow record；按 `(pipeline_id, cohort_id, market_snapshot_hash)` 原子租约去重。已完成四臂但 Paper 暂时失败时只重放 artifact 并重试 Paper，不得重新调用模型；Joint 与四个研究账户不得进入生产链路。
- A/A/B/B 收益主结论使用 episode-level ITT：`no_order` / `entry_not_triggered` 计 `0R`，pending/ambiguous 为 censored，缺失 arm 保留在 coverage 并阻止验收；重叠前向窗口先合并 episode。per-protocol 仅为处理交付诊断，不得取代 ITT。
- 自动回放目标周期由 `general.counterfactual_horizon_bars` 配置，但单条记录不得超过 `analysis_bar_count - 1`；分析最少需要 20 根已收盘 K 线。
- 多资产队列只能接收已冻结 Snapshot；同资产必须 FIFO 单飞、全局并发与 pending 数必须有界。每个任务使用独立 client/orchestrator，任务身份必须绑定 source、venue、symbol、timeframe、snapshot 与 cohort，禁止静默丢弃或复用 GUI 的共享 client。
- Linux Headless 入口不得导入 Qt；`PROJECT_ROOT/PROMPT_DIR` 为只读资源，配置、日志、records、audit 与 experience 必须写入 `PA_AGENT_HOME`。只有已落盘的成功分析进入去重历史，Provider/持久化失败按同一 task ID 有界退避重试。
- 同一分析的 Prompt 文本、Provider Contract、decision-tree materialization、validator、retry contract 与审计 digest 必须来自同一个显式 `prompt_dir`；不得重新引入 import-time 路径分裂或以修改全局环境变量掩盖依赖注入。
- Codex 只能作为 `AnalysisRoleBackend` 产生现有 Provider Draft；不得拥有 Snapshot、Brooks Router、materializer、Validator、Risk、Trader Equation、VPA/Joint 权限或持久化。不同 Frozen Snapshot 必须使用独立会话；同一 Snapshot 内仅 PA Stage 1 首稿通过后可受控续接 PA Stage 2。VPA、Joint 与任何 repair 始终使用独立任务，不得进入 PA 会话；Stage 1 经 repair、Snapshot/cutoff/runtime identity 不一致或续接校验失败时，Stage 2 必须基于已验证 artifact 使用全新 PA 任务。
- VPS Codex 使用独立只读运行用户和发布固定的 Runtime AGENTS/Skills；不得直接读取生产数据库、Provider credential、修改源码或写交易状态。Codex availability fallback 必须重跑完整 Direct PA 链，Schema、事实、权限或专业判断失败不得触发 fallback。
- 发布依赖以 `uv.lock` 为准；Windows/Linux CI 必须运行全部 `not live` 测试、wheel 资源 smoke test 与关键静态错误检查。真实 Provider、行情和交易所测试只能显式标记 `live`，不得进入 CI。
- 业务结果信号不得覆盖 Qt 原生 `QThread.finished()`。运行中的线程必须保持强引用；窗口关闭时若仍有线程，只能协作取消并延迟销毁，禁止 `terminate()` 或对运行线程调用 `deleteLater()`。
- 冻结快照分析期间必须暂停网络刷新；生产置信度执行策略只对正式 PA 结果应用一次。研究 B 臂的 PA baseline 与 Joint 判断均发生在该策略之前。
- DeepSeek 原生 OpenAI-compatible 请求使用 `extra_body.thinking.type` 与顶层 `reasoning_effort`；不得混入 Anthropic `output_config.effort` 语义。
- 非瑣碎改动至少回归原 PA、VPA off、生产 Shadow、研究 A/A/B/B、HTF、订单数学及 records/audit 链路；测试后清理临时目录。

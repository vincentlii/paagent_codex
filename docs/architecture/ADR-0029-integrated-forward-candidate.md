# ADR-0029 集成前向候选版

状态为方案已接受，2026-11-10按用户要求收口为[简化方案v1](../../实施指南简化.md)。[当前状态](../knowledge/current-status.md)和[阶段台账](../quality/pa_vpa_v1_implementation.md)跟踪实现与验收。旧候选`d0fe197`的Windows本地证据保留，[二次原文复核](../quality/forward_scope_recheck_20261106.md)、[C1–C6账本](../superpowers/plans/2026-11-06-pa-vpa-completion.md)及[旧候选验收](../quality/forward_candidate_acceptance_20261109.md)分别记录发现、修复和旧交付。用户指定先本地、最后VPS。Linux、现场与真实前向为v1必经阶段。

## 依据与范围

当前42项范围、原实验变量选择、D项后置、报告原章节子问题及V项验收以[简化方案v1](../../实施指南简化.md)为准。旧[实施基线](../superpowers/plans/2026-11-06-pa-vpa-forward-release.md)保留先前范围和阶段历史，来源仍为用户确认、46页完整指南及21页审查报告。

本版采用一次集成改造后固定Demo前向观察。逐变量A/A/B/B、历史大样本和盲评作为本次Demo观察的前置要求予以后置；原研究协议身份和研究结论口径保留。此例外不授权实盘晋级，不证明单项增益。

## 2026-11-10 v1方案收口

v1将“省去对照实验”落实为显式选择并实现变量。新联合任务选`stage2_session_mode=fresh`，`gpt-6-luna`的Stage 1和VPA选high、联合Stage 2选xhigh，repair沿被修角色档位，Fast关闭。理由和验收分别见v1的E02/E03与I05。F2a已在本地贯通Profile、任务/cohort、恢复、冻结Job、CLI与record，见[阶段验收台账](../quality/pa_vpa_v1_implementation.md)。fresh的全部角色都独立启动，Stage 2使用完整已验证artifact与角色基线。PA-only、旧续接语义和旧冻结身份保留。实际供应方支持与运行代价仍需V02。

v1还要求逐角色交付冲突核查、代码级概率门槛守卫、安全失败子类及Worker域名感知出站控制。所有未完成问题必须挂本轮I包、明确D项、保留B边界、历史X事实或本轮V验收。Linux/现场/运行效果不因旧Windows测试通过而关闭。指标未过不得自动豁免，收益和VPA独立贡献不作无证据承诺。

F2b新增显式Profile选择`evidence_transport_policy=stable_forward_evidence_v1`，与任务/cohort、恢复和Job共同冻结。它在MCP传输中先交付完整mandatory知识，将共同snapshot身份在相等核对后置于顶层，保留canonical资源。角色内重复完整交付以回执引用，未完成交付可按原响应恢复。F2a及未选该字段的旧任务保持原协议。实际CLI用户Prompt与MCP响应量及失败观测分项记录，真实缓存和成本效果待V02。

2026-11-26：V02e在独立的`6f47a4f`候选上显式测试联合Stage 2 `high`，前两角色仍为`high`，Fast关。该选择绑定新Profile及cohort，沿用完整知识交付。Windows三次手动试跑均结束，正式自然样本和专业验收仍开放。VPS最后读回为原候选`cf4071a`及其冻结配置。详见[候选选择和实测](../quality/pa_vpa_v1_implementation.md#v02e-三品种-high-真实模型试跑)。

2026-11-26用户续接调整：V02按实际输入、输出和证据完整性复核分析质量，用量和缓存用于观测。自然样本、耗时和覆盖继续验收。V01–V03及正式前向的启动准备继续执行；V04窗口与依赖该窗口的V05结论等待后续显式启动。旧研究质量门槛和原冻结任务身份沿各自协议。[当前验收条款](../../实施指南简化.md#6-本轮运行验证与阶段通过条件)

## 冻结执行政策

2026-11-15 I11出站控制工程采用外置域名代理与分析UID防火墙，见[专项验收](../quality/codex_egress_acceptance.md)。Worker的模型和认证出站纳入该控制，stdio MCP沿原冻结材料边界。候选还限制本地解析委托路径，配置最终代理环境及安装失败回滚。Linux实际生效和本人凭据操作均待完成，具体三角色复核与本地证据见[v1阶段台账](../quality/pa_vpa_v1_implementation.md#f4b-i11域名控制工程及windows元数据)。

`DemoExecutionPolicy` 增加可空退出模式、最低净RR和突破入场容忍。None省略以保持旧控制、摘要与客户ID。Host对新任务冻结；Worker按每笔自身的协议执行。旧任务不升级。

新 `exit_order_type=stop_market_tp_limit` 使用last触发市价SL、原价限价TP。应急使用reduce-only市价，实际回报和数量归属完整核对，触发/ACK不等于成交。TP未成交、滑点、资金费风险继续披露。新能力使用独立验收名单，不能凭旧双限价验收证书放行。

混合退出的新入场逐笔按 `mixed_exit_acceptances` 匹配执行品种、入场方式（`limit` / `trigger`）以及冻结的保护绑定（`independent` / `entry_attached`）。同品种的其他组合及旧品种名单均不产生新许可。配置只加入已有独立现场回执的组合，非空名单进入切换指纹。空名单保持旧序列化。历史请求及其保护由原计划继续管理。

新 `commission_gate=net_rr_v1` 要求净收益为正、净收益/净风险至少冻结值。首版最低1.0。未校准p保留为原始候选和诊断，既有毛Trader Equation保留。普通限价不保证maker；费用采用每腿确定成交类型，无法保证被动则保守取费率，不计返佣。滑点与资金费未知不填零。

突破使用stop-limit，last触发，最差入场距离不超过触发价5bps且不超过原结构风险0.1R，向严格侧按真实tick取整。父algo与入场child明确区分于退出child，TTL同时管理待触发母单和未成交入场余量。跳空超限不追市价，OHLC无法证明顺序或排队成交时保留不确定。

OKX Demo可为突破触发生成的普通订单分配独立客户端编号。执行器先验证母单身份和冻结参数，将母单明确返回的唯一交易所子单编号写入后再读取子单。只有该绑定可以证明不同客户端编号的归属，且仍须验证子单编号、品种、方向、价格和数量。重启后沿已证实的绑定继续观察。仅由成交补读找到的编号不产生新绑定，子单客户端编号发生冲突时继续阻断。[V01现场回执](../quality/evidence/pa_vpa_v1_v01_8fd6136_limit_matrix_and_btc_trigger_recovery.json)

新任务冻结`commission_entry_basis=worst_stop_limit_v1`，将Host突破净RR资格的核算价与Worker最坏允许入场价统一。该标记进入任务/cohort和执行上下文，原触发及结构价格另存。旧缺标记任务保留原Host核算，Worker继续其原有最坏价检查。阶段证据见[v1台账](../quality/pa_vpa_v1_implementation.md)。

## 分析与数据

PA主框架、独立VPA、联合Stage2、唯一Router/materializer不变。清晰neutral trading_range在明确边界可评估二次入场/失败突破，每轮只选一侧。MTR、通道fade和未授权逆势不扩大。

VPA挑战解释对候选入场区、结构失效和目标路径的具体影响。无关反证不自动要求额外确认，Setup确实缺证据仍合法等待。复用既有Draft说明字段。

保留知识ID、案例、反证、必读交付；清理重复/冲突指令。多HTF使用真实同源4h与日线，全部参与冻结身份、因果校验和引用。量能仅代表指定venue/产品，八周历史按真实闭盘分页，精确时槽与周末/工作日分开，off不新增取数。

## 验证、发布与恢复

必要回归覆盖新模式及历史字节、partial/unknown、重启同CID、维护持锁、实际结果/反事实分离。最终完整非live、关键静态与wheel检查。上线先暂停并排空，新能力分别做现场验收；回退保留兼容reader并先排空新协议订单。

所有新建数据、指标与结论按版本/来源分开。固定前向窗首次四周复盘，不以四周或若干盈利交易替代样本证据。

本地前向登记的v3格式进一步冻结`bounded_entry_ohlc_family_v1`。它以限价、突破和无订单的事先版本映射定义集成政策ITT，失败和缺失时段留在分母，各笔保留组成回放版本。正式时段与反事实共用预登记依赖区块规则，结果分路输出。v1/v2旧登记不改写，未登记此映射的反事实沿原条件子集口径。当前工程证据见[v1阶段台账](../quality/pa_vpa_v1_implementation.md)。

独立公共源以确认闭盘和真实观察时间推进已冻结的新反事实。普通限价同棒进出顺序不明保持ambiguous，stop-limit越限不追入。冻结登记使用真实任务/cohort，prepared与真实开始分开。事实观察和冻结各有独立账本，读取报表不迁移旧分析库；观察故障时缺失仍为未知。调度按剩余时限和近20次成功p90准入，保留FIFO。同步基差只在两边时间和产品匹配时发布，和异步报价偏差、实际成交严格分开。

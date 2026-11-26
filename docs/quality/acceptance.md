# 质量验收契约

本文件定义发布前的最低质量要求。交易表现需要独立样本外验证，本契约不承诺盈利。

2026-10-21可选固定RR模式按ADR-0030（原重号ADR-0027）补充：下文“原TP1不改”仍约束PA模式/旧任务。
固定模式Provider不输出TP1/TP2，唯一materializer先生成目标再做方程；不得在执行末端
覆盖已评估TP。真实目标tick必须冻结、同一policy贯通Prompt/Schema/Validator/record/Intent；
tick变更拒绝新请求，原Entry/SL不改。旧Intent/默认PA身份保持，切换不影响已有挂单持仓。

## 硬不变量

范围说明：下列旧 Joint/soft/Shadow 约束指旧研究仲裁及旧生产协议；ADR-0025 授权的新
显式 pa_vpa_joint 使用原 stage2 角色和唯一物化器，不是放开研究 arbiter 的订单权限。
新版额外验收项与当前非 live 证据见 `phase5_joint_pipeline_acceptance.md`，不代表生产晋级。
新版交付后执行必须同时符合 `phase6_delivery_paper_acceptance.md`：Host 时间、固定 expiry、
入场限价保护、柱内/缺失窗口 censored；`paper_latency_v3` 不与旧 v1/v2 混合统计。

1. 已接受结构化 Claim 的程序事实矛盾为 0。
2. VPA 创建 Setup、翻转方向或改写胜率的权限越界为 0。
3. 同一 Snapshot Bundle 的主周期与高周期来源身份漂移为 0。
4. 非法订单被接受、失败被记录为成功、运行记录静默损坏均为 0。
5. VPA `off` 模式中的 VPA Prompt、测量、Schema 与历史字段泄漏为 0。
6. 普通 PA Stage 1/Stage 2 的 VPA 内容泄漏为 0；Joint 输出订单、价格、胜率或 PA trace 的权限越界为 0。
7. 自由文本 regex 质量发现触发 validation retry 或阻断 PA-only 正式结果的次数为 0。
8. 可执行候选缺少独立 TP2 时的错误拒绝为 0；存在 TP2 时错误几何被执行的次数为 0。
9. VPA 知识模块泄漏 Joint action enum，或窗口 seasonality 在不完整/非因果覆盖下产出可用关系的次数为 0。
10. 持续 A/A/B/B 对同一 `(pipeline, cohort, market_snapshot)` 的并发或重启重复执行为 0；
    研究 Joint/账户进入生产正式结果或 `pa-official` 账户的次数为 0。
11. 同一分析中 Prompt、Provider Contract、materializer、validator 与审计 digest 的资源目录漂移为 0。
12. wheel 安装后缺失 `prompt_engineering` 知识文件的次数为 0。
13. 不同 `PA_AGENT_HOME/config` 之间 TradingView 用户别名缓存污染为 0。
14. Codex 的跨 Snapshot、超 cutoff、未授权 Knowledge/Evidence 读取被接受的次数为 0。
15. Codex 绕过 Draft materializer、Brooks Router、Validator、Risk、Trader Equation 或直接写生产数据库/交易状态的次数为 0。
16. Codex 与 DeepSeek 在同一正式 PA Stage 链中混用，或因 Schema、事实、权限和专业判断失败触发 availability fallback 的次数为 0。
17. Codex worker 读取生产数据库、Paper ledger、DeepSeek credential，或以 Headless Unix 用户执行的次数为 0。
18. Frozen Job、dispatch、worker 实际 runtime identity 与成功 result 任一不一致却被接受的次数为 0。
19. Codex Patch Envelope 修改 Validator allowlist 外 JSON Pointer，或 Host 未以原稿重新验证就接受的次数为 0。
    Canonical 排序下标必须绑定原 Draft，授权数组项删除的位移不能制造重复；多项
    remove、remove+replace 与 survivor 子字段编辑均以原 Draft 权限核验。未授权
    survivor、节点身份、价格或其他语义变化不得借数组缩短进入结果。
20. `codex_only` 因创建 Direct/VPA client 而要求 DeepSeek credential 的次数为 0。
21. `semantic_parity_v1` Codex Stage 1/2 未读取完整 price-only frame、全部已发布 HTF Evidence、
    阶段协议或任一 `loading_policy=mandatory` 模块却被接受的次数为 0；`bounded_context_v2`
    Stage 1 未恰好读取一次 digest-bound Decision Packet（内含完整 price frame、全部 HTF、事实脊柱、
    全部 Host 选择的 mandatory 原文 foundation sections 与完整 section index），或成功 optional
    调查超过两次却被接受的次数为 0。显式冻结 `stage1_investigation_v1` 的新 Stage 1 必须先
    成功读取 Packet，事实调查最多一次、知识调查最多一次、合计最多两次；所有尝试均占配额，
    denied 不得被后续 Draft 掩盖。缺少该字段的历史 Job 保留原契约；未知版本在启动前拒绝。
22. PA Stage 1/2 通过 Frozen Job 或 Evidence 工具读取到 `volume`、`amount` 或 `volume_state` 的次数为 0。
23. `semantic_parity_v1` Job 未按 knowledge manifest 的 `load_order` 首次读取 mandatory 模块却被接受的次数为 0。
24. Dashboard、worker status 或长期日志出现 Codex token、账号标识、原始登录输出或 reasoning stream 的次数为 0。
25. Paper 覆盖已消费历史 OHLC 或改写历史 rejected/订单/收益的次数为 0。用户授权的
    历史冲突隔离只能在跨账户无潜在 pending/open 依赖时进行；隔离不成为 accepted
    revision，延迟新订单不得回放隔离棒，其他冲突仍回滚整批，独立未来订单可继续。
26. OKX Demo 执行必须遵守 `okx_demo_execution_acceptance_20261015.md`：固定500 USDT总价值，
    原 entry/stop/TP1 不改，tick不符拒绝；HTTP ACK不当成交、50004不当明确拒绝，unknown不补发。
    部分成交先保护，OCO触发子订单未终态或仓位覆盖不足不得closed/释放品种。默认不启用、
    未验收品种不得入场，Host冻结代次隔离旧任务。模拟盘/旧Paper/真实收益分离，未知不计零。
    新库及回执备份需持有Demo Worker排他锁；Dashboard仅消费Host脱敏JSON。

## 结构与鲁棒性

- 认证支持严格结构输出的 Provider，首次结构成功率目标不低于 99.5%。
- 1000 组合法格式和措辞扰动中，错误硬拒绝率低于 1%。
- Provider 返回 400、401、429、5xx、timeout、截断 JSON 时均得到可解释状态。
- Codex CLI/auth/worker/evidence runtime 故障必须得到可解释 availability 状态。不同 Frozen Snapshot
  会话隔离率为 100%；同一 Snapshot 只允许通过首稿校验的 PA Stage 1 受控续接 PA Stage 2；VPA、
  Joint、repair 独立率为 100%。Stage 1 repair 或任一续接身份不一致时不得 resume。
- SQLite busy、磁盘写入失败、数据断连时不产生幽灵成功记录。

## 性能

- PA-only 无重试 Prompt 的 p95 token 不超过迁移前匹配基线的 60%。
- 研究 B 臂总 token 不超过同 Snapshot PA-only 的 1.35 倍；生产 Shadow 不调用 Joint。
- Prompt 压缩不得删除 Background、八态频谱、Always In、Setup、竞争假设、HTF、Gate 或核心 VPA 证据域。
- `bounded_context_v2` 不摘要或删除知识：Host 选择的全部 mandatory 知识以原文 section
  常驻 foundation，其他已授权冻结原文按精确 section ID on-demand。历史 `semantic_parity_v1`
  继续原样回放；新策略须通过 matched replay/盲评后方可晋级。
- 记录 Decision Packet bytes/tokens、optional 调查次数和 `last_evidence_to_final_ms`；不得以放大 timeout
  代替架构或模型策略优化。
- 20 个资产并发排队时无丢失、重复、跨资产身份污染或重复数据库记录。
- Windows 与 Linux CI 必须使用 `uv.lock` 运行全部 `not live` 测试；CI 不得访问真实行情、Provider
  或交易 API。wheel smoke 必须从安装位置读取 Prompt，并证明 Headless import 不加载 Qt。
- Codex 初始静态 Context p95 不高于匹配 Direct Prompt 的 40%，包含 Evidence retrieval 的总输入
  p95 不高于 Direct 的 75%；完整运行仍受现有 300 秒 p95、250k token p95 和 1.35 倍研究成本上限约束。
- 上述匹配对照与成本门槛沿旧质量协议。PA/VPA简化v1的单候选V02按[本轮验收](../../实施指南简化.md#6-本轮运行验证与阶段通过条件)判定用时与覆盖，token单独观测，同时核对实际输入和输出的正确性、完整性与重复度。
- `initial_context_bytes/tokens` 只计算身份、角色和 Evidence 索引；完整 `core_context.json` 的实际
  读取计入 retrieval context。总输入 token 必须使用 Provider usage，Evidence retrieval 另报调用数
  与响应字节，三者不得互相替代。

## 交易与研究

- PA `estimated_win_rate` 是明确标注为未校准的 Setup 主观先验，可参与 Brooks Trader
  Equation；不得伪装成历史统计。VPA、外部固定阈值或单次样本不得修改它或建立第二道数字 Gate。
- Stop 必须来自当前 Setup 的结构失效判断；固定跳数、ATR 倍数或区间比例不得替代该判断。
  TP1 是执行与方程基线；TP2 仅是有独立结构依据时的可选研究字段。
- 任何 Joint 生产晋级提案前至少收集 300 个独立 Snapshot 与 100 个有明确结果的匹配样本；
  最终样本量按预注册效应量和统计功效重新计算。
- 相比 PA-only，触发频率下降超过 15% 时，必须由扣除成本后的 EV、MAE 或回撤改善支持。
- 生产环境保持禁止逆势订单；MTR/反转候选仅进入 Shadow 研究。
- A/A/B/B 需要臂顺序平衡，同时报告 intention-to-treat 与 per-protocol。
- 持续 A/A/B/B 必须按生产 Shadow 冻结快照抽样，协议无效为终态；Provider/Paper 暂时失败
  有界退避。已有有效四臂只允许重放并恢复 Paper，不得再次调用模型。
- 定向修复必须同时保留首次失败与最终接受状态：首次失败计入 first-pass 指标；最终已验证
  输出进入 grounding/status 指标；所有尝试均计入 token 与 latency，不得重复惩罚或隐去成本。
- `first_pass_clean` 只评估 Provider 首轮契约：warning（包括程序 execution policy）可接受；
  retry、normalization、fallback、未验证调用和运行失败必须分别给出机器可读原因。
- Stage 2 候选不得因订单数学或置信度被改写；实际执行资格只读取
  `execution_disposition`。Paper `paper_ohlc_v1` 与 `paper_ohlc_v2` 不得混合统计。

## 每阶段完成条件

每个 Phase 必须满足：

1. 新行为有直接测试或可复现验收命令。
2. 相关非 live 回归通过。
3. `git diff --check` 通过。
4. 清理缓存、临时日志与一次性回放产物。
5. 单独提交，提交信息标明 Phase。

## 1h Headless limit_3bar_v1 / paper_latency_v4

- 新任务 marker 必须通过 Frozen payload、codec digest、cohort 与 Orchestrator 到 delivery；旧无 marker 任务保持原结果与执行版本。
- 结果新鲜度下一收盘不变，只有限价 pending 到第三个后续收盘；Broker 写锁内二次核对，迟到不得入单。No Trade 替代使用原新鲜度，失败不续期，market/breakout 不延长。
- 重启恢复、连续棒未触价到期/后续触价、首棒和中间棒缺失均须验证；缺棒不可确认成交或未成交，不确定不计零。
- nullable schema 新列不得回填或改写旧字段、事件、结果；发布前验证一致备份，迁移后比较旧行并 quick_check。回退必须支持 v4 和 quarantine。
- v3/v4 收益、曲线与订单独立展示；共同资本/风险明确标注，范围外活跃订单可见。VPA 显示 applicability 不改 canonical enum，不新增模型调用或订单权限。

## OKX Demo 面板执行设置

- 默认500 USDT / 3h，金额和TTL只冻结于新接收的Demo Host任务/Intent，不进入模型、行情/cohort或切换证书；其他控制写入必须保留设置。
- 新旧任务同时存在、旧Intent摘要/客户ID、重试/重启均保持原金额及绝对到期时间；Worker只能消费冻结值。
- 鉴权、Origin/header、严格字段与数值校验、CAS冲突、Host idle确认和旧Host不支持写入须验证；浏览或编辑不自动保存。
- 合约向下取整、原entry/stop/TP1、杠杆及Paper协议不变；到期撤余量，撤单ACK不是终态。版本升级须协调Host/Worker，不混跑旧Worker。

## 独立Demo计划与冻结Paper历史

- 正式Headless工厂不构造Paper写引擎；刷新、到期、暂停及恢复不推进历史订单，旧行/版本统计不改。
- v2计划以task/epoch永久幂等，同bar不同task可独立；新计划/No Trade不撤旧单；反向预约/挂单/未知请求阻止新增，不能只查净仓。
- 数量来自该计划的真实入场与退出订单，合并净仓只核对合计；快照与后发GET不一致时禁止新增，不推定该计划已退出。
- 每份定量OCO保持原stop/TP1，全部潜在OCO/子单/emergency共享退出预算；未知不能重发或叠加平仓，部分/迟到成交只保护未覆盖增量。
- 新独立模式许可默认空；真实双计划canary、切换证书、旧v1排空及兼容回退须另行验收。本地mock或旧close-all验证不能授权新模式。

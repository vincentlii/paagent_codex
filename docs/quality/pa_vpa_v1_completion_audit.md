# PA/VPA v1逐项验收核对

原始[审查报告][audit]第6–16页逐章节列问题，汇总表跨第15–16页。[完整实施指南][guide]第6–41页给出42项实施要求。[简化v1][v1]定义本轮选定变量、明确后置与验收条件。最初逐项核对以 `cf88099` 为准，三份源文件摘要、历史回归及后续差异见[交付回执][artifact]、[Windows JUnit][junit]和[阶段台账][phases]。当前VPS已安装 `73d8bc7`，通过双平台验收、两套备份及五个库的独立恢复，启动后暂停且正式Demo禁入。V01–V03按本轮条件完成，V04/V05按约定后置。[新版暂停安装](evidence/pa_vpa_v1_i12_73d8bc7_paused_install.json) [上一版公开行情][latest-installed] [订单矩阵][trigger-rechecks]

2026-12-01后续验收采用两条自然完整链的本轮收窗目标，标准性能门槛及先前窗口按原口径。V01可从隔离Demo手动发起同版执行计划，取证实际止损、止盈和部分成交保护。下表中的20条标准和原现场未观察事实均为既有口径及证据。[本轮调整](../../实施指南简化.md#2026-12-01-本轮现场验收调整)

V03已在`bc9bb2b`复核三品种同批常驻调度记录。XAU与BTC等待、ETH回调限价候选均有结构复算，三角色完整交付。原警告继续归存，另修复XAU收盘位置的一条文本误报并完成本地回归。[三品种回执](evidence/pa_vpa_v1_v03_bc9bb2b_three_symbols.json) [专业复核与误报修复](pa_vpa_v1_implementation.md#v03-bc9bb2b-三品种专业复核)

V02按两条自然完整链的本轮条件完成，已有三条实际完整链。标准性能统计仍待足量，BTC本窗资格分母0与实际完成一条分别记载。[收窗回执](evidence/pa_vpa_v1_v02_bc9bb2b_two_chains_closed.json)

V01手动补测取得实际市价止损、限价止盈和部分成交后同量保护。现装 `73d8bc7` 的BTC限价委托0.08张、成交0.04张，保护母单按0.04张创建，先于未成交部分的撤销终态。同计划清理0.04张，正式执行器恢复并完成新鲜七项对账。较早BTC和XAU全成回执仍按各自版本与场景留存。[止损回执](evidence/pa_vpa_v1_v01_bc9bb2b_manual_sl.json) [止盈回执](evidence/pa_vpa_v1_v01_bc9bb2b_tp_and_passive_partial.json) [实际部分成交保护][partial-field] [XAU全成补测](evidence/pa_vpa_v1_v01_73d8bc7_xau_partial.json)

## 审查报告73个子项

### PA/VPA知识体系

| 子项 | 本轮可核对的结果 | 剩余范围 |
| --- | --- | --- |
| K1 硬禁令压缩机会 | I01/I02。F1a交付对比覆盖趋势限价、合法突破及neutral区间单侧边界。用[政策/角色回归][trader]与[突破回归][stop]核对机会和订单同权。 | B01/B02保留角色分工与高潮限制。D04逆势等新权限，D05管理。V03抽查实际模型是否误拒。 |
| K2 教材入场方式不能执行 | I02/E07。stop-limit、最坏价净RR及触发母子单归属有回归。普通限价和突破在三品种、两种保护下共12个组合均有实际入场成交、同量保护及排空回报。[突破回归][stop] [普通限价][limit-matrix] [突破补测][trigger-rechecks] | D04立即市价。自然保护成交、部分成交现场未观察，能力许可待单独授权。 |
| K3 PA与VPA目标张力 | I01/B01。F1a、F2a实际交付中，普通PA看价格，联合读取已验收VPA并可解释对同一候选的支持或挑战。[交付回归][delivery] | V03实际采用方式。D08独立归因。 |
| K4 XAU量能代表性 | I04。单交易所永续范围、时段、星期×小时、历史覆盖和未知值进入VPA与record。V01核验真实产品、分页及八周量能缓存。[量能数据回归][volume] [公开市场回执][public-market] | D07全球黄金、现货及GC。V03抽查模型实际说明量能范围。 |
| K5 信息过载 | I01/I05。F1a清理职责冲突，F2b静态优先、重复取证回执和完整资源逐字段校验。[正常链使用回归][codex] | B05保留完整知识。V02用量、V03专业效果，D08省读对照。 |
| K6 缺品种/事件背景 | I04。单venue与品种时段事实，源/执行产品分别采集，异步偏差单列。[量能][volume] [跨所回归][basis] | D07外部事件、现货及衍生品源。D03事件禁入。V01现场来源。 |
| K7 固定2R与结构TP | I01/I03/E05。选定Profile用结构目标，保留独立结构SL；F3a/F3h核对净RR与旧规则。[执行数学回归][qualify] | B06旧协议。V04实际经济性。 |
| K8 无学习闭环 | I08。F3e/F3f/F3g/F3j的冻结、可重放事实、概率描述和真实/反事实分路。[复盘集成][review] [可靠性和统计][stat] | D06自动经验与校准，D08强制等候影子复盘。V04真实结果。 |
| K9 残留保守措辞 | I01/E04。F1a交付清单含Weak H1、必要跟随、合法挂单和背景不可判读；Profile冻结balanced。[角色回归][trader] [候选回归][candidate] | B02已有边界，D04微通道等权限。V03查实际误伤。 |

### 架构与运行链路

| 子项 | 本轮可核对的结果 | 剩余范围 |
| --- | --- | --- |
| A1 固定名义及组合风控 | I02。[候选模板][candidate]保留已配置名义与TTL，[执行状态机][demo]验证计划保护。 | D03账户/组合风险。V01现场记录实际值。 |
| A2 限价SL与OCO拒绝 | I02/E09。新协议市价SL、限价TP，拒绝码及计划归属已实现。12组实际确认保护及排空，旧XAU经原Worker结案。独立场景取得实际SL、TP及部分成交后同量保护。[普通限价][limit-matrix] [突破补测][trigger-rechecks] [部分成交][partial-field] [XAU现场恢复](evidence/pa_vpa_v1_i02_authorized_xau_recovery.json) | PH-30原错误码仍未知，外盘卷未挂载，归X01。[历史取证](evidence/pa_vpa_v1_ph30_vps_archive_and_okx.json) |
| A3 未校准p闸门 | I03/E06。F3a拒绝把任意p/编号引入新费用门槛；收益与净RR独立计算。[门槛回归][qualify] | B01毛Trader Equation，D06拟合及概率参与执行。 |
| A4 VPA单点 | I01/I07。联合失败、有效无增量与市场等待走不同记录路径。[完整记录][golden] [运行失败回归][runtime] | D02无VPA降级执行。V02统计真实影响。 |
| A5 吞吐和可用性 | I05/I07/E13。提交、启动、重试时效和耗尽/短限流/未知分类经测试。`d5b8826`自然覆盖7/9，分别记录BTC超时和ETH额度耗尽。`bc9bb2b`自然覆盖0/3，三条均为供应方额度耗尽，另有手动BTC重复取证已复放。[覆盖回归][coverage] [旧窗][v02-closed] [新版收窗][v02-current-closed] [手动取证][v02-current-open] | 20条及95%覆盖参考未达。旧BTC超时根因未知，D01只解释有回执的配额，D02降级后置。 |
| A6 主周期写死 | I04/B04。1h主周期，4h和日线原始事实、指标、冻结身份与记录往返。[多HTF回归][htf] | D07周线/任意主周期。V01现场交付。 |
| A7 跨所执行 | I04/I08。F3b–F3d冻结双报价、提交前报价、分位和单边触价；Demo真实、公共路径和反事实分别查询。[跨所回归][basis] [复盘集成][review] | V01/V04真实两边路径。D07切源，D09实盘配对；仍有客观路径差。 |
| A8 复杂度影响迭代 | I06。F1b–F1e划分请求、角色调用、阶段记录，隔离旧VPA角色并清理五个孤儿模块。六类[完整记录][golden]、`8fd6136`双平台工程、跨版本报表读取及同版暂停安装均有回执。[暂停安装][latest-installed] [双平台候选][latest-candidate] [维护演练][latest-drill] | B06兼容，D10活跃历史路径与独立ICT迁包。 |
| A9 知识与实现漂移 | I06/I09。F1e同步规范入口、ADR编号与当前/历史状态；本表从当前候选复核。[治理回执][governance] | 按后续事实维护状态；真实运行保持V01–V05。 |

### Codex、Runtime Skills与MCP

| 子项 | 本轮可核对的结果 | 剩余范围 |
| --- | --- | --- |
| R1 分歧即等待 | I01。F1a实际角色材料将否定资格、降低把握与无关反证落到具体候选。[角色回归][trader] | V03检视真实原输出与是否误拒。 |
| R2 肯定条件不对称 | I01。合法待触发和确实缺信号分别验证，已有成立候选可直接评估Trade，未来确认保持待观察。[角色回归][trader] | B02/D04权限边界，V03实际输出。 |
| R3 权限句与Host手续重复 | I01/I05。F1a对照四类角色实际交付，知识与产品政策/订单能力/操作职责分层。[交付清单][inventory] | B05保留理论与案例。V03验证模型实际接收。 |
| R4 Stage2续接体积 | I05/E02。F2a新联合Stage2独立会话，包含已验证Stage1、Router和VPA；原PA按冻结协议。[Codex链回归][codex] | V02真实用量，V03读实际交付。D08配对。 |
| R5 变化价格在知识前 | I05/E11。F2b完整基线的传输顺序知识优先，原canonical身份逐字段复原。V02可核实输入约22.3%为缓存输入。[Codex链回归][codex] [收窗][v02-closed] | 两次失败用量未知，跨任务缓存提升缺乏归因。 |
| R6 首Prompt动态摘要 | I05/E11。F2b稳定角色说明在动态任务身份前，首轮实际字节、取证响应与供应方usage分别保存。[Codex链回归][codex] | V02真实首轮/全程用量。 |
| R7 每任务cwd | E11/B06。沿用每任务隔离，F2a检查会话模式暨身份。[Codex链回归][codex] | V02观察成本，D08跨任务缓存归因。 |
| R8 多轮上下文和token | I05/E12。F2b角色内无损去重、审计失败重发及I09b观察报表有回归。自然全链7条，token p50/p95为341638/412186.5。全量尝试费用及两次失败用量保留未知。[Codex链回归][codex] [收窗][v02-closed] | B05完整必读内容。V02样本未达20，实际重复度及V03专业输出继续核对。 |
| R9 Stage1推理迟延 | I05/E03。`d5b8826`三角色均选`high`。目标Ubuntu的9次自然尝试有7条完整链，执行p50/p95为197.176/207.480秒，另有一次BTC Stage 1超时。I07新增缺Worker回执的独立诊断，双平台各3007项非实盘通过并随`dab0e3e`安装。[收窗][v02-closed] [超时复核](pa_vpa_v1_implementation.md#i07-等待-worker-回执超时的诊断) | V02样本和覆盖未达。原超时的Worker阶段细节未知，新诊断待新的现场失败回执。 |
| R10 Fast成本 | E01。前向Profile冻结Fast关，设置不接受与该Profile矛盾的Fast配置。[候选回归][candidate] [Codex链回归][codex] | V02真实requested/effective用量。 |
| R11 无告警 | I07。低覆盖、长时熔断/认证阻断走Host WARN和Dashboard横幅。[运行回归][runtime] [界面回归][dashboard] | 当前渠道为日志/看板。V02真实触发。 |
| R12 耗尽与短时限流混类 | I07。保留安全诊断子类和既有熔断策略。自然窗记录各一次额度耗尽与超时，短限流为零。[失败回归][failure] [收窗][v02-closed] | D01配额策略。BTC超时根因未知。 |
| R13 耗尽落unknown | I07。支持已知错误形式，陌生形式保留unknown。自然窗ETH Stage 1实际记为`quota_exhausted`，终端决策及供应方用量为空。[失败回归][failure] [历史手动回执][latest-trial] [收窗][v02-closed] | D01解决额度，继续保留未知分类。 |
| R14 codex_only无回退 | E13。有意选择codex_only，候选控制设置及失败记录有回归。[候选回归][candidate] [失败回归][failure] | D01自动后端切换。 |
| R15 策略子Agent低产出 | I05/E03。新Profile禁用challenge；旧研究按原协议可查。[候选回归][candidate] [Codex链回归][codex] | D08策略子Agent和多臂研究。 |
| R16 明文凭据 | I11。Windows核验实际ACL、可达Git历史和PowerShell标准profile。用户确认撤销旧DeepSeek密钥并暂不使用；收紧权限后移除退役文件。[脱敏回执][acl] [阶段台账][phases] | X02其他平台描述。 |
| R17 无出站白名单 | I11。systemd、nft与Squid组合的隔离回归覆盖域名策略、DNS更新、拒绝直连和代理恢复。`d5b8826`正式Worker固定两个域名实跑完成三品种，CLI二进制摘要与自然任务相符，首次现场任务期间认证文件更新时间变化且健康投影正常。`dab0e3e`核对出站资产后暂停启动。[组合验收](evidence/pa_vpa_v1_i11_cli_egress_composition.json) [出站现场][egress-check] [三品种回执][live-analysis-open] | OAuth请求和HTTP响应未单独采集，专业输出复核见V03。 |

### 开发治理

| 子项 | 本轮可核对的结果 | 剩余范围 |
| --- | --- | --- |
| G1 根AGENTS膨胀 | I06。核心约束在根，历史与适用契约移入专项入口。F1e核对字节、入口及引用。[治理回执][governance] | 进度在状态台账维护。 |
| G2 ICT引用不存在 | I06/X02。F1e按工作区检查三份指向文件存在，独立仓库内容排除审查及PA包。[治理回执][governance] [安装回执][artifact] | D10独立ICT迁包。PA候选归档不承担独立项目内容。 |
| G3 ADR-0027重号 | I06。F1e检查原正式0027与单独归档名称和全部受影响指向。[治理回执][governance] | 随后新增ADR沿同规范维护。 |
| G4 根AGENTS与Skill阅读范围 | I06。按任务索引取权威原文，明确guardrails的0001–0009按改动相关性阅读，并保留其他专项ADR。[治理回执][governance] | 属维护约束。 |
| G5 事故规则/现状混杂 | I06/I09。根入口保持不变量，旧事故与发布历史归档，阶段台账单列候选身份。[治理回执][governance] [阶段台账][phases] | 状态随真实验收更新。 |
| G6 核心条款可能被截掉 | I06。根规则顺序与长度按F1e回执检查，核心前置。[治理回执][governance] | 各外部工具实际截断能力无统一保证。 |

### 运行结果与Demo/Paper

| 子项 | 本轮可核对的结果 | 剩余范围 |
| --- | --- | --- |
| O1 16.3%时段无结果 | I07。应有时段、登记、暂停、停机与首次失败分别入账。`d5b8826`覆盖7/9，XAU 3/3、BTC和ETH各2/3。`bc9bb2b`覆盖0/3，三个品种各1个时段，三条额度失败均已归档。[覆盖回归][coverage] [旧窗][v02-closed] [新版收窗][v02-current-closed] | 两窗分别低于95%覆盖参考。D01解释已分类的额度失败，V04正式分母后置。 |
| O2 Stage1全部proceed | I06。Gate含义为可分析，完整记录验证停止、失败与决策不同。[完整记录][golden] [报表回归][report] | V03查真实Gate，是否全proceed依实际样本。 |
| O3 107次wait均Stage2停止 | I01/I08。候选冲突与等待理由可核对，原结果按时段和Gate进入统计。[角色回归][trader] [报表回归][report] | V03真实等待；D08强制反事实候选。 |
| O4 唯一BTC限价未成 | I01/I02/I04。可达性权衡、合法stop-limit及两边路径提供可核对事实。[突破回归][stop] [复盘集成][review] | V04未来成交事实，D04立即市价。 |
| O5 费用0.24–0.49R | I03。F3i/F3j区分冻结预计分腿费、实际费与敏感性。[报表回归][report] | B04固定1h，D07切源/周期。V02/V04费用，V05经济性。 |
| O6 18候选10份费用不合格 | E06/I03。新门槛要求净收益正及净RR≥1，候选原p与结构价保留。[门槛回归][qualify] [报表回归][report] | B06旧处置。V04真实筛选和扣费后结果。 |
| O7 13挂价两边都未触及 | I01/I04/I08。逐计划对双方完整小时是否触及、缺失、到期和成交分别计数。[跨所回归][basis] [复盘集成][review] | D04立即市价。V03/V04核对选价与结果。 |
| O8 17卖1买 | I01/I08。按方向、Always In、阶段和市场背景输出，供V03核实输入与原解释。[报表回归][report] | V03/V04辨明自然方向差与工程性误判，未指定配平方向。 |
| O9 四笔负收益与两笔保护失败 | I02/I03/I08。新SL协议、partial保护与实际成本、失败归属有本地证据。[执行回归][demo] [复盘集成][review] | X01历史原因，V01现场当前故障，V04/V05以后续实际结果判断。 |
| O10 Paper无平仓及研究无完整样本 | I08。独立公共确认棒推进新版本反事实，冻结TTL及到期未成与未知分列。[结果驱动回归][outcome] [最终复核回归][final] | V04自然反事实/实际各自完整度。D08新大样本配对。 |
| O11 14天11版本/3次参数变化 | I08。源码/资产/Profile/cohort冻结，登记、开窗和关窗不同操作，窗口不能回填或换版本续接。`6f24530` 读取实际三品种冻结任务的预检通过；`8fd6136` 专项报表单列登记窗内同资产转入其他分组的资格时段。`d5b8826`的独立V02窗已关闭并保留原版本。[冻结回归][freeze] [真实预检][latest-trial] [跨版本读取][latest-drill] [收窗][v02-closed] | `dab0e3e`待新冻结窗实测；V04实际连续28天及周报后置。 |
| O12 低频难以累计样本 | I01/I07/I08。启用已选择机会、保留漏时段和依赖区块，统计门槛可复算。[角色回归][trader] [统计回归][stat] | V04频率、V05样本量和区间，D08大型加速研究。 |

### 报告20项风险与问题汇总

| 子项 | 本轮可核对的结果 | 剩余范围 |
| --- | --- | --- |
| S1 无法评估优势 | I08。冻结、逐周事实、依赖区块与ITT工程可重放。[冻结回归][freeze] [统计回归][stat] | V04/V05自然表现，D08独立归因。 |
| S2 出手频率塌缩 | I01/I07。纠正不对称交易指令，并识别非市场漏时段。[角色回归][trader] [覆盖回归][coverage] | V03/V04实测。D01额度，D04新权限，D08强制候选。 |
| S3 机会集过窄 | I01/I02。趋势合法stop-limit、neutral单侧与候选对称。[角色回归][trader] [突破回归][stop] | B02高潮边界，D04其他新入场，D05管理，V03真实专业复核。 |
| S4 缺组合风控 | I02。[执行回归][demo]验证既有保护，固定名义继续。 | 风险层主体D03。 |
| S5 限价SL/OCO未知 | I02/E09。mixed-exit、拒绝归属与重启回归可查。当前XAU实际退出已恢复结案，12组现场已核对保护及排空，另有实际市价止损、限价止盈及部分成交保护。突破父单ACK后触发失败的数字码归入入场腿。[现场恢复](evidence/pa_vpa_v1_i02_authorized_xau_recovery.json) [普通限价][limit-matrix] [突破补测][trigger-rechecks] [部分成交][partial-field] | X01原始拒绝码及未挂载外盘。[历史取证](evidence/pa_vpa_v1_ph30_vps_archive_and_okx.json) |
| S6 费用侵蚀优势 | I03。结构目标、分腿费用与新资格，估计与实际分列。[门槛回归][qualify] [报表回归][report] | V04/V05真实经济性，D07替换源/周期。 |
| S7 额度/可用性 | I05/I07。Fast关、角色档位、原因、时效和告警可查。[Codex链回归][codex] [运行回归][runtime] | V02实测，D01配额与D02降级。 |
| S8 未校准p闸门 | I03/E06。新净费用门槛守卫拒绝未登记概率用途。[资格回归][qualify] | B01毛方程、D06拟合与校准用法。 |
| S9 成本和耗时 | I05。完整fresh、静态优先、重排、角色档位、失败指标和I09b正式观察报表。[Codex链回归][codex] [阶段台账][phases] | V02达到或未达到性能门槛均须报告及处理。 |
| S10 VPA单点 | I07。报告可用性失败，保留报告无增量的独立语义。[完整记录][golden] [运行回归][runtime] | D02降级，V02真实失败分布。 |
| S11 XAU量能代表性 | I04。单venue及八周时段覆盖进入真实角色接口。[量能回归][volume] | V01验真实数据；D07全球黄金源。 |
| S12 跨所/Demo差异 | I04/I08。可比时间、异步偏差、公共路径和实际成交分路。[跨所回归][basis] [复盘集成][review] | V01/V04真实差异。D07切换源，D09实盘配对。 |
| S13 仅1h+4h | I04。日线贯穿快照、角色与reader。[多HTF回归][htf] | B04固定1h，D07其他周期，V01真实交付。 |
| S14 缺事件/品种背景 | I04。现有产品、时段、范围和基差可查。[量能回归][volume] [跨所回归][basis] | D07额外数据，D03事件禁入。 |
| S15 无学习闭环 | I08。事实复盘及TP1先于SL的标签，实际和反事实分开。[复盘集成][review] [最终复核回归][final] | V04实际样本，D06自动学习，D08影子候选。 |
| S16 遗留复杂度 | I06。编排职责和legacy隔离、完整记录、optional与去孤儿。I10在目标Ubuntu通过工程验收。[完整记录][golden] [Linux回执](evidence/pa_vpa_v1_linux_acceptance.json) | D10历史退役及ICT迁包。 |
| S17 固定2R冲突 | I01/I03。结构目标与净RR分别由模型、程序负责。[角色回归][trader] [资格回归][qualify] | B06旧协议，V04实际结果。 |
| S18 治理漂移 | I06/I09。入口、编号、当前源码及所用证据同步。[治理回执][governance] | 持续按版本核对真实部署状态。 |
| S19 凭据安全 | I11。Windows权限风险已按R16处置；交易与分析权限分离见目标Linux出站及本地回归。正式VPS认证文件为专用Worker所有、权限0600，实跑期间有更新证据。[阶段台账][phases] [出站验收条目][egress-check] | X02历史平台描述。认证文件更新与健康有现场证据，OAuth请求未单独采集。 |
| S20 子Agent产出低 | I05。v1选定Profile不带策略challenge。[候选回归][candidate] | B06旧研究隔离，D08重新研究。 |

## 完整指南42项

每行按原指南编号核对，选值、协议细节与验证门槛以[简化v1第4–7节][v1]为准。

| 原指南 | v1采用与候选证据 | 边界或下一项必验 |
| --- | --- | --- |
| P0.1 密钥卫生 | I11核验Windows ACL、本地Git历史和标准profile；用户确认旧值已撤销，退役文件已移除，暂不配置替代密钥。[ACL回执][acl] [阶段台账][phases] | X02平台差异。 |
| P0.2 触发市价止损 | E09选择市价SL＋限价TP。V01真实核对保护类型、全成及部分成交后的同量保护、实际市价止损及限价止盈成交和受控排空。[执行回归][demo] [市价止损现场回执](evidence/pa_vpa_v1_v01_bc9bb2b_manual_depth.json) [限价止盈现场回执](evidence/pa_vpa_v1_v01_bc9bb2b_tp_and_passive_partial.json) [部分成交现场回执][partial-field] | X01历史错误码。 |
| P0.3 账户熔断与上限 | I02维持计划内既有保护与配置名义。[候选回归][candidate] [执行回归][demo] | D03亏损熔断及账户风险主体。 |
| P0.4 告警和Fast | E01关Fast，I07增加安全分类、WARN和横幅。[候选回归][candidate] [运行回归][runtime] | D01配额。V02真实覆盖；告警渠道为日志及看板。 |
| P0.5 治理文档 | I06短根入口、专项导航、编号及状态核对。[治理回执][governance] | X02核对独立ICT路径；保持当前状态标注。 |
| P0.6 版本冻结窗口 | I08按实际cohort绑定，登记、启动和关闭分开，I12a异目录恢复可读。[冻结回归][freeze] [阶段台账][phases] | V04真实28天及周报。D03风险主体、D09实盘。 |
| P1.1 因果快照 | I04/I08复用完整前向快照与原样重放，保全全HTF与v2量能。[多HTF][htf] [量能][volume] | D08任意历史构造器。V01真实数据。 |
| P1.2 防记忆变换 | 自然前向以冻结登记确定知识与行情采集时点。[冻结回归][freeze] | 原历史变换D08。 |
| P1.3 离线回放执行器 | I06/I08工程回放、独立结果驱动和六类完整记录。[完整记录][golden] [结果驱动][outcome] | D08新批量模型研究。 |
| P1.4 ITT净R报表 | I03/I08冻结TTL、费用及依赖区块的ITT。[统计回归][stat] [最终复核回归][final] | 同棒顺序未知、越限未入、可见部分成交假设以E07及v1为准。V04真实数据。 |
| P1.5 等待影子候选 | I01/I08采集实际候选/等待与已知结果。[角色回归][trader] [报表回归][report] | D08强制臂。V03看原等待，不能推断未考虑候选。 |
| P1.6 概率可靠性 | I08原p、已知TP1/SL标签、分箱、精确区间、Brier/ECE。[统计回归][stat] [最终复核回归][final] | D06拟合。V04真实已决样本。 |
| P1.7 对照基线 | I08保留明确零交易参照及结果完整性要求。[报表回归][report] | D08随机、EMA和多臂对照。 |
| P2.1 按风险定仓 | 候选沿用现场名义及TTL，模板可读回。[候选回归][candidate] | 固定风险定仓D03，现场值V01。 |
| P2.2 组合风险层 | I02保护继续，I04会话时段与量能范围。[执行回归][demo] [量能回归][volume] | D03组合及事件禁入，D07事件源。 |
| P2.3 费用资格去概率化 | E06净收益正、净RR≥1，毛方程原p继续；运行时守卫拒绝新概率门槛。[门槛回归][qualify] | D06校准；V04实际处置。 |
| P2.4 分腿费用和滑点 | E08分腿费、有来源的实际成本、敏感性；未知资金费显式留空。[报表回归][report] | D07补数据源，V01/V04实际费率/滑点。 |
| P2.5 突破入场 | E07 stop-limit，tick、极限价、TTL与partial。V01实测未触发撤单、受触发后母子单归属、六组突破成交保护及排空。部分成交同量保护通过普通限价独立场景和触发路径回归取证。[突破回归][stop] [首轮矩阵][latest-candidate] [突破补测][trigger-rechecks] [部分成交现场回执][partial-field] | 普通market归D04。突破单部分成交状态单独由回归覆盖，现场实际部分成交绑定普通限价。 |
| P2.6 结构止盈与最低净RR | E05/E06结构TP及候选资格分别验收。[角色回归][trader] [资格回归][qualify] | D08固定RR对照，V03原输出。 |
| P2.7 基差记录 | I04按采样时钟和产品检查双边可比、异步及单边触价。[跨所回归][basis] | D07切源、D09实盘配对，V01/V04真实路径。 |
| P3.1 机会地图 | I01选定政策的[静态机会地图][map]，I08记录自然时段、方向、Gate及候选。[报表回归][report] | D08强制臂净R地图，V03自然样本。 |
| P3.2 拆“分歧即等待” | I01同候选反证与正反对称。复用现有Draft解释字段。[角色回归][trader] | V03复核真实判断，无硬性Trade率。 |
| P3.3 neutral区间 | B02清晰区间单侧H2/L2或失败突破，角色政策与Router共守。[角色回归][trader] | D04新增权限，V03真实区间。 |
| P3.4 硬禁令条件化 | I01理论、权限及执行形式分层，按角色审查逆势、高潮、管理、量能。[交付清单][inventory] | B01–B03已选边界，D04新交易权限、D05管理，V03实际交付。 |
| P3.5 程序侧管理 | I02继续冻结保护、partial与原TTL。[执行回归][demo] | D05时间止损、保本和管理角色。 |
| P3.6 知识去噪 | I01/I05职责去重及E12交付全量案例与反证。[交付清单][inventory] [Codex链回归][codex] | D04微通道早入；D08省读对照。V02/V03实际。 |
| P3.7 决策姿态 | E04直接选择balanced，Profile冻结。[候选回归][candidate] | D08姿态对照，V03原输出。 |
| P4.1 缓存排序 | E11稳定文本靠前、资源canonical身份不变；保留任务cwd隔离。[Codex链回归][codex] | V02测实际缓存及完整使用。 |
| P4.2 续接与fresh | E02选fresh全基线；用旧协议回归保护原续接。[Codex链回归][codex] [完整记录][golden] | D08配对；V02/V03实际效果。 |
| P4.3 模型与Fast | E01/E03基线选high/high/xhigh，Fast关，角色同档位修复。V02a显式生成high/high/high的新候选供单版本实测。[Codex链回归][codex] [候选复验](evidence/pa_vpa_v1_v02_high_windows.json) | D08多臂，V02实际档位、用量与耗时，V03专业判断。 |
| P4.4 额度调度 | E13单并发、无额外错峰、动态停用关；三处预算和stale_before_retry。[运行回归][runtime] [覆盖回归][coverage] | D01额外配额/回退，V02运行。 |
| P4.5 VPA降级 | I07报告可用性失败，不吞成市场wait；有效无增量保留。[完整记录][golden] | D02无VPA执行。V02归因。 |
| P4.6 品种/量能 | I04单venue、八周因果时段缓存与独立record身份。[量能回归][volume] | D07其他市场证据，V01真实分页及产品。 |
| P4.7 日线背景 | E10固定1h、全量4h＋日线，冻结和record均验证。[多HTF回归][htf] | D07新周期、D08配对。V01/V03实际。 |
| P4.8 拆编排与legacy | I06职责拆分、optional、旧路径、5个孤儿和六类Golden；I10的 `55b9e25` 在Windows及目标Ubuntu各通过3012项非实盘、关键静态和wheel检查，同版已在目标VPS暂停安装。[完整记录][golden] [双平台候选][latest-candidate] [暂停安装][latest-installed] | D10活动路径，浏览器按用户要求跳过。 |
| P5.1 逐笔与错失复盘 | I08实际、反事实分路，原Setup、MAE/MFE和已知时间。[复盘集成][review] [最终复核回归][final] | D08强制错失复盘，V04自然周报。 |
| P5.2 经验池 | I08事实复盘和既有关闭状态。[候选回归][candidate] [复盘集成][review] | D06经验写入、启用及非劣研究。 |
| P5.3 概率校准 | I08原p及已知标签分开记录，guard禁止在新资格中使用。[资格回归][qualify] [统计回归][stat] | D06映射/拟合，V04已决样本。 |
| P5.4 实验登记/节奏 | I08按v1单候选冻结。原V02已按真实时钟关闭。合并候选验证了独立登记、阈值前后排空及额度提前收窗，保留失败和缺失用量。[冻结回归][freeze] [收窗][v02-closed] [合并候选演练](evidence/pa_vpa_v1_v02_dab0e3e_closed_loop_rehearsal.json) | 原V02样本不足，合并候选待新现场运行。D08多臂，V04和依赖它的V05后置。 |
| P6.1 晋级门槛 | v1沿用样本量与证据要求，当前Demo观察口径。[简化v1][v1] | D09实盘门禁工具。V05有条件得出范围内证据。 |
| P6.2 实盘账户隔离 | 当前执行与切换证书绑定Demo账户，历史不跨环境重标。[执行回归][demo] [切换核对][cutover] | D09实盘账户、凭据、服务。 |
| P6.3 小额实盘和放量 | v1没有进入实盘或放量阶段。[简化v1][v1] | D09实盘配对、回撤和放量规则。 |

## 工程缺口与三角色复核

I12安装入口已验证过渡状态拒绝、备份停机边界和固定wheel校验。`55b9e25` 按用户授权先排空，再完成Host及Demo双备份与五库独立恢复。945份源码、313份安装包文件及出站策略核对通过，Host暂停且Demo禁入启动。12种订单组合有产品级现场回执，隔离CLI精确许可准备已复核。执行许可保持关闭，V04正式前向后置。[暂停安装][latest-installed] [空间清理](evidence/pa_vpa_v1_i12_vps_space_cleanup.json) [普通限价][limit-matrix] [突破补测][trigger-rechecks]

隔离恢复验证了六库、三品种冻结任务、三代Demo计划回执及持锁拒绝备份。生产排空后另完成两套真实备份及四个现有库的独立恢复，逐行逻辑摘要与源库相同。[双备份演练](evidence/pa_vpa_v1_i12_backup_restore_rehearsal.json) [生产备份回执](evidence/pa_vpa_v1_i12_production_backup.json)

`cf4071a` 更新使用相同的发布脚本、环境锁和Runtime资产。16项安装器定向回归覆盖活动或无法查询的服务阻断、wheel校验和安装路径。生产实际停写后完成两套备份，五库逐一与独立恢复逻辑比较，包括前向观察库。暂停安装后核验源码、wheel、Runtime权限和原出站配置。首次启动的权限故障、纠正和复验均有记录。[I12h阶段核对](pa_vpa_v1_implementation.md#i12h-cf4071a-授权维护和暂停安装) [该版Ubuntu工程回执][exact-linux] [该版安装回执][exact-deployment]

V01公开数据在Windows和目标Ubuntu取得Binance 1h/4h/日线、源tick、真实分页和八周量能缓存。每个OKX公开映射取得99个共同闭盘及一份时间可比的盘口。已安装版本再次核对三品种近期闭盘、tick及来源身份，覆盖K4/A6/A7与P2.7/P4.6/P4.7的对应数据路径。[公开市场回执][public-market] [现装版行情][latest-installed]

V01的私有预验收入口保留实际GET的产品规格、费率、服务端时钟、接收和对账范围。固定536c5a9使用目标Demo账户完成23次GET。三品种规格与费率、时钟、全覆盖和空仓空单已取证。此后12个订单组合完成实际成交、保护生效和排空验收。[私有只读预检](evidence/pa_vpa_v1_v01_candidate_private_preflight.json) [普通限价][limit-matrix] [突破补测][trigger-rechecks]

`d5b8826` 三资产均完成真实联合分析，基线交付和联合VPA交接已复算。首次调用期间认证文件更新且投影保持健康，未观察HTTP级刷新响应。三个终态均为带警告等待，保留同版复核，手动样本不计入V02自然样本。较早 `cf4071a` 的ETH超时和 `6f24530` 的ETH额度耗尽保留各自原终态。上一版 `dab0e3e` 的三资产1h、4h、日线与tick探针通过，XAU两条、BTC一条手动联合分析真实完成。首条XAU发现区间极值误绑，`55b9e25` 已只读复放修正、通过双平台各3012项非实盘并完成暂停安装。V02自然样本和V03现装版专业复核须另取真实回执。[三资产模型回执][live-analysis-open] [历史试跑][installed-analysis] [现装版行情][latest-installed] [极值复放及双平台回执][latest-candidate]

I05/I07、R8/S9的本地缺口由I09a/I09b补齐，合入e8f663b候选。原[正式前向读取][forward-source]以监控当前`run_id`关联分析，同任务后续完成会替换当前`run_id`。I09a补[每次完成的监控写入][monitor-source]，I09b从正式导出入口按冻结窗口读取该账本，分别报告完整成功链百分位和全部尝试成本。缺失或未知仍单列。实际V02边界见[阶段台账][phases]。

- **PA** 核对F1a和F2a同场景完整交付、D/B权限、待触发与待确认、结构SL/TP以及唯一Router。V03已核对三资产真实等待原稿，交易样本的挂价可达性、止损及TP1权衡继续观察。[同版复核][live-analysis-open]
- **VPA** 三资产原稿保留单venue范围、独立VPA及联合解释权限，区分当前支持和竞争解释。实际候选的量价影响继续观察。独立增益与所有等待的机会成本按D08。[同版复核][live-analysis-open]
- **架构** `55b9e25` 已通过双平台回归及现场暂停安装。12个订单组合均经真实Demo入场成交、同量保护及排空验证，执行许可关闭。`d5b8826` 的V02因额度耗尽收窗，7条完整链与7/9覆盖真实留存。V04连续28天和周报及依赖它的V05结论等待显式启动。[暂停安装][latest-installed] [突破补测][trigger-rechecks] [收窗][v02-closed]

`55b9e25` 后续获准准备V02禁入窗。XAU与BTC手动锚点实际完成，分别为可执行限价候选和等待，六个角色基线的实际MCP字节与冻结原件复算一致。XAU意图被Demo静态禁入拦住，未提交，但仍列为活动本地记录，验收保护因而中止；BTC在途任务随后完成。ETH未发起，V02登记库未创建。该反馈归I02/I07和V02/V03，修复与现场验收分开。[锚点中止回执](evidence/pa_vpa_v1_v02_55b9e25_anchor_interruption.json)

`bc9bb2b` 已安装，在目标VPS独立重放原XAU未提交意图，修复版以 `entry_disabled` 结案。新版手动XAU、ETH有可复核的联合等待及完整交付。新版手动BTC在VPA阶段停止，重复读取和调用预算见离线复放。首个自然时段三品种均在Stage 1因供应方额度耗尽终止，账本完整，收窗后恢复暂停。V03新版BTC完整联合和自然样本、V02覆盖与成功链耗时仍待验。[新版安装](evidence/pa_vpa_v1_i12_bc9bb2b_paused_install.json) [手动样本][v02-current-open] [自然窗终态][v02-current-closed]

2026-12-02收口复核保留上方各历史窗口的原终态。V01含12组产品能力、真实SL/TP/部分成交、拒绝与恢复；V02按授权收窗口径取得3条自然完整链，20条标准性能样本仍不足；V03完成三个品种原稿复核，发现的XAU事实引用误报已修复并验收安装。I12在第106代暂停且正式Demo禁入条件下闭环。V04的正式登记仍未创建。用户跳过的浏览器验收、D01–D10、B01–B06、X01–X02各沿简化v1处理，正式前向、效果和校准结论留待约定阶段。[部分成交][partial-field] [V02收窗](evidence/pa_vpa_v1_v02_bc9bb2b_two_chains_closed.json) [V03三品种](evidence/pa_vpa_v1_v03_bc9bb2b_three_symbols.json) [双平台](evidence/pa_vpa_v1_v03_73d8bc7_dual_platform.json) [现装版本](evidence/pa_vpa_v1_i12_73d8bc7_paused_install.json)

[partial-field]: evidence/pa_vpa_v1_v01_73d8bc7_btc_partial_protection.json
[audit]: ../../PA+VPA+交易机器人全面审查报告.pdf
[guide]: ../../PA+VPA+交易机器人优化与改造实施指南.pdf
[v1]: ../../实施指南简化.md
[v02-closed]: evidence/pa_vpa_v1_v02_d5b8826_closed.json
[v02-current-open]: evidence/pa_vpa_v1_v02_bc9bb2b_window_open.json
[v02-current-closed]: evidence/pa_vpa_v1_v02_bc9bb2b_window_closed.json
[phases]: pa_vpa_v1_implementation.md
[artifact]: evidence/pa_vpa_v1_i12_artifact.json
[junit]: evidence/pa_vpa_v1_i12_windows.xml
[exact-windows]: evidence/pa_vpa_v1_exact_capability_candidate.json
[exact-linux]: evidence/pa_vpa_v1_exact_capability_linux.json
[exact-deployment]: evidence/pa_vpa_v1_i12_cf4071a_paused_install.json
[installed-analysis]: evidence/pa_vpa_v1_v03_6f24530_paused_xau_btc.json
[latest-trial]: evidence/pa_vpa_v1_v01_6f24530_eth_quota.json
[latest-candidate]: evidence/pa_vpa_v1_v03_55b9e25_candidate.json
[live-analysis-open]: evidence/pa_vpa_v1_d5b8826_live_analysis_open.json
[latest-drill]: evidence/pa_vpa_v1_i12_8fd6136_maintenance_rehearsal.json
[latest-installed]: evidence/pa_vpa_v1_i12_55b9e25_paused_install.json
[btc-demo-first]: evidence/pa_vpa_v1_v01_8fd6136_btc_limit_independent.json
[limit-matrix]: evidence/pa_vpa_v1_v01_8fd6136_limit_matrix_and_btc_trigger_recovery.json
[trigger-rechecks]: evidence/pa_vpa_v1_v01_d5b8826_trigger_rechecks.json
[public-market]: evidence/pa_vpa_v1_local_public_market_probe.json
[linux-handoff]: ../linux_headless_deployment.md#7-更新与回滚
[handoff-artifact]: evidence/pa_vpa_v1_linux_handoff_artifact.json
[inventory]: evidence/pa_vpa_v1_f1_knowledge_inventory.json
[governance]: evidence/pa_vpa_v1_f1e_governance.json
[acl]: evidence/pa_vpa_v1_i11_windows_metadata.json
[egress-check]: codex_egress_acceptance.md
[map]: forward_opportunity_map_20261106.md
[basis]: ../../tests/unit/test_forward_basis.py
[candidate]: ../../tests/unit/test_forward_candidate.py
[codex]: ../../tests/unit/test_forward_codex_runtime.py
[coverage]: ../../tests/unit/test_forward_coverage.py
[cutover]: pa_vpa_v1_implementation.md#i12b-切换证书核对完整的暂停和对账投影
[dashboard]: ../../tests/unit/test_forward_dashboard_ui.py
[delivery]: ../../tests/unit/test_runtime_guidance_delivery.py
[demo]: ../../tests/unit/test_independent_demo.py
[egress]: ../../tests/unit/test_codex_egress.py
[failure]: ../../tests/unit/test_monitoring_failure_details.py
[final]: ../../tests/unit/test_forward_final_review.py
[freeze]: ../../tests/unit/test_forward_freeze.py
[golden]: ../../tests/unit/test_forward_golden_records.py
[htf]: ../../tests/unit/test_multiple_htf_forward.py
[outcome]: ../../tests/unit/test_forward_outcome_driver.py
[forward-source]: ../../pa_agent/operations/forward_report.py
[monitor-source]: ../../pa_agent/monitoring/audit.py
[qualify]: ../../tests/unit/test_forward_execution_policy.py
[report]: ../../tests/unit/test_forward_report.py
[review]: ../../tests/unit/test_forward_review_integration.py
[runtime]: ../../tests/unit/test_forward_runtime.py
[stat]: ../../tests/unit/test_forward_statistics.py
[stop]: ../../tests/unit/test_stop_entry_forward.py
[trader]: ../../tests/unit/test_forward_trader_guidance.py
[volume]: ../../tests/unit/test_forward_volume_data.py

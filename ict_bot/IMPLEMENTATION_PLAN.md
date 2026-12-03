# 独立 Zeussy ICT bot 实施计划

更新于 2026-12-03。本页维护 P0–P2 工程底座细项与历史验收证据；Phase 0–6 优化演进的实时进度看板见 [02 路线图与进度看板](vault/02_ROADMAP_AND_PROGRESS.md)，跨 Agent 交接见 [05 Agent 交接协议板](vault/05_AGENT_HANDOFF.md)。规则由[架构](ARCHITECTURE.md)、[剧本契约](application/PLAYBOOK_P0.md)及各专项契约维护。旧日期报告只证明其绑定版本。

## 目标、范围与状态口径

目标是单一 ICT LLM 与代码协作的专业交易员：LLM判断背景、尺度、DOL/POI、竞争路径、确认/失效、结构止损和管理；程序负责因果事实、引用、Schema、触发、订单数学、成本、风险、保护与对账。采用 XYZ100 主市场、SP500 配对、15m 结构及5m确认；CME NQ/ES属于独立历史研究域，不混用价格或成交。

本轮持续授权为完成 P0–P2 的本地实现与适当清理，排除购买 CME 数据及正式 VPS 发布。公共采集按用户最新要求只做短测，连续运行验收留到 VPS。用户另外批准首轮 Paper 的一次性两次模型额度。其他模型批次、账户操作、真实发单和部署需另行授权。

首轮 Paper 采用 `morning_reversal_v2`。纽约 08:45 开始判断，11:30 或更早的场所截止结束新入场。每个上臂剧本必须声明至少一项由行情验证的失效条件。用原首答和冻结快照人工复核，包括环境重置与主动空仓。CME 正式回放、三次独立盲测、三臂对照、同风险对照和正式晋级标准后置。运行 Paper 仍按已批准的模型、费用、额度与时段配置推进。真实账户继续走独立验收。 [本地验收](work/playbook_invalidation_20261126/README.md)

下表分别列实现入口和直接证据。工程构造、真实公共数据、目标模型、实际场所及收益证据不能互相替代。P0–P2 的最终验收仍有下方明确缺项，不能把接口和测试通过写成成熟盈利能力已验证。

表中未带目录的Python模块均位于 `pa_agent/ict_bot/playbook/`；`tests/` 路径从仓库根解释。日期证据里的测试数、安装和容量只认证各自版本，当前源码与最近安装包的对应关系单独核对。

## P0：事实、剧本与确定性执行

| 要求 | 当前实现与入口 | 已有证据及限制 |
|---|---|---|
| 因果公共行情与滚动归档 | `playbook/runner.py`、`supervisor.py`：两市场1m、首次收到时刻、WebSocket提示与HTTP闭盘确认、增量重查和冲突拒绝 | [实际公共宿主](work/public_host_continuity_20261111/README.md)；单市场失败不丢另一市场已取得记录 |
| 启动背景 | 原生15m/1h各最多5,000根，异步回填及更新；与分钟重建、纽约背景分列 | [回填验收](work/playbook_native_backfill_20261109/README.md)；原生棒不冒充外部分钟或历史首次已知时刻 |
| CME导入与换月 | `load-cme` 单合约导入；`load-databento` 双市场原子导入。支持原手工映射以及 Databento 批次 CSV 的官方双向映射，保留原价格、合约、显式延迟、换月和数据身份 | [官方批次交付验收](work/playbook_databento_batches_20261127/README.md) · [换月边界](work/playbook_replay_roll_20261115/README.md)。执行窗及开盘边界分钟换月不计入统计，真实采购数据尚缺 |
| 纽约聚合、DST、日历与内部定价 | `playbook_market.py`、`calendar.py`：5m/15m/30m/1h、18:00锚定4h及末3h、民用/Globex日、已核时段 | [定价分类](work/playbook_pricing_sessions_20261109/README.md)；未知日历禁新，内部棒单列，不补棒 |
| 时间与点位地图 | `measurements.py`及`time_map.py`：当日/前日四时段、90m/30m开盘、关键开盘、周开盘/周末缺口、全部同价形成棒与交互 | [时间地图](work/playbook_time_map_20261109/README.md)；宏时间来源冲突并列，Asia不虚构细分；[换月截断及盲化交付](work/playbook_reference_roll_20261201/README.md) |
| 中性几何、配对与区间 | 摆动/缺口/重叠/等价/收回/摆动越界/极值前摆动/同向首开/序列/位移；同步参照、进行中及已确认摆动区间 | [几何因果](work/playbook_geometry_timing_20261107/README.md)、[结构上下文](work/playbook_structure_context_20261109/README.md)；程序不认证有效CSD/MSS/SMT或重要POI |
| 候选目录与波动背景 | 版本化有界目录、当期/上期完整候选及HTF未穿越候选；二十日振幅、已用比例、各周期分位 | [完整目录](work/playbook_candidate_archive_20261109/README.md)、[表头与首屏](work/playbook_market_header_20261109/README.md)；不足样本、缺路径保持未知 |
| 紧凑交付与溯源 | `compact.py`及只读工具：保留候选完整属性、OHLC可知时钟、成交量、独立场所背景和完整必要知识 | [真实数字抽查](work/playbook_numeric_trace_20261107/README.md)；74项数字及因果来源检查，不认证全部行情或模型理解 |
| Schema、DSL与唯一物化器 | `scenarios.py`、`scenario_engine.py`：0–3互斥剧本、五步覆盖、三值未知、事件变量与结构价格。上午候选校验两市场同窗 SMT，并要求可用行情核验的入场失效条件 | [失效条件与兼容](work/playbook_invalidation_20261126/README.md) · [配对评审修复](work/playbook_review_remediation_20261125/README.md) · [AF10构造机制例](work/playbook_af10_examples_20261107/README.md) |
| Paper生命周期与恢复 | 同一引擎用于前向/回放，限价穿越、分批、保本/收紧、退出、撤单、增量检查点及追加事件。`operator recover-paper` 持原锁恢复指定会话，只推进既有模拟订单 | [原执行检查](work/playbook_execution_reference_20261106/README.md) · [检查点来源](work/playbook_checkpoint_sources_20261107/README.md) · [无模型重启验收](work/playbook_paper_recovery_20261127/README.md)。真实缺路径保持未知 |
| 成本闸门 | `cost.py`、`playbook_paper.py`：显式 `expected_p035_v1`、固定p=0.35及0.1R；仓位另用压力口径 | [公式与隔离检查](work/playbook_expected_cost_20261109/README.md) · [资金费预言机口径](work/playbook_funding_oracle_20261128/README.md) · [报价完整性验收](work/playbook_quote_integrity_20261126/README.md)。入场和保护共用采集时效及盘口完整性检查。入场费率异常不阻止原保护对账 |
| 跨日风险 | `risk.py`、`paper_risk.py`：0.5%基础风险、A+/A/B映射1/0.75/0.5、日2R/周5R、三连亏、版本15R回撤及负期望停止线 | [风险账](work/playbook_risk_20261105/local_verification.json)；版本/周/批次切换不清亏损或停止锁，风险账不进入模型材料 |
| 经济日历与状态展示 | 官方来源更新、因果观察与禁入控制；Host发布白名单JSON，现有ICT页面只读 | [日历恢复](work/economic_sources_20261105/recovery_verification.json)、[状态展示](work/playbook_status_20261106/README.md)；页面不读交易库、不发单，自动来源需在目标网络持续验收 |

## P1：知识、盲化研究与发布纪律

| 要求 | 当前实现与入口 | 已有证据及限制 |
|---|---|---|
| 专业操作手册与知识 | [PB-REV-AM v2](application/PLAYBOOK_HANDBOOK.md)加完整17 AK及必要闭包；反转家族明确多空和两种SMT角色 | [来源转译复核](work/playbook_af10_examples_20261107/README.md)；模型选择参照与失效，代码不评分路由，不声称覆盖全部ICT交易法 |
| 低频判断节奏 | `host.py`、`supervisor.py`：盘前、触发确认、预声明管理、可选13:15重规划、16:15复盘；5m只刷新/确认，不每棒调模型 | [确认链](work/playbook_forward_confirmation_20261110/README.md)、[下午接续审阅](work/playbook_replan_audit_20261111/README.md)；下午默认关闭，独立候选不扩大上午批准 |
| 因果盲化与数据分段 | `replay_source.py`、`research.py`：2023–24 开发、2025 每候选一次验证、2026 年 1–9 月终考。每周时钟/价格变换及出站泄漏检查，登记前可检查执行分钟及换月 | [登记前预检](work/playbook_replay_path_preflight_20261127/README.md) · [历史管理](work/playbook_replay_management_20261106/README.md) · [历史下午](work/playbook_historical_afternoon_20261111/README.md)。真实 CME 周及盲化效果尚未验收 |
| 独立诊断 | 三次独立判断、每周回忆探针、预登记日期域及精确上尾概率，失败/缺失保留，不能替换原首答 | `diagnostics.py`、`diagnostic_gate.py`及[诊断与基线契约](application/PLAYBOOK_P0.md#独立判断回忆探针与基线)；工程替身不证明模型随机性合格 |
| 两步复盘与隔离 | `operator review-first-answers` 只读交付首答与原快照，供首轮人工核对。`process_reviews.py`、`forward_review.py`、`review_catalogue.py`及历史研究命令沿用先过程后结果，只生成待审假设 | [首轮 Paper 核对](work/playbook_paper_readiness_20261120/README.md)、[历史模型复盘](work/playbook_model_review_20261110/README.md)、[前向复盘](work/playbook_forward_review_20261110/README.md)、[多快照目录](work/playbook_review_catalogue_20261110/README.md) |
| 预登记对照与跨域比较 | 机械全做、匹配主臂放行数量的随机跳过；固定全集/种子/同窗，三臂各自风险前缀 | [前向与历史比较](work/playbook_forward_comparison_20261111/README.md)、[管理归因](work/playbook_management_comparison_20261111/README.md)；缺证不算零，管理不增加开盘样本数 |
| 历史归档和报告复算 | `replay_comparison.py`从一次核验的原行情快照、原首答与冻结模板逐日重算三臂，包含确认/下午回执。批量模型回放的盘中事件检查也按批次只校验一次归档 | [报告复算](work/playbook_report_integrity_20261116/README.md) · [批量回放入口回归](work/playbook_replay_batch_scan_20261130/README.md)。临时磁盘索引退出清理，缓存仅保留最近场次 |
| 策略发布与工程补丁 | `releases.py`、`patches.py`：每版最多3处声明改动，v3候选绑定验证；补丁捕获原输入/工具/答复并复算执行，原生执行另有约束 | [v3发布门禁](work/playbook_validation_release_20261115/README.md)、[补丁证据](work/playbook_patch_20261105/local_verification.json)；发布须明确批准，旧v2仍可审计但不能认证新改版 |
| API、CLI、推理与额度 | 显式冻结后端和推理档位，同一完整材料、原批准额度、请求摘要和首尝试。`settle-paper-attempt` 用原账本封存中断结果及原扣额，追加 Paper 失败回执 | [双后端](work/playbook_cli_20261107/README.md) · [推理档位](work/playbook_reasoning_20261106/local_verification.json) · [中断结算验收](work/playbook_attempt_settlement_20261127/README.md)。真实缓存、延迟、用量和日成本待实际批次 |

## P2：本地原生执行能力

| 要求 | 当前实现与入口 | 已有证据及限制 |
|---|---|---|
| 签名、账户和意图 | `venue.py`、`account.py`、`execution.py`：专属账户/网络/签名者/资产绑定、稳定客户端ID、nonce。明确在发送前过期的动作释放认领，真正未知的提交继续对账 | [P2契约](application/PLAYBOOK_P0.md#p2-本地执行接口) · [发送前过期验收](work/playbook_p2_unsent_20261126/README.md)。未启用真实账户 |
| 价格精度 | 写入 P2 意图前确认冻结结构价符合场所精度。确定性保护限价及紧急、时间减仓价格兼顾项目 tick、场所网格和滑点边界 | [本地及安装后验收](work/playbook_venue_grid_20261127/README.md)。场所实际受理待测试网核验 |
| 部分成交与独立保护 | `execution.py` 和 `execution_host.py` 按最新仓位补装保护，独立止损完整覆盖后撤剩余父单。若部分成交尚无独立充分保护且标记价已触及或穿过止损，持久记录后先以只减仓 IOC 退出，确认空仓再撤余单 | [穿止损多空和撤单竞态](work/playbook_p2_crossed_partial_20261128/README.md) · [高频保护对账](work/playbook_p2_reconciliation_20261126/README.md)。真实场所执行仍需独立验收 |
| 减仓、管理与现金账 | 确认实际成交驱动目标/管理，reduce-only IOC、最小重试间隔、止损只收紧、逐笔费用和资金费核算。`--settle-model-reviews` 在账户交接时封存原复核的未知预算结果 | [管理接口](work/playbook_management_20261106/README.md) · [原生复核中断验收](work/playbook_native_attempt_settlement_20261127/README.md)。真实仓位不借用 Paper 触价，现金不明阻止新交易 |
| 原因果回执与版本交接 | `execution_service.py`只读原Paper/模型账本，复算激活和失效。仅管理模式可在确认空仓后完成旧现金结算。旧意图、管理和现金账处理完毕后，重新查询账户并验证快照时效再交接 | [失效与重启验收](work/playbook_invalidation_20261126/README.md) · [恢复和交接验收](work/playbook_p2_recovery_20261126/README.md) |
| CME执行备选 | `cme_execution.py`只定义未来期货适配与数量/规格接口，符合原计划的接口范围 | `tests/unit/test_ict_cme_execution_interface.py`；没有CME经纪商账户或真实执行实现，不能把此接口写成已接券商 |

## 交付、清理与仍需完成的验收

| 项目 | 当前状态 | 下一步及证明条件 |
|---|---|---|
| 本地独立安装与配置 | 当前本地安装包（`work/playbook_reference_roll_20261201/install-bundle.zip`，仓外打包产物由 `.gitignore` 排除）修正 CME 换月时的旧点位交互及其模型视图，包含首轮 Paper 跨日退出修复 | [Windows 隔离安装核对](work/playbook_reference_roll_20261201/README.md)绑定当前包摘要。Trade.xyz 最近成功读取的[官方时段](work/playbook_linux_venue_grid_20261127/calendar-source-recheck.json)核实了 2026 年。11 月 28 日重查页面返回 403，2027 年时段继续待核。[公开复查](work/playbook_handoff_20261129/public-market-recheck.json) |
| Linux安装 | 当前换月修复包在 Ubuntu 24.04.5／CPython 3.12.3 通过全新安装、锁定依赖检查、源码与资产核对及 Linux Codex CLI 隔离，与 Windows 安装身份一致。[当前 Ubuntu 回执](work/playbook_reference_roll_20261201/ubuntu/vm-result.json) · [安装探针](work/playbook_reference_roll_20261201/ubuntu/probe.json) | VPS 专用登录和持续运行随实际部署验收 |
| 公共连续供给 | [纽约上午短测](work/playbook_morning_pair_20261127/README.md)在 Paper 入场窗口核对两个市场各 5 根分钟棒，收盘后 1.291 至 4.372 秒进入宿主，11:20 收盘后 2.937 秒双市场 5m 数据齐备且 15m 背景可读。[真实停机补采](work/playbook_public_restart_20261127/README.md)用原版本与资料路径为两市场各补 28 根并保留旧记录，当前版本可从同一公开归档另开会话 | 按用户要求长时间观察留到 VPS，继续核验上午持续覆盖、断线恢复及日历供给。短测使用公开行情，模型、账户和订单均未启用 |
| 首轮 Paper 成本 | [已实采纽约上午三次](work/playbook_morning_cost_20261127/README.md)，两标的 Growth Mode 开启，XYZ100 价差 1–2 点。按公开费率复算 0.1R 闸门，其中 2 次资金费情景 Paper 需 42–53 点，P2 IOC 需 47–59 点 | 采样为提前收市日。盘前依核实的公开费率及经审核的滑点、资金费假设绑定政策。宿主在实际运行时采集当日报价并复核场所费率参数，在接纳模型答复时再次查价。真实账户费率与滑点另行核验。[首轮操作顺序](application/PLAYBOOK_P0.md#一次性首轮-paper) |
| 真实历史与专业能力 | CSV 导入、盲化日循环、复盘、诊断和对照已实现并完成本地工程验证。复用两次公开行情的原截止点，独立核对双标的 146 个高低点窗口、132 个开盘点位、70 个应缺项窗口及 292 个点位交互。[前向时段对照](work/playbook_public_time_audit_20261201/README.md) · [穿越及缺分钟对照](work/playbook_public_interactions_20261201/README.md) | CME 采购不在本轮范围。真实历史周、完整 20 日时间图验收（含 DST 与假日）、模型专业判断与回忆诊断仍待真实样本 |
| 提供方表现与调用经济性 | 用户已批准一轮独立 Paper，最多两次 `gpt-6-luna/xhigh` 模型分析。本地已验证一次性登记和领取机制，实际首轮尚未登记或调用。历史七笔占额、26 份材料摘要一致，原运行库尚未找回，旧批次保持暂停。[首轮实现](work/playbook_first_paper_budget_20261129/IMPLEMENTED.md) · [预算备份核对](work/playbook_budget_backup_20261128/README.md) | 在目标机选定日期、完成专用登录，盘前绑定已核实费用政策并登记实际首轮批次。启动后由宿主核对当天行情和费用，保存实际交付、缓存、延迟和用量。[首轮操作顺序](application/PLAYBOOK_P0.md#一次性首轮-paper) |
| 工程用例与容量 | [契约复核](work/playbook_contract_recheck_20261125/README.md)通过 30 个独立成交算例、原协议 1,000 组状态及精确恢复。35 天构造输入的事实单约 1.25 秒。两个真实上午归档的开盘请求约 52.2–54.8 万字节。离线代理估算 Brief 约 12.5–13.7 万 token，MCP 实际文本块约 20.7–22.2 万 token。[请求容量](work/playbook_request_size_20261201/README.md) · [MCP 文本及无损编码对照](work/playbook_mcp_context_capacity_20261201/README.md) | 两例均通过本地字节门禁，代理估算明显高于原 Brief 1.2 万、盘前 6 万 token 目标。实际模型上下文、用量、20 日分布及 VPS 端到端耗时仍须运行核对 |
| 真实执行与交易优势 | P2 本地接口已实现。11 月 30 日纽约 11:59 的测试网公开快照显示 XYZ100 买卖价差 4,113 点，SP500 仍标记下架且无买卖档位。账户与订单生命周期未验收 | 双标的 Paper 使用主网公开行情。开始 P2 前需要另行授权、满足 P2 条件的常规模拟盘批次及原回执，并在拟运行时段复核测试网盘口。检查同一计划的部分成交、保护、撤改、断流、资金费和最终排空。[执行接口与证据](application/PLAYBOOK_P0.md#p2-本地执行接口) · [纽约 11 月 30 日测试网公开快照](work/playbook_testnet_market_20261201/observation.json) |
| 清理与维护 | 此前授权的 7 个旧 ICT 测试缓存和本次单独授权的 `.ict-wheel-20261109` 均已清理，Ubuntu 验收临时目录和下载缓存已清理 | [本次旧 wheel 清理回执](work/playbook_handoff_20261129/old-wheel-cleanup.json) · [当前 Ubuntu 临时目录清理](work/playbook_reference_roll_20261201/ubuntu/cleanup.json) · [此前 7 个旧目录回执](work/playbook_completion_audit_20261117/authorized-cache-cleanup.json) |

## 知识与旧路线兼容边界

0.6.1固定来源保留661单元、178例用途、13 UK及20概念；0.7应用版含17自足AK、62应用处置、5独立机制例和25导航项。原5缺证与62未决是来源审计状态，应用处理不恢复未知原话/成交，全部旧案例仍缺可核OHLC/cutoff。用户不再供料，公开补证按[自主补全评估](research/autonomous_knowledge_completion_20261102.md)及[知识计划](KNOWLEDGE_PLAN.md)处理；取得新证据走新发行，不覆盖旧来源。导航、hash或搜索为空不能授引用或扩大作者范围，完整AK及必要闭包可以直接应用。

旧OKX/curated真实模型入口已经退休，只保留观察、原记录读取、离线诊断及 `--recover-only` 原回执/保护恢复。旧回顾模型诊断API/CLI也在读取输入、创建目录或冻结任务前拒绝，[清理与36项相关验证](work/playbook_legacy_diagnostic_20261117/README.md)保留原失败反例与诊断原件。旧N1–N9阶段状态不再作为XYZ路线当前待办：其分页交付、标准比例毛R、watch/复查期限和本地生命周期仍按原冻结协议解释，不移植为新路线的执行或性能结论。兼容操作见[运行说明](../pa_agent/ict_bot/README.md)，原七槽、二十总限、state/runs、首尝试、管理预留及未决恢复规则见[批次契约](application/RESEARCH_BATCH_AND_PREFLIGHT.md)。历史已知费用/用量之外的部分不补零，失败不能冒充市场wait或零收益。

长期资料的职责由[文档规范](DOCUMENTATION.md)维护。当前说明精简不删知识前提、反证、案例、原音/原图或必要HTF；运行无图、不为省token以top-K替完整闭包。旧记录不迁移，PA/VPA权限和用户无关修改不触碰，账户/模型/VPS实际启用与工程准备分别验收。原阶段日志、旧状态表与唯一规则的迁移见[本轮范围整理](work/playbook_scope_reconciliation_20261117/README.md)。

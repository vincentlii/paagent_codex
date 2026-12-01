# 前向事实观察与冻结登记

本页说明已实现的观察与登记接口。首版范围以[简化方案v1](../../实施指南简化.md)为准，安装状态、实际运行和证据见[当前交接](../knowledge/current-status.md)。

Host在新net_rr_v1任务中登记真实cohort的运行资格。应有时段是配置允许运行的UTC小时网格，不是伪造的行情；首次cohort确定前不倒填，暂停/关闭/禁用品种关闭窗口，未关闭窗口跨重启保留停机缺口。近24小时应有覆盖与已登记任务成功率分列；任务/来源失败、限流、熔断、预算和排队延迟分别展示。低覆盖和真实已持续一小时的熔断产生Host WARN。冷启动无成功耗时样本时采用显式300秒运行预算，已有样本则用同资产/cohort最近20次成功耗时的nearest-rank p90；它是调度预算，不是市场交易Gate。

现代账本的覆盖和预算估计以报告/准入时已经收到的完成回执为准。晚到或未知回执不提前贡献成功、失败分类或耗时，诊断会单列有多少此类时段及多少旧账本行。看板分别显示排队与任务执行的p50/p90。Worker明确报告未登录或认证过期且连续观察跨满一小时后，Host可在本地日志发WARN，看板同时显示。最新样本须在90秒内，观察断档或Worker重启后重新计时。

覆盖保留兼容的限流、熔断、预算、其他四类汇总。安全细项可区分额度耗尽、普通限流、连接故障、HTTP服务不可用、认证、调用超时和未知。明确的Host周期预算停止属于预算。旧账本没有结构化分类时保留兼容读取，陌生错误不推断网络或额度原因。此处告警通过Host本地日志与看板呈现。

前向性能报告的尝试明细可读取角色的 `process_ms`。采用 `stable_forward_evidence_v1` 的失败角色若有完整MCP响应审计，还可读取 `last_evidence_to_process_end_ms`。它表示最近一份成功且已序列化的响应对应审计时点到CLI退出或超时返回的间隔，涵盖后续传输、推理及进程退出等待。没有完整审计、时钟越界或缺少进程终点时保留未知。成功角色仍按既有 `last_evidence_to_final_ms` 口径记录，失败时没有最终稿便不补值。

尝试明细中的 `mcp_baseline_receipts` 来自同一冻结任务成功组装、已序列化的角色基线。超时后仍可保留正向回执。历史尝试及没有基线回执的尝试保持未知。这个计数只证明 Host 侧已有响应，模型是否读完和分析是否通过仍按各自回执判断。

基线候选默认使用联合 Stage 2 `xhigh`。本轮性能验证候选显式生成 `high` 模板，按新指纹冻结并记录独立 cohort。Fast 关闭，Demo 入场保持关闭。命令只向标准输出写出模板，现有控制文件可通过 `--control-state` 提供名义金额和有效期来源。

```text
python -m pa_agent.operations.forward_candidate --joint-stage2-effort high
```

使用命令行 `--once` 做隔离分析时，控制、Codex工作目录、记录和执行目录均来自本次试跑，执行配置和Demo Worker不加载。隔离控制设为 `running`，按本候选Profile冻结三品种任务。已经暂停的常驻 Host 使用看板的“Run Once”。手动运行只计入试跑回执，正式V02的20次完整自然样本按登记窗口统计。

首次受理任务的首份终态在独立表留存。看板分列首次终态、同任务重试成功和后续快照修订成功。查询两个回执之间的时点，可看到当时已经收到的首次结果。历史旧行缺首次回执时标为未知。正式覆盖按首次受理任务的可见成功结果计每个source-close，同一个任务预算内重试成功仍计同一时段，修订成功另列。

## 数据与复盘

Demo交易总览的执行复盘分别列`entry_rejection_code`、`protection_rejection_code`和`emergency_rejection_code`，以及`exit_order_type`和`exit_path`。新确定拒绝在原腿响应的`_rejection`保留数字码、来源及接收时钟，旧缺失保持未知。带原生保护的入场被拒仅归属入场，附件未执行不计作独立保护拒绝。参数不一致和GET未知须核对实际委托，不能由拒绝码推算缺失的保护或成交结果。

新状态仅写入PA_AGENT_HOME：`forward-observations.sqlite3`保存目标闭盘路径、双边报价和`forward_trade_reviews_v1`事实投影；`forward-freeze.sqlite3`只存显式登记的冻结定义及开始/结束事件。原分析/成交/反事实表不混写；读取报表不创建这些数据库。

公共观察器是独立、最多一条在途的后台任务，每五分钟最多采样三个品种；不在模型或订单管理线程中等待。每轮独立公共HTTP client，无账户或凭据读取。目标请求沿用Demo环境标记；接口不可用、无确认闭盘、来源/品种/时间不匹配时不补路径。不向普通PA Stage1/2提供这些量价/执行观察。端点/环境及实际Demo路径的现场验收仍未完成，不能以合成传输测试代替。

独立源行情观察先取Binance服务器时钟，再以同一cutoff抓取1h闭盘棒，按原任务真实provider/venue/产品身份推进显式新回放。无需再次调用模型或等待下一条record入库，Host暂停分析期间也可继续观察结果；未确认、缺棒或来源不符不造结果。`AnalysisAuditStore.advance_forward_outcomes`只选择已冻结limit_ohlc_ttl_v1/stop_limit_ohlc_bound_v1的新索引行，旧回放版本、人工analysis_outcomes及原record不重写。普通限价同棒入场/退出即使开盘可触及也继续保留保守ambiguous，不把OHLC视为队列成交证明；这比指南的同棒止损优先假设更严格，首版不增加隐含成交假设。stop-limit越限不成交仍按已校订协议，拒绝指南中“穿越即成交/按更差开盘价追入”的假设。

双边quote只有原始exchange时间均真实、相对接收时钟不旧于5秒、互差不超过1秒且品种映射一致时才算时间可比；这是有限时间差的公共book比较，不是精确同时成交或实际滑点。源收盘与后来目标ticker保留原有异步偏差标签。同一完整小时两边OHLC分别报告是否包含entry/SL/TP价位，单边触价仅说明该产品的路径。按cohort/产品导出基差p05/p50/p95；近期上限100000条，有界截断会标明。

新前向任务在市场准备线程封存前通过独立公共client采一次双边报价，首份结果以task/snapshot/cohort绑定写入`forward_frozen_quotes_v1`。每侧保留各自exchange和主机接收时钟。报告的`basis_near_snapshot`只使用已绑定、当时可知的冻结回执。收盘价对目标盘口中价的异步偏差列在`source_close_to_target_mid_bps`。单边失败保留可用一侧，过期和缺失留原因；旧任务无回执时该字段为空。基差分布按报价协议、cohort和产品分组，历史聚合时钟协议独立展示。

逐笔`submission_quote`记录实际调用入场client前的主机时钟，以及执行快照已收到的目标产品ticker。可查bid/ask/last、报价时间、接收时间、新鲜度与缺失原因。回执在报告时钟已知且与请求和入场腿一致才可读取。`basis_near_submission`单列提交时已知、5秒内的双边观察及其时间差，依赖有效提交回执。未知ACK可以有提交观察，成交仍由独立事实核验。

新任务的`commission_entry_basis=worst_stop_limit_v1`将突破净RR核算绑定到最坏允许入场价。原Stage 2记录的`execution_disposition.checks.commission_net`分别保存`trigger_price`与`commission_entry_price`，可与Intent的`entry_limit_price`、Worker请求价及实际成交比较。原SL/TP与主观概率可从原候选复核，费用资格仍为确定性执行处置。

`expected_cost_groups`读取经校验的分析资格审计，使用正式报表的首次受理时段及窗口分组，可在执行账本缺失时显示被抑制的候选。按组列净RR、净收益/R、胜负费用/R分布、未知资格和抑制原因。每组最多展示三份离净RR门槛最近的案例，含核算入场价、结构SL、TP、费率与门槛。0、1、2 tick仅模拟市价止损在固定佣金下的价格偏离。实际成交、佣金与资金费沿各自的账本来源，报告截断状态适用于这一汇总。

`actual_groups`按cohort、执行产品和Intent版本展示有成交的账本平仓及已知子集的毛R、佣金后R和佣金/R分布。毛R与佣金后R共用实际入场数量乘冻结候选入场至结构SL的距离及合约乘数。数量归属、平仓终态、交易所成交时点和接收回执均可核对时才显示毛R。逐笔USDT佣金不全时仍可显示毛R，佣金后R保持未知。分组使用有界执行账本，和正式时段ITT分开。

`market_stop_deviation`要求同计划退出分类回执在报告时钟内可核验且无冲突，实际子单类型为market。比较SL成交加权均价与冻结触发价，正数表示不利，负数表示更优。显示原价差、USDT、R和有冻结tick时的tick数。这个偏离含触发至成交间的价格变化，不具备同步盘口滑点归因。无完整分类或混入未分类退出的计划保持未知。资金费沿交易总览的模拟账户账单汇总，逐笔资金费未知，未计入毛R或佣金后R。

报表及看板的`basis_touch_groups`按cohort、源/目标产品、Intent协议、入场类型和报价锚点汇总已绑定计划。每组只使用双接收时钟的新版可比报价计算p05/p50/p95，旧报价可在原协议分组查看。冻结报价与提交前附近采样分开。入场、SL、TP1各自按完整小时路径事实分层；突破入场取冻结触发价。每个价位按计划等权，小时数用于展示配对、缺失、待收盘和部分边界覆盖。出现单边触价即可记录这条已见事实。只有所有应配对的完整小时已知且至少有一个完整小时，才判定该完整小时范围内没有单边触价。报价未知的计划仍计数，触价事实与成交、费用或独立样本数分别核验。

复盘只复述当时canonical Setup、失效、watch_points及VPA/联合解释。入场/退出棒数和结果已知时间来自归属已核对的成交及真实接收回执。可靠、连续且完整覆盖持仓的同执行产品路径可算MAE/MFE；柱内起止、分时建减仓、缺棒、冲突或未知归属均逐字段保留unknown/ambiguous。退出后从下一个完整小时开始观察5棒，未完整观察不补“未触及”。MAE/MFE的R是实际入场均价至冻结SL的价格距离；净R另以成交数量乘冻结候选entry–SL及合约乘数为风险单位，费用不重复扣除。

已过期但未入执行库的计划从显式dispatch marker和绑定Worker回执复盘；只有已确认拒绝、无请求/归属冲突且账户账本已绑定才能确认零成交。只有marker、缺回执/缺账本或仅有分析候选时保持未知，不因时间经过自动算0R。实际成交、OHLC反事实和正式时段统计分路；原始概率只提供分箱、Clopper–Pearson精确95%区间、Brier/ECE与低样本提示，不拟合或回写模型概率。

概率事件固定为已成交后TP1先于SL。实际标签要求完整归属的已决成交及报告时钟内已收到的TP/SL分类回执；每笔退出须有一致分类。逐笔`tp_first_label_known_at_ms`记录该标签已知时间，缺失、混合或冲突通过`tp_first_label_reason`说明。费用未知可有已确认的事件标签，净R继续为空。反事实标签要求支持的TP1闭盘回放、严格较晚的退出棒及真实已知时间。未成交、同棒顺序不明、额外退出或无法证实先后的记录保持未知。原p的分箱区间仍是描述性二项区间，区块依赖另见净R统计。

覆盖、正式时段、冻结完成数及反事实统一选择同source-close首次已受理任务；更早的queue_full等准入失败不能吞掉后来首次受理，后来的修订成功也不洗掉首次已受理失败。修订恢复成功另列`later_revision_success_closes`。缺少真实接收时间或结果接收晚于报告`now_ms`时，净R与TP/SL标签不计入当时已知样本。反事实缺失败任务的版本归属/完整研究分母时只给版本化已知子集均值，ITT及区间为空，并列未归属/缺失注册时段数；不能把子集均值当完整总体。

新`forward_freeze_v3`还在登记时冻结`counterfactual_policy`。集成政策`bounded_entry_ohlc_family_v1`事先映射普通限价、突破和无订单的具体回放协议。其完整反事实报表按该冻结窗口及品种纳入全部应有时段，失败、缺失和未决留在分母，各行与`component_versions`保留具体协议。原始候选被有效处置抑制时，采用已冻结的无订单结果。净R依原每腿费用函数计算；交付、expiry、价格或版本矛盾的候选保持未知。旧登记继续提供原版本的条件子集。两类反事实在看板上显示各自假设版本及分母依据。

可选复盘写入或观测资格存储故障不会中断Host运行。报告明确标记存储不可用；资格账本发生故障后本进程不再声明完整ITT或覆盖达标，须排查恢复后重新核验。它不改变原订单管理、失败结果或重试停止事实。

完整导出使用安装包内的`python -m pa_agent.operations.forward_report --help`，显式提供分析、监控、执行数据库路径，观察/冻结数据库和Demo spool根路径为可选参数。`--lookback-hours 672`查看四周应有时段；缺少执行数据库不妨碍已完成的等待分析进入正式时段统计。只有分母已登记、未截断且所有结果可决时才给完整ITT均值和区间。

V02使用同一导出入口，另给`--freeze-db`与`--performance-freeze-id <freeze_id>`。这个区段按登记窗口的实际开始和结束截取应有覆盖与任务回执，关联资产、来源、venue、周期、cohort及source-close。首次受理任务由常驻服务自然调度完成的三角色成功链才进入性能百分位，同一时段最多计一次。自然调度的成功重试沿同一规则入样。尝试明细与`attempt_origins`标出自然、手动、未知来源。命令行`--once`和看板“Run Once”均属手动，旧回执未标记来源时保留未知。窗口内所有实际尝试和已收到的用量仍进入全量统计，覆盖仍按既有资格时段和实际结果报告。报告给出队列、执行和角色延迟，以及实际输入、缓存、输出及总token。可复核的用量子集有单独合计，先前传输尝试用量未知、回执缺失、在途或截断时相应全量合计为空。供应方未报告的美元成本为空，交易成本/R见执行报表。20次完整样本和p50/p95门槛仅描述该窗口，需与同期覆盖一起读取。阶段验收还需要真实V02运行。

V02报表的`successful_full_chains.status`在至少20个完整自然样本后判定账本完整性及分析用时p50/p95。Token的已知／未知数、分位与按角色用量保持独立观测。结合`coverage`及实际模型的证据交付和专业输出复核验收。可使用执行禁入的独立V02窗口；该窗口与正式28天Demo前向分别登记和报告。

`performance.coverage.groups`保留预登记cohort。`other_cohort_groups`显示登记资产在同一窗口内进入其他cohort的资格时段，例如执行端费率或tick暂时不可得。按回执核对分组变化的原因和总覆盖，其他cohort的成功、用量和结果仍与本候选的百分位及样本数分开。

`performance.all_attempts`汇总已登记cohort。`performance.window_attempts`另按登记的品种、来源、venue和周期统计同窗全部cohort的实际尝试，包含费用或tick变化后的尝试。该汇总保留已知用量、未知总量、失败原因及账本完整性，`other_cohort_attempts`提供可归因的逐次回执。收窗时核对20次完整自然分析的登记分组计数与全窗口实际成本。其他cohort的尝试不进入登记分组的成功数和耗时百分位。

禁入采样时，先核对实际安装提交、应用的Profile、Fast关闭及Demo配置`entry_enabled=false`，再从三个真实冻结任务提取锚点。用独立登记库保存V02，锚点保持实际取得时间；正式前向登记库留待另行启动。通过正常常驻调度采样，运行中核对`successful_full_chains.count`、三品种应有覆盖、失败和重试。达到采样条件后恢复暂停，等待已受理任务终态，使用实际结束时间收窗并导出。最后确认禁入、队列已空、当前对账完整及空仓空单。禁入期可能产生未提交的候选，须等原有效期内进入终态后再准备正式切换。

历史冻结窗口用结束时间截取时段及任务回执，用导出时钟校验资格账本心跳。收窗后正常记录的同一cohort心跳或暂停可用于确认原资格区间，新增时段及迟到的分析回执不进入已结束窗口。若资格时钟晚于导出时钟，应有覆盖仍为未知。

额度耗尽后先收窗、排空并按已关闭窗口导出真实分母和所有失败。后续开窗前，读供应方当前额度与重置时间，复核分析暂停、Demo禁入和新鲜完整对账。若现装提交、实际应用Profile、Runtime/知识摘要、Fast、执行政策和资产cohort一致，可用原三条真实受理的冻结任务重新预检。每条锚点须读回冻结内容和摘要。锚点只证明身份，既往分析成功与否照原账本保留。通过预检后以真实登记时间生成新的冻结ID，待实际启用时登记开始时间。旧窗结果和新窗计数分别保存。`bc9bb2b` 曾在第104代暂停下用原三条冻结任务验证新定义可生成，预检未新增登记或调用模型。[现场收窗及额度读回](evidence/pa_vpa_v1_v02_bc9bb2b_window_closed.json)

正式汇总同时列已知平仓数、扣费盈利/亏损/持平及费用/R的min/mean/p50/p90/max。`forward_freeze_v2/v3`固定`overlapping_opportunities_v1`统计规则、种子0、1000次抽样及最低10个可复算区块。正式时段等权，同品种重叠半开区间传递合并，同一冻结窗内跨品种同收盘共用区块。持仓延续过入场TTL时，以真实已确认退出延长区间；等待时段视为收盘时点。报表逐冻结窗口列依赖区块，完整导出保留成员与边界。报告时钟范围须覆盖冻结起点且具备完整资格、已知结果及边界才给区间。观察超过24小时后，可用`--lookback-hours`覆盖冻结起点。v1旧登记继续读取原定义。

研究契约参考为300个独立快照与100个已决结果。前向时段数、跨币同收盘数或四周天数均单独展示。当前未开始观察，参考数尚无真实样本可对照。

## 冻结窗口

安装后使用`python -m pa_agent.operations.forward_freeze_cli --help`；仓库工具`tools/register_forward_freeze.py`是同一入口的薄封装。

1. 使用同一候选、Profile和政策实际受理的冻结任务，每个Profile品种选一个。用[已验证备份](../linux_headless_deployment.md)中的`monitoring.sqlite3`副本，按调度回执的任务ID传入`--monitoring-db <副本>`及每品种一个`--task-id <ID>`。运维也可在副本中用下方查询核对任务ID、品种和cohort。仅有调度回执、缺少实际冻结内容的任务不可做锚点。已有可信的任务导出文件可继续使用`--frozen-task-file`（包含`payload_json`、`payload_digest`的对象列表）。
2. 同时传入`--profile-file`、`--execution-policy-file`、已核验候选的`--source-commit`与包含Runtime和知识的联合清单SHA-256 `--runtime-assets-digest`。CLI读取账本时校验冻结原文、摘要和调度身份，与导出文件共用原有Profile、政策与覆盖校验。默认只预检、输出prepared定义，不建库、不启动任务。输出只含登记所需的定义与身份摘要。Fast默认关闭且须和全部锚点一致。
3. 明确登记才加`--register --registry-db <PA_AGENT_HOME下的forward-freeze.sqlite3>`；登记仍是prepared。commit与发布清单摘要由操作者对照候选manifest核验，CLI不把声明冒充现场验真。
4. 实际开始观察时独立执行`--start <freeze_id> --registry-db ...`；默认为当时Host时钟，也可显式提供真实事件时间。更换版本/政策先以`--end <freeze_id> --reason ...`结束原窗口，再登记新定义；已结束同ID不可重开，重叠资产范围拒绝重叠窗口。
5. `--list`只读；看板展示commit、完整Profile/政策、Runtime/知识摘要、cohort、登记/起止及去重已登记时段数。prepared不生成开始时间或样本数；锚点早于窗口开始不回填为前向样本。同收盘跨币的时段数不是独立市场样本数。首次复盘提示28天，不以天数代替有效样本证据。

```sql
SELECT j.task_id, j.symbol, j.cohort_id, j.snapshot_hash, j.task_created_at_ms
FROM monitoring_jobs AS j
JOIN monitoring_frozen_tasks AS f ON f.task_id = j.task_id
ORDER BY j.task_created_at_ms DESC
LIMIT 30;
```

2026-11-29，目标Ubuntu的公开行情、账户只读预检与12个mixed-exit/trigger组合已有现场回执。独立V02使用现装版三条真实受理任务作为锚点，按授权恢复分析调度，Demo持续禁入，正式V04依然待显式启动。开始时20个合格自然样本的计数为零，三个手动锚点保留原身份。账户风控、持仓复核、拟合、额外市场源和实盘仍依v1后置。[现装版安装](evidence/pa_vpa_v1_i12_d5b8826_paused_install.json) [订单矩阵](evidence/pa_vpa_v1_v01_d5b8826_trigger_rechecks.json) [启窗回执](evidence/pa_vpa_v1_d5b8826_live_analysis_open.json)

2026-11-30，原窗口因额度耗尽关闭并由 `96d918f` 的隔离读取器归档。9次自然尝试中7次完成，另有1次Stage 1超时和1次额度耗尽。7/20和77.8%覆盖低于验证口径。未来采样单独登记固定候选，同一统计继续携带失败、缺失用量和未通过边界。收窗后的分析已暂停、Demo禁入及空仓空单，正式V04仍无活动窗口。[关闭回执及统计](evidence/pa_vpa_v1_v02_d5b8826_closed.json)

合并候选 `dab0e3e` 的安装包本地演练验证了20条样本时仍在途，以及额度不足提前结束两条路径。达到样本目标后先暂停并核对全窗在途数，排空后使用实际结束时钟。额度提前结束时仍导出并保留样本不足与未知用量。演练数据为合成回执。[合并候选演练结果](evidence/pa_vpa_v1_v02_dab0e3e_closed_loop_rehearsal.json)

公共数据协议核对来源：[Binance USD-M Market Data](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data)、[OKX API文档](https://www.okx.com/docs-v5/en/#rest-api-market-data)。这些文档只支持接口实现，不能证明本机或VPS已获得真实可用数据。

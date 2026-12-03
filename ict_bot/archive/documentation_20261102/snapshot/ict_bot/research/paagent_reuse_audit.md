# 独立 ICT bot：PA Agent 平台复用核查

核查日期：2026-10-27。源码基线：`19e14a395147ecfb45d1495cb0db7370a2556648`，branch：`codex-analysis-backend-v1`。

本文件只记录源码核查和建议方案；未实现 ICT runtime、角色、执行契约、账户切换或 Dashboard 入口，也未调用模型、部署或下单。当前已有 `AGENTS.md`、`docs/knowledge/README.md`、`docs/knowledge/research-and-evaluation.md` 及旧 ICT 可行性报告的工作区改动予以保留。

## 1. 结论

可以建设同仓库、同看板的独立 ICT bot，并复用已有行情、闭盘快照、模型传输、调度、执行账本和对账机制。现有系统不是可直接注册新策略的插件平台：PA 理论、角色、账户控制和 1h 执行协议在多个入口中有明确耦合。合理路径是新增一个薄 ICT 应用，复用已验证能力，并在明确的边界增加小型 adapter；不先做全仓库平台化重构。

首版建议：独立 ICT 分析身份与状态目录；使用已有 OKX Swap 公共行情；以一个执行账户、一个执行 Worker、一个账本、一个有效策略所有者推进 Demo。若不新开账户，PA 与 ICT 采用“暂停新入场 → 管理旧计划至排空 → 完整新鲜对账 → 切换执行 epoch”的独占切换。两种策略可同时只读分析，但不得同时写同一个执行控制文件或共享净仓执行权。

## 2. 复用清单与源码证据

以下“直接复用”仅表示函数承担的职责可保留；不代表现有 Dashboard 已能选择 ICT，或现有 Frozen Job 已接受 ICT 角色。

| 能力 | 当前接口与源码 | 处理建议 |
|---|---|---|
| 公共行情、合约约束 | `OkxSwapSource`、`current_identity()`、`current_instrument_spec()`，`pa_agent/data/okx_swap.py:21`；`create_data_source()`，`pa_agent/data/factory.py` | 直接复用 OKX 低周期读取及真实 tick/lot 等事实；不写第二套交易所行情连接器 |
| 仅闭盘分析框架 | `KlineBar` / `KlineFrame`，`pa_agent/data/base.py:13`、`:62`；`build_analysis_frame()`，`pa_agent/data/snapshot.py:213` | 直接复用闭盘选择、排序与输入框架；EMA/ATR 是可选事实，不应因此成为 ICT 决策前提 |
| 输入质量、来源身份 | `validate_analysis_frame()`、`validate_snapshot_identities()`，`pa_agent/data/validation.py:30`、`:233`；`ResolvedInstrumentIdentity`，`pa_agent/data/contracts.py:12` | 直接复用数据几何与来源校验；同名资产、不同 venue 不能合并成同一事实身份 |
| 快照封装、digest | `build_snapshot_bundle()`，`pa_agent/data/snapshot_bundle.py:68`；`canonical_market_snapshot_hash()`，`pa_agent/data/snapshot_identity.py:39` | 可复用序列化、同源与哈希原则；现有 bundle 只有当前周期和一个 HTF，不直接代表 ICT 多周期 packet 已完成 |
| 有界 FIFO 调度 | `AnalysisTask`、`MultiAssetAnalysisScheduler`，`pa_agent/monitoring/scheduler.py:52`、`:211` | 复用队列机制；新增 ICT handler、任务冻结与身份，不复用 PA orchestration 冒充 ICT |
| 模型调用传输 | `AnalysisRoleBackend`、`AnalysisRoleRequest`、`DirectAnalysisRoleBackend`，`pa_agent/ai/analysis_role_backend.py:19`、`:42`、`:63` | 可复用调用、取消、Schema 传输、用量与错误处理；角色 enum、资源权限和契约需要显式扩展 |
| 只读冻结资源 | `FrozenAgentJob`、`FrozenAgentJobBuilder`，`pa_agent/agent_runtime/frozen_job.py:132`、`:164` | 复用 digest-bound resource 模式；增加版本化 ICT role/runtime/knowledge identity，不能改写旧 Job |
| Dashboard 服务、安全控制 | `create_server()`，`pa_agent/dashboard.py:490`；`RuntimeControlStore`，`pa_agent/operations/runtime_state.py:125` | 复用鉴权、JSON 投影、原子控制写入；新增按 bot 隔离的控制与展示 adapter |
| OKX Demo REST | `OkxDemoClient`，`pa_agent/execution/okx_demo.py:157` | 复用 demo-only 签名、请求、结果不确定性处理；LLM 不获取账户密钥或下单客户端 |
| 持久意图、幂等、账本 | `DemoSpool`，`pa_agent/execution/demo_spool.py`；`DemoStore`，`pa_agent/execution/demo_store.py:26` | 复用保存后发送、查询对账、fills/bills 与 receipt 的原则及实现；新 intent 的 codec/身份/期限需版本化适配 |
| 计划保护、恢复、对账 | `DemoWorker`、`IndependentPlanManager`，`pa_agent/execution/demo_worker.py:49`、`pa_agent/execution/demo_independent.py:14` | 优先沿用同一执行所有者；需验证新版 intent 兼容，不复制出独立 ICT Worker 管同一净仓 |
| PA 理论与结论 | Brooks Router、PA Draft/唯一 PA materializer、PA Stage 2 `execution_disposition`、PA 经验/教材 | 不作为 ICT 理论 authority；不能为接入执行器生成伪 PA Setup、Gate、概率或 trace |

## 3. 行情：已有低周期能力，但当前正式链并非同源执行

`OkxSwapSource` 的 `_TIMEFRAMES` 已包含 `1m/3m/5m/15m/30m/1h/4h` 等周期。`_fetch()` 读取 OKX `/api/v5/market/candles`，以 `raw[8] == "1"` 标记确认闭盘；`current_identity()` 明确保存 `provider=okx_swap`、`venue=OKX`、实际合约和 UTC 基准。`_instrument_spec()` 从交易所返回值读取 tick、lot、最小/最大数量和合约乘数。上述能力已经存在，不必为 ICT 重写。

当前正式 Demo 入口则有另一套约束：`AnalysisProfile` 固定 `source=binance_usdm`、`exchange=BINANCE`、`timeframe=1h` 和 `HTF=4h`（`pa_agent/operations/analysis_profile.py:53`）；`compile_demo_intent()` 显式拒绝非 Binance/BINANCE 及非 1h 输入（`pa_agent/execution/demo_plans.py:37`）；`MAPPINGS` 把 Binance 的 BTC/ETH/XAU 符号映射到 OKX SWAP（`pa_agent/execution/demo_contracts.py:20`）。`DemoIntent.check()` 自身也要求 source symbol 命中该映射（`:170`）。因此“项目支持 OKX 行情”不等于“现有正式 Demo dispatcher 已接受 OKX 同源分析”。

ICT 首版宜选 OKX 公共合约行情 → 同一 OKX 合约的 Demo 执行，降低跨交易所价格/极值/FVG 位置差异。仍需区分公共行情身份与 Demo 账户成交环境，不能由相同 symbol 推断模拟成交、点差、流动性必与公共行情相同。若将来研究跨 venue 信号，必须冻结来源与目标两个身份、报价时间和价格转换政策，单列基差与执行误差；不能静默替换价格。

当前 `fetch_higher_timeframe_context()` 有意只取一个背景周期（`pa_agent/data/higher_timeframe.py:62`）。ICT 所需的多周期 packet 应在新应用内组装：每个周期保存完整来源身份、闭盘边界、获取时间、可知时间、数据质量与 digest；所有周期必须在同一决策 cutoff 下可用。不能让当前 1m 决策读取 cutoff 后才闭合的 15m/1h 数据，也不能将形成中 HTF 改标为闭盘。多周期 packet 的新身份不得重定义已有 PA snapshot hash 或历史结果。

## 4. 调度、Frozen Job 与 LLM：复用机制，分开语义

`AnalysisTask.create()` 的 `asset_key` 由 source/venue/symbol/timeframe 构成，`task_id` 由资产身份、snapshot hash 和 cohort hash 构成，未显式保存 `bot_id`（`pa_agent/monitoring/scheduler.py:107`）。PA 的 `create_frozen_analysis_task()` 还绑定 PA settings、profile、历史上下文和执行政策（`pa_agent/monitoring/task_factory.py:232`）。ICT 应有自己的版本化任务 envelope，明确 `bot_id/strategy_version/snapshot_packet_digest/knowledge_release/runtime_identity`，并拥有独立去重与恢复记录。可复用 scheduler，不应只换 Prompt 而共享旧 task/history 命名空间。

`build_headless_monitor()` 当前构造 `ProductionOrchestratorFactory`、`IndependentAnalysisHandler`、PA pending writer，再注入单个 `OfficialExecutionDispatcher`（`pa_agent/headless.py:303`）。它是 PA 应用装配入口，不是 bot factory。首版保留 PA 装配，在 `pa_agent/ict_bot/` 增加自己的小型装配器；复用实际需要的底层服务即可。

当前 `AnalysisRole` 与 Frozen Job 的 `AgentRole` 均仅含 `stage1/stage2/vpa_evidence/joint_arbiter`。新 ICT 必须显式建立自身 role、Schema、知识资源和校验边界，更新相应 allowlist 与 read-only runtime，不能把 ICT 提交为 PA `stage1` 或 `joint_arbiter`。Codex 路线仍采用“首 Prompt 只带身份/角色/索引，完整上下文作为 digest-bound 资源只读读取”的项目 North Star；Direct 路线可复用现有调用传输。两条路线均由 Host 冻结输入、校验输出和执行。

交易解释、叙事冲突、结构失效与不交易理由由 ICT LLM 根据源知识和当前 packet 判断；程序拥有事实测量、引用校验、价格/数量数学、额度和执行安全。不能为了复用 PA qualification 而要求 ICT 模型硬填 Brooks 枚举或伪造概率；是否引入 ICT 概率及净方程应在 ICT 自身决策契约中另行确定。已有佣金计算公式可复用，但它接受 PA 形状的 `decision` 和未校准 `estimated_win_rate`（`pa_agent/ai/trade_execution_context.py:90`），不能原样当作 ICT 已成立的交易优势证据。

## 5. 执行入口：应新增 adapter 的确切位置

### 5.1 当前 PA dispatcher 不能直接当通用入口

`OfficialExecutionDispatcher.submit_official()` 校验冻结执行 epoch、`AnalysisProfile`、PA record 中的 runtime 执行语义，并调用 `compile_demo_intent()`；恢复入口从 PA history/record 重新编译（`pa_agent/execution/demo_dispatch.py:193`、`:260`）。`compile_demo_intent()` 进一步调用 `official_paper_plan()`，读取 PA Stage 2 `execution_disposition`、原始/有效决策、固定 RR 与价格调整政策（`pa_agent/execution/demo_plans.py:37`）。

建议保留该 PA adapter。ICT 新增“已验证 ICT Decision → 版本化 execution intent”的薄 adapter，共享下游执行服务；不构造假 `AnalysisRecord`、不绕过 PA materializer 的权威边界，也不为 ICT 复制完整 PA 编排。初版不要求抽出大型通用平台；只定义新增 intent 所需最小公共执行数据。

### 5.2 解除 1h 绑定不是修改一个 enum

至少涉及以下现状；应由新版本/adapter 承接，旧身份与已提交旧单不迁移：

| 现有绑定 | 证据 | ICT 新协议所需语义 |
|---|---|---|
| PA-only pipeline enum、`timeframe=1h` | `DemoIntent`，`demo_contracts.py:109` | 明确 ICT `bot_id/strategy_id` 与白名单周期，不伪装 `pa_only` |
| `source_close=source_bar+3_600_000` | `DemoIntent.check()`，`demo_contracts.py:187` | 显式冻结 bar open/close、决策 cutoff、交付/激活时间；校验真实周期 |
| dispatcher 固定加 1h，TTL 单位为小时 | `trade_execution_context()`，`demo_dispatch.py:105` | ICT 执行上下文冻结绝对到期时间或独立 duration；区分信号有效期与持仓管理期限 |
| context 校验 1h 与 Binance→OKX 映射 | `frame_trade_context()`，`ai/trade_execution_context.py:138` | 新上下文按实际来源/目标 instrument 和周期验证，不调用旧函数误判同源 OKX |
| task 执行政策只接受 `limit_3bar_v1` 且必须 1h | `monitoring/task_factory.py:258` | ICT 自己冻结执行政策和版本，不复用旧政策名改变含义 |
| compiler 的 source、PA eligibility、小时 TTL | `demo_plans.py:37` | ICT adapter 独立验证模型意图、同源价格、资格和 expiry，再交公共执行层 |
| client order ID 依赖账户/cutover/task/leg/generation | `client_id()`，`demo_contracts.py:340` | 新任务身份显式绑定 bot，新版本保留幂等；旧 client ID 绝不重算 |

还需处理 reader 和管理分支：当前 spool/store 直接用 `DemoIntent` 解析；`DemoWorker.tick()` 仅在 `schema_version == okx_demo_intent_v2` 时进入独立计划管理，其他版本走旧分支；`IndependentPlanManager.accept_reason()` / `_aligned()` 也显式要求 v2（`demo_worker.py:628`、`demo_independent.py:19`、`:41`）。因此只增加 `v3` 字符串可能误入旧路径或拒绝计划。后续须明确版本分派、canary 接受范围和投影解析，并以回归验证证明 PA v1/v2 与 ICT 新版各走正确路径。

新 intent 至少需要：协议版本、bot/strategy 身份、账户与执行 epoch、任务和决策 digest、来源与目标 instrument、snapshot packet digest、bar/cutoff/交付时间、entry 有效期、side/entry/结构 SL/TP、冻结费用/合约/执行政策、内容 digest。结构风险由 ICT 判断，程序只校验数学与安全。不在本轮创建数据库 Schema 或 migration。

### 5.3 现有 sizing 和订单类型应如实继承边界

`DemoConfig` 的基线协议固定 notional=500、leverage=3（`demo_contracts.py:60`），但 `bind_demo_limit()` 优先使用已冻结任务的 `DemoExecutionPolicy.notional_usdt`，并非所有当前订单都固定 500。它按名义金额、合约乘数与 lot 向下取整，保证金用 `notional/3` 计算（`demo_plans.py:153`）。这不是基于 SL 距离的固定亏损风险 sizing。

若 ICT 首版仍沿用现有 Demo sizing，文档必须明示名义额度与实际 SL 风险的区别；若需按亏损风险 sizing，应是后续明确决策与单独验收，不能声称现成可用。共享账户还需同时约束未成交委托、已持仓与保留额度，不能仅分别检查同一份 `available_margin`。

现有新 Demo 使用普通限价入场，冻结上下文允许限价保护退出，附带保护也有建立/部分成交/退出未成交边界；`TradeExecutionContext.guidance()` 已明确这些限制（`ai/trade_execution_context.py:117`）。复用执行器不能保证 ICT 低周期策略的延迟和滑点表现；低周期上线门槛必须包括“模型交付前机会已消失”的过期比例、成交覆盖和退出未成交，不只看分析是否成功。

## 6. 同账户：唯一 Writer 是 MVP 的强边界

当前 Worker 要求 account mode `2`、`net_mode`（`DemoWorker._account_block()`，`demo_worker.py:125`）。`DemoStore.pin_account()` 把账本绑定一个账户（`demo_store.py:84`）。`IndependentPlanManager` 按各计划的已知成交归属、剩余暴露、挂起退出保留量与账户净仓对齐；反向计划/反向仓位被拒绝（`demo_independent.py:19`、`:41`）。这里的“independent”指同一执行所有者下的计划管理，不能推导为跨 bot/跨 Worker 共享账户能力。

`WorkerLock` 锁的是当前账本目录中的 `worker.lock`（`demo_worker.py:18`、`:61`）。两个 bot 各建账本会获得两把不同的锁，并不能防止同一个账户被两个 Worker 同时操作；每方还会将另一方订单/算法视为 external order/algo。单纯分开数据库、换订单前缀、限制不同 symbol，均不足以证明账户级安全。

同账户同品种在净仓模式下，反向交易会净额抵消，交易所仓位本身没有 bot 归属；保护单对共享暴露的影响需要按实际订单/成交分摊验证。LLM 不可依据“当前净仓”替另一 bot 平仓、重建保护或认领盈利。账户资金、fees/bills、外部操作与突发断线同样属于共享边界。

不新增账户时的最小安全流程：

1. ICT 先只读分析或离线回放；现有 PA 继续管理已提交单。
2. 禁止 PA 接收新的执行意图，并由唯一控制所有者暂停新入场。暂停不停止保护和对账。
3. 等待旧所有者的未完成分析/未提交意图处理到明确终态；管理已提交计划至空仓、空普通单、空算法单，且账户、事件和订单覆盖完整、新鲜，无未知结果或恢复阻塞。
4. 按 `apply_execution_cutover()` 的 paused/Host idle/Worker idle/recovery 检查建立新 ICT 执行 epoch。采用一个账户账本和一个 Worker，保留旧账与旧 ID；若需升级 reader，先验证能继续识别旧单，旧 runtime 不得接管新版活跃订单。
5. Dashboard 显示唯一当前 execution owner。仅该所有者可写执行 control 或提交新 intent；PA 可保留只读分析入口。切回 PA 走同样排空流程，不通过启动第二个 Worker 绕过。

若业务需要两 bot 真正同时执行，优先使用不同 Demo 子账户；每个账户独立执行所有者与账本。若坚持同账户并发，账户级资金预留、唯一 Writer、策略租约、逐成交归属、冲突仲裁、保护预算和失败恢复需要作为独立后续项目，不能并入首版“复用下单模块”的假设。

维护退出沿用当前可靠性边界：SIGTERM 只停止新注册/入场，Worker 持锁继续管理旧计划，满足完整新鲜对账且空仓空单后才退出；不得直接强停留下可成交挂单（`docs/quality/engineering_handoff_release_20261026.md`、`demo_worker.py:628` 之后的 tick/停止逻辑）。

## 7. 同看板：一套页面服务，两个分析入口，一个明确执行所有者

现有 Dashboard 读取单个 `RuntimePaths.runtime_status_path` 与 `runtime_control_path`，输出一个 profile、backend、runtime 和 trading projection（`dashboard.py:335`、`:392`；`config/paths.py:16`）。`RuntimeControlState` 也只有一个 desired state、backend、profile 与 execution policy（`operations/runtime_state.py:39`）。直接增加一个下拉框而共用这些文件会混淆暂停、run once、模型设定、恢复状态和执行权限。

建议保留现有 PA 路由和状态协议，在同一 Dashboard 服务增加 ICT 页面/入口与按 bot 命名的 JSON 控制和投影；页面路由名例如 `/ict`、`/api/bots/ict/status` 只是方案，尚未实现。PA、ICT 分别展示分析运行、snapshot/知识版本、最近结果、费用与过期/失败；账户区域展示唯一 execution owner、对账、活动计划和保护健康。

交易概览继续只读 Host 生成的脱敏 JSON，不直接读账本、不调用模型、不读取凭证。统计按 bot/strategy/cohort/账户/执行协议隔离；PA 理论标签不强行塞进 ICT 复盘。既有 Dashboard `bind_demo_order_reviews` 等 PA record 绑定应保留 PA adapter，ICT 输出独立复盘投影。当前 `/api/run-once` readiness 还检查 Binance 固定范围（`dashboard.py:410`），ICT 不能直接复用这个成功响应冒充自己的运行能力。

## 8. 最小目录与分阶段改动

本轮仅新增根目录 `ict_bot/` 的规划和研究文件，避免形成看似可运行的空壳。未来代码建议进入现有 wheel 包范围 `pa_agent/ict_bot/`：当前 setuptools 仅收集 `pa_agent*` 与 `prompt_engineering*`（`pyproject.toml`），把执行代码随意放在根 `ict_bot/` 不会自动进入现有安装包。知识资产的 wheel 包含规则需在后续实现时单独验证。

建议未来模块只按实际职责形成：`contracts.py`（ICT Draft/Decision/packet 契约）、`snapshot.py`（多周期冻结组装）、`runner.py`（单次 LLM 决策与校验）、`execution_adapter.py`（已验证意图编译）、`service.py`（调度/状态装配）。不提前创建多 Agent 委员会、通用插件注册器、全量 ICT 确定性扫描器或另一套交易所执行引擎。

| 阶段 | 最小工作 | 放行证据 |
|---|---|---|
| 规划/知识准备 | 本轮文档、来源与契约设计；下一步再制作知识内容 | 能区分已存在能力、提案和未知项；无运行/上线暗示 |
| 只读纵向切片 | 同源多周期 packet → ICT LLM → 独立 Decision/audit → 脱敏看板；执行禁用 | 同 cutoff、无前视、明确知识引用、结构失效、无机会/冲突能合法不交易；任务恢复和预算有界 |
| 离线与影子验证 | 固定输入、模型/知识版本、成本与延迟、失败/过期/不交易完整记录 | 不依赖挑选成功案例；闭盘反事实与真实成交分开；指标不混入 PA 统计 |
| 独占 Demo 执行 | 版本化 intent + 薄 adapter + 单账户所有者 + 排空切换 | 旧 PA 行为不变；未知 POST 幂等恢复、部分成交、保护失败、费用缺失、到期、重启和停止排空均验证 |
| 可选扩展 | 新账户并行或账户级多策略执行协调 | 先有独占 Demo 证据，再单独评审；不把多 bot 并发作为首版依赖 |

## 9. 验证范围与未完成事项

本核查为只读源码审查和新增文档，不改变运行行为，未运行交易测试、Provider 调用或部署。现有接口已按源码核实；“ICT 新 role、新 intent、多周期 packet、同看板隔离、执行 owner/排空切换产品流程”均为待实现和验收的方案。

实现阶段至少需要的有区分力验证：不同 bot 相同 market snapshot 不冲突；ICT 不可读取 cutoff 后 HTF；新 intent 不被旧 PA reader 错读；分钟级 expiry 不由 1h 常量算错；双 Host 写 control 被拒；非 owner 新意图被拒且旧单持续管理；未知提交只对账不重复下单；旧 PA 历史和指纹保持不变；同账户切换必须完整排空；费用/对账缺失拒新但不撤旧保护；wheel 包含 runtime 与知识资源。

源码结构与项目现行规范支持上述设计方向，但它们不能证明 ICT 解释质量、知识作者的交易优势或机器人扣费后的盈利能力。这些结论必须由后续固定身份、可审计的样本外和前向执行证据产生。

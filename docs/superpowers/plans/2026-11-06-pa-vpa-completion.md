# PA/VPA非后置内容补齐计划

> 执行使用superpowers:executing-plans；独立且不共享文件的实现可并行。用户2026-11-06明确授权：明确后置项暂不完成，其余必须完整正确完成，直接执行，不重复询问既定路线。

**Goal：**补齐[二次原文复核](../../quality/forward_scope_recheck_20261106.md)中的S1/S2、R1–R9及可重复金标准，完成所有保留的本地工程能力，重新制作并核验候选；不操作VPS。

**Spec：**根简化确认清单、46页指南和21页审查报告，范围仍按[42项基线](2026-11-06-pa-vpa-forward-release.md)。本文件不把“校订采用”或测试通过等同于指南全功能完成。

**Architecture：**记录保留完整可重放市场输入，冻结身份与reader共用版本化契约；观察层单独记录应有时段/观测/任务结果；统计、复盘和窗口登记分别负责，Host产生脱敏投影，网页只展示。统计与执行资格隔离，不增加模型轮次或交易Gate。

**Tech Stack：**Python/SQLite/现有网页，无新增运行依赖；数值计算用现有标准库；uv.lock发布。

## 不变量与裁决

- 后置列表保持：账户/组合风险限额、固定风险定仓、强制候选/多基线/批量历史/防记忆研究、MTR/微通道早入场放宽、持仓复核/保本/时间止损、自动经验/校准拟合、现货/GC/OI/资金费/事件源、VPA降级下单/自动换后端、实盘晋级/接入/放量。
- 凭据轮换与录入由用户本人完成；Linux验收、交易所现场验收和四周真实观察另行安排。不得伪造这些结果，也不把本地实现宣称为盈利证明。
- 原任务/hash/catalog/成交/回放版本不迁移。新增记录携带版本化完整快照；旧缺字段保持unknown或明确不可重放，不猜测、不重算hash绕过。
- PA负责结构/Setup/方向/失效；VPA解释范围/位置/量价反证；程序只做事实、引用、数学、时效和安全。Brooks Router/materializer唯一，PA普通Stage保持price-only。
- 同步跨所比较只接受双边真实时间与来源匹配；异步偏差继续保留，不猜同步基差。正式每时段统计与研究反事实分开，未知不填0。
- 当前用户ICT、依赖、公共页面和知识文件改动保留。仅暂存本任务改动；每阶段独立提交，阶段结论核对三份原文。
- 使用当前codex分支及工作区，不另起工作树。必要聚焦测试先红后绿；最终完整not-live、静态、wheel资源/安装验证，避免无变化重复全量。

## Review Focus

1. JSON往返后任一HTF或暖机指标改变是否真实改变新版身份，旧记录字节是否保持。
2. 未登记/取数失败/暂停/刚切cohort/重启时段是否被错误算成成功或0R。
3. 同一source-close的修订和BTC/ETH相关样本是否重复增加独立样本数。
4. 不完整fill路径、柱内先后、费用/已知时间缺失是否被虚构为复盘或概率标签。
5. 网页设置/只读复盘/冻结登记是否越过Host权限，任务过期时是否仍启动或重试长分析。

## C1 完整记录及原样回放（S1/S2；P1.1/P4.6/P4.7）

- 文件：records/schema.py、data/record_snapshot.py、data/snapshot_identity.py、data/snapshot_bundle.py、experiments/replay.py及其snapshot hash消费者、orchestrator/pipeline_support.py。
- 交付：只对新版多HTF/量能记录启用显式完整市场扩展；原始seq与引用偏移分离，保留主周期/全部HTF的指标和元数据。reader严格恢复原catalog，不迁移旧数据。
- [x] 写record JSON往返后日线high/指标变更、全部HTF证据一致、量能hash/catalog一致和历史兼容回归；原代码4失败；研究冻结身份及缺头部各另有真实失败复现。
- [x] 实现并检查canonical/hash/record/replay消费者；当前聚焦含record/PA及Backend研究/恢复/冻结任务68项通过。
- [x] 三角色判断与协议取舍见下方C1账本；本阶段独立提交。

## C2 统计与可靠性（R2/R3；P1.4/P1.6/P3.1/P5.3）

- 文件：新operations/forward_statistics.py及test_forward_statistics.py；主审随后接入forward_report.py。
- 接口：`probability_summary(samples)`返回分箱样本/均值/真实率/95%精确二项区间、低样本标记、Brier/ECE；不拟合、不改p。`episode_summary(rows, *, bootstrap_samples=1000, seed=0)`消费episode_id/source_close_ms/status/net_r/fee_r；每个cohort与品种分别调用，合法未成交和明确no_trade才可0，不完整总体不输出伪ITT。
- [x] 数学、边界、稀疏/未知、去重与确定性区间先红后绿；无新增依赖。
- [x] 主审接入正式时段、反事实分路、等待/Gate分层、成本/R和公开摘要，保留旧输出字段兼容。应有时段需要C4 Host登记；未登记或有界截断不输出ITT。
- [x] 三角色及三份原文核对见下方C2账本；本阶段独立提交。

## C3 网页执行设置与说明（R7/R8/R9；P0.2/P3.6）

- 文件：trading_page.py、其新行为测试；费用说明trade_execution_context.py和教材澄清由主审处理。
- [x] 网页增加退出方式控件、冻结值/生效状态；不自动保存，金额/TTL只改时保留新政策，旧None不静默升级；鉴权/CAS/Host idle沿用。
- [x] 分腿费用说明按冻结模式输出；Weak H1区分真实需要跟随确认与已成立待触发挂单，保留wait H2与微通道原权限。
- [x] 相关页面/Prompt/Skill测试和实际JS执行检查；三角色核对见C3账本后提交。

## C4 时段观测、告警及额度时效（R1/R5；P0.4/P4.4）

- 文件：monitoring的独立时段观测模块及Headless接入、operations/forward_coverage.py、forward_alerts.py、freshness.py及测试。
- [ ] 显式记录配置生效后连续市场应有时段及运行/暂停/取数失败/未知资格；按资产/cohort与24小时报告，历史缺证据不倒填。已登记任务分母继续单列。
- [ ] 失败按限流/熔断/预算/其他分开，持久记录可见原因；低覆盖与长熔断Host WARN/看板横幅，未知不报达标。
- [ ] 近20次耗时p90与剩余窗口比较，stale_before_retry明确终态；保留FIFO，过期不补跑，报告三品种队列延迟。
- [ ] 合成暂停/跨小时/重启/丢小时/最后几秒回归；三角色核对提交。

## C5 逐笔事实复盘、冻结登记及完整看板（R4/R6；P0.6/P2.7/P5.1/P5.4）

- 文件：新forward_reviews.py、forward_freeze.py与必要观察账本；forward_report/Headless/Dashboard投影；工具命令。
- [ ] 可靠路径下计算MAE/MFE、成交/退出棒数、退出后N棒触价；路径/顺序不足逐字段unknown并给依据，不创造人工结果；规范canonical解释和实际/反事实分路。
- [ ] 完整正式时段统计、逐笔列表及可靠性分箱展示；Host脱敏投影，Dashboard不读生产DB。
- [ ] 冻结登记绑定commit、Runtime/知识摘要、完整Profile/政策、真实cohort、开始/结束/变更原因与样本数；本地预检/示例可验，不能伪造真实前向已开始。
- [ ] 时间可比的双边报价可算同步偏差并分布统计；不满足条件的保留异步语义与原因，不切换主源。
- [ ] 必要端到端样例、只读/权限/版本/因果测试；三角色核对提交。

## C6 可重复金标准与最终候选

- [ ] 将原PA/off/shadow/联合/Gate停止/VPA失败的固定输入及比较命令落入可维护回归；继续保留完整知识，隔离仍有调用者的legacy，不擅删用户或活动恢复路径。
- [ ] 按42项及所有保留子要求重新核对，独立最终审阅并修复有实质影响的发现；不能靠阶段勾选自证完成。
- [ ] 完整not-live、静态、锁文件依赖/wheel/安装目录/无Qt/知识资源验收；从仅本任务提交构建候选，不混入用户ICT改动。
- [ ] 更新验收、知识库、三角色和阶段核对；清理本轮临时文件；列出用户本人/现场/Linux/真实前向边界；不操作VPS。

## 阶段账本

起点c96440d。完成范围只以下方逐阶段证据为准；未记录完成的阶段不得沿用旧勾选。

### C1 / 2026-11-07

根因：record只存额外HTF摘要且reader只重建主HTF，新的量能身份字段未完整恢复，暖机指标也会被重新计算。新增record_market_v1存储扩展保留当前/全部HTF的原始seq、元数据及原始指标；行情canonical身份包含真正市场事实，剔除存储时钟/费用刷新等非市场样本因素。PA/Backend研究冻结与record使用同一存储投影。缺少新版头部或available日线原始棒明确不可重放，不猜测恢复。

Ruling：扩展使用现有record的版本化context命名空间，未改旧Task codec/hash或旧record；仅新写完整记录采用新存储格式。这样避免为了修record格式破坏已接受任务，代价是旧已缺数据的记录仍不可原样重放，必须如实报告，不能回填。代码/资源指纹随实现变化形成新cohort。

三份来源：简化方案保留的“已保存快照原样重放”，指南P1.1/P4.6/P4.7，审查#11/#13/#16。PA：结构/Router/判断不变，全部背景仍在；VPA：原catalog严格校验、不重建hash绕过；架构：保存/身份/reader/研究消费者贯通，旧任务兼容。聚焦命令覆盖test_record_market_roundtrip、aabb_replay、pa_vpa_aabb_protocol、backend_aabb_protocol、multiple_htf_forward、record_codec、monitoring_recovery、empty_htf_frozen_task，结果68 passed，17.14s，JUnit在.completion-proof/c1.xml，最终打包前保留证据。尚未做本轮整体验收、Linux或任何现场验收。

Pre-flight：C1的完整快照是C2/C5 record统计/复盘的依据；C2纯数学独立，主审在接口固定后接入；C3只改交易页，不与Host/报表共享写集。C4观测资格先于C2时段ITT分母，C5冻结登记必须绑定C4的真实cohort，不从模板冒造。三份原文与既有基线冲突时，保留用户明确后置和长期不变量，其余补齐并记录裁决。

### C2 / 2026-11-07

接入正式source-close净R、已知/缺失/删失区分、模型等待/候选/执行请求及cycle/direction/Gate条件分层；只在应有时段资格已登记且所有结果可决时提供ITT，截断或资格缺失不冒充完整分母。同source-close修订不增加独立样本，首个已接受失败不能被后续成功洗掉。独立统计模块提供Clopper–Pearson精确95%区间、Brier/ECE、低样本标记和按source-close聚类的确定性bootstrap；原p不调整、不参与新交易Gate。

另补实际调用链发现的P1.4子缺口：新版普通限价反事实冻结真实交付时间及TTL，限价TTL仅限制入场、不当作持仓期限；交付/到期跨棒触价保持ambiguous。新record保存有效价格和分腿费用快照，反事实佣金净R与实际成交严格分路；缺费率/历史缺快照不补零。只对新net_rr_v1记录选择limit_ohlc_ttl_v1，旧closed_ohlc/stop-limit和历史结果不迁移。

三份来源：简化方案保留前向观察、事实统计，指南P1.4/P1.6/P3.1/P5.3及审查#1/#2/#6/#8。PA：统计不改Setup/结构和主观概率；VPA：不把量价关系变成机械Gate；架构：纯统计、账本绑定、公开投影分责，完整分母尚依赖C4接入。可重复证据：C2核心169项通过（11.07s），公开投影新增用例后聚焦11项通过；JUnit在.completion-proof/c2-core.xml。未运行模型、交易所或VPS，未开始四周窗口，不宣称已证明策略收益。C4纯观测窗口/覆盖reader一并作为C2分母基础纳入；Host生命周期与主动告警仍未完成。C5页面、逐笔复盘与冻结登记仍未完成，不能以本阶段统计完成替代。

### C3 / 2026-11-07

交易页新增旧协议/市价SL限价TP/双限价三种退出政策选择，分别展示期望和Host已生效值；显式点击保存、鉴权/CAS/生效边界沿用。修改金额或TTL不丢失其他冻结政策，未知值不当作旧默认，保存失败保留草稿。教材原锚点/案例保留；Weak H1对尚需确认的弱信号继续wait H2，对本已合法但未触发的计划不要求未来跟随已发生，不扩大微通道早入场。新费用模式说明按腿，旧模式措辞保留。

三份来源：简化方案混合退出和指令去噪、指南P0.2/P3.6及审查#3/#5/#6。PA：保留弱信号必要确认与唯一Router权限；VPA：未新增方向、Setup或Gate；架构：UI不直接写交易状态，旧协议不静默升级。聚焦页面、政策、教材/角色契约共88项：受限环境87通过、1项本地HTTP因10013不能连接，随后仅该项在允许本机连接的环境2.00s通过，未跳过；证据.completion-proof/c3.xml与c3-http.xml。新组合交易所能力现场验收仍待另行安排。

# 模型、场景与管理目录

> 自动生成，请修改生成器而非本文件；重建命令见应用README。

本页是发现与来源导航，不是完整教材、自动策略路由或执行许可。
当前知识为0.6.1＋0.5父版；2家族、16分支、7管理意图只作组织。
本地Paper工程已接入；真实前向、专业/性能效果及交易所Demo未验收。
固定support中的pending/runtime_admitted是编译时状态，不能覆盖当前代码或当作新授权。
完整条件、前提、反证、修订与审计仍须按当前冻结知识读取。

[当前支持范围](SUPPORT_SCOPE.md) · [统一知识](../knowledge_base/README.md) · [案例视图](generated/CASE_COVERAGE.md) · [未决视图](generated/CLAIM_LINKS.md)

## 当前关系与动作边界

盘外、15秒和ADD不支持；REENTRY是原计划终态后重新判断的新计划。
本地管理仅hold/cancel/exit/reduce/amend_stop；保护独立于模型。

### models

- **ICT-MODEL-REVERSAL**：在既定背景、目标与POI中研究反转参与；UK发现：按具体来源读取；动作类型：LLM_reasoning_only；本地命令：None
  - 场景关系：ICT-SC-WAIT、ICT-SC-SAME-SHAPE、ICT-SC-NO-RESWEEP、ICT-SC-EARLY-CSD、ICT-SC-LATE-ENTRY、ICT-SC-AT-B、ICT-SC-PAIR-MISSING、ICT-SC-HTF-CONFLICT、ICT-SC-TIME-CONFLICT、ICT-SC-MANAGE、ICT-SC-REENTRY、ICT-SC-RISK、ICT-SC-ENVIRONMENT、ICT-SC-SUBMINUTE、ICT-SC-OUTSIDE-SESSION、ICT-SC-OPERATOR
  - 管理关系：ICT-MGMT-HOLD、ICT-MGMT-EXIT、ICT-MGMT-REDUCE、ICT-MGMT-PROTECT、ICT-MGMT-REENTRY、ICT-MGMT-ADD、ICT-MGMT-CANCEL
- **ICT-MODEL-CONTINUATION**：较大A到B未完成时研究较小分型延续；UK发现：按具体来源读取；动作类型：LLM_reasoning_only；本地命令：None
  - 场景关系：ICT-SC-WAIT、ICT-SC-SAME-SHAPE、ICT-SC-NO-RESWEEP、ICT-SC-EARLY-CSD、ICT-SC-LATE-ENTRY、ICT-SC-AT-B、ICT-SC-PAIR-MISSING、ICT-SC-HTF-CONFLICT、ICT-SC-TIME-CONFLICT、ICT-SC-MANAGE、ICT-SC-REENTRY、ICT-SC-RISK、ICT-SC-ENVIRONMENT、ICT-SC-SUBMINUTE、ICT-SC-OUTSIDE-SESSION、ICT-SC-OPERATOR
  - 管理关系：ICT-MGMT-HOLD、ICT-MGMT-EXIT、ICT-MGMT-REDUCE、ICT-MGMT-PROTECT、ICT-MGMT-REENTRY、ICT-MGMT-ADD、ICT-MGMT-CANCEL

### scenarios

- **ICT-SC-WAIT**：位置或确认尚未齐备；UK发现：UK01、UK02、UK04、UK10、UK12；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-SAME-SHAPE**：同一越界可以反转或延续；UK发现：UK01、UK02、UK09；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-NO-RESWEEP**：已有反转后的新周期不必重扫；UK发现：UK01、UK04、UK09、UK10；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-EARLY-CSD**：早期变化与重要摆动确认；UK发现：UK02、UK03、UK04；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-LATE-ENTRY**：确认更晚但目标空间不足；UK发现：UK02、UK04、UK05；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-AT-B**：到达B后的延续、反转与盘整；UK发现：UK04、UK05、UK10；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-PAIR-MISSING**：必要SMT配对无法验证；UK发现：UK07、UK08；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-HTF-CONFLICT**：大背景与局部逆向并存；UK发现：UK01、UK04、UK05；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-TIME-CONFLICT**：时间主张仍有源内冲突；UK发现：UK01、UK04、UK07、UK08、UK10、UK12；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-MANAGE**：交付持续与主动退出；UK发现：UK03、UK04、UK05、UK12、UK13；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-REENTRY**：退出后新证据与重新参与；UK发现：UK01、UK04、UK05、UK13；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-RISK**：权益、回撤及风险分母；UK发现：UK05、UK06、UK08、UK13；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-ENVIRONMENT**：高影响事件和不清晰交付；UK发现：UK01、UK04、UK08、UK10、UK12；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-SUBMINUTE**：依赖15秒执行/管理的变体；UK发现：UK04、UK07；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-OUTSIDE-SESSION**：日盘外与波段管理；UK发现：UK04、UK05、UK07；动作类型：LLM_reasoning_only；本地命令：None
- **ICT-SC-OPERATOR**：人的心理纪律与机器运行约束；UK发现：UK05、UK06、UK08、UK11、UK13；动作类型：LLM_reasoning_only；本地命令：None

### management

- **ICT-MGMT-HOLD**：复核继续持有；UK发现：UK04、UK05；动作类型：local_management_intent；本地命令：hold
- **ICT-MGMT-EXIT**：结构受损后的主动退出；UK发现：UK03、UK05；动作类型：local_management_intent；本地命令：exit
- **ICT-MGMT-REDUCE**：按目标与背景减仓；UK发现：UK04、UK05、UK06；动作类型：local_management_intent；本地命令：reduce
- **ICT-MGMT-PROTECT**：结构保护更新；UK发现：UK03、UK05；动作类型：local_management_intent；本地命令：amend_stop
- **ICT-MGMT-REENTRY**：退出后独立重新参与；UK发现：UK01、UK04、UK05；动作类型：new_plan_after_terminal；本地命令：None
- **ICT-MGMT-ADD**：加仓的独立风险要求；UK发现：UK05、UK06；动作类型：no_dispatch；本地命令：None
- **ICT-MGMT-CANCEL**：待成交计划失效时的撤销边界；UK发现：UK01、UK05；动作类型：local_management_intent；本地命令：cancel

## 固定0.5 catalog的完整来源定义

以下保留原定义、来源、例外和旧覆盖口径。16/162及未运行等句子仅说明该旧catalog，当前178例处理及5缺证用途见案例视图；不回写固定JSON或把研究定义升级为可交易策略。

### 交易模型研究目录

两个候选家族是本项目对已取得正文的归并，不是宙斯全部策略的数量。所有模型runtime_ready=false。

共同前提：

- 模型数是当前归并得到的两个候选家族，不是宙斯全部模型的总数。
- 场景目录是跨来源研究者归纳，分支不自动成为独立交易策略。
- 178案例本轮完成源文本归属和优先级索引；新增视觉精炼0，旧16已精炼/162未精炼状态不升级。
- 62项全部关联用途边界，新增关闭0；无可靠新增证据不改变原状态。
- 369/SMRT保留独立研究身份，默认运行不纳入。
- 人的心理教育不直接生成机器冷却时间、风险百分比或交易次数Gate。

#### ICT-MODEL-REVERSAL · 在既定背景、目标与POI中研究反转参与

先由高/中间周期解释方向和DOL，再在反向运行到相关POI的过程中等待时间与变化证据。局部越界本身不叫反转。

##### 判断流程

- 明确交易尺度、高周期IOF及竞争路径。
- 区分大DOL、小DOL与等待位置POI。
- 在对应时间背景中观察相关市场/匹配尺度SMT，不由单市场扫取替代。
- 结合原阵列作用变化、相反新失衡和重要摆动，判断CSD是否足够。
- LLM选择有依据的参与方式、结构失效、目标及管理；未形成完整依据就等待。

##### 风险与管理

- 计划构思时一并说明结构失效、剩余空间、风险基数和管理，不等形态选完才附加风控。
- 目标与首次管理参照分别说明；当前预期支阻不成立时重评，不能用最终到达B倒填持有。
- 保护性硬止损与LLM主动退出是不同机制，不能相互取代。

##### 失效与反证

- 期待的原阻力转支撑/原支撑转阻力没有出现。
- 关键反向位移损害所选结构或背景目标已经变化。

##### 等待/不参与

- 完整背景/目标/位置或该变体必需确认无法解释。
- 关键源主张仍未决且本次推断依赖争议部分。
- US100/US500对应市场、摆动与尺度适用性未验证，不能声明已经观察到有效SMT。
- 数据、观察频率、模拟动作或成本覆盖不支持该参与方式。

##### 来源和适用限制

- AP14六步是来源支持的基础反转序列，不是代码阈值或所有市场定律。
- Breaker、Mitigation、FVG属于参与/位置工具，不能计成三个无需背景的独立策略。
- 个人化变量与核心依赖的源内张力保留，不授权删除SMT或其他必需前提。

直接来源单元：AP14-K02、AP14-K03、AP14-K06、AP14-K07、AP14-K08、AP14-K09、AP14-K10、AP14-K11、AP14-K12、AP14-K13、AP14-K14、AP10-K02、AP10-K03、AP10-K04、AP10-K05、AP10-K06、AP10-K07、AP10-K12、AP10-K13、AP10-K14、AP15-K09、AP15-K10

教学案例：AP14-C01、AP10-C01、AP10-C04、AP13-C01、AP13-C04、AF01-C01、AF01-C02

依赖主张数量：284；相交未决：AF01-X05、AF01-X06、AF01-X07、AF01-X08、AF01-X09、AF01-X11、AF02-X01、AF05-X03、AF06-X05、AF08-X02、AF09-X03、AF09-X04、AF12-X02、AF14-X03、AF14-X05、AF15-X02、AF15-X03、AF15-X06、AP01-X03、AP05-X02、AP05-X04、AP06-X03、AP07-X01、AP09-X02、AP12-X02、AP15-X01、AP15-X02

宽读取基线仍包含20核心概念及其前提；不是已验证的生产最小知识集。

#### ICT-MODEL-CONTINUATION · 较大A到B未完成时研究较小分型延续

较大目标仍未到达，已发生的反转/扩张和后续阵列作用继续支持原交付；在较小尺度等待新的可参与结构。

##### 判断流程

- 复核更大A→B是否仍成立，是否已有目标完成或反向证据。
- 区分已发生反转后的延续与尚未确认反转；前者不要求每个新周期重新扫前低/高。
- 结合回撤所在阵列、前周期参照与新的交付确认解释延续，必要配对仍需完整。
- 不同入场阶段分别核查剩余目标空间与结构失效，错过早期不必追价。
- 持仓期间核查新支阻与进度；目标耗尽后中立重评，而非无限续抱。

##### 风险与管理

- 计划构思时一并说明结构失效、剩余空间、风险基数和管理，不等形态选完才附加风控。
- 目标与首次管理参照分别说明；当前预期支阻不成立时重评，不能用最终到达B倒填持有。
- 保护性硬止损与LLM主动退出是不同机制，不能相互取代。

##### 失效与反证

- 关键阵列不再按预期支阻，或所选失效结构被反向位移破坏。
- 更大目标已完成却仍沿旧方向机械寻找同一延续。

##### 等待/不参与

- 完整背景/目标/位置或该变体必需确认无法解释。
- 关键源主张仍未决且本次推断依赖争议部分。
- US100/US500对应市场、摆动与尺度适用性未验证，不能声明已经观察到有效SMT。
- 数据、观察频率、模拟动作或成本覆盖不支持该参与方式。

##### 来源和适用限制

- AP14未列全每种延续变体；本目录跨课综合，不宣称作者已给统一软件协议。
- 已有反转不必每周期重扫，不等于可以省略整体背景或确认。
- 加仓与重新入场分别计算风险，不能由延续叙事自动放行。

直接来源单元：AP14-K04、AP05-K15、AP05-K16、AP05-K17、AP05-K23、AP05-K24、AF02-K08、AF02-K09、AP11-K05、AP11-K09、AP10-K15、AP10-K16、AP10-K17、AP10-K18、AP10-K19、AP10-K20、AP10-K21

教学案例：AF02-C04、AP05-C06、AP05-C08、AP10-C05、AP10-C06、AP11-C01

依赖主张数量：285；相交未决：AF01-X05、AF01-X06、AF01-X07、AF01-X08、AF01-X09、AF01-X11、AF02-X01、AF05-X03、AF06-X05、AF08-X02、AF09-X03、AF09-X04、AF12-X02、AF14-X03、AF14-X05、AF15-X02、AF15-X03、AF15-X06、AP01-X03、AP05-X02、AP05-X04、AP06-X03、AP07-X01、AP09-X02、AP12-X02、AP15-X01、AP15-X02

宽读取基线仍包含20核心概念及其前提；不是已验证的生产最小知识集。
### 场景与变体矩阵

这些是研究者根据源知识归纳的决策分支，不是16个独立交易模型。

| ID / 场景 | 当前条件 | 判断分支 | 5分钟适用状态 | 来源 |
|---|---|---|---|---|
| ICT-SC-WAIT / 位置或确认尚未齐备 | 到POI或扫极值，但必要背景/时间/确认未完整。 | 说明缺什么和等待什么，不由未来结果补齐。 | requires_validation | AP14-K02、AP14-K04、AF04-K14 |
| ICT-SC-SAME-SHAPE / 同一越界可以反转或延续 | 局部同样越前高/低，背景与后续交付不同。 | 比较竞争解释，不能由单一形状固定方向。 | requires_validation | AP02-K05、AP02-K06 |
| ICT-SC-NO-RESWEEP / 已有反转后的新周期不必重扫 | 已有SMR且大目标未达，新周期回撤维持支撑/阻力。 | 判断延续依据是否保持，避免强求再次扫极值。 | requires_validation | AP05-K15、AP05-K16、AP05-K17 |
| ICT-SC-EARLY-CSD / 早期变化与重要摆动确认 | 先越较近失衡但关键摆动尚未确认。 | 解释警告与更充分确认的差异，不把任意高低突破叫CSD。 | requires_validation | AP04-K03、AP04-K04、AP04-K05、AP04-K06 |
| ICT-SC-LATE-ENTRY / 确认更晚但目标空间不足 | 后续出现回撤机会，但已经接近B。 | 结构失效和剩余空间共同判断，允许放弃。 | requires_validation | AF12-K03、AF12-K04、AP10-K17、AP10-K18 |
| ICT-SC-AT-B / 到达B后的延续、反转与盘整 | 原目标已到。 | 先中立，新的计划重新建立依据，不自动反手。 | requires_validation | AP01-K12、AP15-K09、AP14-K08 |
| ICT-SC-PAIR-MISSING / 必要SMT配对无法验证 | 相关市场、日期、尺度或数据不同步。 | 保持不足；US100/US500不自动继承NQ/ES身份与有效性。 | requires_validation | AP14-K11、AP08-K03、AP08-K06 |
| ICT-SC-HTF-CONFLICT / 大背景与局部逆向并存 | 局部反向结构与更大背景不同。 | 分别说明交易尺度和较近目标；未闭合的逆势边界不放行。 | requires_validation | AF12-K05、AP15-K11、AP15-K13 |
| ICT-SC-TIME-CONFLICT / 时间主张仍有源内冲突 | 口述/英文画面与幻灯片窗口不一致。 | 不平均、投票或用第三方指标裁决作者；只限制依赖争议精确时间的推断。 | requires_validation | AP07-K07、AP07-K13、AP14-K10 |
| ICT-SC-MANAGE / 交付持续与主动退出 | 已有持仓，检查原支阻和反向位移。 | 持有、减仓、主动退出与硬止损分开，不能每次影线越界自动退出。 | requires_validation | AF12-K19、AP11-K13、AP11-K14 |
| ICT-SC-REENTRY / 退出后新证据与重新参与 | 先前已退出，后来出现新结构。 | 新任务重查背景、确认和预算，不把两笔拼成从未退出。 | requires_validation | AF07-K05、AF05-K27 |
| ICT-SC-RISK / 权益、回撤及风险分母 | 账户阶段/分母/回撤或风险序列发生变化。 | 先核基数与阶段，源内冲突不通过漂亮曲线关闭。 | requires_validation | AP12-K03、AP12-K05、AP12-K06、AP14-K16 |
| ICT-SC-ENVIRONMENT / 高影响事件和不清晰交付 | 事件背景或目标耗尽使路径反复。 | 判断是否值得参与，不因末端大行情强迫事前入场。 | requires_validation | AF06-K08、AF06-K09、AF11-K07 |
| ICT-SC-SUBMINUTE / 依赖15秒执行/管理的变体 | 原教学参与依赖当前5分钟判断无法观察的细节。 | 知识保留，当前频率不支持；不能改写成五分钟阈值。 | unsupported | AF09-K13、AP09-K17 |
| ICT-SC-OUTSIDE-SESSION / 日盘外与波段管理 | 计划需要盘外主观管理或未定义隔夜政策。 | 标明当前覆盖不足，不能自行添加16:00强平或假定可隔夜。 | unsupported | AF15-K15、AF15-K16、AF15-K17 |
| ICT-SC-OPERATOR / 人的心理纪律与机器运行约束 | 教学涉及焦虑、FOMO或人的执行纪律。 | 保留人的语境；机器的预算、审计和停止条件另作工程设计。 | requires_validation | AP14-K17、AF07-K10、AF07-K11 |
### 持仓管理动作与知识边界

动作是应用层归纳；LLM判断交付和结构，Host只管事实、数量、时序与安全。全部未运行验收。

代码不能因为触区、影线、固定ATR或每根棒就自动决定退出/保本。

#### ICT-MGMT-HOLD · 复核继续持有

持续交付及相关阵列的支阻仍支持A到B时，由LLM解释持有依据。

状态：source_backed_research

不能推导：

- 远目标未到就无条件持有。
- 模型故障自动记作持有建议。

来源：AF12-K15、AF12-K19、AP11-K09；案例：AF12-C04、AP11-C01

#### ICT-MGMT-EXIT · 结构受损后的主动退出

原预期作用失败或反向交付改变论点时，主动退出与实际保护分别存在。

状态：source_backed_research

不能推导：

- 所有影线越界自动平仓。
- 最终又到目标证明早退错误。
- 主动监控替代硬止损。

来源：AF12-K08、AF09-K07、AP11-K13、AP11-K14；案例：AF09-C02、AP11-C02

#### ICT-MGMT-REDUCE · 按目标与背景减仓

首次管理参照、近目标或逆背景均衡可有减仓语境，比例并未统一。

状态：source_backed_research

不能推导：

- 自动填50%减仓比例。
- 所有模型到中点全平。

来源：AF12-K07、AF12-K13、AF12-K15、AF12-K05；案例：AF12-C03、AF12-C04、AF12-C01

#### ICT-MGMT-PROTECT · 结构保护更新

新扩张/回撤结构可改变保护参照，保留过早追踪的教学失败。

状态：source_backed_research

不能推导：

- 固定ATR/跳数追踪。
- 每棒机械保本。
- 用放宽旧SL为原论点无限容错。

来源：AP11-K12、AP11-K14、AF09-K04；案例：AP11-C02、AF09-C01

#### ICT-MGMT-REENTRY · 退出后独立重新参与

重新出现有依据的扩张/回撤后才研究新计划，分别记录原退出。

状态：source_backed_research

不能推导：

- 止损后立刻同向重发。
- 以新计划补写原单盈利。

来源：AF07-K05、AF05-K27；案例：AF07-C01、AF05-C09

#### ICT-MGMT-ADD · 加仓的独立风险要求

作者有盈利加仓和失败加仓案例；组合风险、数量和成交边界未闭合。

状态：requires_separate_risk_and_simulation_design

不能推导：

- 浮盈等于免费风险。
- 延续模型自动允许加仓。

来源：AP11-K05、AF05-K17、AF05-K18；案例：AP11-C01、AF05-C05

#### ICT-MGMT-CANCEL · 待成交计划失效时的撤销边界

由无效想法停止参与推导出的项目模拟动作；来源没有完整撤单/晚到成交协议。

状态：project_application_extension_not_author_order_protocol

不能推导：

- 声称作者给出本项目撤单软件协议。
- 撤单回执当作没有成交。

来源：AF07-K01、AF07-K03、AP14-K16；案例：AF07-C01


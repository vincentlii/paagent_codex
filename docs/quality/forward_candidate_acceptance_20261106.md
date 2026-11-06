# PA/VPA 集成候选本地验收（2026-11-06）

> **同日更正：本报告原有“本地实现与离线验收完成”的总体判断撤回。** [二次原文复核](forward_scope_recheck_20261106.md)逐页核对46页指南、21页报告及简化范围，确认两项record往返缺陷和多项保留子要求未完成。下方测试、安装包和清理回执仍为历史工程证据，但不能证明整个简化方案完成。旧候选保持未发布，补齐后须重新验收。

本报告只证明本地工程实现与离线验收。用户明确要求先本地验收、最后再操作VPS，并决定“先保留本地候选，Linux验收另行安排”。本轮没有连接VPS、变更服务、调用真实模型、访问交易账户或下单。当前候选尚未启动自然前向，不能宣称已成为盈利交易员。

范围依据：[简化方案](../../实施指南简化.md)、[实施指南](../../PA+VPA+交易机器人优化与改造实施指南.pdf)、[审查报告](../../PA+VPA+交易机器人全面审查报告.pdf)。[实施基线](../superpowers/plans/2026-11-06-pa-vpa-forward-release.md)逐项列出42项处理，[ADR-0029](../architecture/ADR-0029-integrated-forward-candidate.md)记录授权的集成前向例外。原指南要求的G1、多臂对照及账户风险模块没有被冒充完成；用户采用简化路线，工程验证后再固定版本前向。

## 本地实现结果与三份文件核对

| 阶段 | 简化方案 / 实施指南 | 审查报告问题 | 实现与证据入口 |
| --- | --- | --- | --- |
| F0 治理 | 保留长期不变量，精简当前入口；P0.1/P0.5/P5.4 | #18/#19/#20 | 根AGENTS压至19行，历史专项保留在task-entry-reference；ADR重号、断链和VPA预算文档漂移修复；新增候选基线；密钥风险见下文 |
| F1 冻结政策 | 市价SL/限价TP、净RR、保守费用；P0.2/P2.3/P2.4/P2.6 | #5/#6/#8/#17 | settings→Host→Context→Intent→Worker冻结贯通；保留旧可选字段省略；实际数量保护与混合退出独立许可；test_forward_execution_policy、test_mixed_demo_exits |
| F2 突破 | stop-limit、容忍、重启/partial/unknown；P2.5/P1.4 | #3/#5/#12 | trigger v3、真实tick及最坏价定量；父algo/普通入场child持久绑定；HTTP ACK不当成交；TTL撤父和child；test_stop_entry_forward、test_stop_limit_replay |
| F3 分析与架构 | neutral边界单侧机会、候选相关VPA反证、指令去噪；P3.1–P3.4/P3.6/P4.1/P4.8 | #2/#3/#9/#16/#18 | 唯一产品政策文件、完整教材/案例及Router保留；two_stage.py由3511行拆至532行，submit约97行；诊断、决策、VPA、持久化分别负责；机会地图见下方链接 |
| F4 数据与时效 | 1h+4h+日线、8周因果量能缓存、覆盖/过期、价格比较；P0.4/P1.1/P2.7/P4.4/P4.6/P4.7 | #7/#11/#12/#13/#14 | 多HTF全部冻结/引用；分页和重启复用历史缓存；零与缺失分开；过期任务不启动模型，重试不越有效期；test_multiple_htf_forward、test_forward_volume_data、test_forward_freshness、test_forward_coverage |
| F5 复盘与候选 | 实际/反事实分开、原始p、固定版本；P0.6/P1.4/P1.6/P5.1/P5.3/P5.4 | #1/#8/#15/#20 | 只读forward_report及Host脱敏面板；实际成交费用后净R、已知结果分箱/Brier；candidate_definition生成关闭Fast且暂停的完整候选，不激活任何运行目录；test_forward_report、test_forward_candidate |

三角色审阅采用判断标准，不要求每次启动三个Agent：

- PA：结构止损、目标与Setup由LLM解释，唯一Router/materializer保持。neutral明确区间边界的H2/L2或失败突破可单侧评估；MTR、通道fade、盲挂边界及追高潮仍未开放。原始p继续保留毛Trader Equation含义；新的外部佣金资格使用净RR。见[机会地图](forward_opportunity_map_20261106.md)。本地权限核对通过，真实模型的判断质量尚未验证。
- VPA：读取真实范围、时段和对照证据，对具体候选说明支持、削弱、否定或无关，不创建第二套Setup或机械Gate。普通PA仍price-only；XAU量能只代表单一交易所合约，不声称全球黄金成交量。真实前向增益尚未知。
- 架构：订单数学、Schema、引用、权限、冻结身份、时间与执行保护归程序；分析编排拆分，legacy隔离；新可选政策显式冻结且旧任务不升级。全量离线回归及聚焦恢复验证通过，Linux与交易所现场行为另行验收。

## 已校订的指南细节与实际偏离

| 项目 | 本版裁决及理由 |
| --- | --- |
| 佣金与概率 | 最低佣金后RR=1.0，净收益必须为正。未经校准的p不参与新外部佣金门槛，仍作为模型原始先验及诊断；不伪造calibration_id。普通限价无法保证maker，分腿保守取费率，返佣不当收益保证 |
| 突破容忍 | 5bps与原结构风险0.1R取较严者，再按真实tick向严格侧取整；最坏入场价格参与数量/净RR，模型结构SL/TP不挪动凑RR。这是起始政策，未经盈利校准 |
| 触发价格 | 交易所trigger采用last，提交前“已经穿越”也检查同一ticker的last；买卖报价仍用于可执行报价与止损关系检查。缺last不猜测、不提交，宽点差的ask触线不会被当作last已触发 |
| 基差 | 没有同刻双方行情，故记录源闭盘与后来目标报价的异步偏差、各自时间及间隔；synchronous_basis为空，不把时间涨跌伪装成跨所基差。同步采样及数据源切换后置 |
| OHLC成交 | stop-limit跳空越限不成交；回触、排队、柱内先后无法证明时保持unsupported/ambiguous/unknown，不制造精确收益。旧回放版本结果不改 |
| 结果已知时间 | fillTime是交易事件时间，不等于本系统已知时间。新增真实观测回执和终态观测时间；旧缺回执记录不补造标签，不进入要求已知时间的概率样本 |
| MAE/MFE与费用 | 未验证的成交后路径保持unknown。净R已计实际成交佣金，成交价已包含实际滑点影响；单独滑点归因、未分摊资金费不补零。实际计划、OHLC反事实、人工核验分开 |
| 覆盖率 | 已注册任务按source close/cohort去重，失败/过期/准入/未知分开；小于95%是观测覆盖提示。尚未知道本应采集的全部源闭盘时，不声称完整95%可用率 |
| Profile | Fast关闭，codex_only，结构目标，1h/4h/日线，三个品种及有界单并发。提供现存control可保留其金额/TTL/代次；不提供时输出明确标注的默认模板，绝不覆盖真实配置 |
| 首次前向 | 尚未开始四周冻结窗。后续通过Linux及Demo现场验收、确认冻结身份后才能启动；四周是首次复盘时间，不是收益显著性门槛 |

## 必要验证

Windows / Python 3.11.15，使用当前锁文件环境。所有测试不访问真实行情、模型或交易API；部分服务测试只绑定本地回环端口。

| 检查 | 结果与限制 |
| --- | --- |
| 完整not-live | 2778 passed、7 deselected，302.38秒。覆盖当前共享工作区，包含用户既有独立模块的本地测试；不把它们归入本次实现 |
| 报表/看板/Headless聚焦 | 111 passed，26.38秒 |
| 最后执行修正与候选保留设置 | 157 passed，23.30秒；在全量测试之后补测受影响的trigger、Client、Worker、混合退出、独立计划、native保护与候选配置 |
| 编排行为比较 | 与起点65859ad比较off、shadow、联合、VPA失败、合法Gate停止五类完整canonical结果相同；仅为重构对照，双方使用同样当前资源，并固定时钟、UUID和validation fingerprint；不证明新Prompt与旧Prompt效果相同 |
| 独立只读工程复核 | 找到并修复：父algo查询故障阻断已绑定入场child保护；Context与冻结policy净RR不一致；fillTime误作系统已知时间。均先复现失败，再验证修复与相邻行为 |
| 静态/资源/安装包 | 最终结果及安装包SHA-256见本报告后续“交付回执”；只覆盖Windows本地 |

主要复现命令（在独立临时目录验收，不能指向生产数据）：

```powershell
.venv/Scripts/python.exe -m pytest -m 'not live' -p no:cacheprovider --basetemp=.pytest-forward-check
.venv/Scripts/python.exe -m ruff check pa_agent tools tests --select E9,F63,F7,F82 --no-cache
git diff --check
```

## 本地核对候选与复盘

下面命令只输出JSON，既不安装也不启用运行策略：

```powershell
.venv/Scripts/python.exe -m pa_agent.operations.forward_candidate
```

若要以现存执行设置制作候选，追加`--control-state <本地控制文件路径>`。只读该文件并保留金额/TTL/代次，输出仍是paused；不要直接覆盖运行文件。模板中的Demo配置默认关闭，新的mixed-exit和trigger许可列表默认空。

仅使用隔离的本地账本副本，可生成复盘：

```powershell
.venv/Scripts/python.exe -m pa_agent.operations.forward_report --execution-db <Demo账本副本> --analysis-db <分析库副本> --monitoring-db <任务库副本>
```

报表以只读SQLite连接读取，不改历史、不调用模型或交易所。Dashboard读取Host的脱敏JSON，不获得数据库或账户凭据访问权限。

## 暂不实现及未验证

以下均与简化范围一致：账户/相关组风险额度与风险定仓；MTR、微型通道顺势早入场放宽；LLM持仓复核、保本/时间止损；强制候选臂、多基线与批量历史研究；概率校准拟合及自动经验回写；现货/GC/OI/资金费/事件源接入与自动数据源切换；VPA不可用降级下单、自动换后端；实盘晋级与放量。市价入场仍未开放，突破由stop-limit承接。

P0.1仅核查文件存在、Git忽略和Windows权限元数据，没有读取或输出凭据。根目录deepseek_api.txt仍存在且ACL较宽；指南提到的macOS 0666与shell环境泄漏不能直接推定为本机事实。凭据轮换、私有文件迁出及权限收紧由用户本人处理，本项未宣称完成。

Linux验收按用户决定后置；没有安装WSL、Docker或变更VPS。交易所mixed-exit、trigger、native保护组合的真实小额Demo验收、XAU合约可交易性/真实tick、权限隔离、维护排空、升级与回退仍须现场证据，不得复用旧能力证书。

真实模型下token/耗时/限流/缓存命中、跨品种排队覆盖、Setup质量、实际成交率、校准可靠性与费用后优势都尚未验证。未做K线图多模态A/B；本版仍为文本证据链。

## 清理与提交原则

未将仍有factory/Backend调用者的A股、TradingView、MT5、yfinance、cursor/qclaw/workbuddy路径按“死代码”删除；原审查的估计不能替代调用证据。旧协议reader与恢复链仍服务历史状态，因此保留并隔离legacy。当前政策只有一个文本源，旧规则作为专项参考归档，修复ADR编号冲突，不堆叠新的备份ZIP。

只清理本次`.pytest-forward-*`、一次性JS及构建中间文件；保留用户ICT目录、临时文件、依赖修改、私有配置与状态。按实施Phase提交，F1/F2作为同一冻结执行协议阶段提交（字段、价格政策、Intent与恢复链相互依赖），其余治理、分析、数据、复盘分别提交。最终安装包从本次提交的已跟踪树构建，不混入用户未提交ICT代码或依赖变更。

## 交付回执

最终候选源码提交为`314875e75864061504f2e39b092f5cc091dc871d`。阶段提交为F0 `60813e9`、F1/F2 `df2a5d8`、F3 `81cd7b5`、F4 `d37aa9f`、F5 `314875e`；各提交只包含本任务文件，共享文件中的用户ICT与备份改动仍留在工作区。

| 最终检查 | 实际结果 |
| --- | --- |
| 关键静态 | ruff E9/F63/F7/F82通过；整个本次提交范围和工作区的git diff --check通过 |
| 依赖 | 当前环境99个包兼容；候选源码的pyproject.toml及uv.lock与起点相同，不纳入用户独立ICT依赖修改 |
| 独立源树补验 | 从314875e已跟踪树导出，112 passed，30.32秒；覆盖共享Dashboard的纯PA版本与候选、复盘、突破、多HTF、量能、交易指令 |
| 安装包 | wheel构建与独立目录安装通过；确实从安装位置导入；35份Prompt文本、政策include及Runtime资源验收通过；Headless未加载Qt；无未提交ICT包 |
| 看板与导航 | 安装候选看板脚本通过node语法检查；已跟踪源树566个相对Markdown链接均有目标。忽略目录内旧实验产物不作为当前导航范围 |
| 清理 | `.pytest-forward-*`剩余0项，根构建中间目录已清理；原始JUnit保留在候选checks目录。受限文件经用户明确同意Windows管理员确认后处理，仅授予本次候选目录用户访问权并删除17个本轮临时目录；未触及运行数据、ICT或VPS |

交付目录为`dist/pa-vpa-forward-20261106/`，含wheel、暂停候选模板、manifest、JUnit回执、清理回执、说明与SHA256SUMS。安装包`pa_agent-0.1.0-py3-none-any.whl`的SHA-256为`95e7e18eac95aa42dd6a522ff4d8f6901b227a2baf9baea490a2e9ba81dab1b4`。候选模板只表达起始政策，未读取私有控制状态；金额/TTL不是当前账户配置的断言。最终文档回执提交晚于源码提交，只补证据，不改变上述安装包的代码身份。

上轮测试和安装包工程检查已完成；整体方案完成结论经同日二次复核撤回，当前缺口以上方更正及独立复核报告为准。Linux及交易所现场验收按用户安排后置，VPS保持未操作；尚未进入四周自然前向，也未达到专业交易能力/盈利的统计证明。

# 独立 ICT 本地研究运行器

新主路径为 XYZ100/SP500、15m 结构、单一 ICT 角色的盘前条件剧本与代码执行，使用 `playbook.supervisor`。新前向配置强制核对经济日历，抓取失败不当作当天没有事件。目前可运行公共观察。用户已单独批准一次首轮模拟盘，两次模型额度尚未使用。实际启动及现场验收进度见[总计划](../../ict_bot/IMPLEMENTATION_PLAN.md)。

本地非开发操作使用 `python -B -m pa_agent.ict_bot.playbook.operator`，提供完整资源校验、观察配置、只读检查、未批准批次和账户候选。安装 wheel 后使用显式外部 `assets`，同一加载器贯穿模型、版本和 P2，不能依赖源码目录补缺。[配置与安装步骤](../../ict_bot/application/PLAYBOOK_P0.md#配置和安装交付)

首轮在核实费用政策、完成专用登录和批次登记后，用 `operator run-paper <操作目录>` 持续运行。盘前 `doctor` 显示 `preopen_ready=true` 时可先预热，程序在当日运行中再核对场所数据。需要独立盘口审计样本时，在纽约入场窗口用 `operator capture-cost <操作目录> <费用草案.json> <新证据.json>` 留存。[首轮操作顺序](../../ict_bot/application/PLAYBOOK_P0.md#一次性首轮-paper)

新主路径的 `--once --batch <已批准批次>` 会在持续观察和保护推进中等待本次答复，保存处理后退出，不领取第二个任务。可选仓位管理及 P2 的 `management_reviews`/`--model-management` 双重启用、额度和恢复规则见[管理契约](../../ict_bot/application/PLAYBOOK_P0.md#可选模型管理)；实现接口不代表已获准启动模型或账户。

已批准 Paper 因模型或预算条件无法重启时，用 `operator recover-paper <原操作目录> --day YYYY-MM-DD` 恢复指定纽约会话；加 `--once` 只检查和推进一轮。恢复使用原运行版本、原会话账本和公开行情，只推进既有模拟挂单与仓位。[恢复契约](../../ict_bot/application/PLAYBOOK_P0.md#配置和安装交付)

若 `doctor` 报前向调用结果未决，用 `operator settle-paper-attempt <原操作目录> --day YYYY-MM-DD` 核对原 Paper 领取与预算账。该命令保留已扣额度、未知结果及原轮次；有未知结果时停止原批次。不在这里核对实盘管理或续批批准。[结算契约](../../ict_bot/application/PLAYBOOK_P0.md#配置和安装交付)

若未决调用来自 P2 已批准的实际仓位管理，使用原 `execution_service` 命令的四个位置参数加 `--settle-model-reviews`，在账户安全交接时封存原记录。[原生复核契约](../../ict_bot/application/PLAYBOOK_P0.md#可选模型管理)

新路线可明确选择 Responses API 或隔离 Codex CLI；两者使用同一完整材料、判断契约与原预算，没有失败后自动切换。CLI 的具体可执行文件、摘要和独立登录目录须冻结，`operator init --transport <transport.json>` 只生成候选，不调用模型。完整字段、输出限制差异和测量边界见[双后端契约](../../ict_bot/application/PLAYBOOK_P0.md#新剧本路线的-cli-与-api)。真实缓存/延迟尚未比较，旧 curated CLI 仍退休。

旧 `curated_knowledge_research_v1`＋`direct_mcp_batches_v1`＋curated decision v2 的记录、预算和恢复接口保留，下面说明其兼容操作。各路线运行无图；代码负责事实、时序、数学和保护，单一 ICT 角色负责专业解释。

当前进度只看[总计划](../../ict_bot/IMPLEMENTATION_PLAN.md)，结构看[架构](../../ict_bot/ARCHITECTURE.md)，维护规则看[文档规范](../../ict_bot/DOCUMENTATION.md)，修改前再读[应用契约](../../ict_bot/application/README.md)。日期work只作证据，本目录AGENTS不替代源码。

新前向配置显式绑定纽约时间 16:15 的两步复盘与全天复盘 token 候选额度。运行前将官方 `o200k_base` 词表准备到 `TIKTOKEN_CACHE_DIR` 所指缓存，启动环境继承该变量。缺词表或完整请求超限时，复盘留下具体阻止原因。已封存归因报告和研究草稿使用只读命令查看。

```powershell
.venv/Scripts/python.exe -B -m pa_agent.ict_bot.playbook.operator review-drafts <操作目录> --day YYYY-MM-DD
```

首轮 Paper 用以下入口按任务核对截至当时的事实、判断和交付。日会话位于 `<批次状态目录>/approved-sessions/<release_id>/session-<纽约日期>.sqlite`。先列任务，再用返回的 `task` 读取原首答及完整快照，无需模型凭据。

```powershell
.venv/Scripts/python.exe -B -m pa_agent.ict_bot.playbook.operator review-first-answers <原会话.sqlite>
.venv/Scripts/python.exe -B -m pa_agent.ict_bot.playbook.operator review-first-answers <原会话.sqlite> --task <任务ID>
```

先按手册核对高周期目标、位置、配对、确认和失效，也审查等待与跳过。记录可复现的误读或执行偏差，再看交易结果和实际调用成本。正式研究对照可等首轮 Paper 之后进行。

复盘在同一批准批次内计费，保留管理额度；首次调度冻结原宿主提交水位。中断后正常 `operator run-paper` 持原所有者锁封存未知复盘结果，再检查启动条件。详细额度、双阶段可见范围和配置选择见[复盘契约](../../ict_bot/application/PLAYBOOK_P0.md#版本登记与研究假设)。

下午重规划默认关闭。新操作目录可加 `operator init ... --afternoon-replan`，历史清单须在首次登记前显式冻结 `afternoon_replan_policy=ny_1315_v1`。历史 `next-intraday` 返回 `replan_ready` 时，继续用该独立案例生成未批准模型批次；不能复用上午案例或补改已登记批次。完整当前材料、上午原首答与执行状态一并交付，下午首答及过程评价完成后再揭示结果。半日省略和已有执行任务的正常跳过，与缺行情、缺成本等失败分别记录；详细边界见[剧本契约](../../ict_bot/application/PLAYBOOK_P0.md)。

默认的上午反转候选在纽约 11:30 或场所规定的更早截止结束新入场。先用原首答核对环境重置理由，再查看执行与收益。场所日历内置 2026 年。后续年份可用 `operator init ... --verified-calendar <已核实日历.json>` 随新候选冻结，文件中的缺日按未知处理。 [剧本契约](../../ict_bot/application/PLAYBOOK_P0.md)

## 旧 curated 路线兼容操作

从项目根运行；路径只是示例。知识和应用资产是显式外部只读资源，安装wheel后仍需提供`--catalog`和`--source`。新curated任务要求在同一releases父目录保留0.5来源父版、0.6.1基础研究版及`0.7.0-applied-knowledge`应用补充版；缺失或hash不符直接拒绝，不静默回退旧知识。

```powershell
# 只读候选预检；无新鲜输入/未获批/不在时窗时退出2，不领取任务
.venv/Scripts/python.exe -B -m pa_agent.ict_bot.preflight --batch-plan ict_bot/application/forward_batch_candidate.json --state-root <实际ICT状态目录>

# 公共采集与本地观察；不调用模型，也不是纯只读预检，会保留观察状态
.venv/Scripts/python.exe -B -m pa_agent.ict_bot.service --windows ict_bot/examples/forward_windows.json --knowledge-delivery curated_knowledge_research_v1 --evidence-transport direct_mcp_batches_v1 --once
```

旧路线的 `--run-model` 已退休，即使提供旧批准批次也拒绝新增真实调用。旧 `preflight` 继续只读审计原配置、身份、预算和状态，但始终返回 `legacy_model_route_retired`，不能作为重启旧模型的批准。新调用统一使用上方剧本入口及其独立批准规则；原历史七槽、二十总限与未决记录不变。

仅恢复原回执和推进原有 Paper 保护时，在上述旧观察命令加 `--recover-only`；不生成新的完整观察、不冻结 Job、不领取新机会。此选项仍读取公共路径、写原恢复/保护状态，不是纯只读。使用原 `--state-root`、catalog/source 和知识协议，不能换目录绕开未决记录。默认状态仍在原 PA_AGENT_HOME 的 ICT 专属目录。

`--once`等待已经启动的有界任务后退出；持续模式按一分钟刷新保护路径、新5m截止刷新完整事实，事件或到期才领取LLM任务。已有保护在批次停止后继续；停进程则本地模拟不再推进，后续缺路径仍保持不确定，不能补猜成交。未知已启动任务必须对账，不自动重跑。

## 模块与单一职责

| 模块 | 职责 |
|---|---|
| market / snapshot / market_context / calendar | 原始公共行情、精确规格、因果闭盘、完整Profile和纽约参照 |
| facts / measurements / window_relation | 指定窗口的可复算事实与关系，不命名有效ICT结构 |
| application_knowledge / curated / support / audit_scope / discovery | 自足AK、固定来源、用途与对象审计/发现；应用和来源身份独立，导航不授知识引用 |
| curated_session / paging / compact | 新冻结身份、无图5只读工具、完整分页/回执、原价包无损表；失败页不授引用 |
| curated_decision / decision / paper | v2论点交接与当前状态、唯一ICT计划物化、原价tick资格及批次入场处置 |
| wake / managed_wake | 稳定watch重臂、状态一次通知、复查、原研究/日/管理额度及持久恢复 |
| research_budget / research_batch / preflight | 固定历史7槽、显式批次/停止、一次真实启动和无写入预检 |
| runtime / service | 隔离CLI/MCP、原任务启动资格与期限、单Host、异步接收/结果恢复和保护推进 |
| simulation / replay | 标准化数量的一分钟OHLC生命周期，歧义/缺路径保留 |
| metrics / presentation / page | 实际/下界/未知用量与时间、Host白名单状态及同看板入口 |
| reference / delivery / experience_review | 旧版来源/交付、离线候选审阅；旧协议不新增真实调用 |
| evaluation | 历史回顾诊断的兼容入口；API和CLI在读取输入或建立任务目录前拒绝新增诊断，原诊断记录保留 |

## 保护、恢复和证据边界

- receipt与watch原子持久化；journal写失败不假装已应用，重启使用原交付时间和原拒绝处置恢复。已拒新计划不能补装，管理命令须当前revision和原保护约束。
- 价格缺失、同棒顺序不明、已消费价格修订或不确定状态不猜补。旧保护不等模型返回；通知失败先保护，再阻新入场。
- 真实模型只读当前冻结资源，无shell/Web/图片/账户/委托。读取SDK成功不等模型专业理解，引用合法也不证明论点成立。
- 当前4632棒/12流并不保证所有场景信息充分，配对SMT未认证；15秒、加仓、盘外执行不支持。5来源缺正文、62未决保留。
- 旧curated Paper数量是剩余比例，毛R是明确假设下的模拟；交易成本未知，净结果不补零。旧路线不提供真实执行；XYZ新路线的P2本地接口见上方剧本契约，实际账户与订单生命周期仍未启用或验收。
- 失败前缀用量只作下界；未知模型调用和费用不计零。30—60秒、数万token及8—12次/日尚未由当前模型前向证实，单次高成本旧失败保留。
- 本地工程、目标模型质量、前向效果和实际发布分开验收，不自动升级runtime_ready，不做历史收益回测。

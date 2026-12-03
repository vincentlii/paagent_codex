# 独立 ICT 本地研究运行器

当前协议是`curated_knowledge_research_v1`＋`direct_mcp_batches_v1`＋curated decision v2，运行无图。代码负责事实、时序、唤醒、数学和保护，单一ICT角色负责专业解释。当前只读公共行情与本地Paper，不向交易所下单。

先读仓库`ict_bot/IMPLEMENTATION_PLAN.md`、`ict_bot/work/pre_forward_20261101/README.md`，再读本次相关application契约；本目录AGENTS提供导航，不替代源码。

## 当前使用

从项目根运行；路径只是示例。知识和应用资产是显式外部只读资源，安装wheel后仍需提供`--catalog`和`--source`，固定0.6.1与其父版0.5同时保留。

```powershell
# 只读候选预检；无新鲜输入/未获批/不在时窗时退出2，不领取任务
.venv/Scripts/python.exe -B -m pa_agent.ict_bot.preflight --batch-plan ict_bot/application/forward_batch_candidate.json --state-root <实际ICT状态目录>

# 公共采集与本地观察；不调用模型，也不是纯只读预检，会保留观察状态
.venv/Scripts/python.exe -B -m pa_agent.ict_bot.service --windows ict_bot/examples/forward_windows.json --knowledge-delivery curated_knowledge_research_v1 --evidence-transport direct_mcp_batches_v1 --once
```

真实模型仅能在明确获批的批次中启动，候选文件`approved_for_execution=false`不能直接使用。实际入口还需显式`--run-model --batch-plan <获批文件> --codex-home <ICT专属已登录目录>`，知识/transport/windows参数与上述当前协议一致，`--state-root`绑定登记目录，runs固定在其下；默认状态位于PA_AGENT_HOME的ICT专属目录。不要复制认证、配置、旧会话或以移动目录重置额度；不要把候选自动改成已批准。详细规则见`ict_bot/application/RESEARCH_BATCH_AND_PREFLIGHT.md`。

`--once`等待已经启动的有界任务后退出；持续模式按一分钟刷新保护路径、新5m截止刷新完整事实，事件或到期才领取LLM任务。已有保护在批次停止后继续；停进程则本地模拟不再推进，后续缺路径仍保持不确定，不能补猜成交。未知已启动任务必须对账，不自动重跑。

## 模块与单一职责

| 模块 | 职责 |
|---|---|
| market / snapshot / market_context / calendar | 原始公共行情、精确规格、因果闭盘、完整Profile和纽约参照 |
| facts / measurements / window_relation | 指定窗口的可复算事实与关系，不命名有效ICT结构 |
| curated / support / audit_scope / discovery | 当前固定知识、用途与对象审计/双语发现；导航不授知识引用 |
| curated_session / paging / compact | 新冻结身份、无图5只读工具、完整分页/回执、原价包无损表；失败页不授引用 |
| curated_decision / decision / paper | v2论点交接与当前状态、唯一ICT计划物化、原价tick资格及批次入场处置 |
| wake / managed_wake | 稳定watch重臂、状态一次通知、复查、原研究/日/管理额度及持久恢复 |
| research_budget / research_batch / preflight | 固定历史7槽、显式批次/停止、一次真实启动和无写入预检 |
| runtime / service | 隔离CLI/MCP、原任务启动资格与期限、单Host、异步接收/结果恢复和保护推进 |
| simulation / replay | 标准化数量的一分钟OHLC生命周期，歧义/缺路径保留 |
| metrics / presentation / page | 实际/下界/未知用量与时间、Host白名单状态及同看板入口 |
| reference / delivery / experience_review / evaluation | 旧版来源/交付、离线候选审阅及历史传输诊断；旧协议不新增真实调用 |

## 保护、恢复和证据边界

- receipt与watch原子持久化；journal写失败不假装已应用，重启使用原交付时间和原拒绝处置恢复。已拒新计划不能补装，管理命令须当前revision和原保护约束。
- 价格缺失、同棒顺序不明、已消费价格修订或不确定状态不猜补。旧保护不等模型返回；通知失败先保护，再阻新入场。
- 真实模型只读当前冻结资源，无shell/Web/图片/账户/委托。读取SDK成功不等模型专业理解，引用合法也不证明论点成立。
- 当前4632棒/12流并不保证所有场景信息充分，配对SMT未认证；15秒、加仓、盘外执行不支持。5来源缺正文、62未决保留。
- Paper数量是剩余比例，毛R是明确假设下的模拟；交易成本未知，净结果不补零。真实Demo adapter/账户与订单执行尚未实现或启用。
- 失败前缀用量只作下界；未知模型调用和费用不计零。30—60秒、数万token及8—12次/日尚未由当前模型前向证实，单次高成本旧失败保留。
- 本地工程、目标模型质量、前向效果和实际发布分开验收，不自动升级runtime_ready，不做历史收益回测。

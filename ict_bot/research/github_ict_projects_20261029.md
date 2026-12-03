---
lifecycle: active
capability: research-only
verification_scope: static-source-review
最后核查: 2026-10-29
---

# GitHub ICT 项目调研与本项目可借鉴部分

## 结论

GitHub 已有 ICT/SMC 机械机器人、代码＋LLM 分析器、知识 Skill 和研究回测。**值得借鉴局部设计，不值得整套替换我们当前的独立 Zeussy ICT bot。** 本次重点核查9个公开项目的目录、相关源码和许可；未找到能核实为宙斯官方实现、又已证明专业判断和成本后表现的完整机器人。这只是本次检索结果，不是全网不存在的证明。

最优先研究：OpenMobius 的作者/学派检索边界，mnq-ai-trader 的静态/动态上下文与事件管理交接，smc-ict-research 的因果与反例测试。不能照搬的部分：代码先替LLM确认专业结构、任意共振评分、把技术失败返回HOLD、用通用ICT摘要替代宙斯原始知识。没有一个已核查项目提供了我们目标市场、完整知识、实际交付时限下的低成本非劣证据。

本任务仅增加研究文档与阅读入口；未安装外部Skill、未执行第三方仓库代码、未运行回测或交易模型、未引入依赖、未改变现有策略/知识发行/默认协议。

## 项目与取舍

| 项目 | 真实形态与源码证据 | 值得借鉴 | 本项目不直接采用的部分 |
|---|---|---|---|
| [MobiusQuant/OpenMobius-skill](https://github.com/MobiusQuant/OpenMobius-skill/tree/4c1cffc2ef03221c25f87ef6ee7feeb4a3852e86) | 宿主LLM使用的知识/行情工具；检索本身不调用另一个LLM | 作者/学派硬过滤、别名＋BM25/语义混合检索、索引与正文区分 | 其结构指标的解释权限；top-K片段不能替代完整前提/反例闭包 |
| [fgomecs/mnq-ai-trader](https://github.com/fgomecs/mnq-ai-trader/tree/811420adff70539e31ababce64c634dd90441f02) | Claude入场/持仓判断、行情与执行模块、会话记忆、事件触发管理 | 稳定规则与动态行情分开、watch交接、减少无变化重复调用、记录输入/答案 | 信号计数预筛、程序方向/阶段/评分、概率常数、固定跳数管理、异常变HOLD |
| [cheetah-trade/tradefloor-mcp](https://github.com/cheetah-trade/tradefloor-mcp/tree/83425c57421b76c16d31113a7e84823a371052a9) | SMC结构计算MCP，输出JSON；不是完整交易机器人 | 明确窗口和时间戳、纯函数与MCP分层、工具返回和权限边界测试 | 将MSS映射ChoCh及代码判断trend/OB/sweep；OHLC不能证明机构行为 |
| [joshyattridge/smart-money-concepts](https://github.com/joshyattridge/smart-money-concepts/tree/1b62fd6c41e1f508e7ed76831a039fa4c82d42f6) | Python SMC指标库；不是LLM bot | 字段组织、几何定义的对照和反例 | 回看标签直接作为实时事实；摆动/FVG/回补均须重新审查可知时间 |
| [harshatangirala/smc-ict-research](https://github.com/harshatangirala/smc-ict-research/tree/69f210cd35605840c811aa865007dde4f3e85970) | 日频美股机械信号研究，有统计/成本/滚动验证代码 | 截断不变性、故意泄漏的测试哨兵、匹配随机基准、边界purge、成本敏感性 | 日频持有模型、同信号棒收盘入场假设、美国股票费用参数和指标许可不能直接搬到OKX |
| [SrsBlack/ict-knowledge-library](https://github.com/SrsBlack/ict-knowledge-library/tree/9b089669e5d1b662c47b426c2ec06ccee01d807e) | ICT概念Wiki与机器可读字段，不含执行/回测 | 概念/模型分层、别名、交叉关系、出处与修订记录 | 不批量导入正文；作者自身审计仍列出无证据和冲突页面，且无明确许可 |
| [Nijatzz/ict_trading_agent](https://github.com/Nijatzz/ict_trading_agent/tree/08147ae28203f1768194271b4a31e807c25e1ea0) | 检测器＋叙述/评估模块；已读回测路径主要机械化 | 保留负面结果、消融/成本研究问题意识 | 高周期可知时间存在具体缺陷；不能把其回测外推为宙斯或LLM无效 |
| [sixscripts-ai/train-ict](https://github.com/sixscripts-ai/train-ict/tree/0f0dd8e8f85af08b1c838ded4c09b8c3d0a45df2) | 教材/交易日志、本地RAG问答及规则工程 | 个人日志与教材区分、正例/反例组织 | 已读RAG仅top-5片段且允许缺证时补一般建议，没有完整条件闭包保证 |
| [IncognitoOmi/Gemini-SMC-Trading-Bot-](https://github.com/IncognitoOmi/Gemini-SMC-Trading-Bot-/tree/efcb66a10da8138c083548849cfd231a52a2584c) | 42行图像上传问答应用 | 作为“AI bot名义不等于交易系统”的反例 | Prompt强制给交易、禁止等待；依赖截图，缺少独立事实/交付/执行约束 |

## 1. 最值得补到本项目：知识发现更好，但不能以命中片段代替读完

OpenMobius 的 `build_where_filter` 将 School 与 source 用AND组合，同字段多值才OR；空范围不自动扩成其他作者。输出也有区分：canonical JSON读取完整卡，School/evidence返回有边界的document/metadata，compact只给发现用的标题/分数/路径。它没有“所有检索均返回完整原始教学”的保证。[过滤源码](https://github.com/MobiusQuant/OpenMobius-skill/blob/4c1cffc2ef03221c25f87ef6ee7feeb4a3852e86/scripts/_lib/retriever.py#L308)、[正文与索引输出](https://github.com/MobiusQuant/OpenMobius-skill/blob/4c1cffc2ef03221c25f87ef6ee7feeb4a3852e86/scripts/kb_retrieve.py#L779)。

本项目已有 `reference.py` 的完整依赖、当前审计和未决闭包，以及 `runtime.py` 的读取回执与全文分页。当前发现入口主要是字面查找，**可增强发现层，保留既有完整读取层**：

1. 用当前已核验的术语、中文/英文别名和主题关系建立轻量索引；先考虑现有依赖可实现的字面/词项排序，不先引入向量平台。
2. 来源至少区分Zeussy原文、ICT原作者、其他讲师、研究者加工；当前发行/研究分支边界仍由Host强制，不由检索分数放宽。不存在的作者元数据不能靠模型补造。
3. 搜索只返回精确ID及可解释匹配原因；LLM按问题选择，再读完整有效单元、依赖、反证、管理限制与当前审计。检索分数不是信号质量/胜率，也不由代码根据行情类型选择交易模型。
4. 增补遗漏前提、同词异义、跨作者污染、空结果不越界的检索评价；只有相关条件/反例召回与完整性通过，才在新冻结协议研究常驻/按需划分。不能为了省token直接把全量必读换成top-5。

OpenMobius 的[运行契约](https://github.com/MobiusQuant/OpenMobius-skill/blob/4c1cffc2ef03221c25f87ef6ee7feeb4a3852e86/SKILL.md#L301)把SMC指标作为结构分析依据，甚至在指定分支将其视为结构ground truth。这是对方的系统选择，不是我们的授权边界；不导入该Skill来接管当前ICT角色。

## 2. 成本与连续管理：借鉴组织方法，不照抄其省钱数字

mnq-ai-trader 的 `analyze_market` 将规则、稳定watch/session与动态行情分块，实际模型请求及用量记录可见；`main.py` 的持仓逻辑根据事件和正常复查间隔决定何时调用。代码还设无变化跳过，但新1m棒、价格阈值、watch刷新等会解除跳过，**不是本项目已批准的5m每棒调用方案，也不是日用成本已过的依据**。[静态/动态分块](https://github.com/fgomecs/mnq-ai-trader/blob/811420adff70539e31ababce64c634dd90441f02/claude_brain.py#L1365)、[模型请求与记录](https://github.com/fgomecs/mnq-ai-trader/blob/811420adff70539e31ababce64c634dd90441f02/claude_brain.py#L1545)、[持仓事件](https://github.com/fgomecs/mnq-ai-trader/blob/811420adff70539e31ababce64c634dd90441f02/main.py#L197)。

本项目已具备事件＋有限全景复查、原观点时点、结构化watch、独立旧保护。新增价值主要是：知识稳定身份与动态事实分离、读取结果避免重复展现、管理交接把“原论点/待确认事实/失效/期限”说清。缓存是否命中和节省多少仍须用本Provider的实际回执验证；不能直接套其他API缓存计价，也不在Frozen Job外建立模型可变记忆。

特别不采用其异常处理：`claude_brain.py` 第1603行起捕获异常后返回HOLD。该项目亦有多项结构/方向/共振评分预筛和固定跳数管理；本项目继续区分technical stop与专业wait，保护路径持续运行，LLM拥有专业有效性判断。[异常分支](https://github.com/fgomecs/mnq-ai-trader/blob/811420adff70539e31ababce64c634dd90441f02/claude_brain.py#L1603)。

这些思路可帮助研究当前3937640 token失败诊断的成本问题，但没有外部证据证明“照搬后可低成本递送我们全部必要知识”。不能把外部短Prompt/小工具调用与本项目完整知识语义视为同等输入。

## 3. 对当前无图目标最有用的教训：标出哪个时点才知道

smart-money-concepts 的FVG使用 `shift(-1)` 并把输出标在中间棒；这类几何要到第三棒闭盘才完整可知。`MitigatedIndex`向后扫描；摆动使用右侧数据，还会删除连续极点、补首尾端点。**这些是有事后含义的序列标签，不天然是实时可交易事件。** 不能仅在最终DataFrame上加一个bar timestamp就当因果事实；future引用并不一概错误，关键在于输出含义和最早可知时间。[FVG和回补](https://github.com/joshyattridge/smart-money-concepts/blob/1b62fd6c41e1f508e7ed76831a039fa4c82d42f6/smartmoneyconcepts/smc.py#L55)、[摆动与端点](https://github.com/joshyattridge/smart-money-concepts/blob/1b62fd6c41e1f508e7ed76831a039fa4c82d42f6/smartmoneyconcepts/smc.py#L136)。

tradefloor-mcp 把窗口下标映回时间戳、区分价格触区与收在区内，纯函数和MCP外壳分开，值得参考。但一个 `time` 不能替代本项目的形成时点/确认时点/known_at/cutoff；其trend、MSS/ChoCh映射和sweep解释不应作为确定性市场事实导入。[工具输出](https://github.com/cheetah-trade/tradefloor-mcp/blob/83425c57421b76c16d31113a7e84823a371052a9/src/tradefloor_mcp/tools.py)、[边界与体积检查](https://github.com/cheetah-trade/tradefloor-mcp/blob/83425c57421b76c16d31113a7e84823a371052a9/tests/test_security_boundaries.py)。

未来只在确需新增测量时验证：删去cutoff之后的数据，当时已知输出不能改变；可回看确认的几何对象另存origin与confirmation时间。任何代码测量仍不替LLM决定重要摆动、有效CSD、优质POI或SMT适用性。

## 4. 验证方法值得用，外部收益结论不能直接用

smc-ict-research 的测试有两层：切掉未来后重新计算，确认当时事件不变；再故意加入会使用未来的label，确认测试真的抓得住，且label不进入可交易事件。滚动训练验证会清除结果尚未在测试开始前已知的训练交易，成本代码另作敏感性分析。[因果与泄漏哨兵](https://github.com/harshatangirala/smc-ict-research/blob/69f210cd35605840c811aa865007dde4f3e85970/tests/test_no_lookahead.py)、[purge实现](https://github.com/harshatangirala/smc-ict-research/blob/69f210cd35605840c811aa865007dde4f3e85970/analytics/walkforward.py#L93)、[成本](https://github.com/harshatangirala/smc-ict-research/blob/69f210cd35605840c811aa865007dde4f3e85970/backtest/engine_tc.py)。

这些可以进入我们未来评价设计；随机对照应匹配市场/时段/风险和持仓机会，不能制造每棒LLM对照。不要照搬其信号棒收盘入场、日频持有及11—26bp美国股票费用，也不要把单信号前瞻收益等同本地限价单的真实生命周期。其结果未经本次重跑，不能外推为宙斯日内、OKX或LLM必然无效。

Nijatzz 项目尤其说明README不足以作验收：数据入口全历史重采样后，4H明确采用左标签，直接把桶起点保存为timestamp；回测用 `timestamp <= current_ts` 切片，没有核查桶的闭盘时间。**静态源码显示该路径可能提前使用尚未闭盘高周期桶的最终OHLC**，本次未执行复现，也未证明所有其他研究脚本均走此路径。已读回测还以机械bias构造mock narrative，把weekly当monthly，不是对完整LLM自主分析的检验。[数据入口](https://github.com/Nijatzz/ict_trading_agent/blob/08147ae28203f1768194271b4a31e807c25e1ea0/data_ingestion.py#L407)、[切片](https://github.com/Nijatzz/ict_trading_agent/blob/08147ae28203f1768194271b4a31e807c25e1ea0/backtester.py#L155)、[mock narrative](https://github.com/Nijatzz/ict_trading_agent/blob/08147ae28203f1768194271b4a31e807c25e1ea0/backtester.py#L189)。

## 5. 知识库参考：先查其自我审计，再看目录完整度

SrsBlack 的概念模板含定义、适用条件、机器字段、常见误用、相关概念和来源，适合参考组织方式。特别有用的是其FVG页将“几何定义”与“具体交易模型需要的位移条件”区分，避免把定义直接当入场资格。[模板](https://github.com/SrsBlack/ict-knowledge-library/blob/9b089669e5d1b662c47b426c2ec06ccee01d807e/TEMPLATE.md)、[FVG审计页](https://github.com/SrsBlack/ict-knowledge-library/blob/9b089669e5d1b662c47b426c2ec06ccee01d807e/concepts/06-fair-value-gaps/fair-value-gap.md#L11)。

但README称226文件，当前树内concepts目录实际有288个md；更实质的是其2026-10-08日志报告68页审计中24页有错误、4页无法验证，并列出剩余冲突与约150个stub来源页面。这是**作者自报审计结果**，并非本次对教学原话的重新认证。不能据README“完整/审计通过”、high置信标签或文件数量相信全库，更不能用它填平我们62项宙斯未决。[作者审计日志](https://github.com/SrsBlack/ict-knowledge-library/blob/9b089669e5d1b662c47b426c2ec06ccee01d807e/log.md#L9)。

sixscripts的已读RAG只取5个相似片段并可在缺证时给一般ICT建议；Gemini截图应用甚至要求无论风险都给交易。两者都不满足我们的完整条件/反例及允许等待要求。[RAG源码](https://github.com/sixscripts-ai/train-ict/blob/0f0dd8e8f85af08b1c838ded4c09b8c3d0a45df2/ai_rag/scripts/rag_chat.py#L15)、[截图应用](https://github.com/IncognitoOmi/Gemini-SMC-Trading-Bot-/blob/efcb66a10da8138c083548849cfd231a52a2584c/vision-app.py#L11)。sixscripts README所指main brain路径在本次树中未找到，未将该部分宣传计为已核查实现。

## 引用、代码复用与实施顺序

“引用链接作研究对照”“借鉴方法自行实现”“复制代码”“导入知识正文”是不同动作。当前只做前两者的研究评估，不引入任何代码或知识内容。

| 项目 | 本次许可核对 | 本项目取舍 |
|---|---|---|
| OpenMobius、tradefloor-mcp | 均有Apache-2.0 LICENSE | 局部代码可列候选；实际使用前按文件检查NOTICE/版权及第三方内容，不能据代码许可认证教材正文权属 |
| smart-money-concepts | MIT LICENSE | 可参考/候选复用，但技术可知时间与专业权限仍须单独审查 |
| smc-ict-research | 根MIT；NOTICE明确5个LuxAlgo衍生文件另属CC-BY-NC-SA-4.0 | 先借鉴测试/评价设计；不把整个仓库误标为MIT搬入，尤其不直接移植signals或legs |
| mnq-ai-trader、Nijatzz、sixscripts、SrsBlack、Gemini截图应用 | 当前树未见明确许可；SrsBlack README还写许可TBD | 暂只链接和研究，不复制正文或代码，不认定已获复用许可 |

许可依据：[OpenMobius](https://github.com/MobiusQuant/OpenMobius-skill/blob/4c1cffc2ef03221c25f87ef6ee7feeb4a3852e86/LICENSE)、[tradefloor](https://github.com/cheetah-trade/tradefloor-mcp/blob/83425c57421b76c16d31113a7e84823a371052a9/LICENSE)、[smart-money-concepts](https://github.com/joshyattridge/smart-money-concepts/blob/1b62fd6c41e1f508e7ed76831a039fa4c82d42f6/LICENSE)、[混合许可NOTICE](https://github.com/harshatangirala/smc-ict-research/blob/69f210cd35605840c811aa865007dde4f3e85970/NOTICE)、[GitHub关于无许可仓库的官方说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)。这是一份当前文件许可清单，不是法律兼容性结论。

建议按现有计划插入，不改市场判断权限：

1. **N4优先**：完善双语术语发现、来源scope与可解释匹配；选中后仍使用现有完整来源闭包与回执。记录召回遗漏、字节/工具次数、实际累计token，不先上Chroma/多Agent知识选择器。
2. **N1/N3同步**：新增几何测量前参考因果反例；保留形成/确认/可知时点，不导入通用库的专业标签。
3. **N5/N6**：知识和事实输入稳定之后，再验证独立ICT模型的背景/竞争路径/失效/管理；参考稳定/动态交接，仍为单逻辑角色＋事件复查。
4. **N7/N8**：借鉴匹配对照、净成本敏感性及失败覆盖；沿用实际Host交付、限价成交歧义、未知费用和历史/前向分离。外部仓库没有替我们完成这些验收。

与本项目的对应源码：[完整依赖读取](../../pa_agent/ict_bot/reference.py)、[冻结/工具/引用审计](../../pa_agent/ict_bot/runtime.py)、[因果窗口测量](../../pa_agent/ict_bot/measurements.py)、[调度](../../pa_agent/ict_bot/wake.py)、[运行Host](../../pa_agent/ict_bot/service.py)。当前成本/失败证据见[本地验收记录末节](../work/layered_delivery_20261029/REVIEW.md)。以上为后续实施建议，尚未接入代码或晋级默认。

## 检索与核查范围

使用GitHub仓库搜索 `ICT trading bot`、`smart-money-concepts`、`Zeussy`；网页检索补充 `ICT LLM bot`、`ICT RAG trading agent`、`Zeussy CSD`、`宙斯 ICT`等。排除同名信息通信技术ICT、仅广告/闭源说明和无关项目。GitHub读取使用官方连接器，源码按上表固定commit核查；没有以星数、README效果图或作者职业自述代替验证。

单个既有ICT专家subagent协助核查OpenMobius/Nijatzz，主线程读取关键源码并复核取舍；没有增加其他subagent。只做静态审查，不是完整安全审计、全部源代码审计、收益复现或宙斯原话认证。相关源码可能更新，后续复制或实施必须重新核对固定版本及许可。新文档校验本地链接/来源定位即可，本任务不重复软件回归测试。

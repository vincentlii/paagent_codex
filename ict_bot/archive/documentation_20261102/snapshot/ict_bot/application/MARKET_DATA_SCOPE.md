# 首发数据与市场边界

2026-11-01。第8步完成当前公共数据供给、源身份与成本未知边界的工程适配；不认证收益、SMT迁移或账户执行资格。

## 数据Profile

新输入`ict_study_input_v2`显式使用`ict_structured_market_v1`，配置见`../examples/forward_windows.json`。每个US100/US500合约提供1m×120、5m×576、15m×1000、1h×400、4h×180、UTC日棒×40，合计4632根。数量是有界信息供给政策，不是宙斯规则或每笔必须扫描的形态条件；更远历史和15秒/tick仍不可用。

相比旧30/20棒示例，新数据可提供前一纽约研究时段、民用日/周与当前日/周开盘的原始依据。1m只覆盖最近两小时，不伪称拥有全天一分钟历史；日/周参照使用其明确15m/1h原生窗口。午夜/现金开盘读对应源棒open，仍须等该源棒闭盘后才能按本协议交付，不能倒填其可知时间。近期开盘棒未闭盘时对应参照明确不可用。

`reference_coverage`逐项列UTC边界、纽约民用或研究身份、源周期、完整/缺失、原fact ID、原值/同价极值和实际known_at。秋季民用周可有169小时，春季可有167小时，不换成UTC周或固定24小时日。无已核验现金研究时段或缺日历时保留具体不可用原因。程序不把这些参照选为重要摆动、目标或POI。

`data_ready`只证明该包声明的原始窗口完整、新鲜及因果，不证明任何ICT判断足够。需要更长背景、细尺度、同步对应锚点或缺失来源时，LLM必须保留具体限制。两合约同步同源也不证明有效SMT，配对适用性继续`unverified`。

## 当前公开观察

本轮新鲜公开采集两合约规格、ticker与资金费，不读取账户或凭证。数据逐份保存实际获取时间、源timestamp及原始字符串，绑定同一Frozen Packet；获取时点晚于闭盘cutoff的报价属于冻结前的执行环境观察，不冒充新的已确认K线。

当前规格观察：US100 tick=1、lot/min=0.0001张；US500 tick=0.1、lot/min=0.001张；两者linear、USDT结算、ctVal/ctMult=1，ctValCcy分别US100/US500。这些只属于本次观察，不永久写死。完整原始字段见本轮JSON，不使用旧浮点spec替代精确执行约束。

账户佣金保持`unknown_no_authenticated_account_read`，滑点未知；一次bid/ask不等实际成交价或订单规模成本，资金费采样不等完整持仓资金费用。净收益继续未知。地区资格、真实账户点值/保证金/数量与执行仍须其独立适配；本地标准化数量Paper不冒充交易所Demo。

源价格使用`last`，历史请求省略`adjust`，按官方默认未复权并在context中固定身份，不发送未记载的`adjust=none`。index/mark/CME/CFD数据不混入。24/7合约时段与项目纽约研究窗口分开；公开资料核查见`../work/pre_forward_20261101/MARKET_SOURCE_REVIEW.md`。

## 实际采集及交付

本次公共采集耗时20.95秒，12流共4632确认棒，各自连续，同截止；10个当日可定义参照均完整。当天为纽约周末，无现金开盘研究时段，未伪造。原采集记录保留，不倒填为前向模型样本。一次采集不证明长期无缺口、所有场景适配或实际端到端性能。

原始价格事实需要288页，超旧证据额度。新数据Host因此显式冻结`lossless_price_table_v1`：复用现有typed record table，只共享字段名/常量，原packet及每行十进制、时间、fact ID完整保留；所有页可精确重组。源查询仍返回原始事实，旧raw任务不变。当前价包含context/参照为143页；该字节下降不作实际token或模型效果证据。

新表格任务的证据预算按`2×全部必读页数+2+128`与原256取较大，覆盖逐页SDK回执并保留128条来源调查事件。它不增加模型调用额度或日预算，不让读取完整来源成为无额度的装饰；调查仍有界，失败/额度耗尽仍为技术停止。旧raw256不迁移。数据更多可能增加实际成本，须由首次前向真实用量评价，不能为了达标删掉必要背景。

## 使用与状态

仅只读新鲜观察示例：

```powershell
.venv/Scripts/python.exe -B -m pa_agent.ict_bot.service --windows ict_bot/examples/forward_windows.json --knowledge-delivery curated_knowledge_research_v1 --evidence-transport direct_mcp_batches_v1 --once
```

未加`--run-model`不会调用模型；本轮没有账户、发单或发布。旧`public_windows.json`保留原示例范围，不能当新Profile充分性证明。下一步确定本地Paper执行路线、冻结约束与启动前整体验收；真实模型频率、性能、知识运用、连续管理和成本后结果仍待前向记录。

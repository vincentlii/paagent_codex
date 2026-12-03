# 纽约上午的公开 Paper 成本验收

2026 年 11 月 27 日纽约 11:02:18 至 11:02:52，使用当前 ICTBot 的 `capture-cost` 同一入口取得三次 XYZ100 报价。三个快照均位于 08:45–11:30 入场窗口，通过原报价验证并可从原始盘口及元数据复算。XYZ100 价差为 1–2 点，盘口年龄 338–397 毫秒。SP500 同期留存了三次公开盘口，价差为 0.1–0.7 点。[XYZ100 原始采样](xyz100-observation-1.json) · [SP500 原始采样](sp500-book-1.json) · [完整复算](cost-sensitivity.json)

两标的元数据均显示 Growth Mode 开启，费率系数为 1.0，显示的每小时资金费率为 0.000625%。Paper 草案采用无折扣 Tier 0 公开费率，maker 0.003%、taker 0.009%。分别在三份原始数据中切换增长模式进行离线检查，原配置均返回 `fee_terms_changed` 并拒绝入场。该草案有日期和有效期，实际账户费率与滑点尚待对应账户和执行证据核实。[费用草案](cost-draft.json) · [官方费率](https://docs.trade.xyz/perp-mechanics/fees/) · [资金费规则](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding)

使用现行成本模型复算被动入场、单目标 2R 的假设计划，覆盖三个实采快照和多空方向。表中为首次满足 0.1R 成本条件的整数点止损距离范围。资金费次数为持仓情景，实际结构止损仍由剧本决定。

| 费用情景 | Paper | P2 IOC 止盈 |
| --- | ---: | ---: |
| 增长模式，2 次资金费 | 42–53 点 | 47–59 点 |
| 增长模式，7 次资金费 | 50–61 点 | 55–67 点 |
| 假设关闭增长模式，7 次资金费 | 285–299 点 | 341–353 点 |

本次观察为感恩节后提前收市日。2 次与 7 次分别是较短和压力持仓情景。成本配置尚未绑定已批准批次，样本只作为首轮准备及费用闸门依据。短测期间无模型、账户或订单操作。[复现用 Profile](observation-profile.json) · [安装包摘要](../playbook_databento_batches_20261127/verification.json)

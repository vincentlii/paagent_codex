# 资金费估算的预言机价格校验

Hyperliquid 的实际资金费以预言机价计算名义金额。Paper 和 P2 入场资格的公共报价在预言机价高于卖一价和标记价时，原本会低估资金费。现采用这三个已核实价格中的最大值，统一用于预计和压力资金费。场所实际结算仍由成交与资金费流水证明。[Hyperliquid 资金费规则](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding)

相关反例先在旧实现中复现。33 项定向回归通过，覆盖 Paper 与 P2 的共同资金费、价格完整性和执行边界。新版 Windows wheel 复跑两种资金费场景。用修复后的源码离线复算已保存的纽约上午三份报价，逐项与原报价一致。[原始上午证据](../playbook_morning_cost_20261127/README.md) · [离线复算记录](morning-recheck.json) · [定向回归](regression.xml) · [安装后回归](installed-tests.xml)

已重建安装包，沿用上一版在 Ubuntu 验收过的依赖锁。当前包已完成 Windows 安装核对，当前包的 Ubuntu 安装待对应检查。已保存的报价及回放数据继续按原身份读取。[安装包](install-bundle.zip) · [核验摘要](verification.json) · [上一版 Ubuntu 验收](../playbook_linux_databento_20261127/README.md) · [文档前版](document-snapshot.json)

# Paper 无模型恢复验收

2026-11-27。正常 Paper 启动要检查原额度、批次和模型凭据。新增 `operator recover-paper` 使用原运行版本和指定纽约会话，从冻结检查点继续原模拟挂单与仓位。恢复持有正常 Paper 状态锁，先追加禁入控制，再采集和逐市场追加闭盘棒。未处理触发不能借重启激活，原生 P2 入场也检查这条门禁。原已收到的管理回执仍按原时钟处理，新的模型复核触发会记录但不排队。真实路径缺失或模型结果未知保留原状态。

回归覆盖批次到期且原预算和模型凭据缺失、已开仓继续推进、模型复核不冻结新任务、配对行情失败时主市场仍能退出、已结束交易写入模拟风险账，以及 P2 阻止领取新入场。共通过 115 项相关离线用例。Windows 隔离安装后运行 2 项恢复用例，核对 96 个 ICT 源文件与 1,021 份资产。P2 回执测试在源码环境运行，其中的构造用例依赖仓库历史资源位置。当前包的 Linux 现场运行仍待验收。[配置契约](../../application/PLAYBOOK_P0.md#配置和安装交付)

另只读检查 Hyperliquid 测试网公开合约目录。`xyz:XYZ100` 未标下架，`xyz:SP500` 已标下架。该快照只证明公开目录状态，测试网双标的验证无法依据这两份目录项完成。此次没有启动真实模型、查询账户或发送订单。[目录证据](testnet-markets.json) · [官方资产编号计算](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/asset-ids)

[安装包](install-bundle.zip) · [摘要](verification.json) · [相关回归](regression.xml) · [隔离安装回归](installed-tests.xml) · [原文快照](document-snapshot.json)

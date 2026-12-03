# Hyperliquid 永续价格精度验收

重现了两类本地错误。Paper 的 tick 允许场所禁止的小数价格进入 P2 意图。紧急减仓按 Paper tick 取整时也可能产生场所拒绝的价格。修复后，入场与管理结构价在写入意图前检查原值；保护限价和有滑点边界的减仓限价使用两个网格的交集。验收覆盖 `szDecimals` 限制、五位有效数字、价格跨越一万时的双向取整，以及整数例外。 [场所精度规范](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size)

25 项定向回归通过。Windows 使用现有测试依赖，单独安装新 wheel 后复跑 4 项，核对 97 个 ICT 源文件、1,021 份资料及原依赖锁。交易观点及结构价格仍由冻结的剧本给出；程序校验场所资格与滑点。实际场所受理、测试网订单生命周期和当前包的 Linux 安装待验。

[安装包](install-bundle.zip) · [核验摘要](verification.json) · [定向回归](regression.xml) · [安装后回归](installed-tests.xml) · [文档前版](document-snapshot.json)

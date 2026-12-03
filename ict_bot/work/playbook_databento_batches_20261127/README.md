# Databento 下载交付与 CME 双市场导入

## 数据交付

使用 Databento Historical 批量 API 取得 `GLBX.MDP3` 的 `ohlcv-1m`，分别请求 `NQ.v.0` 和 `ES.v.0`。两个请求的开始和结束时间一致，`stype_in=continuous`、`stype_out=instrument_id`。供应商根据上一日成交量选择主力，提供原始未复权价格。官方说明连续合约暂不能在网页下载请求页选择。[连续合约规则](https://databento.com/docs/conventions/symbology#continuous) · [历史批量 API](https://databento.com/docs/api-historical/batch/batch-submit-job)

为直接保留供应商映射，可用 `encoding=csv`、`compression=none`、`map_symbols=false`、`pretty_ts=false`、`pretty_px=false`。保留原 CSV、每份 CSV 对应的 `*.symbology.json`，以及批次的 `manifest.json`、`metadata.json`、`condition.json`。另外将两批出现的合约 ID 分别用 `symbology.resolve` 从 `instrument_id` 解析为 `raw_symbol`，保存原始 JSON。每日是否适合回放仍由交易日历和数据缺口检查决定。[下载文件说明](https://databento.com/docs/portal/download-center) · [官方映射 API](https://databento.com/docs/api-historical/symbology)

## 本地导入

`load-databento <新SQLite> <导入清单.json>` 支持 `ict_databento_verified_front_v2`。各市场用 `raw_mapping` 绑定其反向查询响应；`files` 各项除 `path`、`sha256` 外，通过 `continuous_mapping` 指定对应 CSV 的供应商前向映射。这两类映射字段的值同样使用 `path`、`sha256`。单个市场可列多份 CSV，每份绑定自己的映射。按上述取数参数，清单用 `timestamps="unix_ns"`、`prices="fixed_1e9"`。`delay_ms` 是回放中自成交分钟闭盘往后的显式假设，因果回放预检另核对截止是否足够。

导入期间核对每份源的 SHA256，按每根棒的 UTC 日期验证 `*.v.0 → instrument_id → raw_symbol`。若 CSV 自带 `symbol`，也核对该字段。缺失或冲突的映射、错误合约、重复分钟及源字节变化会使双市场事务失败。原 `ict_databento_volume_front_v1` 手工映射清单仍受支持。 [运行契约](../../application/PLAYBOOK_P0.md) · [旧清单示例](../playbook_databento_import_20261127/README.md)

## 验收

13 项定向回归通过，覆盖原清单、无 `symbol` 的供应商格式、两段合约换月、映射摘要变化、错误主力拒绝和回放预检。Windows 安装新 wheel 后复跑 8 项导入回归。测试使用按官方格式构造的行情与映射。真实供应商文件、实际交易周及当前包的 Ubuntu 安装仍待对应实测。[定向回归](regression.xml) · [Windows 安装后回归](installed-tests.xml) · [核验摘要](verification.json) · [安装包](install-bundle.zip) · [文档前版](document-snapshot.json)

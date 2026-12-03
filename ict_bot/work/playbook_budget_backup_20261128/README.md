# 首轮 Paper 原预算库备份预检

当前本机配置仍指向 `runtime/status/ict-study/observations.sqlite`，该路径没有原库。补查七个相邻 PAAgent 项目副本与备份目录，在可读范围未发现同名预算库或原发行登记。其中一个旧项目有 62 个条目拒绝读取。此前在本工作区找到六个单次诊断库，已核验七笔历史占额及其 26 份材料。以上证据尚不足以确认运行库的实际剩余额度和未决项。[补查结果](backup-discovery.json) · [此前预算证据](../playbook_budget_integrity_20261127/README.md)

复现了三个预检缺口。损坏的 SQLite 会使预检报错，存在回滚日志或读取过程中被修改的库仍可能报出余额。当前预检只读取稳定且无 WAL 或回滚日志的库，检测到不一致后保留余额和未决数量为未知。真正的启动与扣额仍使用原所有者锁和数据库事务。27 项相关回归通过。使用同一包在 Windows 和 Ubuntu 安装后核对六种账本状态，结果逐项一致。Ubuntu 全新安装依赖后通过依赖检查，并核对 97 个 ICT 源文件和 1,021 份运行资产。[原失败](red.xml) · [相关回归](regression.xml) · [双平台验收](verification.json) · [Ubuntu 依赖检查](linux/pip-check.log)

找到可信备份后，先核对它来自原 ICT 运行目录，连同原批准、批次与运行回执保留。尚存在写入日志时由原所有者完成对账，随后使用一致的备份，在原绑定路径运行只读预检。保留并结算原未决调用，首轮额度以原库的检查结果为准。所有验收使用构造账本，模型调用、账户请求和真实订单皆为零。[安装包](install-bundle.zip) · [源码与依赖身份](source-snapshot.json) · [复核脚本](probe.py) · [文档前版](document-snapshot.json)

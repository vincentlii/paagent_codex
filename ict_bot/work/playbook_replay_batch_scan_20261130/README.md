# 批量历史回放盘中复核的归档读取

批量回放使用多个交易日的盘中事件时，旧 CLI 为每个新交易日重新扫描并验证原始 CME 全库，同时在内存保留各日来源对象。回归从原 CLI 入口复现了两个交易日触发两次全库扫描。导入本身逐行读 CSV，原问题发生在历史模型批次的盘中事件检查阶段。

`replay-model --execute --all --store ... --manifest ...` 首次需要盘中事件资料时，复用现有 `ReplayArchive` 创建临时磁盘索引，并在同一次读取中核对原冻结库摘要。此后只读各日需要的窗口，内存只缓存最近一个场次的来源对象。进程结束或失败时关闭临时索引。单次调用及只读预算预检沿用原路径。交易策略、冻结档案摘要、审批和额度未变。[原执行契约](../../application/PLAYBOOK_P0.md)

33 项相关历史回归通过，其中实际 CLI 入口的构造用例验证跨日仅扫原库一次、来源缓存有界、临时索引退出关闭及原库字节不变。Windows 隔离安装更新包后复跑该用例，并核对 98 个 ICT 源文件和 1,021 份运行资产。业务代码仅 `research_cli.py` 变化。未下载或购买真实行情，模型调用和交易所请求为零。[回归](regression.xml) · [安装后验证](installed.xml) · [安装包](install-bundle.zip) · [版本核对](verification.json) · [更新前文档](document-snapshot.json)

同一安装包在 Ubuntu 24.04.5 和 CPython 3.12.3 全新安装，依赖检查通过。安装后核对源码与运行资产，使用真实 Linux Codex CLI 验证专用目录和工具隔离，并用两日构造数据复核跨日只扫描一次、关闭临时索引和保留原库字节。Ubuntu 回执成功且关机日志完整。会话切换丢失了宿主进程返回码，使用原客机回执、日志及关机后的镜像摘要独立复核。[Ubuntu 安装](ubuntu/guest-result.json) · [依赖检查](ubuntu/pip-check.log) · [回放核对](ubuntu/replay-probe.json) · [复核回执](ubuntu/verified-guest-evidence.json) · [临时文件清理](ubuntu/cleanup.json)

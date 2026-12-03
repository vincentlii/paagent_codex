# CME 执行路径登记前预检

此前回放覆盖问题在对照汇总时才报告。新增 `replay-fingerprints --check-paths`，在计算资料摘要时使用同一快照扫描，输出清单各场次两侧分钟计数及换约问题。缺分钟、晚于报告截止才可知或执行窗跨换约都会标出；检查失败退出码为 2。检查前不需要已登记 Profile，原研究库、模型和账户均无访问。 [运行契约](../../application/PLAYBOOK_P0.md)

用例覆盖完整执行窗、ES 缺一分钟、NQ 开盘截止边界换约及预检不创建文件。50 项相关离线回归通过。Windows 隔离安装后复跑 2 项预检用例，核对 97 个源文件与 1,021 份资产。场次数据为构造用例。真实 CME 数据、盲化模型表现和最新包的 Linux 安装仍需对应证据。

[当前安装包](install-bundle.zip) · [核验摘要](verification.json) · [相关回归](regression.xml) · [安装后回归](installed-tests.xml) · [文档前版](document-snapshot.json)

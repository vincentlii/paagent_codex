# 首轮 Paper 原预算来源与一致性验收

本机当前配置指向 `runtime/status/ict-study/observations.sqlite`。对工作区内六份同名 SQLite 作只读核对，每份只含单次旧诊断。检查项目交付及备份的 108 个 ZIP 文件目录，未发现原运行账本。这与已核验的七个历史占额、26 份原材料相符；首轮实际可用额度仍待原运行库核实。[本机查找记录](local-ledger-search.json) · [原材料核对](../playbook_linux_current_20261127/budget-lineage.json)

重现了历史摘要存在、占额明细丢失时，新调用仍可成功扣额的问题。修复后，启用时核对历史摘要、每条原始占额及原身份别名；实际领取预算在同一数据库事务再次核对。预检发现不一致时保留未知余额，领取路径返回明确原因。旧库第一次正常继承及已有原预约别名去重继续按原规则处理。[定向回归](regression.xml)

31 项定向回归通过，覆盖历史占额、Paper 预检、申请额度、盘后复盘和原生仓位复核。Windows 单独安装 wheel 后，以包内已核验历史文件复跑两项关键回归。此次只用构造数据库和替身调用，原预算库仍待找回。新包沿用上一版通过 Ubuntu 安装验收的锁定依赖，当前包的 Ubuntu 安装尚待复验。[当前安装包](install-bundle.zip) · [核验摘要](verification.json) · [安装后回归](installed-tests.xml) · [上一版 Ubuntu 验收](../playbook_linux_venue_grid_20261127/README.md) · [文档前版](document-snapshot.json)

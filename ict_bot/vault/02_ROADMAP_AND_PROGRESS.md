---
doc_id: ict-roadmap
doc_type: roadmap
title: 路线图与唯一实时进度看板
status: active
owner_scope: ict
owner_track: ict
updated: 2026-12-03
last_verified_at: 2026-12-03
verified_commit: 9670476
---

# 路线图与唯一实时进度看板

> 本看板遵循 [文档维护规范](../DOCUMENTATION.md) 七维验收口径，负责 **Phase 0 → Phase 6** 优化演进的实时状态追踪；既有 P0–P2 工程底座细项证据单一源维护在 [实施计划](../IMPLEMENTATION_PLAN.md)，两者通过相对链接联动、不双轨抄写。返回总入口见 [00 Home MOC](00_HOME_MOC.md)。

## 1. 七维状态全景基线（截至 2026-12-03）

| 验收维度 | 当前真实状态（不夸大、不混同） | 权威证据入口 |
| :--- | :--- | :--- |
| **已实现** | 知识链 `0.5.0 → 0.6.1 → 0.7.0`、`playbook` P0–P2 本地基础设施（59 核心模块 + 29 退休兼容模块）、Phase 0 双项目 3-Worktree 拓扑与 Obsidian Vault 门禁已完成 | [实施计划](../IMPLEMENTATION_PLAN.md) · [问题台账](04_ISSUES_AND_FIX_LOG.md) |
| **验证环境** | Windows 本地 + Ubuntu 24.04.5 隔离安装、86 份 ICT 单元测试、1,000 组状态机 Fuzz、74 项数值溯源、双市场短时实采（1.3–4.4s）与文档/原件保护门禁均已通过 | [Ubuntu 换月安装回执](../work/playbook_reference_roll_20261201/README.md) · [门禁工具](../tools/check_documentation.py) |
| **是否获准启动** | 仅获准主网公共行情短测与用户单独批准的**一次性首轮 Paper（`gpt-6-luna/xhigh` 最多 2 次，已消耗 `0/2`）**；暂缓启动以待 Phase 1–5 排雷提速。无新增付费批次、真实发单或 VPS 发布授权 | [首轮预算实现](../work/playbook_first_paper_budget_20261129/IMPLEMENTED.md) |
| **专业效果** | **未验证**（真实模型前向调用次数 = `0`，回忆探针与三臂对照样本 = `0`） | [诊断与基线契约](../application/PLAYBOOK_P0.md#独立判断回忆探针与基线) |
| **性能与容量** | **未达标（核心瓶颈）**：当前单轮输入实测 `216,321–228,159 tokens`（逼近 CLI `272k` 硬顶）且 Prefix Cache 命中率 `0%`；目标压缩至 `45k–60k tokens`、`50%–65%` 缓存命中 | [请求容量测量](../work/playbook_request_size_20261201/README.md) · [MCP 容量对照](../work/playbook_mcp_context_capacity_20261201/README.md) |
| **交易结果** | **未验证**（样本外净期望 R = `0` 样本；P2 真实发单 = `0` 次；Testnet 实测 `SP500` 下架且 `XYZ100` 价差 `4,113` 点不可双标的验收） | [测试网公开快照](../work/playbook_testnet_market_20261201/observation.json) |
| **是否发布** | **未发布**（尚未在 VPS 持续运行，尚未启用任何真实交易所账户） | [运维手册](03_OPERATOR_RUNBOOK.md) |

## 2. Phase 0 → Phase 6 里程碑进度矩阵

| Phase | 阶段名称 | 状态 | 核心交付与目标 KPI | 准出验收条件 |
| :--- | :--- | :--- | :--- | :--- |
| **Phase 0** | **双项目分支/3-Worktree 治理与 Obsidian Vault 落地** | **Done（本地门禁全绿，待远端推送确认）** | 保护 Tag、双远端纠偏、检脏清理旧 Worktree/僵尸分支、精细化 `.gitignore` 与 `ict_bot/.gitattributes`、纳管权威文档/`archive`/`research`/证据摘要、3-Worktree 拓扑与 `ict/v0.8-dev`、Obsidian Vault 6 张枢纽卡、升级 `check_documentation.py` 与新增治理单测 | 3 个干净常驻 Worktree、0 僵尸分支；干净 Worktree `check_documentation.py` 0 错误、主工作树 `--preservation` 3,082 项 0 错误；PA/ICT 单元与 Fuzz 全绿；交接板可直接冷启动 Phase 1 |
| **Phase 1** | **`0.8.0` 实战知识库与 2026–2027 跨年日历地基** | Pending | 补齐公开英文 Zeussy 讲义，发布 `0.8.0-applied-knowledge`（双核 + CISD/IFVG/管理纪律）；实装 `load_runtime_teaching` 剥离 62 条考据；内置 2026–2027 日历、剔除周末内部假候选、提取 `NWOG/NDOG`、抽离 `VenueSpec` 费率哨兵 | 知识包哈希闭环；2026–2027 节假日/半日市单测全覆；运行时教学区 `<= 18k tokens` |
| **Phase 2** | **Cache-First 无损上下文与双后端提速** | Pending | 消除 MCP 双重 JSON 转义、合并活跃候选单表、无量纲比值限 4 位小数、`SP500` 首屏聚焦 + `list_facts`/`read_facts` 双后端对等、Cache-First 静态前缀字节序固定 | 首轮总输入降至 `45k–60k tokens`；连续唤醒静态前缀 SHA-256 恒定且缓存命中 `>= 50%`；核心价格精度零损 |
| **Phase 3** | **双核 DSL、SMT 因果修复与 1-Shot 自修复** | Pending | 修复 `arm_start` 延迟竞态、区间端点 `met` SMT + 截至 `asof` 全程未破位核验、新增 `close_beyond_cisd` / `ifvg_inversion` / 位移过滤与 `PB-CONT-AM`、同快照最多 1 次 AST 自修复、解耦单任务拒收与 Batch 熔断 | Fuzz 与注入式 AST 自修复全绿；单次坏输出仅轮空当次任务，不永久杀死整批 Batch |
| **Phase 4** | **双锚点低频调度与多维 `WatchSpec`** | Pending | `08:45` + `09:35` 按需重评、双市场多维 `WatchSpec`（含 `SP500` 越界捕获 Failure Swing SMT 与到期复查）、早盘 `scenario_invalidated` 受控重评、可选独立 `13:30` 下午场 | 5 类黄金场景回放全准确唤醒，且早盘主规划严格 `<= 3` 次 |
| **Phase 5** | **精确成本数学、整点资金费与 P2 预挂限价执行** | Pending | `expected_maker_v2` 剔除重复 `half_spread`、Paper 整点双口径资金费、尾仓自动合并（Target Coalescing）、P2 交易所预挂 `reduceOnly` Maker TP + Trigger SL 原子同步、主网录制 L2 仿真器 `l2_simulator.py` | L2 仿真通过 `Alo` 撞盘、插针止盈、部分成交缩减/保本 SL、断线 `unknown` 恢复与 `SIGTERM` 排空 |
| **Phase 6** | **5 子域模块化收口与三臂对照/微仓就绪** | Pending | `playbook/` 按 `domain/context/llm/execution/runtime` 5 子域收敛并保留门面兼容、更新全套架构/运维文档、准备实时三臂模拟盘与微仓金丝雀 SOP | 全量单元/Fuzz/文档/Wheel 外部资产验收零警告，进入三阶验证飞轮 |

## 3. 当前阻塞项与审阅偏离登记

- **当前活跃阻塞项**：全部 11 项待修理论与代码缺陷（`T1–T4`、`DEF-01`–`DEF-07`）均已登记在 [04 问题追踪与修复台账](04_ISSUES_AND_FIX_LOG.md)，启动首轮真实前向 Paper 前优先推进 Phase 1–5。
- **Phase 0 工程偏离与技术备忘**：
  1. **保护 Tag 名称**：实际仓库在 `2026-12-03` 已先由基线检查点建立 `archive/pre-branch-cleanup-20261203`（锚定 `8f9ef10`，完整覆盖原蓝图所指 `00201c8` 与后续提交），本轮直接沿用保护，不重复造冗余 Tag。
  2. **跨平台原件字节保护**：发现 `ict_bot/archive/documentation_20261102/snapshot/` 包含混合 LF/CRLF 文件，新增 `ict_bot/.gitattributes` 对 `/archive/**`、`/work/**`、`/research/**`、`/knowledge_base/work/**`、`/knowledge_base/samples/**` 显式声明 `-text`，实测 Git Index 内全部 67 份快照与 `original_audit` blob SHA-256 零偏差。
  3. **大包隔离与全量原件核验解耦**：总计 2.25 GB 的 `install-bundle.zip`、旧 `0.1.0–0.4.0/0.6.0` 截图与 `ict_video/` 保持 `.gitignore` 仓外留存于主工作树磁盘，而活跃文档链接的 173 份轻量级权威文档与验收摘要（共 1.55 MB）已无损入库；`check_documentation.py --preservation` 新增可选 `--originals-root` 参数，既可在主工作树零参数验全量 3,082 项原件，也可在干净 `D:/new_paagent_ict` 显式指向主工作树复验，绝不静默跳过缺失原件。
  4. **远端推送门禁**：本轮严格完成本地全量验收并独立提交，等待用户明确确认后再执行 `git push`。

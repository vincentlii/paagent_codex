---
doc_id: ict-roadmap
doc_type: roadmap
title: 路线图与唯一实时进度看板
status: active
owner_scope: ict
owner_track: ict
updated: 2026-12-07
last_verified_at: 2026-12-07
verified_commit: 7c959f5
---

# 路线图与唯一实时进度看板

> 本看板遵循 [文档维护规范](../DOCUMENTATION.md) 七维验收口径，负责 **Phase 0 → Phase 6** 优化演进的实时状态追踪；既有 P0–P2 工程底座细项证据单一源维护在 [实施计划](../IMPLEMENTATION_PLAN.md)，两者通过相对链接联动、不双轨抄写。返回总入口见 [00 Home MOC](00_HOME_MOC.md)。

## 1. 七维状态全景基线（截至 2026-12-07）

| 验收维度 | 当前真实状态（不夸大、不混同） | 权威证据入口 |
| :--- | :--- | :--- |
| **已实现** | 知识链 `0.5.0 → 0.6.1 → 0.7.0 → 0.8.0`（20 AK + Frank369 公开英文补证 + 双核 v3 手册 + `load_runtime_teaching`）、2026–2027 跨年核验日历/半日市/14 天到期预警、周末与维护假候选剥离、`NWOG/NDOG`（含 50% `CE`）、`VenueSpec` 费率哨兵与 `CMEFuturesVenueAdapter` 接口、Phase 2 Cache-First 三段式无损上下文（`ict_xyz_responses_tools_v3` / `cache_first_v3`、零 MCP 双重转义、活跃单表、4 位比值分层、`SP500` 首屏聚焦 + 双后端 `list_facts`/`read_facts` 对等）、Phase 0 三工作树拓扑与 Obsidian Vault 门禁已完成 | [实施计划](../IMPLEMENTATION_PLAN.md) · [问题台账](04_ISSUES_AND_FIX_LOG.md) |
| **验证环境** | Windows 本地 + Ubuntu 24.04.5 隔离安装、88 份 ICT 单元测试（含 Phase 1 边界 11/11 + Phase 2 容量缓存基准 5/5 全绿）、1,000 组状态机 Fuzz、74 项数值溯源、双市场短时实采（1.3–4.4s）与文档/原件保护门禁（3,082 项原件 0 错误）均已通过 | [Ubuntu 换月安装回执](../work/playbook_reference_roll_20261201/README.md) · [门禁工具](../tools/check_documentation.py) |
| **是否获准启动** | 仅获准主网公共行情短测与用户单独批准的**一次性首轮 Paper（`gpt-6-luna/xhigh` 最多 2 次，已消耗 `0/2`）**；暂缓启动以待 Phase 3–5 排雷提速。无新增付费批次、真实发单或 VPS 发布授权 | [首轮预算实现](../work/playbook_first_paper_budget_20261129/IMPLEMENTED.md) |
| **专业效果** | **未验证**（真实模型前向调用次数 = `0`，回忆探针与三臂对照样本 = `0`） | [诊断与基线契约](../application/PLAYBOOK_P0.md#独立判断回忆探针与基线) |
| **性能与容量** | **离线基准已全面达标（真实模型端到端耗时待首轮 Paper 实测）**：全尺寸双市场早盘快照首轮输入由 `200,971`（MCP）/ `172,915`（API）压降至 **`45,965`（MCP）/ `46,151`（API）`o200k_base` tokens**（降 **77.1%**，严格落在 `45k–60k` 目标带），MCP `\"` 双重转义降至 **`0`**，跨日静态前缀 SHA-256 100% 恒定，同日连续唤醒（`08:45`/`09:35`）前缀共享达 **`62.3%–65.1%`**（`>= 50%`） | [请求容量测量](../work/playbook_request_size_20261201/README.md) · [MCP 容量对照](../work/playbook_mcp_context_capacity_20261201/README.md) · [Phase 2 基准测试](../../tests/unit/test_ict_context_budget_and_cache.py) |
| **交易结果** | **未验证**（样本外净期望 R = `0` 样本；P2 真实发单 = `0` 次；Testnet 实测 `SP500` 下架且 `XYZ100` 价差 `4,113` 点不可双标的验收） | [测试网公开快照](../work/playbook_testnet_market_20261201/observation.json) |
| **是否发布** | **未发布**（尚未在 VPS 持续运行，尚未启用任何真实交易所账户） | [运维手册](03_OPERATOR_RUNBOOK.md) |

## 2. Phase 0 → Phase 6 里程碑进度矩阵

| Phase | 阶段名称 | 状态 | 核心交付与目标 KPI | 准出验收条件 |
| :--- | :--- | :--- | :--- | :--- |
| **Phase 0** | **双项目分支/3-Worktree 治理与 Obsidian Vault 落地** | **Done（本地门禁全绿，待远端推送确认）** | 保护 Tag、双远端纠偏、检脏清理旧 Worktree/僵尸分支、精细化 `.gitignore` 与 `ict_bot/.gitattributes`、纳管权威文档/`archive`/`research`/证据摘要、3-Worktree 拓扑与 `ict/v0.8-dev`、Obsidian Vault 6 张枢纽卡、升级 `check_documentation.py` 与新增治理单测 | 3 个干净常驻 Worktree、0 僵尸分支；干净 Worktree `check_documentation.py` 0 错误、主工作树 `--preservation` 3,082 项 0 错误；PA/ICT 单元与 Fuzz 全绿；交接板可直接冷启动 Phase 1 |
| **Phase 1** | **`0.8.0` 实战知识库与 2026–2027 跨年日历地基** | **Done（Commit `3b711e9`，本地全门禁通过，待后续随里程碑合回 `main`）** | 联网核验 Frank369 公开英文讲义并独立发行 `0.8.0-applied-knowledge`（20 AK 含 `AK18`/`AK19`/`AK20`，`0.5–0.7` 零改动）；升级双核 v3 手册并实装 `load_runtime_teaching`（实测 `15,924 tokens <= 18k`）；内置 2026–2027 NYSE/CME/trade.xyz 核验日历与 `doctor` 14 天到期预警；剥离周末与维护假候选；提取 `NWOG/NDOG` 含 50% `CE`；抽离 `VenueSpec` 费率哨兵、`select_execution_market` 与 `CMEFuturesVenueAdapter` | 知识包哈希闭环（`manifest_sha256: 2455c775...`）；2026–2027 节假日/半日市/到期预警单测全覆；运行时教学区 `15,924 <= 18,000 tokens`；全量 ICT 单测 + 1,000 组 Fuzz + `--preservation` 3,082 项全绿 |
| **Phase 2** | **Cache-First 无损上下文与双后端提速** | **Done（Commit `7c959f5`，本地全门禁通过，待确认同步 `main` 与远端推送）** | 三段式 Cache-First 字节序（`static → session → dynamic`，`ict_xyz_responses_tools_v3` / `cache_first_v3`）、CLI 动态哈希后置与 MCP `CallToolResult` 零双重转义、主市场 `active_candidates` 合并单表（剔除 $O(N^2)$ 与陈旧已穿透项）、真实价格零损 + 无量纲比值限 4 位小数（`0.0001`）、`SP500` 首屏聚焦 + `paired_extremes_digest` + 双后端 `list_facts`/`read_facts` 对等 | 首轮总输入实测 `45,965`（MCP）/ `46,151`（API）tokens（`<= 60k`，降 77.1%）；跨日静态前缀 SHA-256 100% 恒定；同日连续唤醒共享前缀 `62.3%–65.1%`（`>= 50%`）；MCP `\"` 归零；核心价格/OHLC/CE 零损；全量单测 + Fuzz + Preservation + Ruff 全绿 |
| **Phase 3** | **双核 DSL、SMT 因果修复与 1-Shot 自修复** | **Next** | 修复 `arm_start` 延迟竞态、区间端点 `met` SMT + 截至 `asof` 全程未破位核验、新增 `close_beyond_cisd` / `ifvg_inversion` / 位移过滤与 `PB-CONT-AM`、同快照最多 1 次 AST 自修复、解耦单任务拒收与 Batch 熔断 | Fuzz 与注入式 AST 自修复全绿；单次坏输出仅轮空当次任务，不永久杀死整批 Batch |
| **Phase 4** | **双锚点低频调度与多维 `WatchSpec`** | Pending | `08:45` + `09:35` 按需重评、双市场多维 `WatchSpec`（含 `SP500` 越界捕获 Failure Swing SMT 与到期复查）、早盘 `scenario_invalidated` 受控重评、可选独立 `13:30` 下午场 | 5 类黄金场景回放全准确唤醒，且早盘主规划严格 `<= 3` 次 |
| **Phase 5** | **精确成本数学、整点资金费与 P2 预挂限价执行** | Pending | `expected_maker_v2` 剔除重复 `half_spread`、Paper 整点双口径资金费、尾仓自动合并（Target Coalescing）、P2 交易所预挂 `reduceOnly` Maker TP + Trigger SL 原子同步、主网录制 L2 仿真器 `l2_simulator.py` | L2 仿真通过 `Alo` 撞盘、插针止盈、部分成交缩减/保本 SL、断线 `unknown` 恢复与 `SIGTERM` 排空 |
| **Phase 6** | **5 子域模块化收口与三臂对照/微仓就绪** | Pending | `playbook/` 按 `domain/context/llm/execution/runtime` 5 子域收敛并保留门面兼容、更新全套架构/运维文档、准备实时三臂模拟盘与微仓金丝雀 SOP | 全量单元/Fuzz/文档/Wheel 外部资产验收零警告，进入三阶验证飞轮 |

## 3. 当前阻塞项与审阅偏离登记

- **当前活跃阻塞项**：`T3`、`T4`（Phase 1）与 `DEF-03`（Phase 2）已闭环验证，`T1`/`T2`/`DEF-04` 已完成 Phase 1 知识与日历地基部分，其余缺陷详见 [04 问题追踪与修复台账](04_ISSUES_AND_FIX_LOG.md)；启动首轮真实前向 Paper 前继续推进 Phase 3–5。
- **Phase 1–2 工程备忘**：
  1. **向后兼容协议冻结**：`load_teaching()`、`pricing_sessions_v1`/`v2` 与 `ict_xyz_responses_tools_v2` 对既有 0.7.0 / v1 / v2 历史资产与测试保持 100% 原协议语义；新增 `load_runtime_teaching()`（`applied_knowledge_0.8.0`）、`cache_first_v3`（Brief Profile）与 `ict_xyz_responses_tools_v3`（Cache-First 双后端协议）供新批次显式冻结，且 `session` 块时间戳以当日纽约 AM 开盘锚点（`07:00 ET`）对齐并优先分配前段 `F` 别名以保障同日多次唤醒前缀字节级恒定。
  2. **2027 耶稣受难日核验**：2027-03-26 为 3 月第 4 个周五（非 NFP 发布日），按 CME Group 股指期货规则为全天休市（区别于 2026-04-03 NFP 周五 09:15 ET 提前收盘）；`operator.initialize` 遇到 2027 年 1–2 月日期自动加载 2026–2027 连续跨年日历以保障 35 日回看无断口。
  3. **不可改生成视图**：`ict_bot/application/MODEL_CATALOG.md` 与 `catalog.json` / `support_scope.json` 保持历史绑定零改动，双核实战说明集中在活跃契约 [PLAYBOOK_HANDBOOK.md](../application/PLAYBOOK_HANDBOOK.md) 与 [0.8.0 发行手册](../knowledge_base/releases/0.8.0-applied-knowledge/README.md)。

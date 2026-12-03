---
doc_id: ict-issues
doc_type: issues
title: 问题追踪与修复台账
status: active
owner_scope: ict
owner_track: ict
updated: 2026-12-03
last_verified_at: 2026-12-03
verified_commit: 9670476
---

# 问题追踪与修复台账

> 统一追踪 2026-12 深度审阅暴露的全部基础设施、理论知识与核心源码缺陷及后续实盘问题。状态流转：`Open` → `In-Progress` → `Fixed` → `Verified`。返回总入口见 [00 Home MOC](00_HOME_MOC.md)，阶段排期见 [02 进度看板](02_ROADMAP_AND_PROGRESS.md)。

## 1. 工程地基与理论知识层问题（`BUG-00`、`T1–T4`）

| ID | 严重级别 | 所属层 | 精确源码 / 资产定位 | 状态 | 根因与修复方案 | 修复 Commit SHA | 对应回归测试路径 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`BUG-00`** | Critical | Layer 0 | [check_documentation.py](../tools/check_documentation.py) · [.gitignore](../../.gitignore) · [ict_bot/.gitattributes](../.gitattributes) | **Verified (Phase 0)** | **根因**：双远端与旧 Worktree/僵尸分支混乱；`ict_bot/archive/`、`research/` 及活跃文档引用的验收摘要未入库，导致干净 Worktree 运行 `check_documentation.py` 直接 `FileNotFoundError`；`archive/snapshot/` 缺 `-text` 属性存在跨平台 CRLF 改写 SHA-256 风险；根目录 `*_fix_*.md` 忽略规则在 Windows 大小写不敏感下误吞 `04_ISSUES_AND_FIX_LOG.md`。<br>**修复**：清理旧 Worktree/僵尸分支，确立 3-Worktree 拓扑；精细化 `.gitignore`（并限定 `/*_fix_*.md` 与显式放行 `04_ISSUES_AND_FIX_LOG.md`）及 `ict_bot/.gitattributes` 锁定 `-text`；原字节无损纳管 173 份权威文档/快照/摘要；建立 Obsidian Vault 6 张枢纽卡并升级 `check_documentation.py` 门禁。 | `9670476` / `fb30823` / `b35e223` + 本收口提交 | [test_ict_documentation_and_vault.py](../../tests/unit/test_ict_documentation_and_vault.py) |
| **`T1`** | High | Layer 1 | [scenarios.py](../../pa_agent/ict_bot/playbook/scenarios.py) · [MODEL_CATALOG.md](../application/MODEL_CATALOG.md) | Open | **根因**：知识目录涵盖反转与延续两大家族，但 `scenarios.py` 将 `setup_ref` 锁死为 `PB-REV-AM` 且强求配对 SMT，趋势延续日只能被迫空仓。<br>**修复（Phase 1 & 3）**：发布 `0.8.0` 实战手册并扩展双核 `Literal["PB-REV-AM", "PB-CONT-AM"]` 各自五步因果校验。 | — | 待 Phase 3 新增双核单测 |
| **`T2`** | High | Layer 1 | [scenarios.py](../../pa_agent/ict_bot/playbook/scenarios.py) · [measurements.py](../../pa_agent/ict_bot/playbook/measurements.py) | Open | **根因**：`displacement_csd="pending"` 强制要求 `close_beyond_swing`（仅认 `k=2` 局部极值），无法表达更敏捷的 `CISD`（同向交付首开）与 `IFVG`（逆向缺口反转），且易受无位移小十字星噪音干扰。<br>**修复（Phase 1 & 3）**：新增 `close_beyond_cisd`、`ifvg_inversion` 与带实体比过滤的位移 `close_beyond_swing`。 | — | 待 Phase 3 新增原语与 Fuzz 测试 |
| **`T3`** | Medium | Layer 1 | [zeussy_source_audit.md](../research/zeussy_source_audit.md) · [KNOWLEDGE_PLAN.md](../KNOWLEDGE_PLAN.md) | Open | **根因**：主教材底稿仍偏重中文二创译制字幕，Frank369 公开英文一手讲义（顺势延续、TP1 后结构保本/追踪纪律）尚未补证入库。<br>**修复（Phase 1）**：按自主补证流程核验公开英文一手资料，独立发行 `0.8.0-applied-knowledge`（保留 `0.5.0–0.7.0` 零改写）。 | — | 待 Phase 1 新增 `0.8.0` 发行校验 |
| **`T4`** | High | Layer 1 & 3 | [teaching.py](../../pa_agent/ict_bot/playbook/teaching.py) | Open | **根因**：每次模型调用将手册全文 + 17 AK + 全部 62 条离线 `claim_dispositions` 文献考据与 `sources` 元数据原样塞入（实测 `49,904 tokens`），稀释注意力且挤占预算。<br>**修复（Phase 1）**：考据留离线 `manifest.json`，运行时新增 `load_runtime_teaching` 精炼至 `<= 18k tokens` 且固定字节序。 | — | 待 Phase 1 新增教学预算单测 |

## 2. 核心源码与执行层七大关键缺陷（`DEF-01`–`DEF-07`）

| ID | 严重级别 | 所属层 | 精确源码定位 | 状态 | 根因与修复方案 | 修复 Commit SHA | 对应回归测试路径 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`DEF-01`** | Critical | Layer 5 | [scenarios.py](../../pa_agent/ict_bot/playbook/scenarios.py) · [runner.py](../../pa_agent/ict_bot/playbook/runner.py) · [model.py](../../pa_agent/ict_bot/playbook/model.py) | Open | **根因**：校验侧强制 `delivered <= scenario.arm_start`，而模型无法预知自己推理耗时，正常 65s 波动即抛 `ValueError` 并永久写死 `ict_playbook_batch.stop_reason` 熔断整批（而求值侧本就按 `max(arm_start, delivered 下一分钟)` 保证因果）。<br>**修复（Phase 3）**：准入改为 `asof <= arm_start < arm_end <= expires and delivered < arm_end`，求值继续严格因果截断。 | — | 待 Phase 3 新增延迟竞态回归 |
| **`DEF-02`** | High | Layer 5 | [scenarios.py](../../pa_agent/ict_bot/playbook/scenarios.py) | Open | **根因**：① `ProcessStep.refs` 硬顶 `max_length=16`，扣除 2 锚点后单市场最多 7 根 5m（35 分钟），误杀长跨度真实 SMT；② 未核验 `path[-1]["end"]` 到 `asof` 期间守住侧是否随后补破导致假 SMT 漏放。<br>**修复（Phase 3）**：支持区间起止 4-ID 引用并强制遍历守住侧直至 `asof` 全程未破位且无缺分钟/换月断层。 | — | 待 Phase 3 新增 SMT 区间与失效单测 |
| **`DEF-03`** | Critical | Layer 3 | [model.py](../../pa_agent/ict_bot/playbook/model.py) · [runner.py](../../pa_agent/ict_bot/playbook/runner.py) · [cli_transport.py](../../pa_agent/ict_bot/playbook/cli_transport.py) · [compact.py](../../pa_agent/ict_bot/playbook/compact.py) · [measurements.py](../../pa_agent/ict_bot/playbook/measurements.py) | Open | **根因**：单轮输入 `216k–228k tokens` 且 Prefix Cache `0%`：① `sort_keys=True` 将动态 `brief` 排在静态 `teaching` 前 + CLI 首部注入动态 `request_sha256` 击穿缓存；② MCP 双重 JSON 转义白耗 ~29k tokens；③ `candidates`/`candidate_details` 重复打印 + $O(N^2)$ 组合 + 休市内部候选；④ 无量纲比值输出 28 位 `Decimal`。<br>**修复（Phase 2）**：Cache-First 静态前置、零转义交付、合并活跃单表、比值限 4 位小数、`SP500` 首屏聚焦 + `list_facts`/`read_facts` 按需拉取，目标降至 `45k–60k tokens` 与 `>= 50%` 缓存命中。 | — | 待 Phase 2 新增 `test_ict_context_budget_and_cache.py` |
| **`DEF-04`** | High | Layer 2 & 4 | [host.py](../../pa_agent/ict_bot/playbook/host.py) · [playbook_paper.py](../../pa_agent/ict_bot/playbook/playbook_paper.py) · [scenario_engine.py](../../pa_agent/ict_bot/playbook/scenario_engine.py) · [supervisor.py](../../pa_agent/ict_bot/playbook/supervisor.py) · [calendar.py](../../pa_agent/ict_bot/calendar.py) | Open | **根因**：① 仅 `08:45` 单点规划，09:30 美股开盘冲刷失效后无重评；② `observe` 仅支持单一主市场价格标量 `watch`，无法捕获反向扫损、`SP500` 单边破底 Failure Swing SMT 或到期复查；③ `calendar.py` 写死 `year == 2026`，跨入 2027 直接抛异常。<br>**修复（Phase 1 & 4）**：内置 2026–2027 跨年日历 + `NWOG/NDOG`；引入 `08:45 + 09:35` 按需双锚点、多维 `WatchSpec` 与可选 `13:30` 下午场（早盘规划 `<= 3` 次）。 | — | 待 Phase 1 & 4 新增跨年日历与 5 类黄金场景回放测试 |
| **`DEF-05`** | High | Layer 5 | [model.py](../../pa_agent/ict_bot/playbook/model.py) | Open | **根因**：对复杂嵌套 AST 采用 0 次修复容错，且单次校验 `ValueError` 即永久写死 `ict_playbook_batch.stop_reason` 关停整个多日批次。<br>**修复（Phase 3）**：在剩余 deadline `>= 20s` 时执行同快照最多 1 次精确报错 1-Shot AST 自修复；单任务拒收与系统级 Batch 熔断彻底解耦。 | — | 待 Phase 3 新增注入式自修复与故障隔离单测 |
| **`DEF-06`** | High | Layer 6 | [playbook_paper.py](../../pa_agent/ict_bot/playbook/playbook_paper.py) · [cost.py](../../pa_agent/ict_bot/playbook/cost.py) | Open | **根因**：① `ALO` 被动限价入场被重复加收 `+ spread / 2`（误杀 20–35 点精细 ICT 结构止损单）；② Paper 无条件硬扣全天压力资金费，无视实际跨越整点数与多空收付方向；③ 总仓位合法但分批后尾仓低于 `lot`/`min_notional` 直接拒单。<br>**修复（Phase 5）**：实装 `expected_maker_v2`、整点真实/压力双口径资金费结算、确定性尾仓自动合并（Target Coalescing）。 | — | 待 Phase 5 新增成本与整点资金费单测 |
| **`DEF-07`** | High | Layer 6 | [execution.py](../../pa_agent/ict_bot/playbook/execution.py) | Open | **根因**：P2 止盈靠本地 15s 轮询触发后发 `IOC` Taker 吃单，易漏掉 DOL 毫秒级插针且多付 2.8 倍 Taker 费；Hyperliquid Testnet `SP500` 下架且价差逾 4,113 点无法双标的现场验收。<br>**修复（Phase 5）**：成交即在交易所预挂 `reduceOnly` Maker 限价 TP 并与 Trigger SL 原子缩减/保本同步；建立主网录制 L2 订单簿撮合仿真器 `l2_simulator.py` + 受控微仓金丝雀验收。 | — | 待 Phase 5 新增 L2 仿真混沌回归测试 |
| **`OBS-CI-01`** | Low (Env Boundary) | Layer 0 | [test_ict_preflight.py](../../tests/unit/test_ict_preflight.py) · [research_history.json](../application/research_history.json) | Open (Documented) | **现象**：在干净 Worktree（`D:/new_paagent_ict`）或 CI 运行 `test_ict_preflight.py` 时，其中 4 项旧 `curated` 预检测试因默认校验仓外 `.gitignore` 排除的 26 份历史 7 槽证明（94.69 MB，含 5 份 18.6 MB 旧 `job.json`）而返回 `historical_evidence_verification_failed`；在保留本地归档的主工作树 `D:/new_paagent_codex_vnext` 上 5/5 全绿。<br>**处置**：严禁塞入 95 MB 历史大文件或削弱 `preflight.py` 校验；本边界明文登记，主工作树执行全量 86 份（含 `test_ict_preflight.py`）验收，干净 Worktree/CI 单独说明或后续评估隔离测试 fixture。 | — | [test_ict_preflight.py](../../tests/unit/test_ict_preflight.py)（主工作树 5/5） |

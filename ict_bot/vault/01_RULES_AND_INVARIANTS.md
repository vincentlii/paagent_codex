---
doc_id: ict-rules
doc_type: rules
title: 核心规则、红线与双项目协作不变量
status: active
owner_scope: ict
owner_track: ict
updated: 2026-12-03
last_verified_at: 2026-12-03
verified_commit: 9670476
---

# 核心规则、红线与双项目协作不变量

> 本卡是 ICT 轨道所有红线与协作契约的集中声明；细则直链权威源文件，不复制完整教材或流水日志。返回总入口见 [00 Home MOC](00_HOME_MOC.md)。

## 1. PA/VPA 与独立 ICT 绝对隔离边界

- **双项目独立域**：独立 Zeussy ICT 拥有独立角色、知识版本、状态库、账本与执行语义；严禁伪造 PA Brooks Setup/trace/概率，严禁复用 Wyckoff VPA 研究身份，严禁改动 PA/VPA 生产权限或破坏 Dashboard 的 `/ict` 只读路由。
- **审阅视角隔离**：ICT 轨道任务采用 **ICT 专业交易员视角 ＋ 量化软件架构师视角** 审阅，不要求 PA/VPA 代审；且与 PA 侧“PA+ICT 辅助研究提案”分属不同范围，互不否定或扩大对方权限。
- **权威规范链接**：[共享双项目开发约定](../../AGENTS.md) · [ICT 开发与审阅指引](../AGENTS.md) · [独立 ICT 架构](../ARCHITECTURE.md)。

## 2. 双项目对称分支、3-Worktree 路径红线与发布纪律

| 分支类别 | 命名规范 | 常驻工作树 | 路径修改硬红线（Path Isolation） | 生命周期与合并节奏 |
| :--- | :--- | :--- | :--- | :--- |
| **常绿发布底座** | `main` | `D:/new_paagent_codex_vnext` | 仅接收双轨已验收分支的受控合并；**严禁在 `main` 上直接写开发代码** | 始终保持 PA + ICT 非实盘全绿，负责打独立 Tag 与构建 wheel |
| **PA 线上热修** | `hotfix/pa-<slug>` | `D:/new_paagent_pa` | 仅 PA/VPA 路径，严禁触碰 ICT | 从 `main`/`pa-v*` 拉出，修完直合 `main` 发版并删分支 |
| **PA 开发线** | `pa/<epic>-dev`、`pa/<feature>` | `D:/new_paagent_pa` | 仅 PA/VPA 代码、文档与非 ICT 测试；**严禁触碰 `ict_bot/`、`pa_agent/ict_bot/`、`tests/**/test_ict_*`** | 短分支合入即删 |
| **ICT 开发线** | `ict/v0.8-dev`、`ict/phase<N>-<slug>` | `D:/new_paagent_ict` | **仅允许 `ict_bot/`、`pa_agent/ict_bot/`、`tests/unit/test_ict_*.py`**；**严禁触碰 PA/VPA 源码、`docs/`、`prompt_engineering/`** | 每 Phase 验收全绿后合回 `ict/v0.8-dev` 并删短分支；Phase 0/2/5/6 稳定里程碑合回 `main` |
| **共享底座变更** | `shared/<topic>` | 主工作树临时分支 | 根 `AGENTS.md`、`README.md`、`.gitignore`、`pyproject.toml`、`uv.lock` 等共享文件 | 必须同时跑通 PA + ICT 双轨回归后合入 `main`，再同步双轨道 |

### 四条日常并行协作铁律
1. **单向定期同步 `main`**：`main` 更新后，两条集成线主动执行 `git merge main` 避免长期漂移。
2. **双项目独立 Tag 解耦发布**：PA 使用 `pa-vX.Y.Z`，ICT 使用 `ict-vX.Y.Z`；安全回溯保护标签（如 `archive/pre-branch-cleanup-20261203`）永久只读。
3. **功能分支合入即删**：绝不累积滞后僵尸分支或废弃 Worktree；清理前必须先逐目录确认无未提交私有文件。
4. **运行态全部出仓**：SQLite 数据库、运行日志、实盘/模拟盘账本与 API/交易所凭据一律放在仓库外 `PA_AGENT_HOME`，严禁提交入库。

## 3. 代码 vs LLM 绝对权限边界

| 责任方 | 唯一拥有权 | 绝对禁令 |
| :--- | :--- | :--- |
| **单一逻辑 ICT LLM** | 高周期背景、尺度、DOL/POI、竞争路径、有效结构与确认/失效、结构止损、持仓管理判断 | 不得越权修改冻结事实、伪造未读知识引用、直接发单或绕过风控/成本闸门 |
| **程序 / Host / 引擎** | 确定性 OHLC 与中性几何事实、首次 `known_at` 因果时钟、引用授权、Schema/AST 校验、触发执行、订单数学、成本/风险闸门、保护对账 | **严禁**用形态评分表或开源 SMC 事后指标代替专业判断；**严禁**自动命名有效 CSD/MSS/SMT 或重要 POI；**严禁**用固定 tick/ATR/比例替代结构 SL；不采用常驻多 Agent 辩论 |

- **运行无图铁律**：运行态只交付结构化事实与完整知识文本，无截图/OCR/图像回退（原图/原音仅用于离线知识制作与审计）。
- **5m 粒度铁律**：5m 是确认截止与事实刷新粒度，绝不每棒调用 LLM；不新增机械每棒对照或历史策略收益回测。

## 4. 因果防前视、失败诚实性与资金风控硬闸门

- **因果与诚实**：所有市场与日历事实均绑定 `known_at` 与 `cutoff`；缺失数据、柱内顺序不明、未知费用、配对未认证保持 `unknown` / `ambiguous`，绝不补零或猜补。
- **失败不伪装**：网络/SDK/超限/校验/预算失败保留原始失败与消耗记录，绝不静默伪装成专业 `HOLD` / `No Trade` 或零收益；不通过换目录或重置 scope 洗掉已消耗额度。
- **风控硬闸门**（详参 [剧本契约](../application/PLAYBOOK_P0.md)）：
  - 基础风险 `0.5%`，分级权重 `A+ / A / B = 1.0 / 0.75 / 0.5`；
  - 跨日硬锁：**日损 2R、周损 5R、连续 3 亏、版本累计回撤 15R、40 笔负期望停机锁**；切换版本/周/批次不清零已触发的亏损或停机锁；风险账本绝不喂入模型上下文；
  - 成本与报价闸门：冻结版本期望成本门槛、压力滑点定仓、mark/oracle 偏离与采集时效核验；入场阻断绝不停止已有持仓的独立保护与对账。
- **授权边界**：当前仅授权本地工程实施、公共行情观察与经用户单独批准的一次性首轮 Paper（0/2 额度暂缓待排雷）。未经另行显式授权，严禁启用交易所真实账户、实盘发单、新增付费批次或 VPS 正式部署。

## 5. 新协议冻结、历史只读与知识升版纪律

- **新协议显式冻结**：所有策略/知识/成本/执行升级必须写入新协议版本号（如 `applied_knowledge_0.8.0`、`morning_dual_core_v3`、`expected_maker_v2`）并冻结入新批次；旧 Frozen Job、receipt、hash、历史 7 槽占额与 20 总限、已提交计划永不迁移、永不重写。
- **四类文档分开处理**（详参 [文档维护规范](../DOCUMENTATION.md)）：
  1. 活跃说明与 [vault/](00_HOME_MOC.md) 枢纽卡可维护，但必须同步源码与门禁校验；
  2. 生成视图（[MODEL_CATALOG.md](../application/MODEL_CATALOG.md)、`application/generated/*.md`）仅由 `build_catalog.py --docs-only` 生成，禁止手改或篡改 `catalog.json` / `support_scope.json`；
  3. 4 份已退休旧 `curated` 契约标记为 `status: legacy_readonly`，退出日常高频维护，仅保留兼容审计；
  4. `archive/`、`research/`、`work/`、`knowledge_base/releases/` 及 `manifest.json` 保护原件严禁改写原字节，且不得执行归档目录内的旧脚本。
- **知识人工审批升版**：盘后复盘（`16:15` ET）只产出待审假设，必须经人工审批、黄金集回归并走新发行（[知识制作规范](../KNOWLEDGE_PLAN.md)）后方可升级；严禁盘中自动修改运行态 Prompt 或知识。

# ICT 文档职责与更新规则

本页是独立ICT部分唯一文档维护规范，继承根AGENTS及项目维护规则。`ict_bot/` 直接作为单一事实源 Obsidian Vault 根目录打开（团队共享配置位于 `.obsidian/app.json` 与 `.obsidian/graph.json`，强制使用标准 Markdown 相对链接并禁用非标准 Wikilinks）。所有人类维护者与 Agent 接手任务的首读入口为 [Vault 总入口](vault/00_HOME_MOC.md) 与 [Agent 交接协议板](vault/05_AGENT_HANDOFF.md)。后续文档/架构/能力变更先读本页和 [总计划](IMPLEMENTATION_PLAN.md)。本规范不授予模型、账户、发布或交易权限。

## 谁维护哪类内容

| 文档 | 唯一职责 | 更新触发 |
|---|---|---|
| [00_HOME_MOC](vault/00_HOME_MOC.md) | Vault 总入口、当前生效版本指纹、双层目录与 3-Worktree 速查 | 顶层入口、活跃协议版本或子域边界变化时 |
| [01_RULES_AND_INVARIANTS](vault/01_RULES_AND_INVARIANTS.md) | 核心红线、代码 vs LLM 边界、风控硬闸门与双项目对称分支规范 | 架构不变量、分支协作规则、安全边界或风控红线调整时 |
| [02_ROADMAP_AND_PROGRESS](vault/02_ROADMAP_AND_PROGRESS.md) | 七维验收口径下的 Phase 0–6 实时里程碑看板、阻塞与审阅偏离登记 | 任一 Phase 状态推进、验收结果更新或新阻塞出现时（与 [IMPLEMENTATION_PLAN](IMPLEMENTATION_PLAN.md) 单一源联动） |
| [03_OPERATOR_RUNBOOK](vault/03_OPERATOR_RUNBOOK.md) | 环境搭建、门禁套件、盘前预检、复盘、断点恢复与 `SIGTERM` 排空 SOP | CLI 参数、操作流程、恢复命令或部署方式变更时 |
| [04_ISSUES_AND_FIX_LOG](vault/04_ISSUES_AND_FIX_LOG.md) | 审阅缺陷与实盘问题追踪修复台账（ID/定位/状态/Commit/回归路径） | 新发现缺陷、完成修复或补充回归测试时 |
| [05_AGENT_HANDOFF](vault/05_AGENT_HANDOFF.md) | 跨 Agent / 团队冷启动交接协议板（工作树、分支、必读清单、禁止路径、起步命令，`<= 120` 行） | 每次 Phase 提交收口、暂停任务或切换负责 Agent 前必须更新 |
| [README](README.md) | 导航、定位与权威入口 | 入口或文档归属改变；不复制待办表 |
| [IMPLEMENTATION_PLAN](IMPLEMENTATION_PLAN.md) | P0–P2 工程底座细项证据、历史验收范围与兼容边界 | P0–P2 细项证据或前向授权范围变化；与 [02 实时进度看板](vault/02_ROADMAP_AND_PROGRESS.md) 分工联动 |
| [ARCHITECTURE](ARCHITECTURE.md) | 当前组件、数据流、代码/LLM权限与长期取舍 | 架构或责任边界变化；不写任务流水 |
| [KNOWLEDGE_PLAN](KNOWLEDGE_PLAN.md) | 来源取得、加工、补证、纠错和发行工序 | 来源/Schema/制作规则改变 |
| [知识入口](knowledge_base/README.md) | 当前版本、覆盖、限制与读取入口 | 新发行或来源覆盖变化；版本状态不能冒充运行晋级 |
| [应用入口](application/README.md) | 本次任务应读哪个契约 | 契约职责、生成目录或入口改变 |
| [剧本契约](application/PLAYBOOK_P0.md) / [操作手册](application/PLAYBOOK_HANDBOOK.md) | XYZ100/SP500 主路线 P0–P2 活跃契约与操作手册 | 剧本引擎、DSL、调度、成本、复盘或执行契约变化 |
| [支持范围](application/SUPPORT_SCOPE.md) | 知识用途、场景/管理支持和未支持边界 | 支持范围或固定元数据解释变化 |
| [事实契约](application/EXACT_FACTS.md) / [市场范围](application/MARKET_DATA_SCOPE.md) | 无图信息/事实接口，以及源市场/Profile/参照和成本边界 | 相应接口、数据来源或供给范围变化 |
| [批次与预检](application/RESEARCH_BATCH_AND_PREFLIGHT.md) | 额度、登记、唯一启动、停止与无写入预检 | 批次/历史额度/入场停止规则改变 |
| [指标与准备](application/METRICS_AND_READINESS.md) | 指标定义和证据入口 | 测量口径或新的安装/容量证据；不重复详细批次规则 |
| 退休旧 `curated` 契约（`status: legacy_readonly`）：[交付](application/CURATED_TRANSPORT.md) / [判断](application/CURATED_DECISION.md) / [Paper](application/PAPER_ROUTE.md) / [调度](application/MANAGED_SCHEDULING.md) | 已退休 OKX `curated` 路线历史协议、恢复与只读审计边界 | 退出日常高频维护，仅在旧恢复兼容变更时审慎修订 |
| [运行说明](../pa_agent/ict_bot/README.md) | 实际命令、外部资产与恢复操作 | CLI或安装/操作方式变化 |

AGENTS只写必须遵守的边界和上述入口，不复制完整教程、阶段日志或长期状态表。嵌套AGENTS按其局部源码/知识范围适用，不把旧工作集指令当当前运行策略。

## 四类文件分开处理

1. **当前说明**：以上文档可维护。变更前核对源码与原始证据，替换旧句，不继续堆叠“最新增补”；只在拥有该职责的文件写完整规则，其他位置链接。
2. **生成视图**：[MODEL_CATALOG](application/MODEL_CATALOG.md)及generated下的案例/主张视图只由生成器写。固定catalog是0.5历史定义，support是另一次编译的用途快照；生成视图明确两者时点，不能修改运行JSON去配合说明。重建只用`--docs-only`。
3. **历史研究/工作/验收**：research及work中的日期报告保留原路径和原字节，退出日常进度入口。日期报告里的“未完成”只说明当时版本；需要新结论时写新的正式证据，不追改旧首答、失败或分数。
4. **知识/运行资产**：releases、来源/字幕/图片、固定应用验收包、Frozen Job/run/audit/result及运行JSON不属于说明清理。知识修订走新发行；运行身份变更走显式协议，不因整理文档重编catalog/support或升级runtime_ready。

## 合并、归档与删除

- 先列迁移表并检查脚本、AGENTS、Markdown链接及审计hash。被引用原文在编辑前按仓库相对路径保存原字节快照，独立manifest登记原路径、快照路径、SHA和替代入口。
- 已有验收记录不回写。验证旧验收时按其原相对路径从对应snapshot解析；新说明在新验证记录中给结论，旧hash不能拿来认证新正文。
- 合并同职责内容，保留唯一规则、例外、反证、来源及兼容边界。分属判断、执行资格、市场或调度的契约保持独立；不为减少文件数合成一本大手册。
- 删除旧活动入口前确认内容已完整迁移/归档，并更新所有活动引用和生成器。历史报告的旧链接由[迁移映射](archive/documentation_20261102/manifest.json)定位原字节，不为修链接改写历史报告。
- 归档目录是只读证据，不能执行其中保存的旧生成器/脚本。当前工具和代码始终从当前源码读取。
- 临时测试/构建/缓存清理；首次模型答案、失败、原始来源、发布版和预算必须保留。需要所有权/ACL等额外权限操作时必须有相应授权，不把批准一个清单扩大到其他目录。

## 状态写法与验证

必须分别写清：已实现、验证环境、是否获准启动、专业效果、性能、交易结果、是否发布。当前能力和未完成项只由[总计划](IMPLEMENTATION_PLAN.md)维护；旧curated标准比例与XYZ新Paper/P2按各自契约解释。5缺正文、62未决、配对未认证、实际未知费用、15秒/ADD/盘外限制不能因文档整合消失；新Paper有假设净额不等于真实执行净成本已知。

0.5的16/162是父版口径；当前0.6.1有178例处理记录，166候选和旧经验覆盖，5例仅缺证边界。全部例子缺可验证原OHLC/cutoff，不把“处理过”写成完整交易样本。固定support内pending等编译时字段原样保留，当前代码接入与实际前向晋级另判。

维护结束运行：

```powershell
.venv/Scripts/python.exe -B -m ict_bot.application.build_catalog --docs-only
.venv/Scripts/python.exe -B ict_bot/tools/check_documentation.py
```

检查当前链接/退休路径、`ict_bot/vault/` 6 张核心枢纽卡 YAML Frontmatter、退休旧 `curated` 契约 `status: legacy_readonly` 标记、禁用非标准 Wikilinks、`.obsidian/app.json` 相对链接锁定、ICT 轨道路径隔离、生成视图、归档和历史 audit 闭包。主工作树另加 `--preservation` 核对全部 3,082 项受保护原件身份（干净独立 Worktree 可配合 `--originals-root <主工作树路径>` 复核仓外历史原件）；后续有意升级运行/知识身份时单独建立对应验证，不回写旧迁移基线。仅生成器修改再跑相关文档/目录检查；纯文档不重跑交易模型、收益回测或无关全量测试。修改共享交易代码时按根 AGENTS 扩大验证。本次整理证据见 [文档迁移档案](archive/README.md)。

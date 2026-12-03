---
status: archived
lifecycle: active
capability: local-integrated-candidate
verification_scope: local
最后核验: 2026-11-11
核验提交: 25e13ff
权威来源:
  - CONTEXT.md
  - docs/architecture/ADR-0001-analysis-authority.md
  - docs/architecture/ADR-0009-production-shadow-research-joint.md
  - docs/architecture/ADR-0023-vps-observability-and-control-plane.md
---

# 项目概览

## 一句话定义

PA Agent对同一份冻结行情快照进行Brooks Price Action分析。显式`pa_vpa_joint`由独立VPA提供量价证据，再由联合Stage 2形成交易判断。程序负责确定事实和执行安全，LLM负责背景、位置、Setup及量价解释。

权威领域定义见 [CONTEXT.md](../../../CONTEXT.md)。

仓库另有[独立Zeussy ICT bot](../../../ict_bot/README.md)，共用看板但保持单独策略、知识、任务和本地状态；其[架构](../../../ict_bot/ARCHITECTURE.md)与[进度](../../../ict_bot/IMPLEMENTATION_PLAN.md)分别维护。当前本地Paper准备完成，真实前向/性能/专业及Demo仍未验收；不扩大上述PA主链权限。

## 项目目标

1. 对多资产、多周期行情生成可审计的 PA 分析、候选订单与风险建议。
2. 让 OHLCV、时间、来源身份、指标、证据引用、订单数学和持久化事实可复算。
3. 保留 LLM 对市场背景、Always-In、周期位置、Setup、结构失效和 VPA 多解语义的裁决权。
4. 按简化v1固定一个集成候选做Demo前向观察。PA-only与PA+VPA的独立增量研究沿隔离研究协议，属于已明确后置的D08。
5. 支持 Headless 无人值守分析与独立执行进程，并提供最小权限 Web 控制面。旧 Qt 桌面端已退役。

项目优先级是事实一致、权限清晰、失败可诊断、订单安全和研究可复现。盈利能力需要长期前向模拟盘验证，不能由设计或测试直接推导。

## 使用场景

| 场景 | 入口 | 主要用途 |
| --- | --- | --- |
| Linux Headless | 非 Qt CLI/service | 多资产有界调度、冻结快照分析、Paper、records/audit 持久化 |
| VPS Dashboard | 独立最小权限 Web 进程 | 查看脱敏状态、切换 `running/paused` desired state |
| A/A/B/B 研究 | 独立研究 executor | 同一 Snapshot 下估计 PA-only 随机性、Joint 随机性和配对增量 |

具体入口和依赖关系见 [架构图谱](architecture-map.md) 与 [分析链路](analysis-pipeline.md)。

## 正式分析与研究边界

当前实施范围为[简化v1](../实施指南简化_v1_frozen.md)和[ADR-0029](../../architecture/ADR-0029-integrated-forward-candidate.md)，本地阶段、现场和真实前向的证据分别见[实施账本](../../quality/pa_vpa_v1_implementation.md)。新任务显式冻结所选pipeline，旧模式和研究账户按各自协议读取。

| 模式 | 正式分析 authority | VPA | Joint | 用途 |
| --- | --- | --- | --- | --- |
| 显式 `pa_vpa_joint` | 联合Stage 2，受已验收PA诊断和唯一Router约束 | 前置独立Evidence Analyst | 联合Stage 2形成自己的Draft和未校准主观先验 | v1集成候选，现场及前向仍待验 |
| `off` | PA Stage 2 | 完全不进入链路 | 不调用 | 原 PA 兼容基线 |
| `shadow` | PA Stage 2 | 独立 Evidence Analyst | 不调用 | 旧Shadow兼容链 |
| `soft` 请求 | PA Stage 2 | 有 | 正式运行收敛为 `shadow` | 兼容旧配置，不授权 Joint |
| A/A/B/B B 臂 | 研究臂结果 | 有 | 有界 decision patch | 隔离研究，不进入正式结果 |

独立VPA只解释证据，Brooks诊断和Router定义允许的背景及Setup范围。旧Shadow保持PA正式结果，VPA失败记warning。显式联合链须先验收VPA报告，再由联合Stage 2形成最终Draft，VPA任务失败会停止该链。两条路径的权限分别见[ADR-0009](../../architecture/ADR-0009-production-shadow-research-joint.md)、[ADR-0025](../../architecture/ADR-0025-joint-stage2-pipeline.md)及[VPA集成规范](../../wyckoff_vpa_integration.md)。

## 代码与 LLM 分工

**程序负责：**

- 数据源、venue、symbol、market、timezone 和合约单位身份；
- 主周期、HTF、volume provenance、时间顺序和 Snapshot 冻结；
- OHLCV、指标、窗口比较、seasonality 可用性和 Evidence Catalog；
- Provider Contract、Schema、静态 trace 物化和明确事实校验；
- 订单价格几何、Trader Equation、成本、风险尺度和执行安全；
- 调度、去重、恢复、持久化、审计和状态投影。

**LLM 负责：**

- Brooks 市场背景、周期、Always-In、竞争假设、Setup 和方向；
- 当前 Setup 的结构失效、入场时机和未校准胜率先验；
- Wyckoff Background、Location、Effort versus Result、序列比较和 acceptance/rejection；
- 在隔离 Joint 研究中对已有 PA candidate 的有界时机/可信度裁决。

程序不能用阈值实现半套 PA/Wyckoff 状态机；LLM 不能改写程序事实或绕过执行安全。原则索引见 [原则与边界](principles-and-boundaries.md)。

## 主要能力

- TradingView 及原生 venue 数据适配、统一 instrument identity 和冻结快照。
- 主周期 + 可选 HTF 上下文、确定性 Evidence Graph 和角色化 Prompt 注入。
- PA Stage 1/Stage 2 Draft v2、单一 materializer、定向修复和事实/权限校验。
- VPA 核心、趋势/回调、突破、区间事件和高潮模块按 PA Context 注入。
- 多资产 FIFO 单飞、全局有界并发、任务去重和有界重试。
- JSON records、audit、SQLite projection、Paper OHLC 反事实回放与恢复。
- Headless、systemd 部署资源和隔离 Dashboard 控制面。
- 持续 A/A/B/B、cohort 隔离、ITT/per-protocol 和样本晋级门禁。

当前实现与验证范围见 [当前状态](current-status.md)。

## 数据与安全边界

- 一次分析必须绑定同源 instrument identity、Snapshot、Prompt/contract digest 和 cohort。
- Headless 的源码/Prompt 可只读，运行状态写入 `PA_AGENT_HOME`。
- Dashboard 只读取 Headless 发布的脱敏 projection，不直接读取配置、Provider 凭据、内部 SQLite 或 Paper 账本。
- Dashboard 只写 `running/paused` desired state；systemd 管进程生命周期。
- 当前能力是 Paper execution。知识库不声称已接入私有交易凭据或提交真实订单。

## 非目标

- 不用代码机械命名趋势、Spring、UTAD、Absorption、Exhaustion 或 Brooks Setup。
- 不以更多硬 Gate、自由文本 regex 或单一样本补丁追求表面“零报错”。
- 不让 VPA 成为 PA 审批器，不让 Joint 进入正式分析结果。
- 不把 `estimated_win_rate` 伪装成历史胜率，不用 VPA 主观提高该数字。
- 不承诺策略盈利、胜率提高或频率不变；这些结论必须由前向、样本外、成本后研究支持。

## 继续阅读

- [架构图谱](architecture-map.md)
- [分析链路](analysis-pipeline.md)
- [研究与评价](research-and-evaluation.md)
- [运行与排障](operations-and-debugging.md)

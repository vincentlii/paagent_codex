---
doc_id: pa-operations
title: 运维手册
status: active
owner_track: pa
last_verified_at: 2026-12-03
verified_commit: 4d0481a
---

# 运维手册

## 本地开发

在 PA 工作树读取 [规则](01_RULES_AND_INVARIANTS.md) 和 [进度](02_ROADMAP_AND_PROGRESS.md)。使用锁定依赖及版本。真实访问类测试必须标记 live 并经明确授权。

~~~powershell
uv sync --frozen --extra vps --extra tradingview --extra cursor --extra dev
python tools/check_pa_vault.py
python -B -m pytest -m "not live"
python -m ruff check pa_agent tools tests --select E9,F63,F7,F82 --no-cache
python -m build --wheel
~~~

生成三并发候选用 python tools/prepare_forward_candidate.py --joint-stage2-effort high --max-concurrency 3。该入口输出暂停、禁入模板。

[前向观察接口](../quality/forward_observation_usage.md)包含只读快照、报告与冻结登记入口。数据、运行恢复和历史故障见 [原排障索引](../99_Archive/knowledge_legacy/operations-and-debugging.md)。安装 wheel 从独立目录核验 Prompt、Runtime 资源及 Headless 无 Qt。

## 看板与对账

在 Analysis Profile 中提交 1／2／3 的 max_concurrency 设置，Host 在 idle 边界确认 generation 并应用。V02 按证据选择；V04 正式窗口保持登记档位和 Profile。看板从 Host 背书的脱敏 JSON 展示状态。历史失败、已接收、实际成交、闭盘回放及成本各自检查。

OKX Demo 维护顺序为暂停 Host 新任务、禁新入场、等待队列清空和在途计划受管理、确认七维新鲜完整对账（orders、algos、fills、bills、positions、account、contracts）与空仓空单，再执行停服务流程。部分成交先按实际计划入场量保护；查不到提交时沿原身份查询。查看保守费用、触价来源及市场范围见 [Demo 运维说明](../quality/okx_demo_execution_acceptance_20261015.md)。

## 目标 VPS

1. 核对前版、变更代次、活跃计划、新鲜对账和空间余量。
2. 依 [Linux 部署](../linux_headless_deployment.md) 暂停和排空，关库双备份，逐库 quick_check 并核验摘要、恢复落点及兼容 reader。
3. 用锁定的候选 wheel 与检查过的资源清单升级。N4 计划使用三并发时同步设置 /etc/pa-agent/pa-agent-codex.env 中的 PA_AGENT_CODEX_MAX_WORKERS=3，并读回 systemd 的 MemoryMax=2G、CPUQuota=300%。按 [隔离验收](../quality/codex_egress_acceptance.md) 核对 Worker UID、Squid 域名允许表、nftables、认证状态以及宿主对照。
4. 装后核对 profile、包身份、Host/Worker、对账与禁入状态，再按授权范围恢复。N4 使用禁入自然窗口，N5 另行登记并切流。

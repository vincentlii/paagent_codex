---
doc_id: pa-agent-handoff
title: Agent 接力板
status: active
owner_track: pa
last_verified_at: 2026-12-03
verified_commit: 6300c5d
---

# Agent 接力板

## 1. 当前工作树与验证基线

PA 工作树 D:/new_paagent_pa，分支 pa/v1-forward-dev。起点 14d58a7，保全标签 archive/pre-branch-cleanup-20261203。共享入口主工作树 D:/new_paagent_codex_vnext，独立 ICT 工作树 D:/new_paagent_ict。卡片的 verified_commit 记录复核基线或已提交的上一阶段，阶段本身由 Git 提交识别。

## 2. 最后核验的 VPS 状态

安装 73d8bc7，第 106 代 paused。Demo 禁入，七维对账齐全且空仓空单，系统盘约 47%。这是 14d58a7 的读回记录，后续状态需要现场重新核验。[验收账本](../quality/pa_vpa_v1_implementation.md)

## 3. 最近阶段

N1 的三档候选、idle 切换、市场取数与 Worker 槽位本地验收完成。[路线与进度](02_ROADMAP_AND_PROGRESS.md)

## 4. 下一步执行入口

N2 从 forward_report.py、forward_costs.py、forward_counterfactual.py、forward_unsubmitted.py 与既有报告测试开始。实现五层等待归因，复用 F3i 与冻结回放证据，跑 test_forward_wait_attribution.py、test_forward_report.py、看板和 Vault 回归。

先读 [规则](01_RULES_AND_INVARIANTS.md) 和 [进度](02_ROADMAP_AND_PROGRESS.md)，再读当轮源码、测试和契约。

## 5. 硬边界

保留交易教材、执行层、独立 ICT 树和 /ict 路由。每阶段 TDD、三角色自检、独立提交。V01 离线核验，历史账本和已冻结任务保留；本轮结束于 N4 前，N6 按 V04 后置。

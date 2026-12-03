---
doc_id: pa-agent-handoff
title: Agent 接力板
status: active
owner_track: pa
last_verified_at: 2026-12-04
verified_commit: 237f740
---

# Agent 接力板

## 1. 当前工作树与验证基线

PA 工作树 D:/new_paagent_pa，分支 pa/v1-forward-dev。起点 14d58a7，保全标签 archive/pre-branch-cleanup-20261203。共享入口主工作树 D:/new_paagent_codex_vnext，独立 ICT 工作树 D:/new_paagent_ict。卡片的 verified_commit 记录复核基线或已提交的上一阶段，阶段本身由 Git 提交识别。

## 2. 最后核验的 VPS 状态

安装 237f740，标签 pa-v1-n4-candidate-20261204。Host 已应用第 109 代 paused，队列为零，Demo 禁入，七维新鲜完整对账且空仓空单。三并发与 cgroup 配额已读回。[N4 现场回执](../quality/evidence/pa_vpa_v1_v02_v03_concurrency3_natural.json)

## 3. 最近阶段

N4 已完成安全备份与暂停安装。首次开窗在首个整点前触发状态守护，回到暂停。自然链为 0，V02 与 V03 待验。[路线与进度](02_ROADMAP_AND_PROGRESS.md)

## 4. 下一步执行入口

停在 N4 禁入暂停。下次现场验证先记录所请求代次、Host 已应用代次与 control_error，再按 [运维手册](03_OPERATOR_RUNBOOK.md) 核对实际状态和三品种自然窗口。达到 V02 与 V03 门槛后，N5 才可装入已复算的 V01 白名单并签发切换代次。

先读 [规则](01_RULES_AND_INVARIANTS.md) 和 [进度](02_ROADMAP_AND_PROGRESS.md)，再读当轮源码、测试和契约。

## 5. 硬边界

保留交易教材、执行层、独立 ICT 树和 /ict 路由。每阶段 TDD、三角色自检、独立提交。V01 离线核验，历史账本和已冻结任务保留；N5 门禁当前未满足，N6 按 V04 后置。

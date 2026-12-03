---
doc_id: pa-issues
title: 问题与修复总账
status: active
owner_track: pa
last_verified_at: 2026-12-03
verified_commit: 4d0481a
---

# 问题与修复总账

## 当前观察

| 现象 | 根因或待查证据 | 修复与防复发 |
| --- | --- | --- |
| 整点第三资产排队 | 数据池和 Spool 槽位可能小于 Profile | N1 校验三档联动；N4 查三资产同飞、p50/p95、排队与 cgroup 指标 |
| 等待量高但归因不足 | Gate、决策树、费用、拒收及执行路径分散 | N2 以冻结任务关联五层事实，缺证显式保留 |
| 已验收能力仍为空 | 正式切换需新的精确组合许可 | N3 离线编译，N5 复核代次与许可 |
| 缺同版三品种冻结锚点 | 旧采样窗口与候选身份不同，现有样本不足 | N4 完成独立禁入自然窗口和三资产 V03 复核 |

## 已复核的近因

| 现象 | 根因 | 修复证据 / 防复发 |
| --- | --- | --- |
| 突破子单与客户端号不一致 | OKX 可独立分配子单客户端号 | d5b8826 仅信任经母单核验的唯一交易所 child 身份。[回执](../quality/evidence/pa_vpa_v1_v01_d5b8826_trigger_rechecks.json) |
| K4 收盘位置触发误报 | 把局部引用和已验证位置混为一个表达 | 73d8bc7 保留引用语义并按冻结原值核对。[验收台账](../quality/pa_vpa_v1_implementation.md) |
| 跨 cohort 后历史覆盖混淆 | 窗口发生切换仍按旧顺序取段 | 8fd6136 核验每个 cohort 的样本及观察状态。[回执索引](../quality/README.md) |
| BTC 委托部分成交 | 父单未全成即需要定量保护与余单排空 | 9ffa85a 保留 0.08 张委托、0.04 张实际成交及同比例保护的现场回执。[回执](../quality/evidence/pa_vpa_v1_v01_73d8bc7_btc_partial_protection.json) |

[PH-01–PH-34 原始台账](../99_Archive/knowledge_legacy/problem-history.md)保留每项现象、根因、证据及复发检查。[审查子问题核对](../quality/pa_vpa_v1_completion_audit.md)保留原编号与凭据、排序和质量语义。历史状态只证明相应版本。

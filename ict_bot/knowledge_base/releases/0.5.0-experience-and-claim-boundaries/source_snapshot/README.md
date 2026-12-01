# Zeussy ICT三层知识库

版本：0.4.0-three-layer-research。日期：2026-10-28。状态：研究知识交付；未启用机器人运行。

## 三个入口

| 层 | 内容 | 入口 |
|---|---|---|
| 来源档案 | AF/AP30课原版整理、历史文字版、联网来源与真实访问范围 | [原30课档案](source_archive/courses/KNOWLEDGE_SYSTEM.md)、[公开来源](source_archive/public_sources.jsonl)、[102视频正文状态](source_archive/SOURCE_COVERAGE.md)、[来源研究](source_archive/research/primary_discovery.md) |
| 统一知识 | 10领域、20核心概念＋独立369分支；公开文字补充、阅读修订及歧义审计 | [知识体系](unified/KNOWLEDGE_SYSTEM.md)、[逐项核对](unified/AMBIGUITIES.md)、[阅读修订](unified/reading_updates.jsonl) |
| 机器人应用 | 按背景、计划、管理、核心学习组织的研究读取清单；数据需求、判断分工及未知边界 | [应用说明](APPLICATION.md)、[机器清单](application/knowledge_manifest.json) |

来源档案保存作者在特定版本讲了什么；统一层说明不同来源如何补充、区别或冲突；应用层再说明机器人需要读什么、还缺什么数据。三者不是三套交易规则。

本轮新增公开网页的日内交付路径、2023执行研究及开盘位置例外，369/SMRT另作研究分支。较新年份不自动覆盖旧课，目录/销售页/第三方指标不补造完整方法。共663个原课/公开文字单元（641＋22），27份独立阅读修订，200项审计（旧197＋新3）；数字不代表独立交易或全部作者知识。详细计数、具体未决和访问缺口见[质量说明](QUALITY.md)、[coverage](coverage.json)。

## 离线使用

```text
python library_tool.py validate
python library_tool.py map
python library_tool.py read --profile planning
python library_tool.py read --profile management
python library_tool.py read --concept ICT-C21
python library_tool.py read --unit AP11-K13
```

读取递送完整概念、完整原源主张和所有显式前提，以及本次所需的审计/阅读修订。原记录若与已核的reading_updates相异，按其audit_ids并读修订解释；不让旧误词覆盖新证据。相关案例先给索引，显式`--case`才读完整案例。图片索引不代表模型已看图。

默认应用排除369新分支；显式读取只供研究，不授交易权。全部知识绑定本包manifest摘要，不边分析边联网改教材。本版没有真实模型理解/视觉/行情/收益测试，不能宣称生产最小知识集、Token优势或可盈利。

## 记录与兼容

原30课与历史文字版原字节存于source_archive，原SRT/原始纠错不修改；阅读修订另有原单元摘要与证据审计。新联网HTML完整缓存不默认分发，仅保存真实访问状态、有限归纳和可回查定位；“读到存档”不等于原站/音视频认证。

[版本变化](CHANGELOG.md) · [质量和边界](QUALITY.md) · [制作来源](build_provenance.json)

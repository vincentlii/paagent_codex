# 2026-11-02 文档迁移记录

整理前67个文件原字节存于snapshot，并为3082份知识/验收/历史/固定运行资产登记未变基线；完整路径、SHA及替代入口见[manifest](manifest.json)。快照包含原有未提交内容，仅作证据，不意味着将它们重做或发布。

## 活动入口迁移

| 原入口 | 当前入口 | 原件 |
|---|---|---|
| PROJECT_PLAN | [当前架构](../../ARCHITECTURE.md) | [原提案](snapshot/ict_bot/PROJECT_PLAN.md) |
| DELIVERY_DESIGN、DISCOVERY | [交付契约](../../application/CURATED_TRANSPORT.md) | [交付原设计](snapshot/ict_bot/application/DELIVERY_DESIGN.md)、[发现原说明](snapshot/ict_bot/application/DISCOVERY.md) |
| NO_CHART_INFORMATION | [事实契约](../../application/EXACT_FACTS.md) | [原5卡/7例样板](snapshot/ict_bot/application/NO_CHART_INFORMATION.md) |
| MODELS、SCENARIOS、MANAGEMENT | [统一自动生成目录](../../application/MODEL_CATALOG.md) | [原模型](snapshot/ict_bot/application/MODELS.md)、[原场景](snapshot/ict_bot/application/SCENARIOS.md)、[原管理](snapshot/ict_bot/application/MANAGEMENT.md) |
| CASE_COVERAGE、CLAIM_LINKS | [生成案例](../../application/generated/CASE_COVERAGE.md)、[生成主张](../../application/generated/CLAIM_LINKS.md) | [原案例](snapshot/ict_bot/application/CASE_COVERAGE.md)、[原主张](snapshot/ict_bot/application/CLAIM_LINKS.md) |

当前进度集中总计划；research/work原报告、旧verification和知识包未移动/重写。上表删除的是已完整迁移的旧活动入口，原内容及身份仍可核。

## 验证方式

旧[前向前需求audit](../../work/pre_forward_20261101/pre_forward_requirements_audit.json)仍保留原字节；其evidence路径指整理前版本。验证时用snapshot/加其原仓库相对路径，不拿合并后的当前文档认证旧hash，也不更新原audit的hash。

```powershell
.venv/Scripts/python.exe -B -m ict_bot.application.build_catalog --docs-only
.venv/Scripts/python.exe -B ict_bot/tools/check_documentation.py --preservation
```

日常链接/生成/档案检查可不加--preservation；该选项额外逐字核对本次迁移的全部受保护原件。后续合法的知识或运行身份升级必须另建对应验证，不能改本次基线来让检查变绿。本次最终结果见[verification](verification.json)。

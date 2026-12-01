# ICT 应用契约导航

本目录的说明拥有各自职责；当前进度只看[总计划](../IMPLEMENTATION_PLAN.md)，维护方式看[文档规范](../DOCUMENTATION.md)。XYZ100/SP500新主路径以[剧本契约](PLAYBOOK_P0.md)和[操作手册](PLAYBOOK_HANDBOOK.md)为入口。下方旧curated专项契约继续约束原记录读取、知识复用与恢复，不把旧阶段状态当作新路线的能力或启动许可。

| 修改内容 | 必读 |
|---|---|
| XYZ100/SP500的P0–P2数据、剧本、回放、发布和执行 | [剧本契约](PLAYBOOK_P0.md)、[操作手册](PLAYBOOK_HANDBOOK.md) |
| 知识/场景/动作支持 | [支持契约](SUPPORT_SCOPE.md)、[自动生成模型目录](MODEL_CATALOG.md) |
| 发现、冻结、读取及引用 | [交付契约](CURATED_TRANSPORT.md) |
| 无图所需信息和事实接口 | [事实契约](EXACT_FACTS.md) |
| 原始数据/Profile/时段/成本 | [市场范围](MARKET_DATA_SCOPE.md) |
| 决策输出/交接/当前状态 | [判断契约](CURATED_DECISION.md) |
| 模拟动作资格与保护 | [Paper路线](PAPER_ROUTE.md) |
| 唤醒/复查/连续管理 | [调度契约](MANAGED_SCHEDULING.md) |
| 历史额度/批次/启动/停止 | [批次与预检](RESEARCH_BATCH_AND_PREFLIGHT.md) |
| 用量/耗时/容量/安装 | [指标与准备](METRICS_AND_READINESS.md) |

## 生成与固定资产

`catalog.json`保留0.5来源定义和旧16/162加工口径；`support_scope.json`保留后来0.6.1用途/关系及编译时pending字段。两者不是当前运行晋级开关，不能为了纠正文档直接改字节。当前178例处理记录、5缺证和62未决按各自范围读取。

`build_catalog.py --docs-only`读取已有固定catalog，生成[模型/场景/管理目录](MODEL_CATALOG.md)、[案例用途/旧来源视图](generated/CASE_COVERAGE.md)、[未决用途视图](generated/CLAIM_LINKS.md)，不改运行JSON。不要手工修改输出；不加该选项的旧构建路径会重算catalog，不用于文档维护。

```powershell
.venv/Scripts/python.exe -B -m ict_bot.application.build_catalog --docs-only
```

旧五份分散投影、交付设计和无图样板见[归档映射](../archive/README.md)。旧`verification.md`是2026-10-28目录验收，保留原字节，不能代表当前全部能力。

知识导航/生成目录不授已读引用，不替来源全文、不由代码挑选市场模型。家族宽关联不是每笔必过条件；ADD、15秒和盘外执行不支持，REENTRY须终态后完整新判断。未知配对/成本/来源不补齐为交易许可。

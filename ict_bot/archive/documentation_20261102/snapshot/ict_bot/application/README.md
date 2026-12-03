# ICT机器人应用目录

状态：研究应用层，2026-10-28。它引用现有0.5知识发行版，不改变底层教材或历史证据，不授予下单权限。

2026-10-29运行交付补充见[知识交付与来源读取](DELIVERY_DESIGN.md)：基础308单元与完整661核心来源分别处理，案例带当前修订和审计，未将知识可访问当成模型成本或质量验收。

## 实际交付

| 产物 | 本轮范围 |
|---|---|
| [模型目录](MODELS.md) | 两个候选家族：反转参与、较大目标未达时的分型延续 |
| [场景矩阵](SCENARIOS.md) | 16个决策分支，包含等待、同形异境、SMT不足、目标完成、失效、风险和管理 |
| [管理目录](MANAGEMENT.md) | 7项管理意图，保留主动退出、硬保护、部分处理的区别及加仓/撤单的未闭合范围 |
| [案例索引](CASE_COVERAGE.md) | 178例源文本归属和加工优先级；16已精炼/162未精炼状态未升级 |
| [主张关联](CLAIM_LINKS.md) | 62项未决按依赖关联模型与案例；新增关闭0 |

两家族数量来自当前有正文资料的归并，不等于宙斯全部模型数量；16场景不计为16套独立策略。所有`runtime_ready=false`，原图不当事前回放、构造题不当真实交易，源内冲突不以投票、回测或第三方资料裁决。

首发研究范围为OKX US100/US500、5分钟闭盘、纽约日盘。市场、报价与交易制度不冒充CME NQ/ES；SMT适用性仍未验证。需要15秒或盘外主观管理的分支在当前频率保持不支持。

## 读取接口

`catalog.json`由`build_catalog.py`的编辑内容和冻结来源生成，Markdown是同一目录的可读投影。来源绑定为`0.5.0-experience-and-claim-boundaries`，manifest SHA-256：`c1b10b8fa76270724c2a08c2d880ebc8c9a2ef2587337793754a6fbd9c82cfa6`。

- `loader.load_catalog(catalog_path=None, source_root=None)`：核对来源成员hash、真实引用、完整案例/未决覆盖和证据边界，返回字典。
- `loader.validate_catalog(catalog, source_root=None)`：独立检查，失败抛出`ValueError`。
- `loader.reading_plan(catalog, model_ids=None)`：返回`concept_ids`、`unit_ids`、`claim_ids`等阅读根。模型选择属于LLM；本函数不接收行情、不识别结构。省略model_ids时返回全部候选模型。

将返回的concept_ids/unit_ids交给0.5的`experience_tool.model_read`，由该工具递送当前effective知识、完整前提、反例、限制和相交歧义。直接单元仅是阅读根，不能代替依赖闭包。默认共同阅读仍包含20核心概念，未声称已找到生产最小集合或已降低模型成本。

```text
python -B -X utf8 ict_bot/application/loader.py validate
python -B -X utf8 ict_bot/application/loader.py reading-plan --model ICT-MODEL-REVERSAL
python -B -m pytest tests/unit/test_ict_model_catalog.py -q
```

## 尚未完成

1. 178案例的新增连续画面/原音复验和162例条件经验精炼。
2. 62项进一步补证及关键依赖闭合。目录关联不等于补证完成。
3. 各候选家族的实际市场、同步配对、目标模型、图像及完整生命周期模拟验收。
4. 该目录的封存行情测试、前向观察、费用与时效评价。

本轮测试只证明目录能可靠读取和拒绝身份/覆盖/状态篡改，不证明语义唯一正确、模型已学会、运行可用或策略盈利。未调用交易模型、未部署、未提交交易订单。

命令、结果和范围见[本地验收](verification.md)。

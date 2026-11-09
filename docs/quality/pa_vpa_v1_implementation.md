# PA/VPA简化v1实施与阶段验收

目标以根[简化v1](../../实施指南简化.md)为准，起点为`e760382`。D01–D10不扩大，Linux、现场和前向属于必经验收。旧候选回执只证明旧范围。用户已授权持续完整实现，当前目标保持active。

## 完成台账

| 阶段 | 当前证据 | 未完成内容 |
| --- | --- | --- |
| F1a 知识与产品政策实际交付 | 本地下述修复及263项聚焦回归通过 | fresh链的最终交付依F2复核，真实模型专业表现依V03，不能据此关闭整个I01 |
| F1b 编排与治理 | 已检查当前函数结构 | decision_steps.run_decision仍647行、diagnosis_steps.run_diagnosis仍463行，需继续按职责细化。I06未完成 |
| F2 Runtime变量 | 方案已有fresh与high/high/xhigh | 尚未实现新冻结字段、实际参数链、恢复与验收 |
| I07错误分类子项 | 唯一子代理并行实现中 | 主审尚未接收验收，不能计完成 |
| F3其他执行/数据/统计 | 原C1–C6证据保留 | 按v1逐子项重新核对，包括episode统计、概率事件、提交报价、门槛守卫 |
| F4本地/Linux/网络/凭据 | 当前仅局部回归 | 完整新候选、Linux、出站控制及本人凭据操作依赖 |
| F5现场与切换 | 只有2026-11-07暂停历史回执 | 新鲜对账、旧计划安全排空、真实链及新组合能力 |
| F6真实前向 | 未开始v1窗口 | V02–V05与28天首报，证据不足不判达标 |

## F1a 知识交付修复

### 原因及范围

实际Direct消息和Codex知识包中，联合persona虽已投影为可用验收VPA报告，仍会同时读到通道/尖峰/区间教材的重复硬约束、尖峰识别中的“PA Agent不依赖成交量识别或决策”，以及二元决策中另一份全局政策清单。只检查persona和单一neutral路由无法暴露全库交付的职责冲突。

本轮删去五份策略开头的重复全局硬约束，把二元决策的权限副本改为指向人设的唯一产品政策。尖峰识别及突破测试改为价格形态不强制量能确认，保留原量能背景描述，不再全局否定其他角色的证据使用。止损教材定位只说明结构和交易数学职责。通道识别引用当前政策，不再引用已删的“策略硬约束”。

微型通道形成中不入场的既有边界集中写入唯一产品政策，说明结束后的合法回撤/失败突破仍可评估。上涨通道补齐与下跌侧相同的适用范围，避免只在一侧说明。未放开逆势、微通道早入场或持仓管理。

### 三份来源及三角色复核

简化v1对应I01、I06、I09，完整指南对应P3.2/P3.4/P3.6/P4.8，审查对应知识问题1/3/5/9及Runtime的分歧、重复权限和职责混杂。没有把教材案例删除当降本。

PA复核保留Brooks背景、结构SL、Router、方向、SPS和neutral边界资格，微通道禁入范围双向一致。VPA复核保留原量能描述和独立报告权限，联合角色不再被教材的全局否定句抵消。架构复核由已有persona和角色协议统一权限，未增加第二份政策解析器或新Schema。

### 证据

- 回归先红，Direct/Codex全策略库交付4项失败，另补突破测试残留后2项失败，均为原问题的实际交付文本。
- 最终聚焦命令包含forward_trader_guidance、forward_guidance、prompt_role_contract_consistency、prompt_txt_files、knowledge_bundle、trader_entry_prompt_cleanup、hypothesis_knowledge_coverage、forward_golden_records、prompt_assembler、prompt_budget_contract、pa_vpa_joint_orchestrator、joint_pipeline_runtime、coherence_checks。263 passed，12.22秒。[JUnit阶段回执](evidence/pa_vpa_v1_f1.xml)保留本轮证据。
- [角色知识清单](evidence/pa_vpa_v1_f1_knowledge_inventory.json)通过`python -m tools.audit_role_knowledge --output <目标路径>`重建。Stage1基线4模块/114节，PA和联合Stage2全库审计各28模块/470节。全库审计覆盖允许文件全集，不代表生产每次强制加载全库。正常冻结MCP基线的完整读取和旧Frozen Job不随新源重投影由相邻集成测试验证。
- 13份修改资源的285个知识锚点顺序逐一与起点比较相等，案例、章节节点和反证保留。
- [六类完整记录差异](evidence/pa_vpa_v1_f1_golden_delta.json)逐叶比较原PA、off、shadow、联合、Gate停止、VPA失败。变化仅在消息全文、请求摘要及对应输入字节/token估计。其余全部record字段、调用顺序、保存次数均相等，再显式更新当前金标准。没有重写历史订单或生产结果。
- 关键Ruff检查通过。源码差异空白检查通过。没有调用真实Provider、行情或交易接口。

### 尚未证明

此阶段没有测模型质量、等待率、实际token/耗时和收益。F2的新fresh交付及角色档位未实现，I06的大步骤仍未拆完，不能把该子阶段验收表述为F1或v1整体完成。

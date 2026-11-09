# PA/VPA简化v1实施与阶段验收

目标以根[简化v1](../../实施指南简化.md)为准，起点为`e760382`。D01–D10不扩大，Linux、现场和前向属于必经验收。旧候选回执只证明旧范围。用户已授权持续完整实现，当前目标保持active。

## 完成台账

| 阶段 | 当前证据 | 未完成内容 |
| --- | --- | --- |
| F1a 知识与产品政策实际交付 | 本地下述修复及263项聚焦回归通过 | fresh链的最终交付依F2复核，真实模型专业表现依V03，不能据此关闭整个I01 |
| F1b 编排与治理 | 诊断初始化、两阶段请求组装、Router与因果经验读取已分离，134项本地回归通过 | 大步骤仍需进一步核对失败/验证职责，依赖、孤儿及治理尚需全量复核。I06未完成 |
| F2 Runtime变量 | F2a已贯通fresh、high/high/xhigh、Fast关、恢复与CLI参数 | F2b需核对E11/E12传输排序、无损去重与指标，供应方能力和真实成本/耗时依V02 |
| I07错误分类子项 | CLI、隔离Spool、Host审计、时段覆盖与看板的安全分类通过159项本地回归 | E13时效、完整覆盖告警和原受理到恢复的证据仍需按I07核对 |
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

## F1b 两阶段请求准备与记录职责

按简化v1的I06.1/I06.2、完整指南P4.8（第35–36页）和审查报告架构问题8（第10页）核对。`submit`继续调度验证后的阶段，Stage 1将部分记录初始化与实际角色输入组装移出执行流程。Stage 2集中路由、因果经验读取及同一诊断下的Direct/Codex输入组装，共用已验证诊断的记录字段。Stage 2主步骤从647行减至499行，Stage 1从463行减至378行。行为约束来自原完整记录及调用顺序，不按行数判完工。

PA复核确认Router输入、Gate语义与决策字段一致。VPA复核确认联合仍先验收独立报告，旧off/shadow及失败出口保持原序。架构复核确认初次Prompt观察点、模型请求、错误出口及保存次数按旧行为保留。使用F1a后六类完整金标准原样比较，未刷新任何fixture。联合编排、订单节点、角色指令和Headless正常入口共134项通过，关键静态检查和diff空白检查通过。[本地回执](evidence/pa_vpa_v1_f1b.xml)

主链仍含较长的取消、验证和失败保存分支。I06的治理、孤儿清理与wheel无可选依赖验证另行收口，仍有实际调用者的历史连接器与协议按D10保留。本次只有本地回归。

## I07 额度与限流安全诊断

对照简化v1的I07.2、完整指南P0.4（第10–11页）、审查报告架构问题5与Runtime额度行为（第10、12页）。在既有`rate_limited`内以可验证的状态和已知错误信号区分`quota_exhausted`、`transient_rate_limit`、`rate_limit_unspecified`。单独429不推断额度；原未知仍为未知。先分类后仅传固定安全文本与白名单字段。Scheduler新列为可空，旧行保持原口径，公开投影和看板仅显示已知分类与计数。拒绝透传隔离Spool的自由文本。

PA与VPA复核确认失败没有改变交易候选、经验或正式收益口径。架构复核确认原retry/circuit/fallback分类与身份不变，缺状态的单独`rate_limit_exceeded`仍保持原有未知；有429佐证时才进入该细分。合成CLI事件经真实Spool、SQLite与公开JSON往返，验证已知限流、额度、未知和伪造文本。看板DOM断言新增分类先红后绿。初跑两项旧研究回归受本机沙箱回环限制，允许本地回环后159项全部通过，包含旧Spool、Worker、研究和看板回归。[本地回执](evidence/pa_vpa_v1_i07_diagnostic.xml)

本子项只验证分类传递。E13提交/启动/重试预算、资格时段分母、告警完整性、首次受理与修订恢复的全链仍按I07逐项核对。没有连接实际Provider或修改额度。

## F2a 独立会话与角色推理档位

按简化v1的E01–E03、I05.1–I05.3、完整指南P4.2/P4.3（第31–32页）、审查报告Runtime成本与吞吐（第11–12页）核对。前向候选显式选择`fresh`、`gpt-6-luna`与三角色`high / high / xhigh`。Profile绑定Settings的显式联合协议，并把选择写入任务、backend identity、cohort和前向冻结登记。Codec恢复先核对Profile摘要及backend镜像，再按冻结身份构建联合链。无选择的Profile省略新字段，旧记录和六类金标准原样比较。控制面拒绝在该Profile开启Fast或切换至Direct/auto。

PA复核确认只有已验证Stage 1与唯一Router进入独立联合Stage 2，结构判断和产品权限不变。VPA复核确认独立VPA完成验收后才交接，联合读取验收报告，不复用VPA会话。架构复核确认Publisher、Frozen Job、Spool、Worker与record对角色档位一致，任何续接或不符的结果身份被拒绝。选定角色的修复使用同一档位和独立指针修复会话。原普通PA、Direct与旧受控续接契约保持独立。

本地合成Draft经过真实Host、冻结恢复、Publisher、Spool、Worker命令生成与MCP读工具，验证三角色及Stage 1修复的档位、独立会话、Fast关、双HTF、验收VPA、联合mandatory知识顺序和call ledger。CLI进程和模型输出由测试替身提供。record分别记录请求及本地CLI配置证据，供应方实际接受档位、真实输入与缓存命中仍依V02。E11/E12的全量传输与性能复核属于F2b。

扩大回归暴露旧前向登记器要求Profile所有模型字段，现已按旧形状或完整新形状验证。新增登记拒绝把新冻结任务重标为旧Profile的回归。最终366项通过，含前向登记、恢复、双HTF、六类完整记录、原Codex续接、Direct/联合、看板与本地回环。关键静态与diff空白检查通过。[本地回执](evidence/pa_vpa_v1_f2a.xml)

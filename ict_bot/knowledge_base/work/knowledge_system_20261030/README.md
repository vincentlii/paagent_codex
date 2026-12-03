# 全库知识整理与完整性入口

更新：2026-10-30。性质：离线编辑与审阅工作集；定稿另行冻结，未进入交易运行。

本轮定稿已另行冻结为[0.6.1本地研究知识版](../../releases/0.6.1-curated-teaching-research/README.md)，[完整ZIP](../../releases/0.6.1-curated-teaching-research.zip)已解包复验。本目录继续保存编辑/审阅过程，不作为可变的运行知识。0.6.1未接入运行器；[整版与读取验证](edition_validation.json)、[解包校验](archive_validation.json)与最终工程结果分别保存。

## 当前权威与阅读顺序

用户最新要求先完善所有知识，再推进运行改造。本目录负责检查整库覆盖与依赖，不以代表子集代替整库完成。本轮来源档案固定为[0.5父版](../../releases/0.5.0-experience-and-claim-boundaries/README.md)，原始字节不改；新的统一阅读与精确字段修订以0.6.1研究版为准，不把本目录在制文件当已冻结知识。

先读[交易问题组织方式](TRADE_REASONING.md)，再读[当前工作集质量](working_set_v5/quality.json)、[全部案例与待办](completion_audit.json)。人工或后续LLM通过索引选择明确对象后，必须读取完整正文、前提和限制；索引不能替代教学。

当前新增的项目知识组织入口：[统一条件UK01—UK13](UNIFIED_CONDITIONS.md)、[场景与管理如何组合条件](SCENARIO_USE.md)、[62项未决的限定用途](UNRESOLVED_USE.md)。这些是研究者跨来源综合，分别保留出处和不适用范围，尚未替代完整教材或接入运行。已有完整内容不再仅按视频分集阅读，分集记录用于回源。13个条件单元的全文定位/hash与完整来源关系见[unified_condition_index.json](unified_condition_index.json)，不另复制一套容易漂移的正文。

工作集来源manifest为`c1b10b8fa76270724c2a08c2d880ebc8c9a2ef2587337793754a6fbd9c82cfa6`。本次保留661有效单元、20概念、178原案例、14已发行经验、62未决边界、200审计和已有阅读修订。没有把研究分支369/C21加入核心。

现有166份候选，加上12例仅在旧版已有经验的案例，已覆盖全部178例；其中4份候选深化已有发行经验，不重复计数。不存在完全未处理的来源案例，但AF09-C07—C10及AF10-C05共5例只完成字幕缺口的证据边界处理，不能算完整交易经验。

166份已完成限定来源的独立ICT专业复核及主线程来源/补充上下文、当前审计、字幕和图片字节核验，并冻结在`reviewed_candidates_v4`；此前65份包保留。逐例来源和用途见[完整清单](completion_audit.json)，当前候选SHA与审阅报告的对应见[review_evidence.json](review_evidence.json)。累计记录11768条案例字幕范围，去重11730个cue身份、294张不同关键帧；共享整课上下文在各课报告另外分列，不计独立交易样本。62项原主张未关闭，运行知识尚未自动升级。

## 组织与用途

| 文件 | 用途与边界 |
|---|---|
| `working_set_v5/source_bank.json` | 完整既有冻结来源库；有效正文、原案例、当前修订和出处完整保留 |
| `reasoning_index.json` | 20概念及全部递归概念前提、源单元前提、相关案例/经验/未决；是发现关系，不是市场判断或每笔交易硬条件 |
| `source_topic_index.json` | 沿用来源已有15类topic，并为20个无topic文字单元保留明确的未分类入口，覆盖全部661单元；解决仅概念显式关联会漏掉358单元的问题，不冒充逐条新增语义审校 |
| `case_condition_index.json` | 全178例关联完整源单元、当前整课审计、未决、修订和已发行经验；保留原始OHLC/cutoff/标注可知时间的实际状态 |
| `claim_impact_index.json` | 全62项的已有明确单元及依赖受影响案例；影响范围未经对象级完整认证，仍保留整课审计回退 |
| `audit_scope.json` | 62条有显式主张单元，另138条保持整课范围；不因索引命中少就删除审计 |
| `model_discovery_index.json` | 两家族284/285来源闭包仅供发现，不能要求每笔交易逐项满足 |
| `application_catalog.json`、`case_coverage.json` | 原样保留现有应用目录与已发行加工状态，候选不覆盖发行统计 |
| `reviewed_candidates_v3/` | 前批65份不可覆盖审阅包；当前新增稿另存，不回写该包，不属于已发行知识 |
| `reviewed_candidates_v4/` | 全166份完成来源范围复核的不可覆盖审阅包；5份仍仅界定证据缺口，全部保持无交易权限 |

以上索引是由已有明确关系确定性构建的编辑辅助，不从价格、关键词或未来图推断有效CSD/SMT、方向、入场或止损。源码见[离线编译器](../../tools/build_working_knowledge.py)。

新工作集v5修复5个无正文案例漏带原课程审计：来源缺口记录仍随案例交付，不恢复旁白或新增交易条件。全839个独立来源读取的边界核验见[reference_scope_audit_v2.json](reference_scope_audit_v2.json)。另有[20个文字单元的主题补注](source_topic_annotations.json)及[合并发现索引](editorial_topic_index.json)，按实际读到的现有完整正文分类，未新增网络正文或认证时效；原topic字段不改。

新发行前的两项窄编辑修订另见[EDITORIAL_CORRECTIONS.md](EDITORIAL_CORRECTIONS.md)和[结构化修订提案](editorial_corrections.json)：18600/18550的范围表述，以及AP15周三旧青色POI与21858.75上周高的对象区分。历史条件仍原样保留，新发行尚未应用，不能据提案宣称运行字段已改。

新增候选的实际字幕/图像审阅范围见[AP11管理复核](../no_chart_refinement_20261029/ap11_c02_review_20261030.md)、[AP12风险复核](../no_chart_refinement_20261029/ap12_review_20261030.md)、[AF09反例与管理复核](../no_chart_refinement_20261029/af09_review_20261030.md)，及[前批累计记录](../no_chart_refinement_20261029/verification.md)。这些记录只证明所列证据范围，不认证整课原音或实际交易。

本轮读取修复的必要验证为22项聚焦检查；新来源对象scope核验839项，均未超过现有运输上限。专业范围复核使用唯一ICT审阅Agent，工程核对由主线程完成。最终本批验证与未验证边界见[verification.json](verification.json)，中间副本和临时目录清理见[cleanup.json](cleanup.json)。

覆盖统计按案例ID取集合：已发行案例与候选可以重叠，必须扣除交集后计算剩余。AP11-C02及AP12三例本来已有发行经验，本轮属于深化，不能再次减少未加工数量。5例字幕缺口仅完成证据边界处理，不能因已有候选就说缺失旁白已恢复。候选的实际额外上下文、审计与未决由`candidate_context_overlay.json`单列，不混入旧发行关系。

## 未完成与状态口径

- 178例均可通过索引读取现有完整来源，不等于178例都已精炼为自足运行经验。已发行经验仅覆盖16例；新增候选与剩余案例分别见机器清单。
- 62项仍按原话缺失28、部分确认19、源内冲突15保留。其用途边界已存在；没有新证据不能改为已解决。优先级为critical24、high32、lexical6，不是交易Gate。
- 20概念的源闭包总体覆盖303单元，剩余358单元通过topic可发现，仍待逐项核对是否需要新增明确概念关联。不能把自动主题索引当专业语义覆盖证明。
- 只有事后图的案例保留教学用途；没有原始OHLC、真实cutoff或标注时点时，不能作为事前交易信号、收益标签或因果回放。
- AP09的十五秒确认、AP11的一分钟管理，以及加仓和人工退出等内容按各自原教学保存；当前机器人支持范围需要另行评价，不能静默近似为5m动作。
- 新候选补入的上下文可能扩大原案例的争议范围。例如AP12-C03候选新增K02后须携带X02，而原来源案例索引不含该关联。读取新候选必须用其完整实际闭包，不能只凭原案例的影响索引删除限制。

## 重建与验证

从仓库根运行，输出必须是不存在的新目录：

```text
python -B -m ict_bot.knowledge_base.tools.build_working_knowledge --output NEW_WORK_DIRECTORY
```

每个JSON成员保存字节数和SHA-256，manifest另有hash。`validate_package`重算所有索引并与来源逐字段比较。结构校验不证明理论正确、原音已核、模型已理解或交易性能达标。新编译器变更后须新建工作集并核验，不用旧投影冒充当前版本。

清理仅移除本轮被替代的编辑投影和临时测试目录。原视频/字幕/图片、旧发行、旧不可覆盖审阅包及首次模型结果不删除。

# EXP09—EXP14：入场、失效、管理与风险经验卡审阅

日期：2026-10-28。仅写cards_management.json与本文件，未修改原视频、字幕、父0.4.0发行或主工具。6卡每卡约391—440个中文字；归纳身份为researcher_source_synthesis，不是已验证交易规律。

## 实际阅读与图像查看

实际读取AP10全部22单元、AP11全部16单元、AP12相关资金单元及AF14-K08—K13，核对父0.4.0 reading_updates优先解释；各源案例记录与条件/误用/限制一并读。首个大批输出发生截断，后针对使用的源单元/案例补读，不将被截断未显示内容记作已核。

原尺寸实际查看11张父版已有图片（EXP09按主审意见更换后新增2张）：

- AP10-F1180：初稿剩余空间卡已实际看过，但与另一组EXP05重复，EXP09现已更换为常规风险回撤修复，不再引用此图。
- AP12-F0120/F0210：常规流程图同时显示until drawdown recovered及右Win→1%简写；假设表的L/W/W中首笔后盈利已修复。实际复读原cue23—45，不能把一例恢复等同任意一赢恢复。
- AP10-F0580：两层上方SIBI、回撤及后续下行，支持SL层级需要解释；未从像素补订单。
- AP11-F1500：影线/实体与原失衡关系的空头管理图。
- AP11额外1439/1444秒帧：前者英文not should, it is could，后者price distortion；确认没有新的skoot术语，采用父版修订。
- AP12-F0360：Challenge幻灯片明确20% of Total Allowed Drawdown。
- AP12-F0620：三笔流程的50%/25%与第三笔赢亏均重置；亏损分支保留回撤修复语境。
- AF14-F0570及AF14-F0660：风险序列表与收益表实际不自洽，保留原数及hypothetical身份，不任选一表修收益。

这些是来源证据复核，不是音频听校、逐帧观看、真实成交或事前可知性认证。所有源案例decision_cutoff/annotation_known_at及原始OHLC仍未知；经验卡causal_reconstruction_verified=false。

## 六卡对应问题

| 卡 | 来源 | 可迁移关系与边界 |
|---|---|---|
| EXP09 | AP12-C01、K02/K03/K04及X02/X03 | 同时保留回撤修复限定与Win箭头简写张力；连亏后小赢未必恢复，未知口径不能自动补规则。 |
| EXP10 | AP10-C02/C05、K03/K07/K09/K14/K18 | 所选结构失效层级与HTF区域共同决定解释，不能由最近框或固定点数代替。 |
| EXP11 | AP11-C02、K10—K14及READ-AP11-K13 | could表示可能，区域反证与固定保护/主动退出分别处理，不无限容错。 |
| EXP12 | AP12-C02、K01/K05—K07 | 账户阶段与风险分母必须一起解释；课堂百分比不当默认参数或当前机构许可。 |
| EXP13 | AP12-C03、K08—K11 | 利润再冒险是有终点/重置的序列，不能当无限复利或自动加仓。 |
| EXP14 | AF14-C01/C02、K08—K13 | 资金序列教学意图可保留，源内冲突阻止将曲线当校准收益。 |

每卡包含context、relations、decision_sequence、conditions、invalidation、alternative、misuse、limits、unknowns和transferable_principle。decision_sequence只表示研究者整理的教学解释顺序，未伪装作者真实下单前记录。每卡反例均标authored_counterfactual，改变一项背景/阶段/证据，不声称原历史真的发生或亏损。

## 本地验收

JSON可解析，6个ID为EXP09—EXP14且唯一；全部concept/unit/case/frame/audit IDs在父0.4.0中存在。每卡至少一引用帧属于所引案例且文件存在；所有引用原帧都已实际查看。runtime_ready/empirical_trade_evidence/causal_reconstruction_verified均false。

未创建预测概率、订单价格、资金默认值或硬Gate。源百分比保留为带账户分母/阶段的作者示例；其他领域整体前提仍需由读取工具展开，单卡不能成为完整交易协议。没有付费模型、行情、交易、收益或视觉模型理解验收。

## 主审修订

主Agent指出原EXP09与结构组EXP05重复，已仅更换EXP09为AP12常规风险恢复范围。EXP10—EXP14规范化内容hash逐项确认不变。新增反例明确为authored_counterfactual，不将构造连亏算例当原课堂/历史记录，AP12-X02维持未决。

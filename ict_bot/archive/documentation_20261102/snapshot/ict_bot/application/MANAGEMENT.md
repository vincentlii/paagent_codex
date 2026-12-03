# 持仓管理动作与知识边界

动作是应用层归纳；LLM判断交付和结构，Host只管事实、数量、时序与安全。全部未运行验收。

代码不能因为触区、影线、固定ATR或每根棒就自动决定退出/保本。

## ICT-MGMT-HOLD · 复核继续持有

持续交付及相关阵列的支阻仍支持A到B时，由LLM解释持有依据。

状态：source_backed_research

不能推导：

- 远目标未到就无条件持有。
- 模型故障自动记作持有建议。

来源：AF12-K15、AF12-K19、AP11-K09；案例：AF12-C04、AP11-C01

## ICT-MGMT-EXIT · 结构受损后的主动退出

原预期作用失败或反向交付改变论点时，主动退出与实际保护分别存在。

状态：source_backed_research

不能推导：

- 所有影线越界自动平仓。
- 最终又到目标证明早退错误。
- 主动监控替代硬止损。

来源：AF12-K08、AF09-K07、AP11-K13、AP11-K14；案例：AF09-C02、AP11-C02

## ICT-MGMT-REDUCE · 按目标与背景减仓

首次管理参照、近目标或逆背景均衡可有减仓语境，比例并未统一。

状态：source_backed_research

不能推导：

- 自动填50%减仓比例。
- 所有模型到中点全平。

来源：AF12-K07、AF12-K13、AF12-K15、AF12-K05；案例：AF12-C03、AF12-C04、AF12-C01

## ICT-MGMT-PROTECT · 结构保护更新

新扩张/回撤结构可改变保护参照，保留过早追踪的教学失败。

状态：source_backed_research

不能推导：

- 固定ATR/跳数追踪。
- 每棒机械保本。
- 用放宽旧SL为原论点无限容错。

来源：AP11-K12、AP11-K14、AF09-K04；案例：AP11-C02、AF09-C01

## ICT-MGMT-REENTRY · 退出后独立重新参与

重新出现有依据的扩张/回撤后才研究新计划，分别记录原退出。

状态：source_backed_research

不能推导：

- 止损后立刻同向重发。
- 以新计划补写原单盈利。

来源：AF07-K05、AF05-K27；案例：AF07-C01、AF05-C09

## ICT-MGMT-ADD · 加仓的独立风险要求

作者有盈利加仓和失败加仓案例；组合风险、数量和成交边界未闭合。

状态：requires_separate_risk_and_simulation_design

不能推导：

- 浮盈等于免费风险。
- 延续模型自动允许加仓。

来源：AP11-K05、AF05-K17、AF05-K18；案例：AP11-C01、AF05-C05

## ICT-MGMT-CANCEL · 待成交计划失效时的撤销边界

由无效想法停止参与推导出的项目模拟动作；来源没有完整撤单/晚到成交协议。

状态：project_application_extension_not_author_order_protocol

不能推导：

- 声称作者给出本项目撤单软件协议。
- 撤单回执当作没有成交。

来源：AF07-K01、AF07-K03、AP14-K16；案例：AF07-C01


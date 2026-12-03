# 真实公开数据的七十四项数字追溯

本轮落实原 P0“随机抽查五十个数字均能追溯来源 ID”的独立证据。对齐当前 UTC 原采集时钟：2026-11-06 16:09:05.919 与 16:09:06.336 分别收到两个市场响应（纽约同日），本地记档日期为 2026-11-07。两个原始响应各含 5,001 行，包括可能尚未结束的棒；仅请求开始前已结束的分钟进入事实，`known` 使用实际收到时间，不倒填历史闭盘时点。

完整来源及核对文件：

- `capture/capture.json`：原请求、开始/接收时钟、源端点及原 HTTP 文件 SHA。
- `capture/candles-0.json`、`candles-1.json`：XYZ100/SP500 的原始 HTTP 响应字节，不是转写或构造 OHLC。
- `verification_geometry/verification.json`：最终 v3 分层随机核对、七十四个逐项值、原始行及完整父闭包。
- `verification_geometry/frozen_brief.json`、`compact_view.json`、`tool_audit.json`：同一冻结事实、紧凑视图与四次真实本地只读工具调用；没有调用 LLM。

固定 seed=20261107，不按收益选择。每标的在 5m、15m、1h、纽约 4h、Globex 日层各随机取一棒，逐项核对 OHLC/成交量，合计五十项。另每标的在 15m 的三棒缺口与 k=2 已确认局部摆动中各随机取一份，核对 low/high/midpoint/formed/confirmed/known，增加二十四项。原响应数字独立做首开/最高/最低/末收/成交量求和，以及缺口边界和摆动左右关系；不调用生产聚合/几何函数来生成“正确答案”。源闭包保留至原始分钟的文件、行号、ID、接收时间和 SHA。

最终结果 **74/74，无缺失**。采集只请求两次公共 candleSnapshot；无账户、凭据、预算库、模型、委托或部署访问。输入数据不足时工具会明确未完成，不补零、不插值、不换抽样补样本。官方公共端点：[Hyperliquid info API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint)；这些数据不证明场所价格质量或长期交易优势。

实现为 [audit_playbook_numeric.py](../../tools/audit_playbook_numeric.py)。四项必要直接检查通过，5.44 秒：原响应 SHA 篡改拒绝、聚合数值即使有自洽新快照 SHA 仍被拒绝、候选中点即使重算 SHA 仍被拒绝，以及七十四项齐全/输出不可覆盖。Ruff 与格式通过。构造检查明确标记 engineering，不冒充上面的真实公开观察。

本轮 `verification/` 是早期固定末棒的五十项检查，`verification_random/` 是增加固定种子的五十项检查。两份保留原报告及原源码摘要，不覆盖为最终几何范围；当前最终证据只看 `verification_geometry/`。没有为了检查而改变生产聚合、候选或交易逻辑。

这证明所抽样的数字、时点、原始源和实际工具交付；不证明全部候选、LLM 理解或收益。真实 CME 的二十日地图/性能与完整周、三份 AF10 教学转译、全 DSL 随机状态覆盖及端到端/双后端仍单独验收。旧 token 指标已由用户授权改为完整信息优先，真实延迟/用量尚不由本工具认证。

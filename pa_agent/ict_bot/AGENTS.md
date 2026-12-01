# ICT 运行模块

修改前读取仓库`ict_bot/AGENTS.md`、`ict_bot/IMPLEMENTATION_PLAN.md`、`ict_bot/DOCUMENTATION.md`和本目录README；再按范围读`ict_bot/application/`当前契约。ICT＋软件工程审阅替代本对话PA/VPA代审，最多一个subagent。

- 模型入口/预算/预检先读`PLAYBOOK_P0.md`及历史`RESEARCH_BATCH_AND_PREFLIGHT.md`：新调用只走批准的XYZ剧本路线；旧curated真实入口已退休，旧预检不得报可启动，保留原七槽、二十总限、state/runs、首尝试及拒绝处置。`--recover-only`恢复原回执和保护，不冻结新机会或领额度；预检不写状态/调用模型，也不能批准自己。
- 来源/交付必读`CURATED_TRANSPORT.md`、`SUPPORT_SCOPE.md`：固定0.6.1＋父版0.5，新curated默认另加载0.7应用补充版；完整AK及实际AK依赖可直接应用，仅授AK引用。原来源导航不授旧unit/case/claim引用，旧源读取仍保留完整前提/修订/审计。SDK失败页不授引用，失败计额，旧观点原cutoff保留，旧任务不迁移。
- 判断/管理必读`CURATED_DECISION.md`、`MANAGED_SCHEDULING.md`：一个ICT物化器，冻结与当前状态双查；稳定watch离区重臂、生命周期一次通知和有界复查。5m不是每棒调用，管理额度不能开新仓；保护不依赖LLM返回。
- 事实/行情先按路线读取：XYZ新主路径用`PLAYBOOK_P0.md`，已实现中性几何候选、同步配对事实及纽约背景；旧curated用`EXACT_FACTS.md`、`MARKET_DATA_SCOPE.md`，不补装新候选。两边均保留十进制、原始OHLC、confirmed/cutoff/known_at和原来源，代码不命名有效ICT结构；配对专业适用性仍未认证。
- 本地执行先按路线读取：XYZ用`PLAYBOOK_P0.md`的Paper/P2契约，旧curated用`PAPER_ROUTE.md`。原结构价不舍入，拒绝不造pending；旧标准比例毛R不是账户金额，新Paper净额也是明确假设。P2本地接口存在不等于实际账户/订单验收，无Demo/实盘操作权限。
- 指标/安装必读`METRICS_AND_READINESS.md`：原始非负int用量、完整/失败前缀/未知分列，启动失败不是调用；真实采集到Host交付，不加重叠耗时。小样本不报稳定p95，字节压缩和软件通过不证明性能/专业/收益。
- 不修改共享PA/VPA或他人的脏文件；旧来源、Job、首次答案/失败/审计/预算不清除。原旧图像/研究协议仅历史读取和本地验证，新运行无图、无自动图像回退。
- 每步相关验证后清理自己的临时产物；不要在runtime源码改动时并行验证冻结身份。root AGENTS与实际源码/当前契约不能被本摘要替代。

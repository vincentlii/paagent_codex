# 场景与变体矩阵

这些是研究者根据源知识归纳的决策分支，不是16个独立交易模型。

| ID / 场景 | 当前条件 | 判断分支 | 5分钟适用状态 | 来源 |
|---|---|---|---|---|
| ICT-SC-WAIT / 位置或确认尚未齐备 | 到POI或扫极值，但必要背景/时间/确认未完整。 | 说明缺什么和等待什么，不由未来结果补齐。 | requires_validation | AP14-K02、AP14-K04、AF04-K14 |
| ICT-SC-SAME-SHAPE / 同一越界可以反转或延续 | 局部同样越前高/低，背景与后续交付不同。 | 比较竞争解释，不能由单一形状固定方向。 | requires_validation | AP02-K05、AP02-K06 |
| ICT-SC-NO-RESWEEP / 已有反转后的新周期不必重扫 | 已有SMR且大目标未达，新周期回撤维持支撑/阻力。 | 判断延续依据是否保持，避免强求再次扫极值。 | requires_validation | AP05-K15、AP05-K16、AP05-K17 |
| ICT-SC-EARLY-CSD / 早期变化与重要摆动确认 | 先越较近失衡但关键摆动尚未确认。 | 解释警告与更充分确认的差异，不把任意高低突破叫CSD。 | requires_validation | AP04-K03、AP04-K04、AP04-K05、AP04-K06 |
| ICT-SC-LATE-ENTRY / 确认更晚但目标空间不足 | 后续出现回撤机会，但已经接近B。 | 结构失效和剩余空间共同判断，允许放弃。 | requires_validation | AF12-K03、AF12-K04、AP10-K17、AP10-K18 |
| ICT-SC-AT-B / 到达B后的延续、反转与盘整 | 原目标已到。 | 先中立，新的计划重新建立依据，不自动反手。 | requires_validation | AP01-K12、AP15-K09、AP14-K08 |
| ICT-SC-PAIR-MISSING / 必要SMT配对无法验证 | 相关市场、日期、尺度或数据不同步。 | 保持不足；US100/US500不自动继承NQ/ES身份与有效性。 | requires_validation | AP14-K11、AP08-K03、AP08-K06 |
| ICT-SC-HTF-CONFLICT / 大背景与局部逆向并存 | 局部反向结构与更大背景不同。 | 分别说明交易尺度和较近目标；未闭合的逆势边界不放行。 | requires_validation | AF12-K05、AP15-K11、AP15-K13 |
| ICT-SC-TIME-CONFLICT / 时间主张仍有源内冲突 | 口述/英文画面与幻灯片窗口不一致。 | 不平均、投票或用第三方指标裁决作者；只限制依赖争议精确时间的推断。 | requires_validation | AP07-K07、AP07-K13、AP14-K10 |
| ICT-SC-MANAGE / 交付持续与主动退出 | 已有持仓，检查原支阻和反向位移。 | 持有、减仓、主动退出与硬止损分开，不能每次影线越界自动退出。 | requires_validation | AF12-K19、AP11-K13、AP11-K14 |
| ICT-SC-REENTRY / 退出后新证据与重新参与 | 先前已退出，后来出现新结构。 | 新任务重查背景、确认和预算，不把两笔拼成从未退出。 | requires_validation | AF07-K05、AF05-K27 |
| ICT-SC-RISK / 权益、回撤及风险分母 | 账户阶段/分母/回撤或风险序列发生变化。 | 先核基数与阶段，源内冲突不通过漂亮曲线关闭。 | requires_validation | AP12-K03、AP12-K05、AP12-K06、AP14-K16 |
| ICT-SC-ENVIRONMENT / 高影响事件和不清晰交付 | 事件背景或目标耗尽使路径反复。 | 判断是否值得参与，不因末端大行情强迫事前入场。 | requires_validation | AF06-K08、AF06-K09、AF11-K07 |
| ICT-SC-SUBMINUTE / 依赖15秒执行/管理的变体 | 原教学参与依赖当前5分钟判断无法观察的细节。 | 知识保留，当前频率不支持；不能改写成五分钟阈值。 | unsupported | AF09-K13、AP09-K17 |
| ICT-SC-OUTSIDE-SESSION / 日盘外与波段管理 | 计划需要盘外主观管理或未定义隔夜政策。 | 标明当前覆盖不足，不能自行添加16:00强平或假定可隔夜。 | unsupported | AF15-K15、AF15-K16、AF15-K17 |
| ICT-SC-OPERATOR / 人的心理纪律与机器运行约束 | 教学涉及焦虑、FOMO或人的执行纪律。 | 保留人的语境；机器的预算、审计和停止条件另作工程设计。 | requires_validation | AP14-K17、AF07-K10、AF07-K11 |

# 当前知识与模型支持契约

本页维护知识用途与模型/场景/管理支持契约；当前curated v2已绑定这些固定资料。工程接入不等目标模型已通过前向或获得交易许可。

## 唯一入口

`support_scope.json`由`build_support.py`从固定0.6.1、应用验收包及原目录编译；`pa_agent.ict_bot.support.SupportScope`按固定SHA读取同份字节并冻结。使用相对项目根路径：

```text
python -B -m ict_bot.application.build_support --output ict_bot/application/support_scope.json
python -B -m pa_agent.ict_bot.support --scope ict_bot/application/support_scope.json --group scenarios --id ICT-SC-WAIT
```

运行安装包只需显式传入支持文件；不导入仓库编译器。当前新curated任务已绑定该身份及0.6.1；旧observe、旧任务和历史记录不改。生成的人类导航见[统一目录](MODEL_CATALOG.md)，不能代替完整知识读取。

## 状态与读取语义

- `units/cases/claims/conditions/concepts`分别保留661/178/62/13/20条记录的用途、当前字段身份、来源关系或边界。案例的人的过程、假设资金与缺证用途保留，不能将173个非缺证案例统称完整交易经验。
- `models/scenarios/management`为2/16/7项的当前应用关系。家族通过`linked_scenario_ids/linked_management_ids`连到已审分支；`discovery_condition_ids`只是UK发现并集，不是每笔必读或必过条件。原目录定义保留在`source_definition`，旧视觉门槛及16/162状态按每次读取同行的`legacy_status_policy`解释。
- 教学用途、`runtime_binding`及`current_action_support`分别表达。固定文件仍记录编译时的`pending_new_frozen_job_protocol`等状态。当前代码接入按新协议和原Job判断；不重写固定字段、不据本地接入宣布运行晋级或外部执行授权。
- 每次`read`只给精确对象及`source_navigation_requests`；它们不是已读知识回执。仍须读取当前完整知识、递归前提、反例、修订及审计。概念导航不等于概念正文已经读完；claim限制记录也不替代其原始教学。
- 责任profile和数据需求只作发现，不能从topic命中生成交易Gate，也不能因一个无关未决封禁整个家族。所选论点依赖未知时，限制该项推断并保留具体缺口。

## 明确支持边界

盘外和15秒分支保留知识，当前执行不支持；已有保护继续。ADD没有管理命令，仍不支持。REENTRY是原计划终态后的独立新计划，须完整重新判断，不映射持仓管理命令。当前仅有本地`hold/cancel/exit/reduce/amend_stop`契约；这些本地契约已接新研究链，但不代表目标模型已正确使用、真实成交或交易所执行已验收。

5例仅证据边界、62项未决与全部178例缺原始可验证OHLC/cutoff的限制不升级。两项ED当前字段与原稿审计并存。未来新证据及新版本必须重新编译、核对身份；模型不能指定任意hash来扩大范围。

0.7应用补充版独立于上述固定支持快照。17AK、62应用处置、5独立例和25个家族/场景/管理关联已接新curated读取；这些关联仅导航，不修改原catalog/support JSON或执行资格。源状态仍未决，不代表应用层继续空缺；应用处置说明已知机制如何用于当前论点、具体依赖和禁推。完整应用单元及AK依赖可直接使用，原词/日期/成交未知不能借此补成真值。

完整知识及引用见[交付契约](CURATED_TRANSPORT.md)，当前任务状态和后续顺序见[总计划](../IMPLEMENTATION_PLAN.md)。本文件不重复教材或充当可变知识源。

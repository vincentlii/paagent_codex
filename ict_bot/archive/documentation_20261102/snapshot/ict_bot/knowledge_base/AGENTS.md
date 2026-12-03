# Zeussy ICT 底层知识库制作规则

- 2026-10-31逐单元应用审阅见`work/application_acceptance_20261031/README.md`、`professional_assessment.json`及`APPLICATION_NOTES.md`。该目录绑定0.6.1及当前教学字段hash，全部661/13UK/20概念已实际复读；来源忠实、可解释使用与真实市场有效性分别评价。应用导航/能力状态不是作者新规则，当前部分功能未实现，不能把全条知识直接编成信号。UK12/C17旧状态文字按本轮应用说明限范围理解，父版与原音/图像未回写。后续接入以完整当前前提、反证与审计为准，13题首答不进入行情输入或训练标签。

- 2026-10-30最新本地研究版为`releases/0.6.1-curated-teaching-research`，先读其README及`work/knowledge_system_20261030/edition_validation.json`。用`tools/curated_edition.py`对应Schema校验/读取；当前正文是`current_reading_units`，`effective_units`保留0.5父版审计。新166候选与旧经验覆盖178例，5份仅界定缺口；62项未关闭。补充上下文可非空，不能由原case的knowledge_ids为空推断整个候选闭包为空。概念ID只作发现，未读正文/递归前提不授已读状态。0.6.1本地研究发行不自动改变运行器0.5默认或交易权限。

- 2026-10-30用户要求先完善全部知识，再推进运行改造。先读`work/knowledge_system_20261030/README.md`、`TRADE_REASONING.md`及`completion_audit.json`。全661单元主题索引、178案例关系和62主张影响索引是离线编辑辅助，不算新经验/补证，不自动进入runtime；20概念的递归前提必须同行。编译器输出使用新目录并校验，不改历史发行。新增候选的补充上下文及全部前提必须实际交付，不能只列ID；当读包版本变化时以当前源码和新包验证，旧包不覆盖。
- 统一内容继续读同工作目录的`UNIFIED_CONDITIONS.md`、`SCENARIO_USE.md`和`UNRESOLVED_USE.md`，不得用短综合替代完整来源。无`knowledge_ids`的案例仍须带本课已有时间/空隙/身份审计；只给已有审计，不补旁白或交易规则。证据边界候选与条件经验分开统计，不能用处理条数掩盖缺失原音/正文。

- 先读本目录 `README.md`、`../KNOWLEDGE_PLAN.md` 第6.1节及当前发行版的README、质量/覆盖与缺口说明。本目录继承上层 AGENTS，内容保持项目中立。
- 0.5父版入口是`releases/0.5.0-experience-and-claim-boundaries/README.md`；先读其`APPLICATION.md`、`QUALITY.md`、`experience/EXPERIENCES.md`、`ambiguity/CLAIM_BOUNDARIES.md`及`work/experience_refinement_20261028/verification.md`。0.4完整原字节在source_snapshot。父版14经验对应16来源案例、162尚未精炼的统计不回写；新加工以0.6.1及本轮清单为准。62未决（28原话/19部分/15冲突）拆为已知/未知范围，禁止状态清零虚报。
- `work/` 是来源核查和审校记录，不是已批准教材。官方视频的标题、时长、字幕轨道存在不等于已读正文。任何正文状态升级须有实际文件与审校记录。
- 用户负责 YouTube 字幕导出；未经用户新要求，不继续请求字幕接口、不操作其导出插件、不登录、不开通服务。字幕收到后先验证视频身份和时间轴，再提炼内容。
- `incoming_subtitles/` 收取未经修改的用户导出。保留原名和原始 SHA-256；修订另存，不能覆盖原始转录。字幕、译文和摘要要分别标明。
- 每个知识主张必须有精确来源定位、版本、适用范围、未知和审校状态。作者主张不能当市场机制证明；专业歧义不得通过代码或通用 ICT 常识补齐。
- `releases/` 使用稳定 ID 和独立版本。发布后不原地改写历史发行；修正以新版本、变更记录和 supersedes 关系处理。
- 源文件、原文缓存、图片和全文字幕不默认随 ZIP 分发；发行包按 manifest 白名单生成，保留真实来源和校验信息。不能把 `work/` 整包当知识成品。
- 每次发行运行该Schema对应的校验器，重新计算覆盖与条数，解包重读ZIP：旧公开文字版用`tools/validate.py`，第一集样板用其`lesson_tool.py validate`，15集/30集版均用各自发行内的`course_tool.py validate`，不可跨Schema替用；三层版用自身`library_tool.py validate`。结构检查不证明语义正确；核心教学/应用缺口未闭合时，分别保持`decision_ready`或`runtime_ready=false`。
- 本知识库不增加 bot 权限、不写交易规则或程序 Gate，不调用交易模型、不部署、不下单；PA 运行配置和既有脏文件保持不变。

- 新版读取必须携带完整概念/源前提、相关歧义和阅读修订，保留原条件/误用/限制；profile不是已验收的生产最小知识集。新元数据不可升级为正文，已失效域名不可继续归作者；新增分支先独立来源核验与应用评价。

- 模型默认阅读`effective_units`，应用已确认的body/title/limits修订；`full_units`/`source_limits`为完整原始审计记录，不能让过期误词优先。新包`release_id`与`source_library_release_id`分开，实际文件使用当前包根的`library_path`等字段。
- 经验卡/构造反例不当历史交易或因果回放；scenario输入不得带源未来图/答案。首次试读原答/缺失保留，教学试读不等于目标生产模型/视觉/收益验收。后续来源补证和案例加工状态均按实际更新。

- 普通知识研究优先使用`experience_tool.py model-read`：完整effective知识/概念/经验/审计字段与read视图一致，只去掉重复原稿与重复修订正文；原稿/修订可按hash用read回查。不得把这一确定性去重称为真实模型非劣或Token/延迟优化证据。evaluation/review中的首次答案与评分不进入普通知识检索或scenario题面。

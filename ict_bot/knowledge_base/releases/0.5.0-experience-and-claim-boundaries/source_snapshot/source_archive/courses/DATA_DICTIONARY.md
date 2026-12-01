# 存储层和读取语义

本版以项目定义的领域模块和概念为主组织，按课保存来源。Markdown正文与JSONL来自同一受控内容，不另建数据库平台或运行交易扫描器。

| 文件 | 职责 |
|---|---|
| `modules.json`、`modules/MNN.md` | 项目定义的领域结构及可独立阅读正文 |
| `concepts.jsonl` | 跨来源综合：解释、前提、误用、限制、来源区别及支持主张ID |
| `KNOWLEDGE_SYSTEM.md` | 主体系与来源档案导航 |
| `knowledge.jsonl` | AF/AP完整忠实源主张、条件、范围、引用及阅读依赖 |
| `sources/AFNN.md`、`sources/APNN.md` | 按原课过程的档案、完整单元、案例与未决；不是主知识结构 |
| `lessons.jsonl`、`sources.jsonl` | 系列/载体/原文身份、hash、时长及真正审校范围 |
| `sections.jsonl` | 每课全部cue顺序覆盖一次的教学段落及原文 |
| `evidence/` | 原SRT副本、原cue索引、证据帧与审校记录 |
| `frames.jsonl` | 图像原PTS、hash、来源与实际视觉检查声明 |
| `cases.jsonl` | 过程、对象、反证、限制及同一行情重标关系 |
| `corrections.jsonl`、`subtitle_gaps.json` | 校正/未决、时间歧义与较长字幕间隙 |
| `relations.jsonl`、`topic_index.json` | 来源主张之间的前提、补充、约束、区别及冲突；主题交叉索引 |
| `reading_routes.json` | 研究阅读路线，非已验收的生产最小必读清单 |
| `evaluation_questions.jsonl` | 尚未对真实模型评分的评审题 |
| `coverage.json`、`build_provenance.json`、`manifest.json` | 实际覆盖、制作输入与历史来源版本、成员白名单及完整性 |
| `course_tool.py` | 本地validate/map/read，不调用LLM、行情、交易或网络 |

## 身份

`lesson_id`是`AF01`或`AP01`等完整系列身份；`episode=1`只有在系列内才有意义，不能据集号互相覆盖。来源单元ID保留不改义，`edition`为本集成版，`origin_edition`与`prior_integration_edition`保留来历。概念ID为`ICT-CNN`，模块为`MNN`，不冒充原作者章节。

`concept.basis=researcher_source_synthesis`明确研究者综合；`knowledge_ids`指向完整支持主张，`source_distinctions`保存范围/版本差异。概念`requires`是概念阅读前提；源主张`requires`是完整读取前提，两者都不是市场入场条件。跨课requires关系与源主张读取依赖必须一致，不能只画关联而漏交正文。

人工纠错的`cues=[首,尾]`通常定位讨论区间；自动时间检查的X90/X91明确使用`cue_locator_kind=explicit_cue_indices`，列表逐项指向实际受影响cue，不以首尾冒充全部问题位置。时间损坏、分数位歧义与教学术语未决不是同一类型，不能按纠错总数推断译文错误率。

## 读取

`map`返回导航；`read --concept`/`--module`返回完整概念及明确前提、完整支持主张和源主张依赖。`--unit`支持精准来源回查，`--case`返回完整案例并补其所引知识。关联案例索引不等于案例已读，图像路径不等于模型已看图。所有未决记录随研究读取保留，因此当前JSON仍可能较大；尚未做交付压缩质量非劣评价。

视频时间、市场事件、截图发布时间和最早可知时间分开。用户的原SRT与原视频不改，关键数字的释义须回到具体cue/帧；不能根据像素或未来走势补真实合约字段、入场价和收益。历史版本本身不被新概念整合回写。

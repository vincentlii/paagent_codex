# 冻结核心知识的中英文发现

2026-11-01。30组已审导航词绑定0.6.1的完整概念hash；源词表为`discovery_terms.json`，专业说明见`../work/pre_forward_20261101/DISCOVERY_TERMS_REVIEW.md`。这是发现层，不是新的教材或ICT信号分类器。

`pa_agent.ict_bot.discovery.build_index`仅使用已验证的冻结知识state及固定词表字节。索引覆盖当前单元字段（含两ED）、原案例、新候选、旧经验正文/反例/限制、20概念和13UK。旧过期字段不覆盖当前字段；来源定位元数据不冒充条件正文。

Host只有在新`freeze_curated_job`显式传入`discovery_terms_bytes`时启用`reviewed_bilingual_lexical_v1`，词表和重建后的索引身份随任务冻结。未传入的默认仍为原字面标题模式。索引重开不读源文件、不访问其他作者或研究分支。

查询仅限`zeussy_core_0.6.1`，支持NFKC/casefold、ASCII词边界、当前语义字段的词项匹配及单跳导航关联。CSD/MSS/SMR不经共享概念传递合并，CB/RECB等未决缩写不自动展开。词组可包含相关但不同义的词；每个匹配理由携带导航组ID及非定义等价说明，不把排序当行情质量。

结果只给kind、精确ID、标题和有界匹配理由，明确`knowledge_content_loaded=false`；可通过offset遍历全部匹配。空结果不扩大来源。模型仍须用完整知识读取工具取得前提、反例、修订与审计；索引命中不授引用，也不选择市场模型。

本阶段11项直接相关检查通过，含身份/范围/修订、结果分页、旧经验反例和5gap候选语义发现、新任务绑定及不授引用。没有交易模型调用，未认证真实问题的召回率、性能或交易效果。

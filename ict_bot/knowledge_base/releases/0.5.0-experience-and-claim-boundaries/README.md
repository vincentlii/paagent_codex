# 当前阅读稿、歧义边界与教学经验

版本0.5.0-experience-and-claim-boundaries，2026-10-28。研究知识交付，不是机器人运行发布。

- [条件经验与反例](experience/EXPERIENCES.md)：背景、关系、顺序、条件、反证和局限；原图按需回查。
- [未决主张边界](ambiguity/CLAIM_BOUNDARIES.md)：62项按已知/未知/受影响知识/具体证据需求拆开，不以改状态制造解决。
- [全部案例加工状态](experience/CASE_COVERAGE.md)：178案例逐项区分已加工教学例与仍为来源档案。
- [机器人读取说明](APPLICATION.md)、[质量边界](QUALITY.md)、[完整父版](source_snapshot/README.md)。

## 使用

```text
python experience_tool.py validate
python experience_tool.py map
python experience_tool.py model-read --profile planning
python experience_tool.py read --experience EXP04
python experience_tool.py read --unit AP11-K13
python experience_tool.py scenario --scenario S04
```

model-read以effective_units提供已合成修订的当前完整正文/标题/限制，保留完整前提、经验、歧义和源hash；重复原稿与重复修订正文按需用read审计视图回查，source_limits仍保留；当前观点必须同时服从claim_boundaries中已知/未知范围。完整概念、来源前提、修订证据不省略。

经验按已审核的任务清单直接递送，不要求遍历图片。要核图才取具体case/frame；图片元数据不证明已看图。经验关系用于解释新行情，不匹配K线外观就下单，不把教例数当胜率样本。

情境为研究者编写的无未来教学题，不是真实历史回放。scenario命令只交给定事实/问题，排除源图片、原案例后续路径和评分答案。实际独立试读及局限以本轮验收报告为准；不能推定目标生产模型或真实行情已通过。

## 本轮实际范围

14条条件经验对应16个原教学案例；其余162例标明尚未精炼，不冒称已形成全部经验。62项未决已拆成具体已知/未知与证据需求，仍为28原话不足、19部分补证、15源内冲突；本轮新增关闭0项。

两名独立Agent首次开卷试读14道构造题，按预设28检查点主审确认27项明确覆盖、1项表达未完整。首次回答未重跑洗掉；随后仅补明歧义处理说明，尚未重新试读证明改善。结果及限制见[试读记录](evaluation/review/teaching_review.md)。它不是目标生产模型或视觉/收益验收。

# 应用目录本地验收

日期：2026-10-28。范围：本目录新文件与`tests/unit/test_ict_model_catalog.py`；未修改历史知识发行版、PA代码或运行配置。

## 已完成

- 2个候选模型家族、16个场景分支、7项管理意图均有真实unit/case引用；作者教学与项目综合身份分开。
- 178案例逐项登记源文本主题、家族相关性、源记录hash、原限制及后续加工优先级。48例先处理相交未决，5例为字幕空档关键证据缺口，5例优先管理精炼，12例已有卡复核，108例待序列经验加工；合计178。
- 62项未决保留原状态、已知/未知、禁止推断、所需证据，并关联具体案例和模型依赖。
- 两模型直接/共同阅读依赖各相交27项未决；其余未决仍逐项保留，没有为了凑模型闭合而纳入或消除。
- README、模型卡、矩阵、管理说明、案例表和主张表与catalog同源生成。
- 源发行manifest及实际读取的knowledge/cases/concepts/claim boundaries/prior coverage成员校验通过。

## 验证证据

先新增9个测试并执行，因loader尚不存在全部失败；实现后9项通过。再加入主张范围、依赖关系和原案例限制篡改3项测试，实际观察到未拒绝的失败；补齐验证后12项通过。

最终命令：

```text
.venv/Scripts/python.exe -B -m pytest tests/unit/test_ict_model_catalog.py -q
.venv/Scripts/python.exe -B -m ruff check --no-cache ict_bot/application/build_catalog.py ict_bot/application/loader.py tests/unit/test_ict_model_catalog.py
python -B -X utf8 ict_bot/application/loader.py validate
```

上述12项是中间结果；后续增加完整源案例覆盖、未决依赖与精确状态保护后，最终目录测试15项通过。静态检查通过；目录valid=true。源码中文教材字符串保留中文标点，仅`build_catalog.py`明确豁免RUF001，未放宽其他文件或规则。完整运行基础的后续证据另见 `../work/implementation_20261028/PROGRESS.md`。

## 未完成与证据限制

- 新增原音检查0、新增连续画面精炼0、未决关闭0。旧16案例已有经验卡/162未精炼状态保持，不把源文本归属冒充视频教学沉淀全部完成。
- 62项中关键依赖仍需定向取证；没有将无法确认部分改成机器人规则。
- 本目录未读取当前行情、调用真实Codex模型、测试视觉传递、实施模拟交易或下单。
- US100/US500 SMT适用性、5分钟节奏是否足以参与、完整知识读取性能与模型理解均未验收。
- 全部runtime_ready=false、trade_authorization=false。15项目录软件测试不是语义正确率、真实模型准确率或盈利证据。

PA/VPA边界审查：本目录不进入原PA主链、唯一Router或VPA角色；量化/软件侧只处理出处、集合、hash、依赖和状态，不以程序判定行情模型。此检查不替代独立专业语义审校。

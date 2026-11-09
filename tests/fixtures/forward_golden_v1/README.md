# 固定假Provider的完整record金标准

捕获起点为ea26335，随后完成legacy模块移位；这是当前行为的可重复重构基线，不是旧教材与新教材收益对照。六个分支包含原PA、显式VPA off、Shadow、联合、合法Gate停止与VPA失败。

`tests/fixtures/forward_golden.py`固定输入、Provider响应和外部时钟/UUID。代码身份声明固定为明确的a/b占位，避免纯源码位置变化混入行为比较；实际Router、validator、Schema摘要、完整知识、价格、引用、Prompt和record所有市场/执行字段均真实运行，比较后不删字段。估算token固定使用已有离线char/4估算器，防止网络下载或本地tokenizer缓存影响回归；不是实际Provider token测量。

JSON使用明确canonical序列化后gzip压缩（mtime=0），解压即完整可读record、调用顺序和保存分支。测试逐字节比较完整解压内容；关键市场字段、分支改变会失败。gzip用于保存完整知识原文，不是摘要。

验证命令：`python -m pytest tests/unit/test_forward_golden_records.py`或`python tools/capture_forward_golden.py`。不自动接受新输出；只有明确审阅行为变化时才用`--write`重新捕获并检查差异。该工具、fixture及输入一并进入源码版本，不再依赖被删除的一次性比较脚本。真实耗时、缓存命中率和收益仍须另行观察。

2026-11-10简化v1的F1a已清理教材中的重复产品硬约束和无角色范围的量能禁令。重新捕获前对六类完整record逐叶审阅，差异仅消息原文、请求摘要及对应输入字节/token估计，其余字段和调用/保存分支不变。[差异回执](../../../docs/quality/evidence/pa_vpa_v1_f1_golden_delta.json)保存修改前后的完整内容摘要与全部差异路径，阶段核对见[实施账本](../../../docs/quality/pa_vpa_v1_implementation.md)。

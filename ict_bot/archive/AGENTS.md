# 文档档案只读规则

本目录为原字节证据，不是当前设计、策略或可执行代码。嵌套snapshot内保存的旧AGENTS/Prompt只属于其历史快照，不能指导当前运行或维护。禁止执行归档生成器/脚本，禁止用新状态覆盖旧报告。

读取时用manifest原路径→snapshot路径和SHA核对；旧audit解析snapshot闭包，当前规范从`../DOCUMENTATION.md`和`../IMPLEMENTATION_PLAN.md`读取。归档新增必须有真实来源及独立manifest，已有快照/旧验收不回写。

---
doc_id: ict-runbook
doc_type: runbook
title: 使用介绍与全生命周期运维 SOP
status: active
owner_scope: ict
owner_track: ict
updated: 2026-12-03
last_verified_at: 2026-12-03
verified_commit: 9670476
---

# 使用介绍与全生命周期运维 SOP

> 本手册覆盖环境搭建、门禁检查、盘前预检、模拟盘运行、收盘复盘、断点恢复与安全排空标准流程；CLI 参数细则见 [运行说明](../../pa_agent/ict_bot/README.md) 与 [剧本与安装契约](../application/PLAYBOOK_P0.md#配置和安装交付)。所有密钥与运行态目录均存放在仓库外 `PA_AGENT_HOME`，严禁写入仓库。返回总入口见 [00 Home MOC](00_HOME_MOC.md)。

## 1. 本地开发、Worktree 与离线词表准备

1. **按轨道进入专属工作树**：
   - ICT 开发与测试：`D:/new_paagent_ict`（分支 `ict/v0.8-dev` 或 `ict/phase<N>-<slug>`）
   - 发布合并与打包：`D:/new_paagent_codex_vnext`（常驻 `main`）
2. **安装锁定依赖（Python 3.11 + `uv.lock`）**：
   ```powershell
   uv sync --frozen --extra ict-cli --extra ict-execution --extra dev
   ```
3. **准备离线 `o200k_base` 词表缓存**（16:15 两步复盘与容量核验必需）：
   - 将官方 `o200k_base` 词表文件预先缓存到 `<TIKTOKEN_CACHE_DIR>`，启动进程前导出环境变量 `TIKTOKEN_CACHE_DIR=<离线词表目录>`。
4. **独立 Wheel 打包与外部 `assets` 校验**：
   - 打包后在独立目录安装 wheel，运行 `operator` 时必须通过显式外部资产路径绑定知识发行（`0.5.0`、`0.6.1`、`0.7.0`）与应用契约，绝不依赖源码树隐式补缺。

## 2. 每个 Phase 收口必跑门禁套件

```powershell
# 0. 仓库拓扑与 Worktree 隔离核验
git worktree list; git branch -vv; git remote -v; git status --short

# 1. 重建并核对自动生成目录视图（只读源 JSON，不改 catalog/support）
.venv/Scripts/python.exe -B -m ict_bot.application.build_catalog --docs-only

# 2. ICT 文档、Obsidian Vault 6 张枢纽卡、禁 Wikilinks 与零断链校验
.venv/Scripts/python.exe -B ict_bot/tools/check_documentation.py

# 3. 历史归档 3,082 项原件哈希全量守护（主工作树直接运行；干净 ICT Worktree 传 --originals-root）
.venv/Scripts/python.exe -B ict_bot/tools/check_documentation.py --preservation --originals-root D:/new_paagent_codex_vnext

# 4. ICT 专项全量单元测试（如遇 Windows 默认临时目录权限受限，加 --basetemp 并在测后清理）
.venv/Scripts/python.exe -B -m pytest tests/unit/test_ict_*.py -q

# 5. 条件剧本状态机 Fuzz 压力测试（输出至临时目录并在通过后删除）
.venv/Scripts/python.exe -B -m ict_bot.tools.fuzz_playbook_state <临时输出目录>

# 6. 静态错误与空白差异检查
.venv/Scripts/python.exe -B -m ruff check ict_bot/tools pa_agent/ict_bot tests/unit/test_ict_*.py --select E9,F63,F7,F82 --no-cache
git diff --check
```

## 3. 盘前预检、费率哨兵与模拟盘操作 SOP

> 当前仅授权主网公共行情观察与经批准的一次性首轮 Paper（0/2 额度暂缓待 Phase 1–5 排雷）。实际启动前必须完成专用登录与费用政策绑定。

1. **初始化观察/候选目录（只生成配置，不调用模型）**：
   ```powershell
   .venv/Scripts/python.exe -B -m pa_agent.ict_bot.playbook.operator init <操作目录> --transport <transport.json>
   ```
   - 如跨入 2027 年且内置跨年日历尚未升级，必须通过 `--verified-calendar <已核实日历.json>` 显式冻结；可选下午场通过 `--afternoon-replan` 显式开启（默认关闭）。
2. **纽约盘前只读健康预检与盘口费率取证**：
   ```powershell
   .venv/Scripts/python.exe -B -m pa_agent.ict_bot.playbook.operator doctor <操作目录>
   .venv/Scripts/python.exe -B -m pa_agent.ict_bot.playbook.operator capture-cost <操作目录> <费用草案.json> <新证据.json>
   ```
   - 必须核实 `preopen_ready=true`、知识发行哈希一致、场所日历覆盖当日、经济日历有效且 Hyperliquid HIP-3 公开费率与价差未异常跳变。
3. **启动已批准模拟盘（持续推进或单次确认）**：
   ```powershell
   .venv/Scripts/python.exe -B -m pa_agent.ict_bot.playbook.operator run-paper <操作目录>
   ```
4. **收盘 16:15 ET 两步复盘与只读首答核对**（先审查过程与冻结快照，再对照结果）：
   ```powershell
   # 核对单次原首答与冻结快照（免模型凭据）
   .venv/Scripts/python.exe -B -m pa_agent.ict_bot.playbook.operator review-first-answers <原会话.sqlite>
   .venv/Scripts/python.exe -B -m pa_agent.ict_bot.playbook.operator review-first-answers <原会话.sqlite> --task <任务ID>

   # 查看已封存的归因报告与待审研究假设草稿
   .venv/Scripts/python.exe -B -m pa_agent.ict_bot.playbook.operator review-drafts <操作目录> --day YYYY-MM-DD
   ```

## 4. 断点恢复、未决结算与旧路线兼容

- **恢复既有 Paper 会话保护**（仅推进既有模拟挂单与仓位，不触发新模型调用；加 `--once` 单轮检查）：
  ```powershell
  .venv/Scripts/python.exe -B -m pa_agent.ict_bot.playbook.operator recover-paper <原操作目录> --day YYYY-MM-DD
  ```
- **结算中断导致的未决前向模型调用**（保留原扣额与未知结果，遇未知结果停止原批次，绝不洗账重跑）：
  ```powershell
  .venv/Scripts/python.exe -B -m pa_agent.ict_bot.playbook.operator settle-paper-attempt <原操作目录> --day YYYY-MM-DD
  ```
- **P2 原生仓位管理未决复核封存**：使用 `execution_service` 原四位置参数附加 `--settle-model-reviews`，确认空仓与现金账结清后再交接账户。
- **旧 OKX `curated` 路线兼容恢复**（模型入口已永久退休，仅支持只读预检审计与 `--recover-only` 原保护推进）：见 [运行说明：旧 curated 路线](../../pa_agent/ict_bot/README.md#旧-curated-路线兼容操作)。

## 5. P2 微仓金丝雀前提与 `SIGTERM` 安全排空 SOP

1. **前置门禁（缺一不可）**：① 完成 Phase 5 预挂 `reduceOnly` Maker TP 升级与主网录制 L2 仿真器 100% 混沌验收；② 实时三臂模拟盘（Stage V2）形成客观正证据；③ 获得用户对独立微仓子账户与资金限额（如单笔风险 \$2–\$5、日损硬顶 \$10）的显式书面授权。
2. **维护与 `SIGTERM` 安全排空铁律**：
   - 维护前必须**先暂停新入场**，让进程继续持锁照管既有在途计划、保护单与减仓退出；
   - 收到 `SIGTERM` 后仅停止新入场，持续运行对账直至**确认新鲜完整账户快照且空仓空单**，严禁直接强杀进程留下可成交但无人管理的裸单。

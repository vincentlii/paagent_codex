# 首轮 Paper 的 Codex CLI 登录和工具隔离

使用本机实际 Codex CLI `0.171.0-alpha.13.2` 和空专用登录目录验证 `login status` 返回未登录。用临时测试项目的上级配置注册一个不会启动的测试工具，开启生产配置的根目录隔离后，真实 CLI 的工具列表只剩 ICTBot 的 `ict_playbook`。该对照在源码和新安装的 Windows wheel 中结果一致。本次调用的是状态和工具清单命令，没有真实模型、账户请求或订单。[本机 CLI 回执](cli-offline.json) · [安装后回执](scoped-installed-cli-offline.json) · [验证脚本](verify_codex_offline.py)

启动固定使用专用目录的文件凭据。预检只核对文件类型、链接与可执行文件身份，未读取登录凭据内容。显式禁止继承上级项目配置，MCP 继续使用原冻结事实范围。41 项离线回归通过，涵盖真实本地 MCP 子进程和完整上下文交付。首次本地回归受 Windows 进程通信限制，允许本机通信后复跑，另修正一条完整请求额度的旧测试预期。[原反例](confirmed-red.xml) · [中间回归](loopback-regression.xml) · [最终回归](regression-final.xml)

直接构建时检测到当前工作区含一处无关的 PAAgent 执行改动。最终包在临时副本中保留上一已核验包的对应共享文件。逐项比较显示本版唯一业务源码变化为 `cli_transport.py`，未修改工作区里的 PAAgent 文件，锁定依赖和运行资产摘要仍一致。网络登录、真实模型交付以及目标 Linux CLI 版本仍需独立验收。[当前安装包](install-bundle.zip) · [范围核对](packaging-scope.json) · [核验摘要](verification.json) · [更新前文档](document-snapshot.json)

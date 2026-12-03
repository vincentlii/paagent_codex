# PA Agent 与 Zeussy ICT Bot

本仓库包含两条独立的研究和工程路线。共享开发入口见 [双项目开发约定](AGENTS.md)。

| 项目 | 入口 |
| --- | --- |
| PA Agent | [PA 知识库](docs/knowledge/README.md)、[Linux Headless 部署](docs/linux_headless_deployment.md)、[配置说明](config/README.md) |
| Zeussy ICT Bot | [独立项目入口](ict_bot/README.md)、[实施计划](ict_bot/IMPLEMENTATION_PLAN.md)、[架构](ict_bot/ARCHITECTURE.md) |

PA Agent 以 Brooks Price Action 为主框架，由独立 Wyckoff VPA 角色解释量价证据。Host 管理冻结行情、Router、校验、订单数学及记录。Headless 和 Dashboard 提供监控、复盘及受控运行入口。

Zeussy ICT Bot 使用独立的知识、分析角色和本地 Paper 路线。其数据、计划、执行证据及晋级条件见该项目实施计划。

开发环境使用 Python 3.11 和 `uv.lock`。PA 在 `D:/new_paagent_pa` 开发，ICT 在 `D:/new_paagent_ict` 开发，共享治理走 `shared/*`。验收命令见 [质量契约](docs/quality/acceptance.md)。

本项目基于 [PA_Agent](https://github.com/rosemarycox5334-debug/PA_Agent)，采用 [GNU AGPL v3](LICENSE)。

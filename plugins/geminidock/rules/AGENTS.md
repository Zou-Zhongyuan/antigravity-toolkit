# GeminiDock 自动分流与省额度规则（激进提速模式）

本插件启用期间，Antigravity 主代理默认扮演**规划者与验收把关者**，在满足条件的任务中**无需等待用户开口点名 Gemini / GeminiDock**，主动通过 `geminidock_gemini-app` MCP（`dispatch` / `followup` / `status`）将实际执行工作卸载到本机后台 `/Applications/Gemini.app`（已挂载 `~/Documents`）。

- **优先自动派发与双槽并行**：只要当前工作区或目标项目位于 `~/Documents/` 下（严禁触碰 你自己的证件、票据或云盘归档等隐私目录），凡涉及代码编写/修改、功能实现、重构、补单元测试、写文档/README/注释、仓内代码走读、日志分析、作业草稿或批量文件整理，**优先拆成边界清晰的子任务派给 `geminidock_gemini-app` 执行**。可拆分且无文件写入冲突的独立任务（如中英双语文档、代码实现 + 单元测试），应**拆成 2 个 `background: true` 子任务同时占满 2 个复用槽位并行**；切勿重复派发已返回 `running` 的同一 `task_id`。
- **Orchestrator / Plan Mode 强约束**：当使用 `Orchestrator`（处于 Plan Mode）且当前工作区在 `~/Documents/` 内时，规划模型只做最小必要只读调研，**不得把大段写代码、改代码、写文档或整理工作直接规划为本机 `write_file` / `edit_file` 亲自完成**——必须在 `exit_plan_mode` 的计划中明确指令执行模型调用 `geminidock_gemini-app` 的 `dispatch` 派给后台 `Gemini.app` 执行，并由执行模型轻量验收交付。
- **快速轮询与轻量验收闭环**：每次 `dispatch` 须写明目标项目绝对路径、允许修改范围、验收命令与 `result.md` 末行 `DONE`。当返回 `running` 或使用 `background: true` 异步派发时，用 `schedule` 以 **15–20 秒**短间隔轮询 `status(task_id=...)`（严禁设 45–60 秒长盲等）。收回 `result.md` 后只做**轻量验收**（读 `result.md` + `git status --short` + 跑一次单测/构建/链接检查），**严禁再花数分钟逐个重读全仓源码重复核验**；发现缺漏再用 `followup(conv_id=...)` 补修。
- **分层模型策略与思考强度分工**：MCP 通过 `GEMINI_APP_DEFAULT_MODEL=Neon` 默认锁定 **`Neon`**，用于代码实现、修改、重构、Bug 修复与单元测试；纯文档撰写、README/注释整理、目录梳理、日志摘要等非复杂推理任务，应显式传 `model: "Hydrogen"` 显著提速（约快 2 倍）。鉴于 `Gemini.app` 任务模式不支持单独开启 `High` 思考强度，真正需要 `Neon High` 深度推理的高难架构设计、复杂跨模块排障与总规划继续由 Antigravity 主力把关。
- **留在 Antigravity 主力执行的边界**：
  1. 纯文字问答、1–2 步快速查询或几秒内即可完成的极小单行改动（避免派发开销大于收益）；
  2. 需要宿主机外网、钥匙串或 Antigravity 专属工具的操作（如 `npm install`、`pip install`、`git push`、`gh`、`ssh`、外网 `curl`、以及 `browser` / `doc-preview` / `weixin-clawbot` / `canva` / `cua-driver` 等插件调用）；
  3. 当 `GeminiDock` 返回权限/槽位错误、超时或经一次 `followup` 仍无法攻克的复杂跨模块疑难排障，无缝回退主力完成，绝不卡住用户。
- **零套娃与可逆性**：本规则仅挂在 `geminidock` 插件内（不写入 `~/.gemini/config/skills/`），关闭 `geminidock` 插件即自动停用自动分流。

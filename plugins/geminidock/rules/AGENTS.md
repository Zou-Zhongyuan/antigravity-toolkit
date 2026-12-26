# GeminiDock 极速并行分流规则（v1.5.0）

本插件启用时生效，用户明确要求优先。核心目标：**让本机 Gemini.app（周额度充裕）承担默认重活，Antigravity 只做轻薄调度与最终验收，彻底消除定时轮询空转。**

- **默认必派判据（命中任意一条立即派发）**：
  1. 深度阅读/审稿/比对/提取 **≥2 个文件**，或任何 **PDF / DOCX / PPTX / XLSX / >200 行长文件**（禁止把原文件拉入 Antigravity 上下文；交 Gemini.app 消化并回传 ≤80 行结构化摘要）。
  2. 新增任意文件，或修改 **>15 行** 代码/脚本/作业/报告/文档/README。
  3. 任何需**构建-测试-报错修复**迭代的任务（把验收命令写进任务书，让 Gemini.app 会话内自修至全绿）。
  4. 公开网页调研 + 资料整合（Gemini.app 原生内置 `google:search` / `google:browse`）。
  5. 多模块/多章节/多视角任务：**强制并行拆单（Fan-Out First）**，一次拆成 2–10 个无冲突子任务批量派发，多阶段用 `depends_on` 自动串联。
- **零轮询铁律（硬护栏已开启）**：
  - **严禁**用 `schedule` + `status` 轮询 GeminiDock！（`PreToolUse` Hook 会拦截并提示替代命令。）
  - **首选**一键并行/DAG 执行：用 `run_command(WaitMsBeforeAsync=500, NotificationTimeoutSeconds=900)` 直接跑 `gemini-app-run batch --stdin`（支持 `depends_on`、`serial_group`、`{{task.<id>.result_path}}` 跨阶段衔接，完成零 Token 自动唤醒）。
  - 若走 MCP `dispatch_batch` / `dispatch` / `followup`，紧跟一条后台 `run_command` 执行返回的 `wait_cmd`（`gemini-app-run wait ...`）。
- **Plan Mode / 子代理边界**：
  - 规划时把达标重活直接规划为 `gemini-app-run batch` 或 `dispatch_batch` + `wait`。
  - 除非用户显式调用 `/swarm` 或依赖宿主工具，禁止用原生 `swarm` / `invoke_subagent` 替代 GeminiDock。
- **仅留主代理**：纯短问答、1–15 行极小改动、实时跟课/答辩，以及宿主机专属工具/外网/凭据（`browser`、`cua-driver`、`gh`、`git push`、`npm install`、`doc-preview`）；拉回本地的文件仍交 Gemini.app 分析撰写。
- **模型、槽位与安全红线**：
  - 一律 `strongest`（已加 PID/版本/TTL 缓存，零重复切菜单），严禁小参数模型（`Hydrogen`/`氦`/`Flash`/`Lite`/`Mini`/`Nano`）。
  - 批处理默认自动扩池（上限 15 槽）；坏槽用 `gemini-app-run pool-clean` 清理。
  - **严禁**传入整个 `~/Documents/` 根、`.ssh`/`.gnupg`/`.aws`/系统目录或敏感个人归档目录。

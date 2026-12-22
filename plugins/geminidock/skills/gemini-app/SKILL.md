---
name: gemini-app
description: 把独立的代码编写、成组测试、文档整理或仓内调研派给本机 Gemini.app（Task 模式）在后台执行，经 MCP 异步回收结果或在同一对话追问。
---

# 用本机 Gemini App 当子代理（v1.4.0）

优先使用 `geminidock_gemini-app` MCP 工具（`dispatch` / `status` / `followup`）把可离线执行的独立任务派给本机 `/Applications/Gemini.app`（Task 模式，默认零弹窗后台运行，持久化状态目录 `~/.local/state/geminidock/`）。

## 1. 首选方式：`geminidock_gemini-app` MCP

1. **派发新任务（`dispatch`）**
   ```text
   call_mcp_tool(
     ServerName="geminidock_gemini-app",
     ToolName="dispatch",
     Arguments={
       "dir": "~/Documents/Projects/demo",
       "brief_text": "目标、允许修改范围、验收命令、写入 result.md 且末行写 DONE",
       "model": "strongest",
       "background": true,
       "timeout_min": 15
     }
   )
   ```
   - `dir`（必填）：目标项目文件夹绝对路径。
   - `brief_text`（必填）：完整任务书正文。
   - `model`（可选）：默认 `"strongest"`（每次自动枚举当前客户端全部可用模型并切换至最新、最强旗舰档，未来 Google 更新模型自动升级，主动排除 `Hydrogen`/`氦`/`Flash`/`Lite`/`Mini`/`Nano` 等小参数模型）；省略则沿用 `GEMINI_APP_DEFAULT_MODEL`（默认 `strongest`）。
   - `background`（推荐 `true`）：2.5 秒健康检查后立即返回 `task_id` 与 `status: "running"`，避免长等待阻塞；若设为 `false`，同步模式最多等待 `wait_seconds`（默认 **145 秒**，上限 165 秒），超时不杀进程并转为返回 `running`。
   - `timeout_min`（推荐，默认 15）：显式分钟单位总超时（优先于 `timeout`）。
   - 参数报错时再查阅 `~/.gemini/antigravity/mcp/geminidock_gemini-app/*.json`；无效/缺失参数会返回 JSON-RPC `-32602`。

2. **轮询与回收（`status`）**
   ```text
   call_mcp_tool(ServerName="geminidock_gemini-app", ToolName="status", Arguments={"task_id": "<task_id>"})
   ```
   - 用 `schedule` 每 **20–30 秒**（短任务 15–20 秒）轮询一次，收到 `done`/`error`/`exited` 立即停止；切勿重派仍在 `running` 的任务。
   - 返回结构化状态与已生成的 `result.md` 内容；进程异常退出会被 `_pid_alive` 自动标为 `exited`。传 `{"all": true}` 可查看历史任务。

3. **同一对话追问（`followup`）**
   ```text
   call_mcp_tool(
     ServerName="geminidock_gemini-app",
     ToolName="followup",
     Arguments={
       "conv_id": "<conv_id>",
       "dir": "~/Documents/Projects/demo",
       "text": "请补充修复 ...",
       "model": "strongest",
       "background": true,
       "timeout_min": 15
     }
   )
   ```
   - 回收后做**轻量验收**：读 `result.md`、看 diff、跑针对性测试/构建/链接检查。有缺漏先做 1 次 `followup`，仍失败再由主代理接手。

## 2. 文件访问与自动暂存桥

- **`~/Documents/**`**：原生后台直读直写（`folder_mode: "parent"`，零弹窗抢焦点）。
- **挂载范围外目录**：默认开启**自动暂存桥**（`GEMINI_APP_AUTO_STAGE` 默认开启）：安全目录自动复制到 `~/Documents/.geminidock-staging/stage-<task_id>-<pid>/`，在已连接根内后台执行，完成后回写新增/修改文件及 `.gemini-task/<task_id>/result.md` 至原 `dir`；`done` 时自动清理暂存目录，失败时保留便于排查。
- **自动暂存限制与拦截**：单目录上限 **200 MB / 2000 文件**；跳过符号链接及 `.git` / `node_modules` / `__pycache__` / `.venv` / `.gemini-task`；严禁暂存 `/`、`~`、`~/Documents` 根、`.ssh`/`.gnupg`/`.aws`、系统目录及个人隐私归档目录。

## 3. 备选方式：`gemini-app-run` CLI

仅在 MCP 不可用或需要排查环境时使用 CLI（默认状态目录 `~/.local/state/geminidock/`，默认父目录 `~/Documents`）：

```bash
# 环境与权限检查
gemini-app-run check
gemini-app-run resolve-mount --dir ~/Documents/Projects/demo

# 派发与追问（--no-stage 可关闭自动暂存并恢复严格 exit 13）
gemini-app-run --dir ~/Documents/Projects/demo --brief /tmp/brief.md --timeout 15 --model strongest
gemini-app-run --dir ~/Documents/Projects/demo --conv-id <conv_id> --brief /tmp/followup.md

# 查看状态 / 自动切至最新最强模型 / 按需补建复用槽位（理论并发上限 15 槽）
gemini-app-run status --all
gemini-app-run select-strongest
gemini-app-run prepare-pool --dir ~/Documents --count <N>
```

> 关键环境变量：`GEMINI_APP_RUN_STATE_DIR`（默认 `~/.local/state/geminidock`）、`GEMINI_APP_RUN_PARENT_ROOTS`（默认 `~/Documents`）、`GEMINI_APP_DEFAULT_MODEL`（默认 `strongest`，动态探测最新最强旗舰模型）、`GEMINI_APP_RUN_MAX_IDLE_PER_MOUNT`（默认已提升至 `15`，对应理论并发上限 15 槽）、`GEMINI_APP_ALLOW_SMALL_MODEL`（设为 `1` 允许显式使用小参数模型）、`GEMINI_APP_AUTO_STAGE`（设 `0` 关闭暂存）、`GEMINI_APP_STAGING_ROOT`。

## 4. 退出码与稳定性说明

- `0`：成功完成，读 `result.md` 验收（`DONE`）。
- `10`：缺少 macOS 辅助功能权限（到「系统设置 → 隐私与安全性 → 辅助功能」勾选终端与 `gemini-ax-helper`）。
- `11`：检测到**锁屏或息屏**（或目标窗口不可用），解锁亮屏后重试。
- `13`：目录未连接且被自动暂存拦截（命中隐私/系统目录、超限或传了 `--no-stage`），或无可用会话槽位。
- `16` / `17` / `124`：未写完 `DONE` / 等人工确认超时 / 总超时；先读已生成的 `result.md` 判断进度，再用 `conv_id` 追问续跑。

## 5. 不适用场景

- 任务需要外网（`curl`、装包、`git push`）、钥匙串/登录态（`gh`、`ssh`）或宿主机专属工具（`cua-driver`、`browser`、`doc-preview` 等）。
- 纯问答、1–2 行极小改动或实时交互场景。

# GeminiDock 自动分流规则（v1.4.0）

本插件启用时生效，用户明确指定方式时从其要求。本规则将可离线执行的项目工作卸载到闲置的本机 `/Applications/Gemini.app` 额度，节省主代理额度，**无需等待用户点名**，命中判据即可主动派发。

- **自动派发判据（任一命中即派发）**：① 预计新增/重写 **≥2 个文件**；② 独立模块实现、重构或修 Bug；③ 成组测试/脚本；④ 文档、README、报告撰写或批量整理；⑤ 边界清晰的仓内调研/日志分析。
- **Plan Mode / Orchestrator 约束**：计划中须把达标步骤直接写为 `call_mcp_tool("geminidock_gemini-app", "dispatch", ...)`，不得默认规划本机批量 `write_file`/`edit_file` 或多路原生 `swarm`/`invoke_subagent`。
- **与原生子代理边界**：除非用户显式调用 `/swarm`，或依赖宿主机工具、外网、凭据或实时交互，否则优先 `geminidock_gemini-app`，避免消耗主代理额度。
- **MCP 极简签名（免预读 schema）**：
  - `dispatch`: `{"dir":"<abs>","brief_text":"...","model":"strongest","background":true,"timeout_min":15}`
  - `status`: `{"task_id":"..."}` / `followup`: `{"conv_id":"...","dir":"<abs>","text":"...","model":"strongest","background":true}`
  - 仅在参数报错时读 `~/.gemini/antigravity/mcp/geminidock_gemini-app/*.json`。任务书须含绝对路径、允许修改范围、验收命令，以及写入 `result.md` 且末行 `DONE`。
- **模型、轮询与验收**：所有任务（代码、调试、测试、作业、文档、README、报告、调研与摘要）一律使用 `"strongest"`（自动枚举当前客户端全部可用模型并切换至最新、最强旗舰档，未来 Google 更新更高阶模型时自动跟进切换；严禁选用 `Hydrogen`/`氦`/`Flash`/`Lite`/`Mini`/`Nano` 等小参数模型，传入也会被底层自动升级为 `strongest`）。默认 `background:true`，用 `schedule` 每 **20–30s**（短任务 15–20s）查 `status`，`done`/`error` 即停，勿重派 `running`。独立无冲突任务最高可并行 **15 槽**（对应 `gemini-app-run` 设计满载理论上限，单挂载目录空闲复用池上限同步设为 `15`；注意同一项目/同文件不可并发写入）。回收后读 `result.md`、看 diff 并跑针对性检查，不重扫全仓；缺漏先 1 次 `followup`，仍失败再本机接手。
- **并行槽位维护（已授权）**：准备并行派发 `N` 路任务（`1 <= N <= 15`）或遇 `exit 13`「无空闲已挂载会话」/ 槽位因 `failed`、`needs_attention` 被排除导致健康槽位不足时，先执行 `gemini-app-run pool-status` 检查健康槽位；若健康槽位 `< N`（常规保底至少 2 槽，高并发按需补齐至 `N` 槽，理论上限 15 槽），直接执行 `gemini-app-run prepare-pool --dir ~/Documents --count <缺口数>` 补足，验证 `pool-free` 后再继续并行派发。
- **文件访问与自动暂存**：`~/Documents/**` 原生后台直读直写。挂载外安全目录默认由**自动暂存桥**复制至 `~/Documents/.geminidock-staging/` 执行并回写变更与 `result.md`（≤200 MB、≤2000 文件；跳过软链及 `.git`/`node_modules`/`__pycache__`/`.venv`/`.gemini-task`）。
- **留在主代理**：纯问答、1–2 行小改、实时交互；外网/凭据/发布/宿主工具（`gh`/`cua-driver`/`browser`/`doc-preview`）。**严禁**传入整个 `~/Documents/` 根、`.ssh`/`.gnupg`/`.aws`/系统目录或个人隐私/证件归档目录。

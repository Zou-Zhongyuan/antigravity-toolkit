# GeminiDock for Antigravity

把本机闲置的 `/Applications/Gemini.app`（任务模式）封装为 Antigravity 的极速、并行、零轮询 MCP 子代理（`dispatch` / `dispatch_batch` / `followup` / `status`），内置反转型自动分流规则与防轮询 `PreToolUse` Hook，让主代理保持轻薄调度、由 Gemini 客户端主力执行并显著节省 Antigravity 额度。

本插件是 Antigravity 侧的封装、Hook 与规则包；底层 MCP 服务、`batch_runner.py` 与 Swift Accessibility 辅助程序建议使用配套增强 Fork **[Zou-Zhongyuan/geminidock](https://github.com/Zou-Zhongyuan/geminidock)**（Fork 自 MIT 上游 [hejingzhouai/geminidock](https://github.com/hejingzhouai/geminidock)）。

## 内容

| 文件 | 说明 |
| --- | --- |
| `plugin.json` | 插件清单（v1.5.0） |
| `hooks.json` + `scripts/guard_no_poll.py` | 防轮询 `PreToolUse` Hook：拦截针对活跃 GeminiDock 任务/批次的一次性 `schedule` timer，提示改用 `gemini-app-run wait`（不干扰 `CronExpression` 定时任务） |
| `mcp_config.json` | MCP 配置模板，默认 `GEMINI_APP_DEFAULT_MODEL=strongest`、`GEMINI_APP_RUN_MAX_IDLE_PER_MOUNT=15`、`GEMINI_APP_AUTO_PREPARE_POOL=1`、`GEMINI_APP_SKIP_PRECHECK=1`、`GEMINI_APP_RUN_CONTINUE_CHECK_SEC=15` |
| `rules/AGENTS.md` | 极速并行分流规则：命中 ≥2 文件/PDF/DOCX/>15 行改动/测试修复循环立即派发、强制并行拆单、零轮询铁律、禁止用原生 `swarm` 替代 GeminiDock |
| `skills/gemini-app/SKILL.md` | 4 套黄金模板（`batch --stdin` 并行/DAG、MCP `dispatch_batch` + `wait`、大文件审读卸载、槽位运维与 `stats` 看板） |

## 安装

1. 安装底层增强版（保留 MIT 协议）：
   ```bash
   git clone https://github.com/Zou-Zhongyuan/geminidock.git
   cd geminidock && bash install.sh --add-path
   ```
2. 在本仓库根目录运行 `sh ./install.sh geminidock`（自动安装到 `~/.gemini/config/plugins/geminidock/` 并替换 `${HOME}` 模板），或在 `mcp_config.json` 中手动替换 `${HOME}` 为家目录绝对路径。
3. 在 `Gemini.app` 中挂载 `~/Documents`（或你的项目父目录），并在「系统设置 → 隐私与安全性 → 辅助功能」授权 `Antigravity.app` 与 `gemini-ax-helper`。
4. 可随时运行 `gemini-app-run select-strongest` 刷新最强模型缓存，运行 `gemini-app-run stats --days 7 --with-antigravity` 查看轮询占比与并行派发率。

## 实测亮点（v1.5.0）

- **彻底告别轮询空转**：用 `gemini-app-run batch` / `wait` 零 Token 自动唤醒 + `PreToolUse` Hook 硬拦截。
- **派发锁耗时大幅下降**：配合 `Zou-Zhongyuan/geminidock` v1.5.0 的模型探测缓存、`skipPostWait` 修复与备份提示自适应退避，实测 `dispatch` 持锁中位数 **7.24s → 2.43s（-66%）**，`dismiss-backup` 争锁降约 **83%**。

## 致谢

上游项目：[hejingzhouai/geminidock](https://github.com/hejingzhouai/geminidock)（MIT License）。

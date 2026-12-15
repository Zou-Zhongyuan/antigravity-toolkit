# GeminiDock for Antigravity

把本机闲置的 `/Applications/Gemini.app`（任务模式）封装为 Antigravity 的后台 MCP 子代理（`dispatch` / `followup` / `status`），并附带一套自动分流与提速规则，让主代理无需点名就能把编码、单测、文档、调研任务卸载给 Gemini 客户端额度。

本插件只是 Antigravity 侧的封装与规则包；底层 MCP 服务与 Accessibility 辅助程序来自上游 [hejingzhouai/geminidock](https://github.com/hejingzhouai/geminidock)（MIT 协议），请先按其说明安装。

## 内容

| 文件 | 说明 |
| --- | --- |
| `plugin.json` | 插件清单 |
| `mcp_config.json` | MCP 配置模板，默认模型 `Neon` |
| `rules/AGENTS.md` | 自动分流规则：Orchestrator/Plan Mode 强制委派、双槽并行、15–20 秒短轮询、轻量验收、`Neon`（代码）/`Hydrogen`（文档）分层路由 |
| `skills/gemini-app/SKILL.md` | 上游 skill 原文 |

## 安装

1. 安装上游 geminidock，得到 `~/.local/share/geminidock/mcp_server.py`。
2. 复制本目录到 `~/.gemini/config/plugins/geminidock/`。
3. 编辑 `mcp_config.json`，把 `${HOME}` 替换为你的家目录绝对路径。
4. 在 `Gemini.app` 中挂载 `~/Documents`，并在 系统设置 → 隐私与安全性 → 辅助功能 中授权 `Antigravity.app`。

## 使用经验

- `Gemini.app` 窗口需与 Antigravity 处于同一 Space，且未被 Stage Manager 收到屏幕外，否则会报找不到空闲会话。
- 更新 `Antigravity.app` 后若辅助功能授权失效，在列表中删除再重新添加即可。
- 挂载目录文件数超过 10 万会触发备份告警并拖慢任务，可在 `Gemini.app` 设置中关闭失败备份提醒，或挂载更小的目录。
- 纯文档任务显式使用 `Hydrogen`，速度明显更快。
- 本规则默认假设项目位于 `~/Documents/` 下，其他位置请自行修改。
- 关闭插件即停用自动分流。

## 致谢

上游项目：hejingzhouai/geminidock（MIT）。

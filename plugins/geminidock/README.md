# GeminiDock for Antigravity

把本机闲置的 `/Applications/Gemini.app`（任务模式）封装为 Antigravity 的后台 MCP 子代理（`dispatch` / `followup` / `status`），并附带一套自动分流与提速规则，让主代理无需点名就能把编码、单测、文档、调研任务卸载给 Gemini 客户端额度。

本插件是 Antigravity 侧的封装与规则包；底层 MCP 服务与 Accessibility 辅助程序建议使用配套增强 Fork **[Zou-Zhongyuan/geminidock](https://github.com/Zou-Zhongyuan/geminidock)**（Fork 自 MIT 上游 [hejingzhouai/geminidock](https://github.com/hejingzhouai/geminidock)）。

## 内容

| 文件 | 说明 |
| --- | --- |
| `plugin.json` | 插件清单（v1.4.0） |
| `mcp_config.json` | MCP 配置模板，默认 `GEMINI_APP_DEFAULT_MODEL=strongest`、`GEMINI_APP_RUN_MAX_IDLE_PER_MOUNT=15` |
| `rules/AGENTS.md` | 自动分流规则：Orchestrator/Plan Mode 主动委派、最高 **15 槽**并行上限、20–30 秒短轮询、轻量验收、全量 **`strongest` 动态最强模型策略**（禁小参数模型） |
| `skills/gemini-app/SKILL.md` | `gemini-app` 使用说明与 CLI 备选命令（含 `select-strongest` 与按需建槽） |

## 增强亮点（v1.4.0）

- **15 并发槽满载上限**：底层单挂载目录空闲复用池上限提升至 `15`，MCP 服务工作线程池提升至 `16`（15 路并发派发 + 1 路实时 `status`/`ping`）。
- **`strongest` 动态最强模型自动跟进**：每次派发/追问通过菜单栏 `下一个模型 / Next Model` 零弹窗枚举全部可用模型，结合中英文元素周期表原子序数（1–118）、版本号与旗舰词自动选中最新最强模型，并拦截 `Hydrogen`/`氦`/`Flash`/`Lite`/`Mini`/`Nano` 等小参数档（未来 Google 更新模型自动升级，无需手动改配置）。

## 安装

1. 安装底层增强版（保留 MIT 协议）：
   ```bash
   git clone https://github.com/Zou-Zhongyuan/geminidock.git
   cd geminidock && bash install.sh --add-path
   ```
2. 复制本目录到 `~/.gemini/config/plugins/geminidock/`。
3. 编辑 `mcp_config.json`，把 `${HOME}` 替换为你的家目录绝对路径。
4. 在 `Gemini.app` 中挂载 `~/Documents`，并在「系统设置 → 隐私与安全性 → 辅助功能」中授权 `Antigravity.app` 与 `gemini-ax-helper`。
5. 可随时运行 `gemini-app-run select-strongest` 零弹窗验证当前客户端可用模型与自动锁定的最强档。

## 使用经验

- `Gemini.app` 窗口需处于可用状态，避免被关闭；更新 `Antigravity.app` 后若辅助功能授权失效，在列表中删除再重新添加即可。
- 挂载目录文件数过多可能触发备份提醒并拖慢任务，可在 `Gemini.app` 设置中关闭失败备份提醒，或挂载更小的目录。
- 本规则默认假设项目位于 `~/Documents/` 下，其他位置可通过自动暂存桥或自行修改父目录配置处理。
- 关闭插件即停用自动分流。

## 致谢

上游项目：[hejingzhouai/geminidock](https://github.com/hejingzhouai/geminidock)（MIT License）。

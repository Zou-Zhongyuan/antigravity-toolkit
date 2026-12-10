---
name: weixin-clawbot
description: Use when the user wants to bind, check status, list contacts, poll incoming messages, or send text, images, files, or videos via WeChat ClawBot (官方微信 ClawBot 接口 / weixin-mcp) without ban risk, OR search/read locally downloaded Mac WeChat files and read-only summarize an open Mac WeChat chat window.
---

# 微信 ClawBot 接入与使用指南

本技能用于通过腾讯官方 **ClawBot（iLink Bot API）** 通道（封装自 `weixin-mcp`）在 Antigravity 中实现个人微信 1v1 安全双向通信，并结合 **Mac 微信本地文件零封号只读检索** 与 **按需窗口只读总结** 辅助处理小组发来的文件与消息。

## 1. 手机微信前置开启步骤

在扫码绑定前，用户需先在手机端最新版微信中开启 ClawBot 插件：
1. 打开手机端最新版微信，进入 **我 → 设置 → 插件 → 微信 ClawBot**（部分版本在「设置 → 通用/插件」中）。
2. 创建或启用自己的 **微信 ClawBot**。

## 2. 登录与 CLI 诊断命令

插件内置的辅助脚本会自动定位本插件目录下的 `weixin-mcp` 与 `agy-node`，并与 MCP 共享默认的 `~/.weixin-mcp/`（以及兼容的 `~/.openclaw/openclaw-weixin/`）凭证目录：

```bash
WEIXIN_CLI="${HOME}/.gemini/config/plugins/weixin-clawbot/scripts/weixin.sh"

# 1. 扫码登录（终端会输出二维码与登录链接）
"$WEIXIN_CLI" login

# 2. 查看登录账号与守护进程状态
"$WEIXIN_CLI" status

# 3. 查看已建立对话的联系人
"$WEIXIN_CLI" contacts

# 4. 手动拉取新消息（仅调试时使用）
"$WEIXIN_CLI" poll

# 5. 发送文本 / 图片 / 文件 / 视频（支持短 ID 前缀）
"$WEIXIN_CLI" send <to> "消息内容"
"$WEIXIN_CLI" send <to> --image /path/to/photo.jpg --caption "说明"
"$WEIXIN_CLI" send <to> --file /path/to/file.pdf
"$WEIXIN_CLI" send <to> --video /path/to/video.mp4

# 6. 下载媒体文件
"$WEIXIN_CLI" download -e <param> -k <key> -o <output_file>
```

## 3. MCP 工具调用说明

当 `weixin-clawbot` 插件启用后，Antigravity 会挂载以下标准 MCP 工具：

| 工具名 | 用途 | 关键参数 |
| :--- | :--- | :--- |
| `weixin_contacts` | 获取联系人列表及 `user_id` | 无 |
| `weixin_poll` | 拉取待处理消息 | `reset_cursor?` |
| `weixin_send` | 发送文本消息 | `to`, `text`, `context_token?` |
| `weixin_send_image` | 发送图片 | `to`, `source`, `caption?` |
| `weixin_send_file` | 发送文件 | `to`, `source`, `caption?` |
| `weixin_get_config` | 获取账号/联系人配置 | `user_id` |
| `weixin_download` | 下载收到的媒体文件 | `encrypt_query_param`, `aes_key` |

建议工作流：
1. 先调用 `weixin_contacts` 确认联系人 ID（首次绑定后，需先在手机微信里给 ClawBot 发一条任意消息，联系人列表才会记录你的微信 ID）。
2. 如需回复用户来信，优先调用 `weixin_poll` 获取来信及 `context_token`，再带上下文回复。
3. 发送本地文件或图片前，先确认目标文件真实存在且路径为绝对路径。

## 4. Mac 微信本地文件零封号只读检索

Mac 微信收到或下载的群聊/好友文件会以常规文件保存在本地目录，可直接只读检索，不触碰微信进程或 `.db` 数据库（100% 零封号）：

```bash
WECHAT_FILES="${HOME}/.gemini/config/plugins/weixin-clawbot/scripts/wechat-files.py"

# 1. 查看本地微信文件目录统计
"$WECHAT_FILES" stats

# 2. 按时间倒序列出最近 7 天收到的文件（支持 --ext 过滤后缀、--json 输出）
"$WECHAT_FILES" recent --days 7 --limit 20

# 3. 按关键词搜索文件名/路径
"$WECHAT_FILES" search "<关键词>" --limit 20
```

- 定位到 `.pdf` / `.docx` / `.xlsx` / `.pptx` / `.md` 等目标文件后，可直接读取分析，或调用 `doc-preview` 的 `preview_document` 在侧边栏渲染预览。
- 提示用户可在 Mac 微信 **设置 → 通用 / 文件管理** 中勾选 **「开启文件自动下载」**，这样小组群收到的文件会自动落盘，无需每次手动点击下载。

## 5. Mac 微信聊天窗口按需只读总结（`cua-driver` 护栏模式）

仅当用户明确要求查看「别人发过什么 / 当前打开的群聊或好友消息摘要」时，才可配合 `cua-driver`（`get_window_state`、`get_accessibility_tree` 或截屏只读）读取用户当前在 Mac 微信打开的窗口内容并整理摘要。

- **严格只读**：只看窗口内容并做总结/待办提取。
- **严禁自动操作**：绝对禁止通过 Mac 微信 UI 自动发送消息、禁止后台无人值守轮询截屏、禁止批量自动切换群聊窗口。

## 6. 防封号与运行安全红线

1. **仅走官方 ClawBot 1v1 单聊接口**：严禁使用微信协议逆向（如 iPad 协议破解）、内存/DLL/dylib Hook 注入、或读取/解密微信 `.db` 聊天数据库等违规手段。
2. **禁止并发双轮询**：在 Antigravity stdio MCP 服务运行期间，**不要**同时对同一账号启动 `weixin.sh start` 后台 HTTP 轮询守护进程，否则会导致游标冲突或消息重复/丢失。
3. **发送前确认**：除非用户已明确给出接收者与具体发送内容，否则在向外发送消息或文件前，必须先向用户确认接收人与内容摘要。
4. **合规边界**：ClawBot 仅用于个人助理 1v1 文本与多媒体交互，不支持微信群聊机器人，也不得尝试自动化发红包、转账或群发垃圾消息。

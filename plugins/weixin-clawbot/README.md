# 微信 ClawBot Antigravity 插件（v1.1.0）

基于腾讯官方 **微信 ClawBot（iLink Bot API）** 与开源 MCP 桥接服务 [`weixin-mcp`](https://www.npmjs.com/package/weixin-mcp) 封装的 Antigravity 插件，用于在零封号风险的官方通道下实现个人微信与 Antigravity 的 1v1 双向通信（支持文本、图片、文件与视频），并集成 **Mac 微信本地文件只读检索** 与 **配套定时自动收件箱**。

## 使用前准备

1. 在手机端最新版微信进入：**我 → 设置 → 插件 → 微信 ClawBot**，开启并创建你的 ClawBot。
2. 在本机终端运行登录脚本并扫码确认：
   ```bash
   ~/.gemini/config/plugins/weixin-clawbot/scripts/weixin.sh login
   ```
3. 登录成功后，在手机微信里给你的 ClawBot 发送一条任意消息（如“你好”），即可让本地记录下你的联系人 ID。
4. （可选）在 Mac 微信 **设置 → 通用 / 文件管理** 中开启 **「开启文件自动下载」**，让小组群收到的文件自动落盘，便于本地零封号直接检索。

## 常用诊断与文件检索命令

```bash
# 查看 ClawBot 登录状态与守护进程状态
~/.gemini/config/plugins/weixin-clawbot/scripts/weixin.sh status

# 查看联系人列表
~/.gemini/config/plugins/weixin-clawbot/scripts/weixin.sh contacts

# 只读统计 Mac 微信本地文件目录
~/.gemini/config/plugins/weixin-clawbot/scripts/wechat-files.py stats

# 列出最近 7 天 Mac 微信收到的文件
~/.gemini/config/plugins/weixin-clawbot/scripts/wechat-files.py recent --days 7 --limit 20

# 按关键词检索 Mac 微信本地文件
~/.gemini/config/plugins/weixin-clawbot/scripts/wechat-files.py search "报告"
```

## 提供的 MCP 工具

- `weixin_contacts`：查看已记录的联系人
- `weixin_poll`：拉取未读消息
- `weixin_send`：发送文本消息
- `weixin_send_image`：发送图片
- `weixin_send_file`：发送文件
- `weixin_get_config`：获取配置信息
- `weixin_download`：下载收到的媒体附件

## 配套定时自动化

- **微信 ClawBot 自动收件箱**（`weixin-clawbot-inbox`）：每 5 分钟（`Asia/Kuala_Lumpur`）自动巡检 `weixin_poll`；无新消息静默结束，收到你本人微信号发来的消息或转发文件后自动处理（含调用 `wechat-files.py` 检索 Mac 微信文件）并回传至你的微信。请在 **Automations** 面板中手动开启。

## 注意事项

- 凭证默认保存在 `~/.weixin-mcp/`（并兼容 `~/.openclaw/openclaw-weixin/`），请勿在 Antigravity stdio MCP 运行期间同时用 `weixin.sh start` 启动同一账号的后台 HTTP 轮询。
- 官方 ClawBot 接口目前面向 1v1 单聊助手场景，不支持拉入微信群聊，也不支持发红包/转账/群发营销消息。

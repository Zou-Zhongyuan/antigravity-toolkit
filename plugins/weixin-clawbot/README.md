# 微信 ClawBot Antigravity 插件（v1.2.0）

基于腾讯官方 **微信 ClawBot（iLink Bot API）** 与开源 MCP 桥接服务 [`weixin-mcp`](https://www.npmjs.com/package/weixin-mcp) 封装的 Antigravity 插件，用于在零封号风险的官方通道下实现个人微信与 Antigravity 的 1v1 双向通信（支持文本、图片、文件与视频），并集成 **Mac 微信本地文件只读检索** 与 **零 Token 常驻长连接收件箱（`inbox-daemon`）**。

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

## 配套零 Token 常驻长连接收件箱（`inbox-daemon`，v1.2.0）

`inbox-daemon/` 提供可直接部署为 Antigravity 后台 Sidecar 的**零 Token 常驻守门脚本**（`inbox-poller.mjs --daemon`），相比定时 cron 轮询大幅降低响应延迟并提升 macOS 休眠/暗唤醒场景下的收发成功率：

- **闲置 0 Token**：本地直接长轮询 `ilink/bot/getupdates`（单次超时 `45s`，无缝衔接下一轮），没有新消息时绝不调用大模型。
- **休眠 / 暗唤醒时钟跳变检测**：每 2 秒比对 `Date.now()`，一旦检测到系统从休眠或 Power Nap 醒来（跳变 > `8s`），立即中止休眠前的僵死连接、重置退避计数，等待 `1.5s` 让 Wi-Fi 恢复后立刻重连。
- **断网渐进退避重试**：遇暗唤醒网络未就绪或短暂抖动时，按 `2s → 3s → 5s → 8s → 15s` 自动重试（不再直接报错退出）；重复错误自动抑制刷屏并在恢复时记录日志。
- **按需临时防休眠（不改系统 `pmset`）**：平时绝不阻止 Mac 休眠；仅在收到白名单账号新消息时，在 macOS 临时拉起 `caffeinate -i -s -t 180`（默认 3 分钟，可用 `WEIXIN_CAFFEINATE_SECONDS` 调整），保障回复稳稳发出。

### 启用步骤

```bash
mkdir -p ~/.gemini/config/sidecars/weixin-clawbot-inbox
cp inbox-daemon/inbox-poller.mjs ~/.gemini/config/sidecars/weixin-clawbot-inbox/inbox-poller.mjs
chmod +x ~/.gemini/config/sidecars/weixin-clawbot-inbox/inbox-poller.mjs
cp inbox-daemon/sidecar.json.example ~/.gemini/config/sidecars/weixin-clawbot-inbox/sidecar.json
```

编辑 `~/.gemini/config/sidecars/weixin-clawbot-inbox/sidecar.json`，将占位符 `<HOME>`、`<YOUR_WECHAT_ILINK_USER_ID>` 与 `<YOUR_WECHAT_FILES_DIR>` 替换为你的本机信息，然后在 Antigravity **Automations** 面板中手动启用 **微信 ClawBot 自动收件箱**。

> 注意：模板刻意放在 `inbox-daemon/` 而非 `sidecars/`，避免安装插件时自动注册未配置的空模板。

### 自检与单测

```bash
node ~/.gemini/config/sidecars/weixin-clawbot-inbox/inbox-poller.mjs --test-self
WEIXIN_ALLOWED_USER_ID="<YOUR_WECHAT_ILINK_USER_ID>" \
  node ~/.gemini/config/sidecars/weixin-clawbot-inbox/inbox-poller.mjs --check
```

## 注意事项

- 凭证默认保存在 `~/.weixin-mcp/`（并兼容 `~/.openclaw/openclaw-weixin/`），请勿在 Antigravity stdio MCP 运行期间同时用 `weixin.sh start` 启动同一账号的后台 HTTP 轮询。
- 官方 ClawBot 接口目前面向 1v1 单聊助手场景，不支持拉入微信群聊，也不支持发红包/转账/群发营销消息。

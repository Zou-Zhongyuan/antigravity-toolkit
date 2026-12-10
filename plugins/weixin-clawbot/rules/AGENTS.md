# 微信 ClawBot 插件规范

- 进行微信 ClawBot 消息收发、联系人查询或状态检查时，优先使用 `weixin-clawbot` 插件提供的官方 MCP 工具（`weixin_send`、`weixin_send_image`、`weixin_send_file`、`weixin_poll`、`weixin_contacts`、`weixin_get_config`、`weixin_download`）或其封装脚本 `~/.gemini/config/plugins/weixin-clawbot/scripts/weixin.sh`。
- 检索或读取本机 Mac 微信已下载文件时，使用 `~/.gemini/config/plugins/weixin-clawbot/scripts/wechat-files.py` 进行纯只读访问，严禁读取、拷贝或尝试解密任何微信 `.db` 聊天数据库文件。
- 仅在用户明确要求查看当前 Mac 微信窗口聊天内容时，才可配合 `cua-driver` 执行严格只读的屏幕/无障碍读取，严禁通过 Mac 微信 UI 自动发送消息或后台轮询翻窗。
- 严禁建议、编写或执行任何非官方微信协议逆向、二进制 Hook、内存注入或绕过微信风控的方案。
- 在向任何微信联系人发送消息或文件前，除非用户已在当前请求中明确指定接收人与完整内容，否则必须先向用户确认接收人及内容摘要后再发送。
- 在 Antigravity stdio MCP 服务激活期间，严禁对同一账号额外启动后台 HTTP 轮询守护进程（`weixin.sh start`），以免并发轮询冲突。

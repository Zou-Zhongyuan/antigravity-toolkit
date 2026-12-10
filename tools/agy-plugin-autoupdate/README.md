# `agy-plugin-autoupdate`

macOS `launchd` 自动跟随更新器（559 行 Python 脚本），用于监听 `/Applications/Antigravity.app/Contents/Info.plist` 变更并每 6 小时巡检一次，在客户端会话空闲时安全校验并更新 `agy-powertools` 与 `cua-driver` 本机驱动。

## 核心特性

- **文件锁保护**：基于 `fcntl` 防止并发执行冲突。
- **SHA-256 校验与日志轮转**：自动控制日志体积上限（200 KB），避免长期后台运行撑爆磁盘。
- **支持 Dry Run**：可先预览变更而不写入本机配置。

## 手动用法

```bash
# 仅检查更新，不安装
python3 ~/.local/bin/agy-plugin-autoupdate.py --dry-run

# 立即执行一次检查与更新
python3 ~/.local/bin/agy-plugin-autoupdate.py --no-delay
```

如需注册 macOS 定时任务，可复制 `local.agy-plugin-autoupdate.plist.example` 至 `~/Library/LaunchAgents/local.agy-plugin-autoupdate.plist` 并替换其中的 `/Users/YOUR_USERNAME` 为你的用户名后加载：

```bash
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/local.agy-plugin-autoupdate.plist
```

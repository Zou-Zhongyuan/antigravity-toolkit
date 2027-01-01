<div align="center">
  <h1>antigravity-toolkit</h1>
  <p><strong>一套自研的 Antigravity 技能、插件与 macOS 自动化工具合集</strong></p>
  <p><em>Original Antigravity skills, plugins, and macOS automation tools: publication-grade Word CLI, WeChat ClawBot read-only integration, plugin auto-updater, and visual progress skill.</em></p>

  <p>
    <img src="https://github.com/Zou-Zhongyuan/antigravity-toolkit/actions/workflows/ci.yml/badge.svg" alt="CI Status" />
    <img src="https://img.shields.io/badge/Python-3.11%2B-3776ab" alt="Python 3.11+" />
    <img src="https://img.shields.io/badge/license-MIT-slate" alt="MIT License" />
  </p>
</div>

<p align="center">
  <a href="https://zou-zhongyuan.github.io/watch/antigravity-toolkit/">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="./docs/film/poster.jpg">
      <img src="./docs/film/preview.webp" alt="Antigravity Toolkit · 从 Markdown 到通过校验的 Word 文件。 点击观看有声版。" width="800">
    </picture>
  </a>
  <br>
  <a href="https://zou-zhongyuan.github.io/watch/antigravity-toolkit/"><strong>▶ 播放 Antigravity Toolkit 宣传片 · 00:24</strong></a> &nbsp;·&nbsp; <a href="https://raw.githubusercontent.com/Zou-Zhongyuan/antigravity-toolkit/main/docs/film/antigravity-toolkit.mp4">高清 MP4</a>
</p>

---

## 收录组件一览

| 组件 | 类型 | 代码规模 | 核心用途 |
| --- | --- | --- | --- |
| [`skills/docx-builder`](skills/docx-builder) | Skill + Python CLI | Python + python-docx | 从 Markdown / JSON 直接生成排版规范的 `.docx`，支持按锚点回填已有模板并保留原版式与 OOXML 校验 |
| [`plugins/weixin-clawbot`](plugins/weixin-clawbot) | Plugin (MCP + Skill + Rule + Daemon) | `219` 行只读检索 + `inbox-daemon` 零 Token 长连接守门 | 基于腾讯官方 iLink Bot API 实现个人微信 1v1 通信；v1.2.0 新增零 Token 常驻长连接收件箱（休眠/暗唤醒重连、断网退避重试、收到消息按需 `caffeinate` 防休眠）与 Mac 微信本地文件只读检索 |
| [`plugins/geminidock`](plugins/geminidock) | Plugin (MCP + Skill + Rule + Hook) | 规则包 + `guard_no_poll.py` + MCP 模板 | 把本机 Gemini.app 任务模式封装为零轮询并行子代理（`v1.5.0`）：防轮询 `PreToolUse` Hook、反转型分流规则、4 套 `batch`/`wait` DAG 黄金模板、最高 15 槽与 `strongest` 自动切换（配套增强 Fork：[Zou-Zhongyuan/geminidock](https://github.com/Zou-Zhongyuan/geminidock)） |
| [`tools/agy-plugin-autoupdate`](tools/agy-plugin-autoupdate) | macOS `launchd` 工具 | `559` 行 Python | 监听 `Antigravity.app` 更新并定期巡检，带文件锁与 SHA-256 校验安全更新核心插件与驱动 |
| [`skills/visual-progress`](skills/visual-progress) | Skill | 纯规则提示词 | 用简体中文流程图与阶段状态更新可视化展示多步骤任务进度 |

> 💡 **配套文档预览主仓**：[Zou-Zhongyuan/antigravity-doc-preview](https://github.com/Zou-Zhongyuan/antigravity-doc-preview) — 与 `docx-builder` 形成“Word 生成 + 侧边栏交互预览”完整闭环（[在线演示](https://zou-zhongyuan.github.io/antigravity-doc-preview/)）。

---

## 快速安装

```bash
git clone https://github.com/Zou-Zhongyuan/antigravity-toolkit.git
cd antigravity-toolkit

# 安装全部组件
sh ./install.sh --all

# 或按需安装单个组件
sh ./install.sh docx-builder
sh ./install.sh weixin-clawbot
```

---

## 依赖与隐私/合规说明

- **`docx-builder`** 需要 Python 依赖 `python-docx`：
  ```bash
  pip install python-docx
  ```
- **`weixin-clawbot`** 严格基于官方 ClawBot 通道与本地文件系统只读遍历，**不读取、不解密、不触碰微信 `.db` 数据库或进程内存**；安装后需在插件目录运行 `npm ci --omit=dev` 并使用手机端微信官方「插件 → 微信 ClawBot」扫码登录。

---

## 本地测试

```bash
pip install python-docx
python3 -m unittest discover -s tests -v
```

`create` 和 `fill-template` 先在输出目录内生成临时文件，默认通过校验后再原子替换目标文件。写入或校验失败会保留原文件。即使指定 `--overwrite-template`，失败也会保留原模板。

测试套件会验证 `docx_builder.py` 的 `create` / `inspect` / `fill-template` 全流程、`wechat-files.py` 与 `agy-plugin-autoupdate.py` CLI 入口、`weixin-clawbot` 清单 JSON 合法性，以及仓库敏感字符串扫描。

---

## License

[MIT License](LICENSE) © 2026 Zhongyuan Zou

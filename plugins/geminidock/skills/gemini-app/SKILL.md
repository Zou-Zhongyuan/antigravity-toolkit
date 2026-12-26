---
name: gemini-app
description: 把代码编写、大文件/PDF 审读、构建测试、文档整理与多阶段任务并行派给本机 Gemini.app（Task 模式），采用零轮询 wait/batch 自动唤醒回收结果。
---

# 用本机 Gemini App 当主力执行器（v1.5.0）

核心原则：**Antigravity 只做轻调度与验收，不吞大文件、不做反复调试、不用 `schedule` 轮询**；所有达标任务优先**并行拆单**交给本机 `/Applications/Gemini.app`（旗舰最强模型，已启用 PID/版本/TTL 缓存，默认零弹窗后台运行）。

## 模板 A：一键并行 / 多阶段 DAG（最推荐，零轮询、零阶段切换 Token）

用 `run_command(WaitMsBeforeAsync=500, NotificationTimeoutSeconds=900)` 直接跑 `gemini-app-run batch --stdin`：

```bash
gemini-app-run batch --stdin <<'JSON'
{
  "max_parallel": 6,
  "auto_prepare_pool": true,
  "retries": 1,
  "tasks": [
    {
      "id": "mod_a",
      "dir": "/path/to/project",
      "brief_text": "实现并测试模块 A，result.md 写精简摘要，末行写 DONE"
    },
    {
      "id": "mod_b",
      "dir": "/path/to/project",
      "brief_text": "实现并测试模块 B，result.md 写精简摘要，末行写 DONE"
    },
    {
      "id": "integrate",
      "dir": "/path/to/project",
      "depends_on": ["mod_a", "mod_b"],
      "brief_text": "读取 {{task.mod_a.result_path}} 与 {{task.mod_b.result_path}} 完成联调与测试，result.md 写汇总，末行写 DONE"
    }
  ]
}
JSON
```

- 同一批内同文件修改加 `"serial_group": "same-file"` 防冲突。
- 自动扩池、瞬态 `exit 13/14` 自动重试一次、`depends_on` 自动传递 `{{task.<id>.result_path}}` / `conv_id` / `task_id`。
- 完成后零 Token 自动唤醒并打印加速比与截断保护后的汇总表（默认单任务最多 `6000` 字符）。

## 模板 B：MCP `dispatch_batch` / `dispatch` + 零轮询 `wait`

1. 批量：`call_mcp_tool("geminidock_gemini-app", "dispatch_batch", {"tasks": [...], "max_parallel": 8, "background": true})`
2. 单件：`call_mcp_tool("geminidock_gemini-app", "dispatch", {"dir": "/path/to/project", "brief_text": "...", "model": "strongest", "background": true, "timeout_min": 15})`
3. **紧跟一条后台命令等待**（严禁用 `schedule` 轮询，Hook 会拦截）：
   - 批次：`run_command(CommandLine="gemini-app-run wait --batch <batch_id>", WaitMsBeforeAsync=500, NotificationTimeoutSeconds=900)`
   - 单件/多件：`run_command(CommandLine="gemini-app-run wait <task_id_1> <task_id_2>", WaitMsBeforeAsync=500, NotificationTimeoutSeconds=900)`
4. 需要即刻看进度或验收时可用 `status(batch_id=...)` / `status(task_ids=[...])` / `status(task_id=...)`（单次查询，不循环轮询）。

## 模板 C：大文件 / PDF / DOCX 审读卸载（防 Antigravity 爆窗）

不要用 `read_file` 把 PDF、DOCX、长日志或大量源码直接读进 Antigravity。直接派给 Gemini.app：
- 在 `brief_text` 写清目标问题、核对字段与输出要求（**≤80 行精简结构化摘要** + 页码/文件行号证据）；
- 只把回传的摘要读入 Antigravity 供决策与最终答复。

## 模板 D：槽位运维与效率看板

```bash
gemini-app-run check                               # 权限、账号与连接目录自检
gemini-app-run pool-status                         # 查看全部槽位状态
gemini-app-run pool-clean                          # 清理坏槽（failed/mount_mismatch 等）
gemini-app-run prepare-pool --dir ~/Documents --count 4
gemini-app-run select-strongest                    # 强制重新探测并刷新最强模型缓存
gemini-app-run stats --days 7 --with-antigravity   # 查看吞吐、锁耗时、加速比与额度占比
```

## 退出码与边界

- 退出码：`0` 成功；`10` 缺辅助功能权限；`11` 锁屏/息屏/无主窗口；`13` 未挂载或无可用槽位；`14` 发送失败（含 `MAYBE_SENT` 时先核对会话勿重发）；`16/17/124` 未写完 DONE / 等确认超时 / 总超时。
- 不适用：外网鉴权命令（`gh`、`git push`、`npm install`、`curl`）、`browser`、`cua-driver`、`doc-preview` 及极小改动（≤15 行）。

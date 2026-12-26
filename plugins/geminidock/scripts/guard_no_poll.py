#!/usr/bin/env python3
"""PreToolUse hook: block one-shot `schedule` timers that poll active GeminiDock tasks/batches."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

STATE_DIR = Path(
    os.environ.get("GEMINI_APP_RUN_STATE_DIR", str(Path.home() / ".local" / "state" / "geminidock"))
)

POLL_KEYWORDS_RE = re.compile(
    r"geminidock|gemini-app|gemini_app|result\.md|task_id|batch-|conv_id|"
    r"状态.{0,6}轮询|轮询.{0,6}状态|检查.{0,8}gemini|查看.{0,8}gemini|查.{0,6}status|"
    r"gemini.{0,12}(任务|进度|状态|结果|完成)",
    re.IGNORECASE,
)

TERMINAL_BATCH_STATUSES = {"done", "partial", "failed", "cancelled"}


def _pid_alive(pid: object) -> bool:
    try:
        p = int(pid or 0)
    except (TypeError, ValueError):
        return False
    if p <= 0:
        return False
    try:
        os.kill(p, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _find_active_wait_cmd(state_dir: Path) -> str:
    bdir = state_dir / "batches"
    if bdir.is_dir():
        for p in sorted(bdir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            if p.name.endswith(".spec.json"):
                continue
            d = _read_json(p)
            bid = str(d.get("batch_id") or "")
            st = str(d.get("status") or "")
            if bid and st not in TERMINAL_BATCH_STATUSES and _pid_alive(d.get("controller_pid")):
                return f"gemini-app-run wait --batch {bid}"

    tdir = state_dir / "tasks"
    active_ids: list[str] = []
    if tdir.is_dir():
        for p in sorted(tdir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            d = _read_json(p)
            st = str(d.get("status") or d.get("app_state") or "")
            if st in ("queued", "dispatching", "running") and _pid_alive(d.get("pid")):
                tid = str(d.get("task_id") or "").strip()
                if tid and tid not in active_ids:
                    active_ids.append(tid)
                if len(active_ids) >= 6:
                    break
    if active_ids:
        return "gemini-app-run wait " + " ".join(active_ids)
    return ""


def _allow() -> int:
    sys.stdout.write(json.dumps({"decision": "allow"}) + "\n")
    return 0


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        return _allow()

    if not isinstance(payload, dict):
        return _allow()
    tc = payload.get("toolCall") or {}
    args = tc.get("args") or {}
    if not isinstance(args, dict):
        return _allow()

    # Never interfere with recurring cron jobs
    if str(args.get("CronExpression") or "").strip():
        return _allow()

    # Only guard one-shot timers
    if args.get("DurationSeconds") is None:
        return _allow()

    prompt = str(args.get("Prompt") or "")
    if not POLL_KEYWORDS_RE.search(prompt):
        return _allow()

    wait_cmd = _find_active_wait_cmd(STATE_DIR)
    if not wait_cmd:
        return _allow()

    reason = (
        "禁止用 schedule 定时轮询 GeminiDock（每次唤醒都会重读长上下文浪费额度）。"
        f"请改用 run_command(WaitMsBeforeAsync=500, NotificationTimeoutSeconds=900) 后台执行 `{wait_cmd}`，"
        "任务完成将零 Token 自动唤醒。"
    )
    sys.stdout.write(json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

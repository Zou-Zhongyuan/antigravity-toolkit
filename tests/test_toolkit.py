import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCX_BUILDER = ROOT / "skills" / "docx-builder" / "scripts" / "docx_builder.py"
WECHAT_FILES = ROOT / "plugins" / "weixin-clawbot" / "scripts" / "wechat-files.py"
AUTOUPDATE = ROOT / "tools" / "agy-plugin-autoupdate" / "agy-plugin-autoupdate.py"


class ToolkitTests(unittest.TestCase):
    def test_docx_builder_create_inspect_and_fill(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            md_path = tmp_path / "sample.md"
            out_docx = tmp_path / "sample.docx"
            md_path.write_text(
                "---\ntitle: Sample Report\nauthor: Alex Chen\n---\n\n## Overview\n\nHello **Antigravity**.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n",
                encoding="utf-8",
            )

            create_res = subprocess.run(
                [
                    sys.executable,
                    str(DOCX_BUILDER),
                    "create",
                    "--output",
                    str(out_docx),
                    "--from-markdown",
                    str(md_path),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(create_res.returncode, 0, create_res.stderr)
            self.assertTrue(out_docx.exists())
            self.assertGreater(out_docx.stat().st_size, 5000)

            inspect_res = subprocess.run(
                [sys.executable, str(DOCX_BUILDER), "inspect", str(out_docx), "--non-empty"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(inspect_res.returncode, 0, inspect_res.stderr)
            self.assertIn("Overview", inspect_res.stdout)

            # Create a minimal template with an anchor paragraph and fill it
            tpl_docx = tmp_path / "template.docx"
            filled_docx = tmp_path / "filled.docx"
            spec_create = json.dumps({
                "title": "Worksheet",
                "cover_table": [["Student name", ""], ["Student ID", ""]],
                "blocks": [
                    {"type": "paragraph", "text": "(a) Explain why validation matters."},
                    {"type": "paragraph", "text": "[10 marks]"},
                ],
            })
            subprocess.run(
                [sys.executable, str(DOCX_BUILDER), "create", "--output", str(tpl_docx), "--spec", "-"],
                input=spec_create,
                text=True,
                capture_output=True,
                check=True,
            )

            spec_fill = json.dumps({
                "cover_fills": [
                    {"table": 0, "label": "Student name", "value": "Alex Chen"},
                    {"table": 0, "label": "Student ID", "value": "S20260001"},
                ],
                "insertions": [
                    {
                        "anchor_text": "[10 marks]",
                        "prev_contains": "(a)",
                        "header": "Answer:",
                        "markdown": "Validation ensures outputs match requirements.",
                    }
                ],
            })
            fill_res = subprocess.run(
                [
                    sys.executable,
                    str(DOCX_BUILDER),
                    "fill-template",
                    "--template",
                    str(tpl_docx),
                    "--output",
                    str(filled_docx),
                    "--spec",
                    "-",
                ],
                input=spec_fill,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(fill_res.returncode, 0, fill_res.stderr)
            self.assertTrue(filled_docx.exists())

    def test_cli_help_flags(self):
        for script in (WECHAT_FILES, AUTOUPDATE):
            res = subprocess.run(
                [sys.executable, str(script), "--help"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, f"{script} --help failed: {res.stderr}")

    def test_plugin_manifests_valid_json(self):
        for name in ("plugin.json", "mcp_config.json", "package.json"):
            path = ROOT / "plugins" / "weixin-clawbot" / name
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict)
        for name in ("plugin.json", "mcp_config.json", "hooks.json"):
            path = ROOT / "plugins" / "geminidock" / name
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict)
        gd_mcp = json.loads((ROOT / "plugins" / "geminidock" / "mcp_config.json").read_text(encoding="utf-8"))
        gd_env = gd_mcp["mcpServers"]["gemini-app"]["env"]
        self.assertEqual(gd_env["GEMINI_APP_DEFAULT_MODEL"], "strongest")
        self.assertEqual(gd_env["GEMINI_APP_RUN_MAX_IDLE_PER_MOUNT"], "15")
        self.assertEqual(gd_env["GEMINI_APP_AUTO_PREPARE_POOL"], "1")
        self.assertEqual(gd_env["GEMINI_APP_SKIP_PRECHECK"], "1")
        self.assertEqual(gd_env["GEMINI_APP_RUN_CONTINUE_CHECK_SEC"], "15")

    def test_geminidock_no_poll_hook(self):
        hook = ROOT / "plugins" / "geminidock" / "scripts" / "guard_no_poll.py"
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            (state / "tasks").mkdir()
            (state / "batches").mkdir()
            env = os.environ.copy()
            env["GEMINI_APP_RUN_STATE_DIR"] = str(state)

            def invoke(args):
                res = subprocess.run(
                    [sys.executable, str(hook)],
                    input=json.dumps({"toolCall": {"name": "schedule", "args": args}}),
                    capture_output=True,
                    text=True,
                    env=env,
                    check=True,
                )
                return json.loads(res.stdout)

            # No active tasks -> allow
            self.assertEqual(invoke({"DurationSeconds": 20, "Prompt": "check geminidock status"})["decision"], "allow")

            # Active task -> deny with wait command
            (state / "tasks" / "T100-1.json").write_text(
                json.dumps({"task_id": "T100", "pid": os.getpid(), "status": "running"}),
                encoding="utf-8",
            )
            r1 = invoke({"DurationSeconds": 20, "Prompt": "轮询 GeminiDock 任务状态"})
            self.assertEqual(r1["decision"], "deny")
            self.assertIn("gemini-app-run wait T100", r1["reason"])

            # Cron job -> allow
            self.assertEqual(invoke({"CronExpression": "*/5 * * * *", "Prompt": "check geminidock"})["decision"], "allow")

            # Unrelated timer -> allow
            self.assertEqual(invoke({"DurationSeconds": 60, "Prompt": "remind me to stretch"})["decision"], "allow")

            # Active batch -> deny with wait --batch
            (state / "batches" / "b1.json").write_text(
                json.dumps({"batch_id": "b1", "controller_pid": os.getpid(), "status": "running"}),
                encoding="utf-8",
            )
            r2 = invoke({"DurationSeconds": 20, "Prompt": "check result.md"})
            self.assertEqual(r2["decision"], "deny")
            self.assertIn("gemini-app-run wait --batch b1", r2["reason"])

    def test_weixin_inbox_poller_self_test_and_template(self):
        poller = ROOT / "plugins" / "weixin-clawbot" / "inbox-daemon" / "inbox-poller.mjs"
        example = ROOT / "plugins" / "weixin-clawbot" / "inbox-daemon" / "sidecar.json.example"
        self.assertTrue(poller.exists())
        self.assertTrue(example.exists())

        tpl = json.loads(example.read_text(encoding="utf-8"))
        self.assertIn("command", tpl)
        self.assertIn("--daemon", tpl.get("args", []))
        self.assertEqual(tpl.get("restart_policy"), "always")
        self.assertEqual(
            tpl.get("env", {}).get("WEIXIN_ALLOWED_USER_ID"),
            "<YOUR_WECHAT_ILINK_USER_ID>",
        )

        node_bin = None
        for candidate in (
            "node",
            str(Path.home() / "Library/Application Support/Antigravity/bin/agy-node"),
        ):
            check = subprocess.run(["which", candidate], capture_output=True, text=True, check=False)
            if check.returncode == 0 or Path(candidate).exists():
                node_bin = candidate
                break
        if node_bin is None:
            self.skipTest("No Node.js runtime available")

        for cmd in (
            [node_bin, "--check", str(poller)],
            [node_bin, str(poller), "--test-self"],
            [node_bin, str(poller), "--test-prompt"],
        ):
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 0, f"{cmd} failed: {res.stderr}")
            if "--test-self" in cmd:
                payload = json.loads(res.stdout)
                self.assertTrue(payload.get("ok"))

    def test_no_machine_specific_paths_or_ids(self):
        forbidden = (
            "/Users/" + "zouzhongyuan",
            "SWE2409" + "076",
            "o9cq803tD8RRrB3a" + "Bh3n2kndd7jY",
            "wxid_lgsdk74i421g22" + "_f5d1",
            "471c0aa95a45" + "-im-bot",
        )
        for path in ROOT.rglob("*"):
            if not path.is_file() or ".git" in path.parts:
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for needle in forbidden:
                self.assertNotIn(needle, content, f"Forbidden string found in {path}")


if __name__ == "__main__":
    unittest.main()

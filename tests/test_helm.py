"""Unit and integration tests for Helm (pure Python stdlib)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from helm.config import load_config, redact_config, save_config
from helm.connectors.email_imap import email_send, email_status
from helm.workspace import STANDARD_DIRS, append_changelog, init_project, list_missing_minutes


class TestConfig(unittest.TestCase):
    def test_save_load_and_env_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            save_config(
                {
                    "workspace": {"root": tmp},
                    "email": {
                        "address": "alice@example.com",
                        "password": "secret-app-password",
                        "imap_host": "imap.example.com",
                        "imap_port": 993,
                        "smtp_host": "smtp.example.com",
                        "smtp_port": 465,
                        "use_ssl": True,
                    },
                },
                config_path=cfg_path,
            )

            # Verify UTF-8 without BOM
            raw_bytes = cfg_path.read_bytes()
            self.assertFalse(raw_bytes.startswith(b"\xef\xbb\xbf"))

            loaded = load_config(cfg_path)
            self.assertEqual(loaded["workspace"]["root"], tmp)
            self.assertEqual(loaded["email"]["address"], "alice@example.com")
            self.assertEqual(loaded["email"]["password"], "secret-app-password")

            # Verify redaction never leaks password
            safe = redact_config(loaded)
            self.assertEqual(safe["email"]["password"], "***")
            self.assertTrue(safe["email"]["has_password"])

            # Verify environment variable override
            old_ws = os.environ.get("HELM_WORKSPACE")
            old_port = os.environ.get("HELM_EMAIL_IMAP_PORT")
            try:
                os.environ["HELM_WORKSPACE"] = "/override/work"
                os.environ["HELM_EMAIL_IMAP_PORT"] = "1993"
                overridden = load_config(cfg_path)
                self.assertEqual(overridden["workspace"]["root"], "/override/work")
                self.assertEqual(overridden["email"]["imap_port"], 1993)
            finally:
                if old_ws is None:
                    os.environ.pop("HELM_WORKSPACE", None)
                else:
                    os.environ["HELM_WORKSPACE"] = old_ws
                if old_port is None:
                    os.environ.pop("HELM_EMAIL_IMAP_PORT", None)
                else:
                    os.environ["HELM_EMAIL_IMAP_PORT"] = old_port


class TestWorkspace(unittest.TestCase):
    def test_init_project_creates_dirs_and_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = init_project(tmp, "Demo Project")
            root = Path(tmp)
            for name in STANDARD_DIRS:
                self.assertTrue((root / name).is_dir())
            self.assertTrue((root / "README.md").is_file())
            self.assertTrue((root / "变更日志.md").is_file())
            self.assertEqual(set(res["created_dirs"]), set(STANDARD_DIRS))

            # Idempotent on second call
            res2 = init_project(tmp, "Demo Project")
            self.assertEqual(res2["created_dirs"], [])
            self.assertEqual(res2["created_files"], [])

    def test_append_changelog_reverse_chronological(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            append_changelog(tmp, "新建", "a.md", "First entry", date_str="2026-01-01", time_str="09:00")
            append_changelog(tmp, "修改", "a.md", "Second same-day", date_str="2026-01-01", time_str="10:30")
            append_changelog(tmp, "归档", "b.md", "Next day entry", date_str="2026-01-02", time_str="08:15")

            text = (Path(tmp) / "变更日志.md").read_text(encoding="utf-8")
            idx_day2 = text.index("## 2026-01-02")
            idx_day1 = text.index("## 2026-01-01")
            self.assertLess(idx_day2, idx_day1)

            idx_second = text.index("Second same-day")
            idx_first = text.index("First entry")
            self.assertLess(idx_second, idx_first)

    def test_list_missing_minutes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            init_project(tmp, "Demo")
            root = Path(tmp)
            (root / "会议转录" / "Weekly_2026-01-01.md").write_text("transcript 1", encoding="utf-8")
            (root / "会议转录" / "Sync_2026-01-02.md").write_text("transcript 2", encoding="utf-8")
            (root / "会议转录" / "Done_2026-01-03.md").write_text("transcript 3", encoding="utf-8")

            # Sync has only CN
            (root / "会议纪要" / "Sync_2026-01-02_中文纪要.md").write_text("cn", encoding="utf-8")
            # Done has both CN and EN
            (root / "会议纪要" / "Done_2026-01-03_中文纪要.md").write_text("cn", encoding="utf-8")
            (root / "会议纪要" / "Done_2026-01-03_英文纪要.md").write_text("en", encoding="utf-8")

            res = list_missing_minutes(tmp)
            self.assertEqual(res["total_transcripts"], 3)
            self.assertEqual(res["missing_count"], 2)
            by_name = {item["transcript"]: item for item in res["missing"]}
            self.assertTrue(by_name["Weekly_2026-01-01.md"]["missing_cn"])
            self.assertTrue(by_name["Weekly_2026-01-01.md"]["missing_en"])
            self.assertFalse(by_name["Sync_2026-01-02.md"]["missing_cn"])
            self.assertTrue(by_name["Sync_2026-01-02.md"]["missing_en"])


class TestEmailSafety(unittest.TestCase):
    def test_email_send_defaults_to_dry_run(self) -> None:
        cfg = {
            "email": {
                "address": "me@example.com",
                "password": "dummy",
                "imap_host": "imap.example.com",
                "smtp_host": "smtp.example.com",
            }
        }
        res = email_send(cfg, to="bob@example.com", subject="Hi", body="Hello")
        self.assertTrue(res["ok"])
        self.assertFalse(res["sent"])
        self.assertTrue(res["requires_confirmation"])

    def test_email_status_unconfigured(self) -> None:
        res = email_status({"email": {}}, verify_login=False)
        self.assertFalse(res["configured"])
        self.assertIn("address", res["missing_fields"])
        self.assertNotIn("password", res)


class TestMcpServerStdio(unittest.TestCase):
    def test_stdio_jsonrpc_handshake_and_tools(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        mcp_script = repo_root / "helm" / "mcp_server.py"

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            ws_dir = Path(tmp) / "ws"
            save_config({"workspace": {"root": str(ws_dir)}}, config_path=cfg_path)

            env = os.environ.copy()
            env["HELM_CONFIG"] = str(cfg_path)

            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "helm_init_project", "arguments": {"project_name": "TestProj"}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "helm_append_changelog",
                        "arguments": {"category": "新建", "targets": "doc.md", "summary": "Added doc"},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "helm_list_missing_minutes", "arguments": {}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {"name": "helm_doctor", "arguments": {}},
                },
            ]
            stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"

            proc = subprocess.run(
                [sys.executable, str(mcp_script)],
                input=stdin_payload,
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                timeout=15,
                check=True,
            )

            lines = [line for line in proc.stdout.splitlines() if line.strip()]
            self.assertEqual(len(lines), 6)  # notification produces no response
            responses = [json.loads(line) for line in lines]

            # 1: initialize
            self.assertEqual(responses[0]["id"], 1)
            self.assertEqual(responses[0]["result"]["serverInfo"]["name"], "helm")

            # 2: tools/list
            tool_names = {t["name"] for t in responses[1]["result"]["tools"]}
            expected = {
                "helm_doctor",
                "helm_init_project",
                "helm_append_changelog",
                "helm_list_missing_minutes",
                "helm_email_status",
                "helm_email_list_inbox",
                "helm_email_send",
                "helm_feishu_status",
            }
            self.assertEqual(tool_names, expected)

            # 3: init_project
            init_payload = json.loads(responses[2]["result"]["content"][0]["text"])
            self.assertEqual(init_payload["project_name"], "TestProj")
            self.assertTrue((ws_dir / "会议转录").is_dir())

            # 4: append_changelog
            log_payload = json.loads(responses[3]["result"]["content"][0]["text"])
            self.assertIn("Added doc", log_payload["row"])

            # 5: list_missing_minutes
            min_payload = json.loads(responses[4]["result"]["content"][0]["text"])
            self.assertEqual(min_payload["missing_count"], 0)

            # 6: doctor
            doc_payload = json.loads(responses[5]["result"]["content"][0]["text"])
            self.assertEqual(doc_payload["version"], "1.0.0")
            self.assertTrue(doc_payload["workspace"]["exists"])


if __name__ == "__main__":
    unittest.main()

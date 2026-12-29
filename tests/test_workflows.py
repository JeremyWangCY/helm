"""Local regression tests. Never use a real account or user config."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from helm.cli import main
from helm.config import load_config, save_config
from helm.connectors.email_imap import email_send, _open_imap
from helm.mcp_server import handle_request
from helm.workspace import init_project, list_missing_minutes


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.config = self.base / "config.json"
        self.root = self.base / "A"
        env = patch.dict(os.environ, {"HELM_CONFIG": str(self.config), "HOME": temp.name,
                                      "USERPROFILE": temp.name,
                                      "HELM_FEISHU_CLI": "nonexistent-helm-test"}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def cli(self, *args, code=0):
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            self.assertEqual(main(list(map(str, args))), code, out.getvalue())
        return out.getvalue()

    def call(self, name, **args):
        return handle_request({"id": 1, "method": "tools/call",
                               "params": {"name": name, "arguments": args}})["result"]

    def test_switch_and_override(self):
        self.cli("init", "A", "--root", self.root, "--activate", "--language", "en",
                 "--folder", "transcripts=Calls", "--output", "en")
        self.cli("init", "B", "--root", self.base / "B", "--activate")
        self.cli("workspace", "use", "A")
        (self.root / "Calls" / "sync.txt").touch()
        self.assertEqual(json.loads(self.cli("minutes", "missing"))["missing_count"], 1)
        (self.root / "Minutes" / "sync_英文纪要.md").touch()
        self.assertEqual(json.loads(self.cli("minutes", "missing"))["missing_count"], 0)
        self.cli("log", "--type", "note", "--files", "sync", "--summary", "recorded")
        self.assertIn("recorded", (self.root / "CHANGELOG.md").read_text(encoding="utf8"))
        with patch.dict(os.environ, HELM_WORKSPACE=str(self.base)):
            self.assertEqual(json.loads(self.cli("workspace", "list"))["effective_root"], str(self.base))
        self.cli("workspace", "use", "unknown", code=1)
        self.assertEqual(load_config()["workspace"]["root"], str(self.root))

    def test_preserve_workspace(self):
        init_project(self.root, "A")
        doc = self.root / "README.md"
        doc.write_text("keep")
        self.assertEqual(init_project(self.root, "A")["created_files"], [])
        with self.assertRaises(ValueError):
            init_project(self.root, "A", language="en")
        self.assertEqual(doc.read_text(), "keep")

    def test_invalid_folder(self):
        for name in ("..", "../outside", "README.md", "会议纪要", "C:invalid"):
            with self.assertRaises(ValueError):
                init_project(self.root, "A", folders={"transcripts": name})
        self.assertFalse(self.root.exists())

    def test_missing_root(self):
        self.cli("minutes", "missing", "--root", self.root, code=1)
        self.assertTrue(self.call("helm_list_missing_minutes", root=str(self.root))["isError"])

    def test_setup_no_env_persistence(self):
        answers = [str(self.root), "", "en", "zh", "auto", "y", "", "", "", ""]
        with patch.dict(os.environ, HELM_EMAIL_PASSWORD="env-only", HELM_WORKSPACE="temporary"):
            with patch("builtins.input", side_effect=answers):
                self.cli("setup")
            self.assertNotIn("env-only", self.config.read_text(encoding="utf8"))
            self.assertEqual(load_config()["email"]["password"], "env-only")
        self.assertEqual(load_config()["workspace"]["root"], str(self.root))

    def test_install_preserves_local_skills(self):
        target = self.base / ".agents" / "skills"
        existing = target / "helm-setup" / "SKILL.md"
        existing.parent.mkdir(parents=True)
        existing.write_text("local")
        answers = [str(self.root), "", "", "", "", "y", "", "", "", "", "y"]
        with patch("builtins.input", side_effect=answers):
            self.cli("setup", "--offer-skills")
        self.assertEqual(existing.read_text(), "local")
        self.assertEqual(len(list(target.glob("helm-*/SKILL.md"))), 6)

    def test_cancel(self):
        with patch("builtins.input", side_effect=[str(self.root), "", "", "", "", "n"]):
            self.cli("setup", code=2)
        self.assertFalse(self.root.exists())
        self.assertFalse(self.config.exists())

    def account(self):
        cfg = load_config(runtime=False)
        cfg["email"].update(address="user@example.org", password="test", imap_host="imap.invalid",
                            smtp_host="smtp.invalid")
        save_config(cfg)
        return cfg

    @patch("helm.connectors.email_imap.smtplib.SMTP_SSL")
    def test_preview_and_boolean(self, smtp):
        cfg = self.account()
        args = dict(to="test@example.org", subject="Example", body="Text")
        for value in ("false", "true", 1, None):
            self.assertTrue(self.call("helm_email_send", confirm=value, **args)["isError"])
            self.assertFalse(email_send(cfg, confirm=value, **args)["sent"])
        self.assertFalse(self.call("helm_email_send", **args)["isError"])
        smtp.assert_not_called()
        server = smtp.return_value.__enter__.return_value
        server.send_message.return_value = {}
        self.assertFalse(self.call("helm_email_send", confirm=True, **args)["isError"])
        server.send_message.assert_called_once()

    @patch("helm.connectors.email_imap._open_imap", side_effect=OSError("offline"))
    def test_failed_status(self, connect):
        self.account()
        self.cli("email", "status", "--offline")
        connect.assert_not_called()
        self.cli("email", "status", code=1)
        self.cli("doctor", "--verify-email", code=1)
        for tool in ("helm_email_list_inbox", "helm_email_status"):
            self.assertTrue(self.call(tool)["isError"])

    @patch("helm.connectors.email_imap.imaplib.IMAP4")
    def test_no_login_after_tls_failure(self, imap):
        client = imap.return_value
        client.starttls.side_effect = OSError("TLS failed")
        with self.assertRaises(OSError):
            _open_imap({"imap_host": "test.invalid", "use_ssl": False})
        client.login.assert_not_called()

    def test_mcp_layout(self):
        self.assertFalse(self.call("helm_init_project", root=str(self.root), project_name="A",
                                   language="en", output="zh")["isError"])
        (self.root / "Transcripts" / "sync.md").touch()
        (self.root / "Minutes" / "sync_中文纪要.md").touch()
        self.assertEqual(list_missing_minutes(self.root)["missing_count"], 0)

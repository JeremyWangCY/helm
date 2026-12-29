"""Unit and integration tests for Helm (pure Python stdlib)."""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from helm.config import list_projects, load_config, redact_config, save_config
from helm.connectors.email_imap import email_send, email_status
from helm.daily_report import build_daily_report
from helm.weekly_report import build_weekly_report
from helm.people import list_people, load_people, save_people
from helm.plan import load_major_plan, save_major_plan, upsert_milestone
from helm.portal import build_portal
from helm.reminder import (
    DEFAULT_AUMID,
    _build_toast_script,
    check_and_notify,
    ensure_windows_aumid,
    send_test_notification,
)
from helm.schedule import add_event, expand_schedule, load_schedule, save_schedule_data, upcoming_events, upsert_event
from helm.skills import discover_skill_targets, install_skills, render_skill_guide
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
                "helm_build_portal",
                "helm_schedule_list",
                "helm_schedule_add",
                "helm_schedule_upsert",
                "helm_people_list",
                "helm_project_list",
                "helm_build_daily_report",
                "helm_build_weekly_report",
                "helm_plan_list",
                "helm_plan_upsert",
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
            self.assertEqual(doc_payload["version"], "1.7.2")
            self.assertTrue(doc_payload["workspace"]["exists"])


class TestSchedule(unittest.TestCase):
    def test_add_load_env_override_and_upcoming(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sched_path = Path(tmp) / "schedule.json"
            old_env = os.environ.get("HELM_SCHEDULE")
            try:
                os.environ["HELM_SCHEDULE"] = str(sched_path)
                res1 = add_event("2026-06-01", "15:00", "Weekly Sync")
                self.assertTrue(res1["ok"])
                self.assertEqual(res1["event"]["weekday"], "周一")
                # Duplicate same date/time/title updates instead of duplicating
                res_dup = add_event("2026-06-01", "15:00", "Weekly Sync", weekday="Mon")
                self.assertTrue(res_dup["updated"])
                self.assertEqual(res_dup["total"], 1)

                add_event("2026-06-01", "14:40", "Past Sync")
                add_event("2026-06-01", "15:10", "Soon Sync")
                add_event("2026-06-01", "15:30", "Later Sync")

                loaded = load_schedule()
                self.assertEqual(len(loaded), 4)
                self.assertEqual([e["time"] for e in loaded], ["14:40", "15:00", "15:10", "15:30"])

                now = dt.datetime(2026, 6, 1, 14, 55)
                up = upcoming_events(lead_minutes=15, now=now)
                self.assertEqual([e["title"] for e in up], ["Weekly Sync", "Soon Sync"])
                self.assertEqual([e["minutes_until"] for e in up], [5, 15])
            finally:
                if old_env is None:
                    os.environ.pop("HELM_SCHEDULE", None)
                else:
                    os.environ["HELM_SCHEDULE"] = old_env

    def test_recurring_expansion_and_single_day_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sched_path = Path(tmp) / "schedule.json"
            rem_path = Path(tmp) / "reminded.json"
            save_schedule_data(
                recurring=[
                    {
                        "id": "mon-sync",
                        "title": "Weekly Sync",
                        "series": "Weekly Sync",
                        "weekday": 1,
                        "time": "15:00",
                        "duration_min": 60,
                        "color": "indigo",
                        "expected_attendees": [{"name": "Alex Morgan", "call_as": "Alex", "role": "Lead"}],
                        "expected_topics": ["Default recurring topic"],
                    }
                ],
                events=[],
                schedule_path=sched_path,
            )
            # Override only 2026-06-08 (Monday), leaving 2026-06-01 untouched
            upsert_event(
                {
                    "date": "2026-06-08",
                    "rule_id": "mon-sync",
                    "time": "15:00",
                    "title": "Weekly Sync",
                    "agenda": ["Special Q2 gate review"],
                    "meeting_id": "123 456 789",
                },
                schedule_path=sched_path,
            )
            expanded = expand_schedule("2026-06-01", "2026-06-14", schedule_path=sched_path)
            self.assertEqual(len(expanded), 2)
            first, second = expanded[0], expanded[1]
            self.assertEqual(first["date"], "2026-06-01")
            self.assertEqual(first["agenda"], [])
            self.assertEqual(first["expected_topics"], ["Default recurring topic"])
            self.assertEqual(second["date"], "2026-06-08")
            self.assertEqual(second["agenda"], ["Special Q2 gate review"])
            self.assertEqual(second["meeting_id"], "123 456 789")
            # Attendee inherited from recurring rule
            self.assertEqual(second["expected_attendees"][0]["call_as"], "Alex")

            # Reminder includes first agenda topic for recurring+override event
            sent: list[tuple[str, str]] = []
            res = check_and_notify(
                lead_minutes=15,
                now=dt.datetime(2026, 6, 8, 14, 50),
                schedule_path=sched_path,
                reminded_path=rem_path,
                notifier=lambda t, m: (sent.append((t, m)), {"ok": True, "method": "mock"})[1],
            )
            self.assertTrue(res["ok"])
            self.assertEqual(len(sent), 1)
            self.assertIn("Special Q2 gate review", sent[0][1])


class TestPortal(unittest.TestCase):
    def test_build_portal_default_and_configured_pinned(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "demo_ws"
            cfg_path = Path(tmp) / "config.json"
            sched_path = Path(tmp) / "schedule.json"
            init_project(root, "Demo")
            (root / "学习资料").mkdir(exist_ok=True)
            (root / "参考材料").mkdir(exist_ok=True)
            (root / "学习资料" / "guide.html").write_text("<h1>Guide</h1>", encoding="utf-8")
            (root / "学习资料" / "notes.md").write_text("# Plain Notes\n\nNo source header.\n", encoding="utf-8")
            (root / "参考材料" / "spec_2026-05-10.pdf").write_text("pdf", encoding="utf-8")
            (root / "会议转录" / "Sync_2026-06-01.md").write_text(
                "# Sync\n\n条目：10\n\n## 来源：2026-06-01_100000_abcdef123456.sqlite3\n",
                encoding="utf-8",
            )
            (root / "学习资料" / "~$temp.docx").write_text("temp", encoding="utf-8")
            (root / ".hidden").write_text("secret", encoding="utf-8")

            add_event("2026-06-01", "15:00", "Demo Meeting", schedule_path=sched_path)
            save_config({"workspace": {"root": str(root)}}, config_path=cfg_path)

            res = build_portal(
                config_path=cfg_path,
                schedule_path=sched_path,
                now=dt.datetime(2026, 6, 1, 10, 0),
            )
            self.assertTrue(res["ok"])
            out_file = Path(res["output"])
            self.assertTrue(out_file.is_file())
            self.assertEqual(res["schedule_count"], 1)
            self.assertEqual(res["teamsub_count"], 1)
            self.assertGreaterEqual(res["pinned_count"], 2)  # guide.html + 变更日志.md

            html_text = out_file.read_text(encoding="utf-8")
            self.assertIn("guide.html", html_text)
            self.assertIn("Demo Meeting", html_text)
            self.assertIn('rel="icon" type="image/svg+xml"', html_text)
            self.assertIn('class="brand-logo"', html_text)
            self.assertIn("projectSwitcherBtn", html_text)
            self.assertIn("shellWinControls", html_text)
            self.assertIn("__HELM_SHELL__", html_text)
            self.assertIn("renderCalendarView", html_text)
            self.assertIn("openBriefModal", html_text)
            self.assertIn("#3D6CE0", html_text)
            self.assertIn("#5B8DEF", html_text)
            self.assertIn('"teamsub_session": "2026-06-01_100000_abcdef123456"', html_text)
            self.assertIn("teamsub://open?session=", html_text)
            self.assertIn('"name": "notes.md"', html_text)
            # Plain markdown has empty teamsub_session
            import re as _re
            m = _re.search(r"const PORTAL = (\{.*?\});", html_text, _re.S)
            self.assertIsNotNone(m)
            portal_data = json.loads(m.group(1).replace("<\\/", "</"))
            by_name = {f["name"]: f for f in portal_data["files"]}
            self.assertEqual(by_name["Sync_2026-06-01.md"]["teamsub_session"], "2026-06-01_100000_abcdef123456")
            self.assertEqual(by_name["Sync_2026-06-01.md"]["biz_date"], "2026-06-01")
            self.assertEqual(by_name["notes.md"]["teamsub_session"], "")
            self.assertEqual(by_name["guide.html"]["cat"], "学习材料")
            self.assertEqual(by_name["guide.html"]["raw_cat"], "学习资料")
            self.assertEqual(by_name["spec_2026-05-10.pdf"]["cat"], "学习材料")
            self.assertEqual(by_name["spec_2026-05-10.pdf"]["raw_cat"], "参考材料")
            self.assertIn("data-file-src", html_text)
            self.assertIn("data-file-col", html_text)
            self.assertIn("data-toggle-recent-sort", html_text)
            self.assertIn("data-plan-col", html_text)
            self.assertIn("dailyDateBtn", html_text)
            self.assertNotIn("~$temp.docx", html_text)
            self.assertNotIn(".hidden", html_text)
            self.assertNotIn('"name": "工作导航台.html"', html_text)

            # Custom portal.pinned from config.json
            save_config(
                {
                    "workspace": {"root": str(root)},
                    "portal": {
                        "title": "Custom Hub",
                        "pinned": [{"file": "guide.html", "label": "Quick Guide", "category": "学习资料"}],
                    },
                },
                config_path=cfg_path,
            )
            res2 = build_portal(config_path=cfg_path, schedule_path=sched_path)
            self.assertEqual(res2["pinned_count"], 1)
            self.assertEqual(res2["title"], "Custom Hub")
            self.assertIn("Quick Guide", Path(res2["output"]).read_text(encoding="utf-8"))


class TestReminder(unittest.TestCase):
    def test_check_and_notify_window_and_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sched_path = Path(tmp) / "schedule.json"
            rem_path = Path(tmp) / "reminded.json"
            add_event("2026-06-01", "15:00", "Standup", schedule_path=sched_path)
            add_event("2026-06-01", "15:25", "Too Far", schedule_path=sched_path)
            add_event("2026-06-01", "14:50", "Already Past", schedule_path=sched_path)

            sent: list[tuple[str, str]] = []

            def fake_notify(title: str, message: str) -> dict:
                sent.append((title, message))
                return {"ok": True, "method": "mock"}

            now = dt.datetime(2026, 6, 1, 14, 52)
            first = check_and_notify(
                lead_minutes=15,
                now=now,
                schedule_path=sched_path,
                reminded_path=rem_path,
                notifier=fake_notify,
            )
            self.assertTrue(first["ok"])
            self.assertEqual(first["checked"], 1)
            self.assertEqual(len(first["notified"]), 1)
            self.assertEqual(len(sent), 1)
            self.assertIn("15:00", sent[0][0])
            self.assertIn("Standup", sent[0][1])
            self.assertIn("8 分钟", sent[0][1])

            # Second run in same window must deduplicate via reminded.json
            second = check_and_notify(
                lead_minutes=15,
                now=dt.datetime(2026, 6, 1, 14, 55),
                schedule_path=sched_path,
                reminded_path=rem_path,
                notifier=fake_notify,
            )
            self.assertTrue(second["ok"])
            self.assertEqual(len(second["notified"]), 0)
            self.assertEqual(len(second["skipped_reminded"]), 1)
            self.assertEqual(len(sent), 1)

            # Test notification helper
            t_res = send_test_notification(notifier=fake_notify)
            self.assertTrue(t_res["ok"])
            self.assertEqual(len(sent), 2)

            # Toast script uses custom Helm.WorkHub AUMID and includes appLogoOverride when logo_uri is provided
            self.assertEqual(DEFAULT_AUMID, "Helm.WorkHub")
            with_logo = _build_toast_script("Title", "Body", logo_uri="file:///C:/helm-icon.png")
            self.assertIn("Helm.WorkHub", with_logo)
            self.assertIn("appLogoOverride", with_logo)
            self.assertIn("file:///C:/helm-icon.png", with_logo)
            without_logo = _build_toast_script("Title", "Body", logo_uri="")
            self.assertIn("$logoUri = ''", without_logo)
            if sys.platform == "win32":
                aumid_res = ensure_windows_aumid()
                self.assertTrue(aumid_res["ok"])


class TestSkills(unittest.TestCase):
    def test_render_skill_guide(self) -> None:
        guide = render_skill_guide()
        self.assertIn("[helm:skill]", guide)
        self.assertIn("helm_build_portal", guide)
        self.assertIn("python -m helm.cli skill install", guide)

    def test_discover_and_install_skills(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            (fake_home / ".claude").mkdir()
            (fake_home / ".cursor").mkdir()

            targets = discover_skill_targets(home=fake_home)
            self.assertIn(fake_home / ".agents" / "skills", targets)
            self.assertIn(fake_home / ".claude" / "skills", targets)
            self.assertIn(fake_home / ".cursor" / "skills", targets)
            self.assertNotIn(fake_home / ".codex" / "skills", targets)

            res1 = install_skills(home=fake_home, overwrite=False)
            self.assertTrue(res1["ok"])
            self.assertEqual(len(res1["targets"]), 3)
            self.assertEqual(len(res1["skills"]), 6)
            for entry in res1["targets"]:
                self.assertEqual(len(entry["installed"]), 6)
                self.assertEqual(entry["skipped"], [])

            # Modify one installed skill and verify overwrite=False preserves it
            marker = fake_home / ".agents" / "skills" / "helm-setup" / "SKILL.md"
            marker.write_text("custom-local", encoding="utf-8")
            res2 = install_skills(home=fake_home, overwrite=False)
            self.assertEqual(marker.read_text(encoding="utf-8"), "custom-local")
            self.assertEqual(len(res2["targets"][0]["skipped"]), 6)

            # With overwrite=True it updates cleanly
            res3 = install_skills(home=fake_home, overwrite=True)
            self.assertNotEqual(marker.read_text(encoding="utf-8"), "custom-local")
            self.assertEqual(len(res3["targets"][0]["updated"]), 6)


class TestPeople(unittest.TestCase):
    def test_save_load_filter_and_portal_integration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            people_path = Path(tmp) / "people.json"
            root = Path(tmp) / "ws"
            cfg_path = Path(tmp) / "config.json"
            init_project(root, "Demo")
            save_config({"workspace": {"root": str(root)}}, config_path=cfg_path)

            payload = {
                "title": "Demo Org Map",
                "updated_at": "2026-06-01",
                "camps": [
                    {
                        "id": "client",
                        "name": "Client Team",
                        "tiers": [
                            {
                                "level": "L1",
                                "title": "L1 Chief Engineers",
                                "members": [
                                    {
                                        "name": "Alex Morgan",
                                        "alias": "Alex",
                                        "role": "Chief Engineer",
                                        "scope": "Architecture sign-off",
                                        "email": "alex@example.com",
                                        "tags": ["CE"],
                                    }
                                ],
                            },
                            {
                                "level": "L2",
                                "title": "L2 Module Managers",
                                "members": [
                                    {
                                        "name": "Jordan Lee",
                                        "alias": "Jordan",
                                        "role": "Systems Manager",
                                        "scope": "Baseline delivery",
                                        "email": "jordan@example.com",
                                        "tags": ["Systems"],
                                    }
                                ],
                            },
                        ],
                    }
                ],
            }

            old_env = os.environ.get("HELM_PEOPLE")
            try:
                os.environ["HELM_PEOPLE"] = str(people_path)
                save_people(payload)
                loaded = load_people()
                self.assertTrue(loaded["exists"])
                self.assertEqual(loaded["total"], 2)
                self.assertEqual(len(loaded["camps"][0]["tiers"]), 2)

                filtered = list_people(camp="client", query="jordan")
                self.assertEqual(filtered["total"], 1)
                self.assertEqual(filtered["camps"][0]["tiers"][0]["members"][0]["name"], "Jordan Lee")

                portal_res = build_portal(config_path=cfg_path)
                self.assertEqual(portal_res["people_count"], 2)
                html_text = Path(portal_res["output"]).read_text(encoding="utf-8")
                self.assertIn("Demo Org Map", html_text)
                self.assertIn("Alex Morgan", html_text)
                self.assertIn("tier-connector", html_text)
            finally:
                if old_env is None:
                    os.environ.pop("HELM_PEOPLE", None)
                else:
                    os.environ["HELM_PEOPLE"] = old_env


class TestDailyReport(unittest.TestCase):
    def test_build_daily_report_renders_html_and_json(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        example_path = repo_root / "templates" / "daily-report.example.json"
        payload = json.loads(example_path.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            init_project(ws, "Demo")
            (ws / "会议纪要" / "Weekly_Sync_2026-06-01_中文纪要.docx").write_text("cn", encoding="utf-8")
            (ws / "会议纪要" / "Weekly_Sync_2026-06-01_英文纪要.docx").write_text("en", encoding="utf-8")
            (ws / "会议转录" / "Weekly_Sync_2026-06-01.md").write_text(
                "# Weekly Sync\n\n## 来源：2026-06-01_100000_abcdef123456.sqlite3\n",
                encoding="utf-8",
            )
            res = build_daily_report(payload, workspace_root=ws)
            self.assertTrue(res["ok"])
            html_path = Path(res["html"])
            json_path = Path(res["json"])
            self.assertEqual(html_path.parent, ws / "日报")
            self.assertTrue(html_path.is_file())
            self.assertTrue(json_path.is_file())
            self.assertEqual(html_path.name, "2026-06-01_工作日报.html")
            self.assertEqual(json_path.name, "2026-06-01_工作日报.json")

            html_text = html_path.read_text(encoding="utf-8")
            self.assertIn("2026-06-01 工作日报", html_text)
            self.assertIn('class="brand-logo"', html_text)
            self.assertIn("← 返回工作导航台", html_text)
            self.assertIn("../%E5%B7%A5%E4%BD%9C%E5%AF%BC%E8%88%AA%E5%8F%B0.html", html_text)
            self.assertIn("../%E4%BC%9A%E8%AE%AE%E7%BA%AA%E8%A6%81/", html_text)
            self.assertIn("../%E5%8F%98%E6%9B%B4%E6%97%A5%E5%BF%97.md", html_text)
            self.assertIn("teamsub://open?session=2026-06-01_100000_abcdef123456", html_text)
            self.assertIn("复制路径", html_text)
            self.assertIn("#3D6CE0", html_text)
            self.assertIn("#5B8DEF", html_text)
            self.assertIn("Systems &amp; Schematic", html_text)
            self.assertIn("Confirm final fuse rating report", html_text)
            self.assertIn("已跳过", html_text)
            self.assertIn("次日催办微信（一键复制）", html_text)
            self.assertIn("核验依据（不随复制）", html_text)
            self.assertIn("data-copy-followup", html_text)
            self.assertIn("FOLLOWUP_MSGS", html_text)


class TestMajorPlanAndDailyBoard(unittest.TestCase):
    def test_major_plan_and_portal_daily_board(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        plan_tpl = json.loads((repo_root / "templates" / "major-plan.example.json").read_text(encoding="utf-8"))
        report_tpl = json.loads((repo_root / "templates" / "daily-report.example.json").read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            cfg_path = Path(tmp) / "config.json"
            plan_path = Path(tmp) / "major_plan.json"
            init_project(ws, "Demo")
            save_config({"workspace": {"root": str(ws)}}, config_path=cfg_path)

            old_env = os.environ.get("HELM_MAJOR_PLAN")
            try:
                os.environ["HELM_MAJOR_PLAN"] = str(plan_path)
                save_major_plan(plan_tpl)
                upsert_milestone(
                    {
                        "program": "Model-A",
                        "code": "PR-ECR",
                        "name": "Prototype Release ECR Freeze",
                        "level": "P1",
                        "phase": "Prototype",
                        "baseline_date": "2026-06-15",
                        "forecast_date": "2026-06-20",
                        "status": "延期风险",
                    }
                )
                loaded = load_major_plan(today=dt.date(2026, 6, 1))
                self.assertEqual(loaded["default_program"], "Model-A")
                self.assertEqual(loaded["programs"], ["Model-A", "Model-B"])
                self.assertEqual(loaded["summary"]["total"], 7)
                self.assertEqual(loaded["summary"]["completed"], 3)
                self.assertEqual(loaded["summary"]["delayed"], 1)
                self.assertEqual(loaded["summary"]["next_p0"]["code"], "EP")
                self.assertEqual(loaded["summary"]["next_p0"]["program"], "Model-A")

                # Build two daily reports under workspace
                build_daily_report(report_tpl, workspace_root=ws, config_path=cfg_path)
                day2 = dict(report_tpl)
                day2["date"] = "2026-06-02"
                day2["headline"] = "Day 2 progress summary"
                build_daily_report(day2, workspace_root=ws, config_path=cfg_path)

                portal_res = build_portal(config_path=cfg_path, now=dt.datetime(2026, 6, 2, 10, 0))
                self.assertEqual(portal_res["plan_count"], 7)
                self.assertEqual(portal_res["daily_report_count"], 2)
                html_text = Path(portal_res["output"]).read_text(encoding="utf-8")
                self.assertIn("renderPlanView", html_text)
                self.assertIn("data-plan-prog", html_text)
                self.assertIn("renderDailyReportView", html_text)
                self.assertIn("data-copy-followup", html_text)
                self.assertIn("dailyCalPopover", html_text)
                self.assertIn("data-min-lang", html_text)
                self.assertIn("Day 2 progress summary", html_text)
                self.assertIn("Production Try-Out", html_text)
                # Empty 周报 dir stays in sidebar categories when no weekly report exists; 日报 is not duplicated
                cat_match = re.search(r'"categories":\s*(\[[^\]]*\])', html_text)
                self.assertIsNotNone(cat_match)
                cats = json.loads(cat_match.group(1))
                self.assertIn("周报", cats)
                self.assertNotIn("日报", cats)
                self.assertNotIn("renderFileSortBar", html_text)
                self.assertIn('data-plan-col="baseline"', html_text)
                self.assertIn('data-file-col="name"', html_text)

                # Build a weekly report + a minimal DOCX to test weekly board & in-app DOCX preview
                import zipfile
                docx_path = ws / "会议纪要" / "demo_minutes.docx"
                with zipfile.ZipFile(docx_path, "w") as zf:
                    zf.writestr(
                        "word/document.xml",
                        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                        "<w:body><w:p><w:r><w:t>Hello DOCX Preview Content</w:t></w:r></w:p>"
                        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>ColA</w:t></w:r></w:p></w:tc>"
                        "<w:tc><w:p><w:r><w:t>ColB</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>",
                    )
                weekly_tpl = json.loads((repo_root / "templates" / "weekly-report.example.json").read_text(encoding="utf-8"))
                wres = build_weekly_report(weekly_tpl, workspace_root=ws, config_path=cfg_path)
                self.assertTrue(wres["ok"])
                w_html = Path(wres["html"]).read_text(encoding="utf-8")
                self.assertIn("2026-W23 工作周报", w_html)
                self.assertIn("cp-strip", w_html)
                self.assertIn("事实与影响", w_html)
                self.assertIn("处置动作", w_html)
                self.assertIn("复制纯文本", w_html)
                self.assertIn("../%E5%B7%A5%E4%BD%9C%E5%AF%BC%E8%88%AA%E5%8F%B0.html", w_html)

                portal_res2 = build_portal(config_path=cfg_path, now=dt.datetime(2026, 6, 2, 10, 0))
                self.assertEqual(portal_res2["weekly_report_count"], 1)
                html_text2 = Path(portal_res2["output"]).read_text(encoding="utf-8")
                self.assertIn("renderWeeklyReportView", html_text2)
                self.assertIn("Hello DOCX Preview Content", html_text2)
                cat_match2 = re.search(r'"categories":\s*(\[[^\]]*\])', html_text2)
                cats2 = json.loads(cat_match2.group(1))
                self.assertNotIn("周报", cats2)
                # Transcripts must appear before Minutes
                self.assertLess(cats2.index("会议转录"), cats2.index("会议纪要"))
                self.assertIn("missingMinutes", html_text2)
                self.assertIn("查漏补缺", html_text2)
                self.assertIn("复制补齐指令", html_text2)
            finally:
                if old_env is None:
                    os.environ.pop("HELM_MAJOR_PLAN", None)
                else:
                    os.environ["HELM_MAJOR_PLAN"] = old_env


if __name__ == "__main__":
    unittest.main()

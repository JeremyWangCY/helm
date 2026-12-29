"""Command-line interface for Helm."""

from __future__ import annotations

import argparse
import datetime as dt
import getpass
import json
from pathlib import Path
import shutil
import sys
from typing import Any

# Support direct script execution as well as module execution
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helm import __version__
from helm.config import (
    EMAIL_PRESETS,
    get_config_path,
    list_projects,
    load_config,
    redact_config,
    save_config,
)
from helm.connectors.email_imap import email_list_inbox, email_status
from helm.connectors.feishu import feishu_status
from helm.connectors.wechat import wechat_status
from helm.daily_report import build_daily_report
from helm.weekly_report import build_weekly_report
from helm.people import list_people
from helm.plan import load_major_plan, upsert_milestone
from helm.portal import build_portal
from helm.reminder import check_and_notify, install_windows_task, send_test_notification
from helm.schedule import add_event, expand_schedule, load_schedule, upcoming_events, upsert_event
from helm.skills import install_skills, render_skill_guide
from helm.workspace import OUTPUTS, append_changelog, init_project, layout, list_missing_minutes


def run_doctor(cfg: dict[str, Any], verify_email_login: bool = False) -> dict[str, Any]:
    ws_root = str(cfg.get("workspace", {}).get("root", "")).strip()
    ws_path = Path(ws_root).expanduser() if ws_root else None
    email = email_status(cfg, verify_login=verify_email_login)
    return {
        "ok": not verify_email_login or email.get("connected", False),
        "hosts": {name: shutil.which(name) is not None for name in ("claude", "codex", "cursor", "antigravity", "opencode")},
        "version": __version__,
        "config_path": str(get_config_path()),
        "config_exists": get_config_path().is_file(),
        "workspace": {
            "root": ws_root,
            "exists": bool(ws_path and ws_path.is_dir()),
            "layout": layout(ws_path) if ws_path and ws_path.is_dir() else None,
        },
        "email": email,
        "feishu": feishu_status(cfg),
        "wechat": wechat_status(cfg),
        "config_preview": redact_config(cfg),
    }


def _register(cfg, name, root, **options):
    ws = cfg["workspace"]
    projects = ws["projects"]
    path = str(Path(root).expanduser().resolve())
    name = name.strip()
    if not name or (name in projects and projects[name] != path):
        raise ValueError("Choose a unique, nonempty project name")
    if ws["root"]:
        previous = Path(ws["root"]).expanduser().resolve()
        if str(previous) != path and str(previous) not in projects.values():
            key = previous.name or "previous"
            while key in projects or key == name:
                key += "-old"
            projects[key] = str(previous)
    result = init_project(path, name, **options)
    projects[name] = ws["root"] = path
    return result


def _offer_skills() -> None:
    if input("Install missing Helm skills into detected agent skill directories? [y/N] ").strip().lower() != "y":
        return
    res = install_skills(overwrite=False)
    if not res.get("ok"):
        print(res.get("error", "Install skills from the Helm checkout."))
        return
    for entry in res.get("targets", []):
        for name in entry.get("installed", []):
            print(f"Installed {Path(entry['target']) / name}")
        for name in entry.get("skipped", []):
            print(f"Skipped existing {Path(entry['target']) / name}")


def _interactive_setup() -> int:
    print(f"=== Helm Setup Wizard (v{__version__}) ===")
    cfg = load_config(runtime=False)
    ws = cfg["workspace"]
    print("[Stage 1/4] Workspace & Project")
    default = ws["root"] or str(Path.home() / "HelmWork")
    root = Path(input(f"Workspace root [{default}]: ").strip() or default).expanduser().resolve()
    name = next((k for k, v in ws["projects"].items() if v == str(root)), root.name or "work")
    project = input(f"Project [{name}]: ").strip() or name
    current = layout(root)
    lang = input(f"Folders zh/en [{current['language']}]: ").strip() or current["language"]
    output = input(f"Minutes zh/en/both [{current['output']}]: ").strip() or current["output"]
    interaction = input(f"Agent language auto/zh/en [{ws['interaction']}]: ").strip() or ws["interaction"]
    if interaction not in ("auto", "zh", "en"):
        raise ValueError("Choose auto, zh or en")
    ws["interaction"] = interaction
    if input(f"Create missing files in {root} and save local settings? [y/N] ").lower() != "y":
        print("Setup cancelled.")
        return 2
    _register(cfg, project, root, language=lang, output=output)

    # Stage 2: Email
    print("\n[Stage 2/4] Email (IMAP / SMTP)")
    preset_keys = list(EMAIL_PRESETS.keys())
    for idx, key in enumerate(preset_keys, 1):
        print(f"  {idx}. {EMAIL_PRESETS[key]['label']}")
    print("  7. Custom IMAP/SMTP")
    print("  0. Skip / keep current")
    choice = input("Select email provider [0]: ").strip() or "0"
    if choice not in {"0", "1", "2", "3", "4", "5", "6", "7"}:
        raise ValueError("Choose a provider from 0 to 7")
    old_account = tuple(cfg["email"][k] for k in ("address", "imap_host", "smtp_host"))
    if choice in {"1", "2", "3", "4", "5", "6"}:
        preset = EMAIL_PRESETS[preset_keys[int(choice) - 1]]
        cfg["email"]["imap_host"] = preset["imap_host"]
        cfg["email"]["imap_port"] = preset["imap_port"]
        cfg["email"]["smtp_host"] = preset["smtp_host"]
        cfg["email"]["smtp_port"] = preset["smtp_port"]
        cfg["email"]["use_ssl"] = preset["use_ssl"]
        addr = input(f"Email address [{cfg['email'].get('address', '')}]: ").strip()
        if addr:
            cfg["email"]["address"] = addr
    elif choice == "7":
        addr = input(f"Email address [{cfg['email'].get('address', '')}]: ").strip()
        if addr:
            cfg["email"]["address"] = addr
        imap_h = input(f"IMAP host [{cfg['email'].get('imap_host', '')}]: ").strip()
        if imap_h:
            cfg["email"]["imap_host"] = imap_h
        imap_p = input(f"IMAP port [{cfg['email'].get('imap_port', 993)}]: ").strip()
        if imap_p.isdigit():
            cfg["email"]["imap_port"] = int(imap_p)
        smtp_h = input(f"SMTP host [{cfg['email'].get('smtp_host', '')}]: ").strip()
        if smtp_h:
            cfg["email"]["smtp_host"] = smtp_h
        smtp_p = input(f"SMTP port [{cfg['email'].get('smtp_port', 465)}]: ").strip()
        if smtp_p.isdigit():
            cfg["email"]["smtp_port"] = int(smtp_p)
        cfg["email"]["use_ssl"] = input("Use implicit TLS? [Y/n] ").lower() != "n"
    if choice != "0":
        if old_account != tuple(cfg["email"][k] for k in ("address", "imap_host", "smtp_host")):
            cfg["email"]["password"] = ""
        pwd = getpass.getpass("App password (stored in plain JSON, Enter to skip/keep): ")
        if pwd:
            cfg["email"]["password"] = pwd

    # Stage 3: Feishu & WeChat
    print("\n[Stage 3/4] Feishu & Optional WeChat Bridge")
    feishu_cli = input(f"Feishu CLI command [{cfg['feishu'].get('cli', 'lark-cli')}]: ").strip()
    if feishu_cli:
        cfg["feishu"]["cli"] = feishu_cli
    wc_dir = input(f"Optional WeChat decrypted data_dir [{cfg['wechat'].get('data_dir', '')}]: ").strip()
    if wc_dir:
        cfg["wechat"]["data_dir"] = wc_dir
    wc_entry = input(f"Optional WeChat CLI entry [{cfg['wechat'].get('cli_entry', '')}]: ").strip()
    if wc_entry:
        cfg["wechat"]["cli_entry"] = wc_entry

    saved_path = save_config(cfg)
    print(f"\nSaved config to {saved_path}")

    # Stage 4: MCP snippet
    mcp_path = Path(__file__).resolve().parent / "mcp_server.py"
    print("\n[Stage 4/4] MCP Server Configuration Snippet")
    snippet = {
        "mcpServers": {
            "helm": {
                "command": sys.executable,
                "args": [str(mcp_path)],
            }
        }
    }
    print(json.dumps(snippet, ensure_ascii=False, indent=2))
    print(f'Claude Code: claude mcp add helm -- "{sys.executable}" "{mcp_path}"')
    print('[mcp_servers.helm]')
    print(f"command = {json.dumps(sys.executable, ensure_ascii=False)}")
    print(f"args = {json.dumps([str(mcp_path)], ensure_ascii=False)}")
    return 0


def _resolve_root(explicit_root: str | None, cfg: dict[str, Any]) -> str:
    if explicit_root:
        return explicit_root
    root = str(cfg.get("workspace", {}).get("root", "")).strip()
    if not root:
        raise SystemExit("Workspace root is not configured. Pass --root or run 'helm setup'.")
    return root


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="helm", description="Helm personal work hub CLI")
    parser.add_argument("--version", action="version", version=f"helm {__version__}")
    sub = parser.add_subparsers(dest="command")

    setup = sub.add_parser("setup", help="Interactive setup wizard")
    setup.add_argument("--offer-skills", action="store_true", help="Offer to install missing skills from checkout")

    p_doctor = sub.add_parser("doctor", help="Check Helm configuration and connectors")
    p_doctor.add_argument("--verify-email", action="store_true", help="Attempt live IMAP login")

    p_init = sub.add_parser("init", help="Initialize standard project workspace folders")
    p_init.add_argument("project", help="Project name")
    p_init.add_argument("--root", help="Target workspace root directory")

    p_log = sub.add_parser("log", help="Prepend an entry to 变更日志.md")
    p_log.add_argument("--type", dest="category", required=True, help="Change type (e.g. 新建/修改/纪要生成)")
    p_log.add_argument("--files", dest="targets", required=True, help="Affected files or directories")
    p_log.add_argument("--summary", required=True, help="Concise one-line summary")
    p_log.add_argument("--note", default="", help="Optional remark")
    p_log.add_argument("--root", help="Workspace root override")

    p_email = sub.add_parser("email", help="Email status and inbox listing")
    email_sub = p_email.add_subparsers(dest="email_cmd")
    p_estatus = email_sub.add_parser("status", help="Check email config and IMAP login")
    p_estatus.add_argument("--offline", action="store_true", help="Skip live IMAP login")
    p_einbox = email_sub.add_parser("inbox", help="List recent inbox headers")
    p_einbox.add_argument("--limit", type=int, default=10)
    p_einbox.add_argument("--keyword", default="")
    p_einbox.add_argument("--unread", action="store_true")

    p_min = sub.add_parser("minutes", help="Meeting minutes utilities")
    min_sub = p_min.add_subparsers(dest="minutes_cmd")
    p_missing = min_sub.add_parser("missing", help="Find transcripts missing bilingual minutes")
    p_missing.add_argument("--root", help="Workspace root override")

    p_portal = sub.add_parser("portal", help="Build offline HTML workspace portal")
    p_portal.add_argument("--root", help="Workspace root override")
    p_portal.add_argument("--output", help="Output HTML filename inside workspace")
    p_portal.add_argument("--title", help="Portal page title override")

    p_sched = sub.add_parser("schedule", help="Manage meeting schedule (~/.helm/schedule.json)")
    sched_sub = p_sched.add_subparsers(dest="schedule_cmd")
    p_slist = sched_sub.add_parser("list", help="List scheduled meetings")
    p_slist.add_argument("--upcoming", action="store_true", help="Only show upcoming meetings within lead window")
    p_slist.add_argument("--expand", action="store_true", help="Expand recurring rules + overrides for a date range")
    p_slist.add_argument("--days", type=int, default=7, help="Number of days for --expand (default: 7)")
    p_slist.add_argument("--lead-minutes", type=int, default=15, help="Lead window in minutes for --upcoming")
    p_sadd = sched_sub.add_parser("add", help="Add or update a scheduled meeting")
    p_sadd.add_argument("--date", required=True, help="Meeting date (YYYY-MM-DD)")
    p_sadd.add_argument("--time", required=True, help="Meeting start time (HH:MM)")
    p_sadd.add_argument("--title", required=True, help="Meeting title")
    p_sadd.add_argument("--weekday", default="", help="Optional weekday label (auto-computed if omitted)")
    p_supsert = sched_sub.add_parser("upsert", help="Upsert a structured event/override from JSON string")
    p_supsert.add_argument("--json", dest="payload_json", required=True, help="JSON object describing the event")

    p_proj = sub.add_parser("projects", help="List configured projects")
    proj_sub = p_proj.add_subparsers(dest="projects_cmd")
    proj_sub.add_parser("list", help="List projects from ~/.helm/config.json")

    p_rep = sub.add_parser("report", help="Render structured daily or weekly work report HTML")
    rep_sub = p_rep.add_subparsers(dest="report_cmd")
    p_rbuild = rep_sub.add_parser("build", help="Render daily report HTML from a JSON file")
    p_rbuild.add_argument("--input", dest="input_json", required=True, help="Path to structured daily report JSON")
    p_rbuild.add_argument("--output-dir", default="", help="Optional output directory override")
    p_rweek = rep_sub.add_parser("weekly", help="Render weekly report HTML from a JSON file")
    p_rweek.add_argument("--input", dest="input_json", required=True, help="Path to structured weekly report JSON")
    p_rweek.add_argument("--output-dir", default="", help="Optional output directory override")

    p_plan = sub.add_parser("plan", help="Inspect or update Major Plan milestones (~/.helm/major_plan.json)")
    plan_sub = p_plan.add_subparsers(dest="plan_cmd")
    plan_sub.add_parser("list", help="List project milestones and summary")
    p_pupsert = plan_sub.add_parser("upsert", help="Upsert a milestone entry from JSON string")
    p_pupsert.add_argument("--json", dest="payload_json", required=True, help="JSON object describing the milestone")

    p_people = sub.add_parser("people", help="Inspect hierarchical people directory (~/.helm/people.json)")
    people_sub = p_people.add_subparsers(dest="people_cmd")
    p_plist = people_sub.add_parser("list", help="List people by camp and tier")
    p_plist.add_argument("--camp", default="", help="Filter by camp name or id")
    p_plist.add_argument("--query", default="", help="Filter by name, alias, role, scope, or email")

    p_rem = sub.add_parser("remind", help="Windows desktop meeting reminder")
    rem_sub = p_rem.add_subparsers(dest="remind_cmd")
    p_rcheck = rem_sub.add_parser("check", help="Check upcoming meetings and send toast reminders")
    p_rcheck.add_argument("--lead-minutes", type=int, default=15, help="Lead window in minutes (default: 15)")
    rem_sub.add_parser("test", help="Send a test Windows toast notification")
    p_rinst = rem_sub.add_parser("install", help="Register Windows Scheduled Task (HelmMeetingReminder)")
    p_rinst.add_argument("--repo-root", help="Helm repository root path")
    p_rinst.add_argument("--lead-minutes", type=int, default=15, help="Lead window in minutes (default: 15)")
    p_rinst.add_argument("--interval", type=int, default=5, help="Check interval in minutes (default: 5)")

    p_skill = sub.add_parser("skill", help="Print Helm agent usage guide or install bundled skills")
    skill_sub = p_skill.add_subparsers(dest="skill_cmd")
    skill_sub.add_parser("show", help="Print Helm CLI/MCP/workflow guide")
    p_skinst = skill_sub.add_parser("install", help="Sync skills/helm-* into detected agent skill directories")
    p_skinst.add_argument("--force", action="store_true", help="Overwrite existing installed Helm skill directories")
    p_skinst.add_argument("--target", action="append", default=[], help="Explicit target directory (repeatable)")

    p_init.add_argument("--language", choices=("zh", "en"))
    p_init.add_argument("--output", choices=OUTPUTS)
    p_init.add_argument("--folder", action="append", default=[], metavar="KEY=NAME")
    p_init.add_argument("--activate", action="store_true", help="Register and select this project")
    workspace = sub.add_parser("workspace", help="List or select registered projects")
    commands = workspace.add_subparsers(dest="action", required=True)
    commands.add_parser("list")
    commands.add_parser("use").add_argument("name")
    return parser


def _run(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 0

    if args.command == "setup":
        status = _interactive_setup()
        if status == 0 and args.offer_skills:
            _offer_skills()
        return status

    if args.command == "skill":
        if args.skill_cmd in (None, "show"):
            print(render_skill_guide())
            return 0
        if args.skill_cmd == "install":
            res = install_skills(targets=args.target or None, overwrite=args.force)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1
        return 0

    if args.command == "workspace":
        stored = load_config(runtime=False)
        ws = stored["workspace"]
        if args.action == "use":
            root = ws["projects"].get(args.name)
            if not root or not Path(root).is_dir():
                raise ValueError("Unknown or missing project. Run workspace list.")
            layout(root)
            ws["root"] = root
            save_config(stored)
        print(json.dumps({**ws, "effective_root": load_config()["workspace"]["root"]}, ensure_ascii=False, indent=2))
        return 0

    cfg = load_config()
    if args.command == "doctor":
        result = run_doctor(cfg, verify_email_login=args.verify_email)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1

    if args.command == "init":
        root = args.root or cfg["workspace"].get("root") or str(Path.cwd())
        folders = dict(pair.split("=", 1) for pair in args.folder)
        options = dict(language=args.language, output=args.output, folders=folders)
        if args.activate:
            if not args.root:
                raise ValueError("Provide --root when using --activate")
            stored = load_config(runtime=False)
            res = _register(stored, args.project, root, **options)
            save_config(stored)
            res["effective_root"] = load_config()["workspace"]["root"]
        else:
            res = init_project(root, args.project, **options)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "log":
        root = _resolve_root(args.root, cfg)
        res = append_changelog(root, args.category, args.targets, args.summary, args.note)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "email":
        if args.email_cmd == "status":
            res = email_status(cfg, verify_login=not args.offline)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("configured" if args.offline else "connected") else 1
        if args.email_cmd == "inbox":
            res = email_list_inbox(cfg, limit=args.limit, keyword=args.keyword, unread_only=args.unread)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1
        parser.parse_args(["email", "--help"])
        return 0

    if args.command == "minutes":
        if args.minutes_cmd == "missing":
            root = _resolve_root(args.root, cfg)
            res = list_missing_minutes(root)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res["transcripts_dir_exists"] else 1
        parser.parse_args(["minutes", "--help"])
        return 0

    if args.command == "portal":
        root = _resolve_root(args.root, cfg)
        res = build_portal(root, output_name=args.output, title=args.title)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.command == "schedule":
        if args.schedule_cmd == "list":
            if args.upcoming:
                events = upcoming_events(lead_minutes=args.lead_minutes)
            elif args.expand:
                today = dt.date.today()
                events = expand_schedule(today, today + dt.timedelta(days=max(0, args.days - 1)))
            else:
                events = load_schedule()
            print(json.dumps({"ok": True, "count": len(events), "events": events}, ensure_ascii=False, indent=2))
            return 0
        if args.schedule_cmd == "add":
            res = add_event(args.date, args.time, args.title, weekday=args.weekday)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1
        if args.schedule_cmd == "upsert":
            data = json.loads(args.payload_json)
            if not isinstance(data, dict):
                raise ValueError("--json must be a JSON object")
            res = upsert_event(data)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1
        parser.parse_args(["schedule", "--help"])
        return 0

    if args.command == "projects":
        if args.projects_cmd == "list":
            projs = list_projects(cfg)
            print(json.dumps({"ok": True, "count": len(projs), "projects": projs}, ensure_ascii=False, indent=2))
            return 0
        parser.parse_args(["projects", "--help"])
        return 0

    if args.command == "report":
        if args.report_cmd == "build":
            raw = Path(args.input_json).expanduser().read_text(encoding="utf-8-sig")
            payload = json.loads(raw)
            res = build_daily_report(payload, output_dir=args.output_dir or None)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1
        if args.report_cmd == "weekly":
            raw = Path(args.input_json).expanduser().read_text(encoding="utf-8-sig")
            payload = json.loads(raw)
            res = build_weekly_report(payload, output_dir=args.output_dir or None)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1
        parser.parse_args(["report", "--help"])
        return 0

    if args.command == "plan":
        if args.plan_cmd == "list":
            res = load_major_plan()
            print(json.dumps({"ok": True, **res}, ensure_ascii=False, indent=2))
            return 0
        if args.plan_cmd == "upsert":
            data = json.loads(args.payload_json)
            if not isinstance(data, dict):
                raise ValueError("--json must be a JSON object")
            res = upsert_milestone(data)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1
        parser.parse_args(["plan", "--help"])
        return 0

    if args.command == "people":
        if args.people_cmd == "list":
            res = list_people(camp=args.camp, query=args.query)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        parser.parse_args(["people", "--help"])
        return 0

    if args.command == "remind":
        if args.remind_cmd == "check":
            res = check_and_notify(lead_minutes=args.lead_minutes)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1
        if args.remind_cmd == "test":
            res = send_test_notification()
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1
        if args.remind_cmd == "install":
            res = install_windows_task(
                repo_root=args.repo_root,
                lead_minutes=args.lead_minutes,
                interval_minutes=args.interval,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res.get("ok") else 1
        parser.parse_args(["remind", "--help"])
        return 0

    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return _run(argv)
    except (ValueError, OSError, EOFError) as exc:
        print(f"Helm: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

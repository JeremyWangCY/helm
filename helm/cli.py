"""Command-line interface for Helm."""

from __future__ import annotations

import argparse
import getpass
import json
from pathlib import Path
import sys
from typing import Any

# Support direct script execution as well as module execution
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helm import __version__
from helm.config import (
    EMAIL_PRESETS,
    get_config_path,
    load_config,
    redact_config,
    save_config,
)
from helm.connectors.email_imap import email_list_inbox, email_status
from helm.connectors.feishu import feishu_status
from helm.connectors.wechat import wechat_status
from helm.workspace import append_changelog, init_project, list_missing_minutes


def run_doctor(cfg: dict[str, Any], verify_email_login: bool = False) -> dict[str, Any]:
    ws_root = str(cfg.get("workspace", {}).get("root", "")).strip()
    ws_path = Path(ws_root).expanduser() if ws_root else None
    return {
        "version": __version__,
        "config_path": str(get_config_path()),
        "config_exists": get_config_path().is_file(),
        "workspace": {
            "root": ws_root,
            "exists": bool(ws_path and ws_path.is_dir()),
        },
        "email": email_status(cfg, verify_login=verify_email_login),
        "feishu": feishu_status(cfg),
        "wechat": wechat_status(cfg),
        "config_preview": redact_config(cfg),
    }


def _interactive_setup() -> int:
    print(f"=== Helm Setup Wizard (v{__version__}) ===\n")
    cfg = load_config()

    # Stage 1: Workspace
    print("[Stage 1/4] Workspace & Project")
    current_root = cfg["workspace"].get("root", "") or str(Path.cwd() / "work")
    ws_root = input(f"Workspace root [{current_root}]: ").strip() or current_root
    project_name = input("Initial project name (leave blank to skip init): ").strip()
    cfg["workspace"]["root"] = ws_root
    if project_name:
        res = init_project(ws_root, project_name)
        print(f"  Initialized: {res['root']} (dirs: {res['created_dirs']}, files: {res['created_files']})")

    # Stage 2: Email
    print("\n[Stage 2/4] Email (IMAP / SMTP)")
    preset_keys = list(EMAIL_PRESETS.keys())
    for idx, key in enumerate(preset_keys, 1):
        print(f"  {idx}. {EMAIL_PRESETS[key]['label']}")
    print("  7. Custom IMAP/SMTP")
    print("  0. Skip / keep current")
    choice = input("Select email provider [0]: ").strip() or "0"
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
        pwd = getpass.getpass("Auth code / app password (hidden, Enter to keep current): ")
        if pwd:
            cfg["email"]["password"] = pwd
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
        pwd = getpass.getpass("Auth code / app password (hidden, Enter to keep current): ")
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

    sub.add_parser("setup", help="Interactive setup wizard")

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

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 0

    if args.command == "setup":
        return _interactive_setup()

    cfg = load_config()

    if args.command == "doctor":
        print(json.dumps(run_doctor(cfg, verify_email_login=args.verify_email), ensure_ascii=False, indent=2))
        return 0

    if args.command == "init":
        root = args.root or cfg["workspace"].get("root") or str(Path.cwd())
        res = init_project(root, args.project)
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
            return 0 if res.get("configured") else 1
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
            return 0
        parser.parse_args(["minutes", "--help"])
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

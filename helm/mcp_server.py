"""Standard JSON-RPC 2.0 stdio MCP Server for Helm (pure Python stdlib).

All diagnostic logs go strictly to stderr; stdout is reserved exclusively for JSON-RPC frames.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any

# Support direct execution via `python path/to/helm/mcp_server.py`
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helm import __version__
from helm.cli import run_doctor
from helm.config import list_projects, load_config
from helm.connectors.email_imap import email_list_inbox, email_send, email_status
from helm.connectors.feishu import feishu_status
from helm.daily_report import build_daily_report
from helm.weekly_report import build_weekly_report
from helm.people import list_people
from helm.plan import load_major_plan, upsert_milestone
from helm.portal import build_portal
from helm.schedule import add_event, expand_schedule, load_schedule, upcoming_events, upsert_event
from helm.workspace import append_changelog, init_project, list_missing_minutes

PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "helm_doctor",
        "description": "Inspect Helm configuration, workspace status, email config, Feishu CLI, and optional WeChat bridge.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "verify_email_login": {
                    "type": "boolean",
                    "description": "When true, test live IMAP login (default: false).",
                    "default": False,
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_init_project",
        "description": "With user approval, create missing workspace files and directories. Does not switch projects.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "language": {"type": "string", "enum": ["zh", "en"]},
                "output": {"type": "string", "enum": ["both", "zh", "en"]},
                "folders": {"type": "object", "description": "Optional names for transcripts, minutes, tables, reports, study."},
                "project_name": {"type": "string", "description": "Display name of the project."},
                "root": {"type": "string", "description": "Target directory path; defaults to configured workspace.root."},
            },
            "required": ["project_name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_append_changelog",
        "description": "With user approval, prepend a concise project changelog entry.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {"type": "string", "description": "Entry type (e.g. 新建, 修改, 纪要生成, 归档)."},
                "targets": {"type": "string", "description": "Affected files or directories."},
                "summary": {"type": "string", "description": "Concise one-line summary."},
                "note": {"type": "string", "description": "Optional remark.", "default": ""},
                "root": {"type": "string", "description": "Workspace root override."},
            },
            "required": ["category", "targets", "summary"],
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_list_missing_minutes",
        "description": "List transcripts missing minutes in the configured output languages.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string", "description": "Workspace root override."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_email_status",
        "description": "Check email configuration and optionally verify live IMAP login.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "verify_login": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_email_list_inbox",
        "description": "List recent IMAP inbox email headers (subject, sender, date, unread) with optional keyword filtering.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 10, "minimum": 1, "maximum": 50},
                "keyword": {"type": "string", "default": ""},
                "unread_only": {"type": "boolean", "default": False},
                "folder": {"type": "string", "default": "INBOX"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_email_send",
        "description": "Preview or send a plain-text email via SMTP. Defaults to confirm=false (dry-run); set confirm=true only after explicit user confirmation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {
                    "oneOf": [
                        {"type": "string"},
                        {"type": "array", "items": {"type": "string"}},
                    ],
                    "description": "Recipient email address(es).",
                },
                "subject": {"type": "string"},
                "body": {"type": "string", "description": "Plain-text email body."},
                "cc": {
                    "oneOf": [
                        {"type": "string"},
                        {"type": "array", "items": {"type": "string"}},
                    ],
                },
                "confirm": {
                    "type": "boolean",
                    "description": "Must be true to actually send; defaults to false (dry-run preview).",
                    "default": False,
                },
            },
            "required": ["to", "subject", "body"],
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_feishu_status",
        "description": "Check Feishu lark-cli installation and authentication status.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_build_portal",
        "description": "Generate or refresh the offline searchable HTML workspace portal using ~/.helm/config.json and ~/.helm/schedule.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string", "description": "Workspace root override."},
                "output": {"type": "string", "description": "Optional output HTML filename inside workspace."},
                "title": {"type": "string", "description": "Optional portal title override."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_schedule_list",
        "description": "List scheduled meetings from ~/.helm/schedule.json, optionally filtered to upcoming events.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "upcoming_only": {"type": "boolean", "default": False},
                "lead_minutes": {"type": "integer", "default": 15, "minimum": 0},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_schedule_add",
        "description": "Add or update a meeting entry in ~/.helm/schedule.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "Meeting date in YYYY-MM-DD format."},
                "time": {"type": "string", "description": "Meeting start time in HH:MM (24-hour) format."},
                "title": {"type": "string", "description": "Meeting title."},
                "weekday": {"type": "string", "description": "Optional weekday label.", "default": ""},
            },
            "required": ["date", "time", "title"],
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_people_list",
        "description": "List hierarchical project people/contacts from ~/.helm/people.json, with optional camp or keyword filtering.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "camp": {"type": "string", "description": "Optional camp name or id filter.", "default": ""},
                "query": {"type": "string", "description": "Optional keyword filter across name, alias, role, scope, and email.", "default": ""},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_schedule_upsert",
        "description": "Insert or update a single-day meeting event or recurring-day pre-meeting briefing override in ~/.helm/schedule.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "Meeting date (YYYY-MM-DD)."},
                "time": {"type": "string", "description": "Meeting start time (HH:MM)."},
                "title": {"type": "string", "description": "Meeting title."},
                "rule_id": {"type": "string", "description": "Optional recurring rule id to override for this date."},
                "series": {"type": "string", "description": "Optional series keyword for matching historical minutes/transcripts."},
                "duration_min": {"type": "integer", "default": 60, "minimum": 5},
                "color": {"type": "string", "enum": ["blue", "indigo", "teal", "amber"]},
                "meeting_link": {"type": "string"},
                "meeting_id": {"type": "string"},
                "passcode": {"type": "string"},
                "expected_attendees": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "call_as": {"type": "string"},
                            "role": {"type": "string"},
                        },
                    },
                },
                "expected_topics": {"type": "array", "items": {"type": "string"}},
                "agenda": {"type": "array", "items": {"type": "string"}},
                "notes": {"type": "string"},
            },
            "required": ["date", "time", "title"],
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_project_list",
        "description": "List configured projects from ~/.helm/config.json with main/archived flags and portal paths.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_build_daily_report",
        "description": "Render a standard offline HTML daily work report (<date>_工作日报.html + .json) from a structured JSON payload.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "payload": {
                    "type": "object",
                    "description": "Structured daily report data (date, headline, performance, channels, project_progress, tomorrow_tasks, tomorrow_meetings, outputs).",
                },
                "output_dir": {
                    "type": "string",
                    "description": "Optional output directory override; defaults to <workspace>/日报.",
                },
            },
            "required": ["payload"],
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_build_weekly_report",
        "description": "Render a standard offline HTML weekly work report (<week>_工作周报.html + .json) in Clean Sheet format.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "payload": {
                    "type": "object",
                    "description": "Structured weekly report data (week, period, title, headline, redlines, next_week_plan, next_week_meetings, risks, progress, performance, outputs).",
                },
                "output_dir": {
                    "type": "string",
                    "description": "Optional output directory override; defaults to <workspace>/周报.",
                },
            },
            "required": ["payload"],
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_plan_list",
        "description": "Read the AI-maintained Major Plan milestones and summary from ~/.helm/major_plan.json.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_plan_upsert",
        "description": "Insert or update a Major Plan milestone by code in ~/.helm/major_plan.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "program": {"type": "string", "description": "Optional vehicle/product line (e.g. Model-A).", "default": ""},
                "code": {"type": "string", "description": "Milestone code (e.g. KO, FC, EP, PTO, SOP)."},
                "name": {"type": "string", "description": "Milestone display name."},
                "level": {"type": "string", "enum": ["P0", "P1", "P2"], "default": "P1"},
                "phase": {"type": "string", "default": ""},
                "baseline_date": {"type": "string", "description": "Baseline date (YYYY-MM-DD).", "default": ""},
                "forecast_date": {"type": "string", "description": "Forecast or actual date (YYYY-MM-DD).", "default": ""},
                "status": {"type": "string", "description": "e.g. 未开始, 进行中, 已完成, 延期风险.", "default": "未开始"},
                "notes": {"type": "string", "default": ""},
            },
            "required": ["code", "name"],
            "additionalProperties": False,
        },
    },
]


def _resolve_root(args: dict[str, Any], cfg: dict[str, Any]) -> str:
    root = str(args.get("root") or cfg.get("workspace", {}).get("root") or "").strip()
    if not root:
        raise ValueError("Workspace root is not set. Pass 'root' or configure workspace.root in ~/.helm/config.json.")
    return root


def dispatch_tool(name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
    args = arguments or {}
    if not isinstance(args, dict):
        raise ValueError("arguments must be an object")
    for key in ("confirm", "verify_login", "verify_email_login", "unread_only", "upcoming_only"):
        if key in args and type(args[key]) is not bool:
            raise ValueError(f"{key} must be a JSON boolean")
    cfg = load_config()

    if name == "helm_doctor":
        return run_doctor(cfg, verify_email_login=bool(args.get("verify_email_login", False)))

    if name == "helm_init_project":
        root = _resolve_root(args, cfg)
        return init_project(root, str(args["project_name"]), language=args.get("language"),
                            output=args.get("output"), folders=args.get("folders"))

    if name == "helm_append_changelog":
        root = _resolve_root(args, cfg)
        return append_changelog(
            root=root,
            category=str(args["category"]),
            targets=str(args["targets"]),
            summary=str(args["summary"]),
            note=str(args.get("note", "")),
        )

    if name == "helm_list_missing_minutes":
        root = _resolve_root(args, cfg)
        return list_missing_minutes(root)

    if name == "helm_email_status":
        return email_status(cfg, verify_login=bool(args.get("verify_login", True)))

    if name == "helm_email_list_inbox":
        return email_list_inbox(
            cfg,
            limit=int(args.get("limit", 10)),
            keyword=str(args.get("keyword", "")),
            unread_only=bool(args.get("unread_only", False)),
            folder=str(args.get("folder", "INBOX")),
        )

    if name == "helm_email_send":
        return email_send(
            cfg,
            to=args["to"],
            subject=str(args["subject"]),
            body=str(args["body"]),
            cc=args.get("cc"),
            confirm=args.get("confirm", False),
        )

    if name == "helm_feishu_status":
        return feishu_status(cfg)

    if name == "helm_build_portal":
        root = _resolve_root(args, cfg)
        return build_portal(
            root=root,
            output_name=args.get("output"),
            title=args.get("title"),
        )

    if name == "helm_schedule_list":
        if args.get("upcoming_only", False):
            events = upcoming_events(lead_minutes=int(args.get("lead_minutes", 15)))
        else:
            events = load_schedule()
        return {"ok": True, "count": len(events), "events": events}

    if name == "helm_schedule_add":
        return add_event(
            date=str(args["date"]),
            time=str(args["time"]),
            title=str(args["title"]),
            weekday=str(args.get("weekday", "")),
        )

    if name == "helm_people_list":
        return list_people(
            camp=str(args.get("camp", "")),
            query=str(args.get("query", "")),
        )

    if name == "helm_schedule_upsert":
        return upsert_event(args)

    if name == "helm_project_list":
        projs = list_projects(cfg)
        return {"ok": True, "count": len(projs), "projects": projs}

    if name == "helm_build_daily_report":
        return build_daily_report(
            args["payload"],
            output_dir=args.get("output_dir") or None,
        )

    if name == "helm_build_weekly_report":
        return build_weekly_report(
            args["payload"],
            output_dir=args.get("output_dir") or None,
        )

    if name == "helm_plan_list":
        return {"ok": True, **load_major_plan()}

    if name == "helm_plan_upsert":
        return upsert_milestone(args)

    raise KeyError(f"Unknown tool: {name}")


def handle_request(request: dict[str, Any]) -> dict[str, Any] | None:
    """Process a single JSON-RPC 2.0 request and return a response dict (or None for notifications)."""
    if not isinstance(request, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    method = request.get("method")
    req_id = request.get("id")
    params = request.get("params") or {}

    if not isinstance(params, dict):
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "Invalid params"}}
    if req_id is None or method == "notifications/initialized":
        return None

    if method == "initialize":
        client_version = params.get("protocolVersion") if isinstance(params, dict) else None
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": client_version or PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "helm", "version": __version__},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments", {})
        try:
            payload = dispatch_tool(tool_name, tool_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}
                    ],
                    "isError": payload.get("ok") is False or payload.get("connected") is False,
                },
            }
        except KeyError as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": str(exc)},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> int:
    # Ensure UTF-8 stdio on Windows
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue

        resp = handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

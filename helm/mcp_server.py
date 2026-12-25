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
from helm.config import load_config
from helm.connectors.email_imap import email_list_inbox, email_send, email_status
from helm.connectors.feishu import feishu_status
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
        "description": "Initialize standard project directories (会议转录/, 会议纪要/, 项目表格/, 汇报材料/, 学习资料/), README.md, and 变更日志.md.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_name": {"type": "string", "description": "Display name of the project."},
                "root": {"type": "string", "description": "Target directory path; defaults to configured workspace.root."},
            },
            "required": ["project_name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "helm_append_changelog",
        "description": "Prepend a concise reverse-chronological entry to 变更日志.md.",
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
        "description": "Scan 会议转录/ and list transcripts missing _中文纪要.md or _英文纪要.md in 会议纪要/.",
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
]


def _resolve_root(args: dict[str, Any], cfg: dict[str, Any]) -> str:
    root = str(args.get("root") or cfg.get("workspace", {}).get("root") or "").strip()
    if not root:
        raise ValueError("Workspace root is not set. Pass 'root' or configure workspace.root in ~/.helm/config.json.")
    return root


def dispatch_tool(name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
    args = arguments or {}
    cfg = load_config()

    if name == "helm_doctor":
        return run_doctor(cfg, verify_email_login=bool(args.get("verify_email_login", False)))

    if name == "helm_init_project":
        root = _resolve_root(args, cfg)
        return init_project(root, str(args["project_name"]))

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
            confirm=bool(args.get("confirm", False)),
        )

    if name == "helm_feishu_status":
        return feishu_status(cfg)

    raise KeyError(f"Unknown tool: {name}")


def handle_request(request: dict[str, Any]) -> dict[str, Any] | None:
    """Process a single JSON-RPC 2.0 request and return a response dict (or None for notifications)."""
    method = request.get("method")
    req_id = request.get("id")
    params = request.get("params") or {}

    if method == "notifications/initialized" or (req_id is None and str(method).startswith("notifications/")):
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
                    "isError": False,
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

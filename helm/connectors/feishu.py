"""Feishu (Lark) connector wrapping lark-cli."""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any

RENEWAL_COMMAND = "lark-cli auth login --domain im,calendar,docs,drive"


def _cli_name(cfg: dict[str, Any]) -> str:
    feishu = cfg.get("feishu", {}) if isinstance(cfg, dict) else {}
    return str(feishu.get("cli", "lark-cli")).strip() or "lark-cli"


def _run_cli(cli_path: str, args: list[str], timeout: int = 15) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            [cli_path, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except Exception as exc:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": str(exc)}

    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def feishu_status(cfg: dict[str, Any]) -> dict[str, Any]:
    """Check whether lark-cli is installed and authenticated."""
    cli = _cli_name(cfg)
    resolved = shutil.which(cli)
    if not resolved:
        return {
            "installed": False,
            "cli": cli,
            "authenticated": False,
            "hint": f"Install lark-cli and authenticate with: {RENEWAL_COMMAND}",
        }

    res = _run_cli(resolved, ["auth", "status"])
    parsed: Any = None
    if res["stdout"]:
        try:
            parsed = json.loads(res["stdout"])
        except Exception:
            parsed = res["stdout"]

    return {
        "installed": True,
        "cli": resolved,
        "authenticated": res["ok"],
        "status": parsed,
        "stderr": res["stderr"] if not res["ok"] else "",
        "renewal_command": RENEWAL_COMMAND,
    }


def feishu_search_chats(cfg: dict[str, Any], query: str, limit: int = 10) -> dict[str, Any]:
    """Search Feishu chats via lark-cli."""
    cli = _cli_name(cfg)
    resolved = shutil.which(cli)
    if not resolved:
        return {"ok": False, "error": f"{cli} not found in PATH"}

    res = _run_cli(
        resolved,
        ["im", "+chat-search", "--query", query, "--page-size", str(max(1, min(limit, 50)))],
    )
    if not res["ok"]:
        return {"ok": False, "error": res["stderr"] or res["stdout"]}
    try:
        return {"ok": True, "data": json.loads(res["stdout"])}
    except Exception:
        return {"ok": True, "raw": res["stdout"]}


def feishu_fetch_messages(cfg: dict[str, Any], chat_id: str, limit: int = 20) -> dict[str, Any]:
    """Fetch recent messages from a Feishu chat via lark-cli."""
    cli = _cli_name(cfg)
    resolved = shutil.which(cli)
    if not resolved:
        return {"ok": False, "error": f"{cli} not found in PATH"}

    res = _run_cli(
        resolved,
        ["im", "+chat-messages-list", "--chat-id", chat_id, "--page-size", str(max(1, min(limit, 50)))],
    )
    if not res["ok"]:
        return {"ok": False, "error": res["stderr"] or res["stdout"]}
    try:
        return {"ok": True, "data": json.loads(res["stdout"])}
    except Exception:
        return {"ok": True, "raw": res["stdout"]}

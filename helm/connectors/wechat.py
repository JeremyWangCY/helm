"""WeChat optional read-only bridge status checker."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def wechat_status(cfg: dict[str, Any]) -> dict[str, Any]:
    """Check whether local optional WeChat read-only CLI and decrypted DB directory exist."""
    wcfg = cfg.get("wechat", {}) if isinstance(cfg, dict) else {}
    cli_entry = str(wcfg.get("cli_entry", "")).strip()
    data_dir = str(wcfg.get("data_dir", "")).strip()

    cli_exists = bool(cli_entry) and Path(cli_entry).expanduser().is_file()
    data_path = Path(data_dir).expanduser() if data_dir else None
    data_exists = bool(data_path) and data_path.is_dir()

    db_count = 0
    if data_exists and data_path is not None:
        db_count = sum(1 for p in data_path.rglob("*.db") if p.is_file())

    return {
        "configured": bool(cli_entry or data_dir),
        "ready": cli_exists and data_exists,
        "cli_entry": cli_entry,
        "cli_exists": cli_exists,
        "data_dir": data_dir,
        "data_dir_exists": data_exists,
        "db_files_found": db_count,
        "mode": "read-only",
        "note": (
            "WeChat bridge is optional and strictly read-only. "
            "Configure wechat.cli_entry and wechat.data_dir in ~/.helm/config.json "
            "or register your local WeChat MCP server separately in your AI host."
        ),
    }

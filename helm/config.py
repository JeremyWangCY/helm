"""Cross-host configuration management for Helm.

Stores user-level settings in ~/.helm/config.json (UTF-8 without BOM)
and supports HELM_* environment variable overrides.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = Path.home() / ".helm" / "config.json"

EMAIL_PRESETS: dict[str, dict[str, Any]] = {
    "netease_qiye": {
        "label": "网易灵犀 / 网易企业邮 (NetEase Enterprise)",
        "imap_host": "imaphz.qiye.163.com",
        "imap_port": 993,
        "smtp_host": "smtphz.qiye.163.com",
        "smtp_port": 465,
        "use_ssl": True,
    },
    "163": {
        "label": "网易 163 邮箱",
        "imap_host": "imap.163.com",
        "imap_port": 993,
        "smtp_host": "smtp.163.com",
        "smtp_port": 465,
        "use_ssl": True,
    },
    "qq": {
        "label": "QQ 邮箱",
        "imap_host": "imap.qq.com",
        "imap_port": 993,
        "smtp_host": "smtp.qq.com",
        "smtp_port": 465,
        "use_ssl": True,
    },
    "gmail": {
        "label": "Gmail (App Password)",
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 465,
        "use_ssl": True,
    },
    "outlook": {
        "label": "Outlook / Office 365",
        "imap_host": "outlook.office365.com",
        "imap_port": 993,
        "smtp_host": "smtp.office365.com",
        "smtp_port": 587,
        "use_ssl": False,
    },
    "feishu": {
        "label": "飞书企业邮箱 (Feishu Mail)",
        "imap_host": "imap.feishu.cn",
        "imap_port": 993,
        "smtp_host": "smtp.feishu.cn",
        "smtp_port": 465,
        "use_ssl": True,
    },
}


def default_config() -> dict[str, Any]:
    return {
        "workspace": {
            "root": "",
            "projects": {},
            "interaction": "auto",
        },
        "email": {
            "address": "",
            "password": "",
            "imap_host": "",
            "imap_port": 993,
            "smtp_host": "",
            "smtp_port": 465,
            "use_ssl": True,
        },
        "feishu": {
            "cli": "lark-cli",
        },
        "wechat": {
            "data_dir": "",
            "cli_entry": "",
        },
        "portal": {
            "title": "",
            "filename": "工作导航台.html",
            "pinned": [],
        },
        "projects": [],
    }


def get_config_path(explicit_path: str | Path | None = None) -> Path:
    if explicit_path:
        return Path(explicit_path).expanduser()
    env_path = os.environ.get("HELM_CONFIG", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return DEFAULT_CONFIG_PATH


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _parse_bool(value: str, default: bool = True) -> bool:
    norm = value.strip().lower()
    if norm in ("1", "true", "yes", "on"):
        return True
    if norm in ("0", "false", "no", "off"):
        return False
    return default


def _parse_int(value: str, default: int) -> int:
    try:
        return int(value.strip())
    except ValueError:
        return default


def load_config(config_path: str | Path | None = None, *, runtime: bool = True) -> dict[str, Any]:
    """Load config from JSON file and apply HELM_* environment overrides."""
    path = get_config_path(config_path)
    cfg = default_config()

    if path.is_file():
        raw = path.read_text(encoding="utf-8-sig")
        if raw.strip():
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object in Helm config")
            cfg = _deep_merge(cfg, data)

    dict_sections = ("workspace", "email", "feishu", "wechat", "portal")
    if any(not isinstance(cfg[key], dict) for key in dict_sections):
        raise ValueError("Invalid config section")
    if not isinstance(cfg.get("projects", []), list):
        raise ValueError("Expected projects to be a list")
    if not isinstance(cfg["workspace"]["projects"], dict):
        raise ValueError("Expected workspace.projects to be an object")
    if not runtime:
        return cfg

    env_map = {
        ("workspace", "root"): os.environ.get("HELM_WORKSPACE"),
        ("email", "address"): os.environ.get("HELM_EMAIL_ADDRESS"),
        ("email", "password"): os.environ.get("HELM_EMAIL_PASSWORD"),
        ("email", "imap_host"): os.environ.get("HELM_EMAIL_IMAP_HOST"),
        ("email", "smtp_host"): os.environ.get("HELM_EMAIL_SMTP_HOST"),
        ("feishu", "cli"): os.environ.get("HELM_FEISHU_CLI"),
        ("wechat", "data_dir"): os.environ.get("HELM_WECHAT_DATA_DIR"),
        ("wechat", "cli_entry"): os.environ.get("HELM_WECHAT_CLI_ENTRY"),
    }
    for (section, key), val in env_map.items():
        if val is not None and val.strip() != "":
            cfg[section][key] = val.strip()

    imap_port = os.environ.get("HELM_EMAIL_IMAP_PORT")
    if imap_port:
        cfg["email"]["imap_port"] = _parse_int(imap_port, cfg["email"]["imap_port"])

    smtp_port = os.environ.get("HELM_EMAIL_SMTP_PORT")
    if smtp_port:
        cfg["email"]["smtp_port"] = _parse_int(smtp_port, cfg["email"]["smtp_port"])

    use_ssl = os.environ.get("HELM_EMAIL_USE_SSL")
    if use_ssl:
        cfg["email"]["use_ssl"] = _parse_bool(use_ssl, cfg["email"]["use_ssl"])

    return cfg


def save_config(cfg: dict[str, Any], config_path: str | Path | None = None) -> Path:
    """Persist config as UTF-8 (no BOM) JSON."""
    path = get_config_path(config_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    merged = _deep_merge(default_config(), cfg)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
    temp = Path(stream.name)
    try:
        with stream:
            json.dump(merged, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def list_projects(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Return normalized project entries from config.projects (gracefully falling back to workspace)."""
    raw_list = cfg.get("projects")
    portal_filename = str(cfg.get("portal", {}).get("filename") or "工作导航台.html").strip() or "工作导航台.html"
    active_root = str(cfg.get("workspace", {}).get("root") or "").strip()
    active_resolved = str(Path(active_root).expanduser().resolve()) if active_root else ""

    projects: list[dict[str, Any]] = []
    if isinstance(raw_list, list) and raw_list:
        for idx, item in enumerate(raw_list):
            if not isinstance(item, dict):
                continue
            root = str(item.get("root", "")).strip()
            name = str(item.get("name", "")).strip() or (Path(root).name if root else f"Project {idx + 1}")
            proj_id = str(item.get("id", "")).strip() or f"proj-{idx + 1}"
            resolved = str(Path(root).expanduser().resolve()) if root else ""
            portal_path = (Path(resolved) / portal_filename).as_uri() if resolved else ""
            projects.append(
                {
                    "id": proj_id,
                    "name": name,
                    "subtitle": str(item.get("subtitle", "")).strip(),
                    "root": root,
                    "is_main": bool(item.get("is_main", False)),
                    "archived": bool(item.get("archived", False)),
                    "is_current": bool(resolved and resolved == active_resolved),
                    "portal_uri": portal_path,
                }
            )
        return projects

    # Graceful fallback from workspace.projects + workspace.root
    ws_projects = cfg.get("workspace", {}).get("projects", {})
    seen_roots: set[str] = set()
    if isinstance(ws_projects, dict):
        for name, root in ws_projects.items():
            r_str = str(root).strip()
            if not r_str:
                continue
            resolved = str(Path(r_str).expanduser().resolve())
            seen_roots.add(resolved)
            projects.append(
                {
                    "id": name,
                    "name": name,
                    "subtitle": "主项目" if resolved == active_resolved else "",
                    "root": r_str,
                    "is_main": resolved == active_resolved,
                    "archived": False,
                    "is_current": resolved == active_resolved,
                    "portal_uri": (Path(resolved) / portal_filename).as_uri(),
                }
            )
    if active_resolved and active_resolved not in seen_roots:
        projects.insert(
            0,
            {
                "id": Path(active_resolved).name or "default",
                "name": str(cfg.get("portal", {}).get("title") or Path(active_resolved).name or "Workspace"),
                "subtitle": "主项目",
                "root": active_root,
                "is_main": True,
                "archived": False,
                "is_current": True,
                "portal_uri": (Path(active_resolved) / portal_filename).as_uri(),
            },
        )
    return projects


def redact_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return a deep copy with secrets redacted for safe display."""
    safe = copy.deepcopy(cfg)
    email = safe.get("email", {})
    if isinstance(email, dict):
        has_pwd = bool(email.get("password"))
        email["password"] = "***" if has_pwd else ""
        email["has_password"] = has_pwd
    return safe

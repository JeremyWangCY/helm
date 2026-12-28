"""Offline single-file workspace HTML portal generator for Helm (pure Python stdlib)."""

from __future__ import annotations

import base64
import datetime as dt
import html
import json
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import quote

from helm.config import load_config
from helm.people import load_people
from helm.schedule import load_schedule

DEFAULT_PORTAL_FILENAME = "工作导航台.html"
ROOT_CATEGORY = "根目录"
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
TEAMSUB_SOURCE_RE = re.compile(r"^##\s*(?:来源|Source)[：:]\s*([^\s]+?)(?:\.sqlite3)?\s*$")

FALLBACK_ICON_SVG = (
    '<svg viewBox="0 0 128 128" width="128" height="128" xmlns="http://www.w3.org/2000/svg">'
    '<defs>'
    '<linearGradient id="bg" x1="10" y1="8" x2="118" y2="120" gradientUnits="userSpaceOnUse">'
    '<stop offset="0%" stop-color="#FFFDF9"/><stop offset="100%" stop-color="#EDF2FA"/></linearGradient>'
    '<linearGradient id="sail" x1="30" y1="24" x2="84" y2="88" gradientUnits="userSpaceOnUse">'
    '<stop offset="0%" stop-color="#5B8DEF"/><stop offset="100%" stop-color="#355DC4"/></linearGradient>'
    '<linearGradient id="sun" x1="74" y1="26" x2="100" y2="52" gradientUnits="userSpaceOnUse">'
    '<stop offset="0%" stop-color="#FDE08D"/><stop offset="100%" stop-color="#F5935B"/></linearGradient>'
    '</defs>'
    '<rect x="6" y="6" width="116" height="116" rx="30" fill="url(#bg)" stroke="#DCE5F2" stroke-width="2"/>'
    '<circle cx="86" cy="42" r="14" fill="url(#sun)"/>'
    '<path d="M58 26 C38 44, 30 64, 30 82 C30 85, 33 87, 36 87 L82 87 C86 87, 88 84, 86 81 C74 64, 65 44, 63 28 C62 24, 60 24, 58 26 Z" fill="url(#sail)"/>'
    '<path d="M27 94 C27 92, 29 91, 31 91 L97 91 C99 91, 100 93, 99 95 C92 102, 80 105, 64 105 C48 105, 35 102, 27 94 Z" fill="#3B558C"/>'
    '</svg>'
)


def _load_icon_svg() -> str:
    icon_path = ASSETS_DIR / "helm-icon.svg"
    if icon_path.is_file():
        text = icon_path.read_text(encoding="utf-8").strip()
        if text.startswith("<svg"):
            return text
    return FALLBACK_ICON_SVG


def _extract_teamsub_session(fpath: Path) -> str:
    """Inspect the first 15 lines of a Markdown file for a TeamsSub session header."""
    try:
        with fpath.open("r", encoding="utf-8", errors="ignore") as handle:
            for _ in range(15):
                line = handle.readline()
                if not line:
                    break
                match = TEAMSUB_SOURCE_RE.match(line.strip())
                if match:
                    return match.group(1)
    except OSError:
        return ""
    return ""


def scan_workspace_files(root: Path, exclude_names: set[str] | None = None) -> list[dict[str, Any]]:
    """Recursively scan non-hidden files under workspace root."""
    excluded = exclude_names or set()
    items: list[dict[str, Any]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames if not d.startswith(".") and d not in {"__pycache__", "node_modules"}
        ]
        for fname in filenames:
            if fname in excluded or fname.startswith(".") or fname.startswith("~$"):
                continue
            fpath = Path(dirpath) / fname
            if not fpath.is_file():
                continue
            rel = fpath.relative_to(root)
            parts = rel.parts
            cat = parts[0] if len(parts) > 1 else ROOT_CATEGORY
            sub = "/".join(parts[1:-1]) if len(parts) > 2 else ""
            stat = fpath.stat()
            mtime = dt.datetime.fromtimestamp(stat.st_mtime)
            ext = fpath.suffix.lstrip(".").upper() or "FILE"
            href = "/".join(quote(p) for p in parts)
            teamsub_session = _extract_teamsub_session(fpath) if ext == "MD" else ""
            items.append(
                {
                    "name": fname,
                    "cat": cat,
                    "sub": sub,
                    "rel": rel.as_posix(),
                    "abs": str(fpath),
                    "href": href,
                    "ext": ext,
                    "mtime": mtime.strftime("%Y-%m-%d %H:%M"),
                    "mtime_ts": stat.st_mtime,
                    "size_kb": round(stat.st_size / 1024, 1),
                    "teamsub_session": teamsub_session,
                }
            )
    items.sort(key=lambda x: (-x["mtime_ts"], x["rel"]))
    return items


def _resolve_pinned(items: list[dict[str, Any]], pinned_cfg: list[Any] | None) -> list[dict[str, str]]:
    """Build pinned cards from config.portal.pinned or fallback to latest HTML + changelog."""
    by_rel = {it["rel"]: it for it in items}
    by_name = {it["name"]: it for it in items}
    pinned: list[dict[str, str]] = []
    seen_rels: set[str] = set()

    if isinstance(pinned_cfg, list) and pinned_cfg:
        for entry in pinned_cfg:
            if isinstance(entry, str):
                target = entry.strip()
                label = ""
                cat = ""
            elif isinstance(entry, dict):
                target = str(entry.get("file") or entry.get("path") or "").strip()
                label = str(entry.get("label") or "").strip()
                cat = str(entry.get("category") or entry.get("cat") or "").strip()
            else:
                continue
            if not target:
                continue
            norm = target.replace("\\", "/")
            match = by_rel.get(norm) or by_name.get(Path(norm).name)
            if not match or match["rel"] in seen_rels:
                continue
            seen_rels.add(match["rel"])
            pinned.append(
                {
                    "label": label or match["name"],
                    "cat": cat or match["cat"],
                    "href": match["href"],
                    "abs": match["abs"],
                    "ext": match["ext"],
                }
            )
        return pinned

    # Default fallback: newest HTML files + changelog
    html_items = [it for it in items if it["ext"] == "HTML"][:5]
    for it in html_items:
        seen_rels.add(it["rel"])
        pinned.append(
            {
                "label": Path(it["name"]).stem,
                "cat": it["cat"],
                "href": it["href"],
                "abs": it["abs"],
                "ext": it["ext"],
            }
        )
    for changelog_name in ("变更日志.md", "CHANGELOG.md"):
        it = by_name.get(changelog_name)
        if it and it["rel"] not in seen_rels:
            seen_rels.add(it["rel"])
            pinned.append(
                {
                    "label": Path(it["name"]).stem,
                    "cat": it["cat"],
                    "href": it["href"],
                    "abs": it["abs"],
                    "ext": it["ext"],
                }
            )
            break
    return pinned


def _ordered_categories(items: list[dict[str, Any]], pinned: list[dict[str, str]]) -> list[str]:
    cats = sorted({it["cat"] for it in items if it["cat"] != ROOT_CATEGORY})
    preferred: list[str] = []
    for p in pinned:
        c = p.get("cat", "")
        if c and c in cats and c not in preferred:
            preferred.append(c)
    ordered = preferred + [c for c in cats if c not in preferred]
    if any(it["cat"] == ROOT_CATEGORY for it in items):
        ordered.append(ROOT_CATEGORY)
    return ordered


def render_portal_html(
    *,
    title: str,
    root: Path,
    items: list[dict[str, Any]],
    pinned: list[dict[str, str]],
    schedule_events: list[dict[str, str]],
    people: dict[str, Any] | None = None,
    now: dt.datetime | None = None,
) -> str:
    current = now or dt.datetime.now()
    categories = _ordered_categories(items, pinned)
    safe_title = html.escape(title)
    icon_svg = _load_icon_svg()
    favicon_b64 = base64.b64encode(icon_svg.encode("utf-8")).decode("ascii")
    inline_logo = icon_svg.replace(
        'width="512" height="512"',
        'class="brand-logo" width="32" height="32" aria-hidden="true"',
    )
    if 'class="brand-logo"' not in inline_logo:
        inline_logo = inline_logo.replace(
            "<svg ",
            '<svg class="brand-logo" width="32" height="32" aria-hidden="true" ',
            1,
        )
    data_json = json.dumps(
        {
            "title": title,
            "workspaceName": root.name,
            "generatedAt": current.strftime("%Y-%m-%d %H:%M"),
            "today": current.strftime("%Y-%m-%d"),
            "nowTime": current.strftime("%H:%M"),
            "root": str(root),
            "schedule": schedule_events,
            "people": people or {"exists": False, "title": "人员图谱", "updated_at": "", "total": 0, "camps": []},
            "pinned": pinned,
            "categories": categories,
            "files": items,
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    return f"""<!doctype html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,{favicon_b64}" />
<title>{safe_title}</title>
<script>
  try {{
    const t = localStorage.getItem("helm_portal_theme");
    if (t === "dark" || t === "light") document.documentElement.dataset.theme = t;
  }} catch {{}}
</script>
<style>
  /* Helm — C2 Warm Sail & Morning Sun Design System */
  :root,
  [data-theme="light"] {{
    color-scheme: light;
    --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    --font-mono: "JetBrains Mono", Consolas, ui-monospace, SFMono-Regular, Menlo, monospace;
    --bg-app: #F8F9FC;
    --bg-sidebar: #F2F5FA;
    --bg-surface: #FFFFFF;
    --bg-subtle: #F2F5FA;
    --bg-hover: #E6ECF5;
    --bg-active: #E0E8F5;
    --border: #E3E8F2;
    --border-strong: #CBD5E6;
    --text-primary: #141B2D;
    --text-secondary: #4A556E;
    --text-muted: #76839B;
    --accent: #3D6CE0;
    --accent-hover: #2F58C4;
    --accent-soft: #EEF3FE;
    --accent-text: #2F58C4;
    --accent-fg: #FFFFFF;
    --ring: rgba(61, 108, 224, 0.28);
    --ok-bg: #ECFDF5;
    --ok-fg: #15803D;
    --ok-border: #BBF7D0;
    --warn-bg: #FFF7ED;
    --warn-fg: #C25E24;
    --warn-border: #FDE0C2;
    --err-bg: #FEF2F2;
    --err-fg: #DC2626;
    --err-border: #FECACA;
    --shadow-xs: 0 1px 2px rgba(20, 27, 45, 0.04);
    --shadow-card: 0 1px 2px rgba(20, 27, 45, 0.04), 0 0 0 1px rgba(20, 27, 45, 0.01);
    --shadow-card-hover: 0 4px 12px rgba(20, 27, 45, 0.06);
  }}
  [data-theme="dark"] {{
    color-scheme: dark;
    --bg-app: #0E121A;
    --bg-sidebar: #131823;
    --bg-surface: #19202E;
    --bg-subtle: #222B3D;
    --bg-hover: #29344A;
    --bg-active: #2F3C54;
    --border: #263145;
    --border-strong: #374663;
    --text-primary: #F4F7FC;
    --text-secondary: #A3B1C9;
    --text-muted: #7484A0;
    --accent: #5B8DEF;
    --accent-hover: #7AA5F8;
    --accent-soft: rgba(91, 141, 239, 0.16);
    --accent-text: #93B8FA;
    --accent-fg: #FFFFFF;
    --ring: rgba(91, 141, 239, 0.38);
    --ok-bg: rgba(34, 197, 94, 0.14);
    --ok-fg: #4ADE80;
    --ok-border: rgba(74, 222, 128, 0.25);
    --warn-bg: rgba(245, 147, 91, 0.16);
    --warn-fg: #FDBA8C;
    --warn-border: rgba(245, 147, 91, 0.30);
    --err-bg: rgba(239, 68, 68, 0.14);
    --err-fg: #F87171;
    --err-border: rgba(248, 113, 113, 0.28);
    --shadow-xs: 0 1px 2px rgba(0, 0, 0, 0.32);
    --shadow-card: 0 1px 2px rgba(0, 0, 0, 0.32);
    --shadow-card-hover: 0 6px 18px rgba(0, 0, 0, 0.42);
  }}

  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0; padding: 0; height: 100%;
    background: var(--bg-app); color: var(--text-primary);
    font-family: var(--font-sans); font-size: 13px; line-height: 1.45;
    font-variant-numeric: tabular-nums;
    -webkit-font-smoothing: antialiased;
    text-rendering: optimizeLegibility;
  }}
  .mono, kbd {{ font-family: var(--font-mono); font-variant-numeric: tabular-nums; }}
  .truncate {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}

  /* App Shell */
  .shell {{ display: flex; height: 100vh; overflow: hidden; }}
  .sidebar {{
    width: 228px; flex: 0 0 228px;
    background: var(--bg-sidebar); border-right: 1px solid var(--border);
    display: flex; flex-direction: column; overflow: hidden;
    transition: width 0.16s ease, flex-basis 0.16s ease;
  }}
  .sidebar.collapsed {{ width: 0; flex-basis: 0; border-right: 0; }}
  .side-top {{ padding: 14px 12px 10px; display: flex; flex-direction: column; gap: 10px; }}
  .brand-box {{
    display: flex; align-items: center; gap: 10px; padding: 4px 6px; border-radius: 10px;
    cursor: pointer; transition: background 0.12s ease;
  }}
  .brand-box:hover {{ background: var(--bg-hover); }}
  .brand-logo {{ width: 32px; height: 32px; flex: 0 0 32px; display: block; border-radius: 9px; }}
  .brand-meta {{ min-width: 0; flex: 1; }}
  .brand-title {{ font-size: 13.5px; font-weight: 700; color: var(--text-primary); line-height: 1.25; }}
  .brand-sub {{ font-size: 11px; color: var(--text-muted); margin-top: 1px; }}

  .search-box {{
    display: flex; align-items: center; gap: 7px;
    height: 32px; padding: 0 9px; border-radius: 8px;
    background: var(--bg-surface); border: 1px solid var(--border);
    transition: border-color 0.12s ease, box-shadow 0.12s ease;
  }}
  .search-box:focus-within {{
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--ring);
  }}
  .search-box svg {{ width: 14px; height: 14px; color: var(--text-muted); flex-shrink: 0; }}
  .search-box input {{
    flex: 1; min-width: 0; border: 0; outline: 0; background: transparent;
    color: var(--text-primary); font-size: 12.5px; font-family: inherit;
  }}
  .search-box input::placeholder {{ color: var(--text-muted); }}
  .search-kbd {{
    font-size: 10.5px; padding: 1px 5px; border-radius: 5px;
    background: var(--bg-subtle); color: var(--text-muted);
    border: 1px solid var(--border); flex-shrink: 0;
  }}

  .side-nav {{
    flex: 1; overflow-y: auto; padding: 4px 10px 10px;
    display: flex; flex-direction: column; gap: 2px;
  }}
  .nav-sep {{ height: 1px; background: var(--border); margin: 6px 4px; }}
  .nav-item {{
    width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 7px 10px; border: 0; border-radius: 8px; background: transparent;
    color: var(--text-secondary); font-size: 13px; font-weight: 500; font-family: inherit;
    cursor: pointer; text-align: left; transition: background 0.12s ease, color 0.12s ease;
  }}
  .nav-item:hover:not(.active) {{ background: var(--bg-hover); color: var(--text-primary); }}
  .nav-item.active {{ background: var(--accent-soft); color: var(--accent-text); font-weight: 600; }}
  .nav-left {{ display: flex; align-items: center; gap: 9px; min-width: 0; flex: 1; }}
  .nav-left svg {{ width: 15px; height: 15px; flex-shrink: 0; }}
  .nav-badge {{
    font-family: var(--font-mono); font-size: 11px; color: var(--text-muted);
    padding: 0 5px; border-radius: 5px; background: transparent;
  }}
  .nav-item.active .nav-badge {{ color: var(--accent-text); }}

  .side-foot {{
    border-top: 1px solid var(--border); padding: 8px 10px;
    display: flex; flex-direction: column; gap: 4px;
  }}
  .foot-meta {{
    padding: 2px 10px 4px; font-family: var(--font-mono);
    font-size: 11px; color: var(--text-muted);
  }}

  /* Main Workspace */
  .main-col {{ flex: 1; min-width: 0; display: flex; flex-direction: column; overflow: hidden; }}
  .topbar {{
    height: 50px; flex: 0 0 50px; padding: 0 18px;
    background: var(--bg-surface); border-bottom: 1px solid var(--border);
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
  }}
  .topbar-left {{ display: flex; align-items: center; gap: 10px; min-width: 0; }}
  .icon-btn {{
    width: 30px; height: 30px; border-radius: 8px; border: 0; background: transparent;
    color: var(--text-muted); display: inline-flex; align-items: center; justify-content: center;
    cursor: pointer; transition: background 0.12s ease, color 0.12s ease;
  }}
  .icon-btn:hover {{ background: var(--bg-subtle); color: var(--text-primary); }}
  .icon-btn svg {{ width: 16px; height: 16px; }}
  .page-title {{ margin: 0; font-size: 14px; font-weight: 600; color: var(--text-primary); }}
  .topbar-right {{ display: flex; align-items: center; gap: 8px; }}
  .pmo-btn {{
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    height: 30px; padding: 0 11px; border-radius: 8px;
    border: 1px solid var(--border); background: var(--bg-surface); color: var(--text-primary);
    font-size: 12px; font-weight: 500; font-family: inherit; cursor: pointer;
    box-shadow: var(--shadow-xs); text-decoration: none; white-space: nowrap;
    transition: background 0.12s ease, border-color 0.12s ease;
  }}
  .pmo-btn:hover {{ background: var(--bg-subtle); border-color: var(--border-strong); }}

  .content {{
    flex: 1; min-width: 0; overflow-y: auto; overflow-x: hidden;
    padding: 18px 22px 32px; display: flex; flex-direction: column; gap: 16px;
  }}

  /* KPI Strip */
  .kpi-grid {{
    display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 12px;
  }}
  .kpi-card {{
    min-width: 0; display: flex; flex-direction: column; justify-content: space-between;
    padding: 13px 15px; border-radius: 12px; text-align: left; font-family: inherit;
    border: 1px solid var(--border); background: var(--bg-surface);
    box-shadow: var(--shadow-card); cursor: pointer;
    transition: border-color 0.14s ease, box-shadow 0.14s ease, transform 0.12s ease;
  }}
  .kpi-card:hover {{
    border-color: var(--border-strong); box-shadow: var(--shadow-card-hover);
    transform: translateY(-1px);
  }}
  .kpi-head {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; width: 100%; }}
  .kpi-label {{ font-size: 12px; font-weight: 500; color: var(--text-secondary); }}
  .kpi-ico {{
    width: 24px; height: 24px; border-radius: 7px; flex-shrink: 0;
    display: inline-flex; align-items: center; justify-content: center;
    background: var(--bg-subtle); color: var(--text-secondary);
  }}
  .kpi-ico svg {{ width: 13.5px; height: 13.5px; }}
  .kpi-ico.accent {{ background: var(--accent-soft); color: var(--accent-text); }}
  .kpi-ico.ok {{ background: var(--ok-bg); color: var(--ok-fg); }}
  .kpi-ico.warn {{ background: var(--warn-bg); color: var(--warn-fg); }}
  .kpi-val {{
    margin-top: 8px; font-family: var(--font-mono); font-size: 24px;
    font-weight: 600; line-height: 1; letter-spacing: -0.02em; color: var(--text-primary);
  }}
  .kpi-val.accent {{ color: var(--accent-text); }}

  /* Dashboard 2-Column Grid */
  .dash-grid {{
    display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); gap: 16px;
    align-items: start;
  }}
  .card {{
    min-width: 0; background: var(--bg-surface); border: 1px solid var(--border);
    border-radius: 12px; box-shadow: var(--shadow-card); padding: 16px;
  }}
  .sec-head {{
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    margin-bottom: 12px;
  }}
  .sec-title-wrap {{ display: flex; align-items: center; gap: 8px; min-width: 0; }}
  .sec-title {{ margin: 0; font-size: 14px; font-weight: 600; color: var(--text-primary); }}
  .sec-count {{
    padding: 1px 6px; border-radius: 6px; background: var(--bg-subtle);
    color: var(--text-muted); font-family: var(--font-mono); font-size: 11px; font-weight: 500;
  }}

  /* Quick Tiles (Pinned) */
  .pin-grid {{
    display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px;
  }}
  .quick-tile {{
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 10px 12px; border-radius: 10px; text-decoration: none;
    border: 1px solid var(--border); background: var(--bg-surface); color: var(--text-primary);
    transition: border-color 0.14s ease, background 0.14s ease, transform 0.12s ease;
  }}
  .quick-tile:hover {{
    border-color: var(--accent); background: var(--bg-subtle); transform: translateY(-1px);
  }}
  .quick-main {{ min-width: 0; flex: 1; }}
  .quick-label {{ font-size: 13px; font-weight: 600; color: var(--text-primary); }}
  .quick-cat {{ font-size: 11px; color: var(--text-muted); margin-top: 2px; }}

  /* Recent / File Rows */
  .section-divider {{ height: 1px; background: var(--border); margin: 16px 0; }}
  .file-list {{ display: flex; flex-direction: column; }}
  .file-row {{
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    padding: 9px 10px; margin: 0 -10px; border-radius: 8px;
    border-bottom: 1px solid var(--border); transition: background 0.12s ease;
  }}
  .file-row:last-child {{ border-bottom: 0; }}
  .file-row:hover {{ background: var(--bg-subtle); }}
  .file-main {{ display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1; }}
  .file-cat-pill {{
    padding: 2px 7px; border-radius: 6px; background: var(--bg-subtle);
    color: var(--text-secondary); font-size: 11.5px; font-weight: 500; flex-shrink: 0;
  }}
  .file-name-wrap {{ min-width: 0; flex: 1; }}
  .file-link {{
    color: var(--text-primary); text-decoration: none; font-weight: 500; font-size: 13px;
    display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }}
  .file-link:hover {{ color: var(--accent-text); text-decoration: underline; }}
  .file-sub {{ font-size: 11.5px; color: var(--text-muted); margin-top: 1px; }}
  .file-right {{ display: flex; align-items: center; gap: 10px; flex-shrink: 0; }}

  /* Schedule Banner & List (Legacy Right Card Style) */
  .banner-info {{
    padding: 12px 13px; border-radius: 10px; margin-bottom: 10px;
    border: 1px solid rgba(61, 108, 224, 0.24);
    background: var(--accent-soft); color: var(--accent-text);
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
  }}
  .banner-kicker {{ font-size: 11px; font-weight: 600; opacity: 0.88; }}
  .banner-title {{ font-size: 13.5px; font-weight: 700; color: var(--text-primary); margin-top: 2px; }}
  .banner-right {{ text-align: right; flex-shrink: 0; }}
  .banner-time {{ font-family: var(--font-mono); font-size: 13px; font-weight: 700; color: var(--text-primary); }}
  .banner-tag {{ font-family: var(--font-mono); font-size: 11px; font-weight: 600; margin-top: 2px; }}

  .sched-list {{ display: flex; flex-direction: column; }}
  .sched-row {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 8px 6px; margin: 0 -6px; border-radius: 7px;
    border-bottom: 1px solid var(--border);
  }}
  .sched-row:last-child {{ border-bottom: 0; }}
  .sched-row:hover {{ background: var(--bg-subtle); }}
  .sched-left {{ display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1; }}
  .sched-badge {{
    padding: 1px 6px; border-radius: 5px; font-size: 11px; font-weight: 600; flex-shrink: 0;
    background: var(--bg-subtle); color: var(--text-secondary); border: 1px solid var(--border);
  }}
  .sched-badge.today {{
    background: var(--accent-soft); color: var(--accent-text); border-color: rgba(61, 108, 224, 0.32);
  }}
  .sched-title {{ font-size: 12.5px; color: var(--text-primary); font-weight: 500; }}
  .sched-dt {{ font-family: var(--font-mono); font-size: 11.5px; color: var(--text-muted); flex-shrink: 0; }}

  /* Badges & Action Buttons */
  .ext {{
    display: inline-block; font-family: var(--font-mono); font-size: 10.5px; font-weight: 700;
    padding: 2px 6px; border-radius: 5px; background: var(--bg-subtle); color: var(--text-muted);
    flex-shrink: 0;
  }}
  .ext-HTML {{ background: var(--accent-soft); color: var(--accent-text); }}
  .ext-DOCX {{ background: var(--accent-soft); color: var(--accent-text); }}
  .ext-XLSX {{ background: var(--ok-bg); color: var(--ok-fg); }}
  .ext-PDF {{ background: var(--err-bg); color: var(--err-fg); }}
  .ext-PPTX {{ background: var(--warn-bg); color: var(--warn-fg); }}
  .mtime {{ font-family: var(--font-mono); font-size: 11.5px; color: var(--text-muted); white-space: nowrap; }}
  .actions {{ display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }}
  .copy-btn {{
    display: inline-flex; align-items: center; text-decoration: none;
    border: 1px solid var(--border); background: var(--bg-surface); color: var(--text-secondary);
    border-radius: 6px; padding: 3px 8px; font-size: 11.5px; font-family: inherit; cursor: pointer;
    transition: border-color 0.12s ease, color 0.12s ease, background 0.12s ease;
  }}
  .copy-btn:hover {{ border-color: var(--accent); color: var(--accent-text); }}
  .teamsub-btn {{
    border-color: var(--accent); background: var(--accent-soft); color: var(--accent-text); font-weight: 600;
  }}
  .teamsub-btn:hover {{ background: var(--accent); color: #FFFFFF; }}
  .empty {{ text-align: center; padding: 36px 16px; color: var(--text-muted); font-size: 13px; }}

  /* Table View for Category / Search */
  .table-card {{ padding: 0; overflow: hidden; }}
  table {{ width: 100%; border-collapse: collapse; }}
  thead th {{
    text-align: left; font-size: 11.5px; font-weight: 600; color: var(--text-muted);
    background: var(--bg-subtle); padding: 9px 14px; border-bottom: 1px solid var(--border);
  }}
  tbody td {{
    padding: 9px 14px; border-bottom: 1px solid var(--border); vertical-align: middle;
  }}
  tbody tr:last-child td {{ border-bottom: 0; }}
  tbody tr:hover {{ background: var(--bg-subtle); }}

  /* People Map (Top-Down Tiered Flow) */
  .people-toolbar {{
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
  }}
  .seg-group {{
    display: inline-flex; flex-wrap: wrap; align-items: center; gap: 4px;
    padding: 3px; border-radius: 9px; background: var(--bg-subtle); border: 1px solid var(--border);
  }}
  .seg-btn {{
    display: inline-flex; align-items: center; gap: 5px;
    height: 28px; padding: 0 11px; border-radius: 7px; border: 0; background: transparent;
    color: var(--text-secondary); font-size: 12.5px; font-weight: 500; font-family: inherit;
    cursor: pointer; transition: background 0.12s ease, color 0.12s ease;
  }}
  .seg-btn:hover:not(.active) {{ color: var(--text-primary); }}
  .seg-btn.active {{
    background: var(--bg-surface); color: var(--accent-text); font-weight: 600;
    box-shadow: var(--shadow-xs);
  }}
  .seg-cnt {{ font-family: var(--font-mono); font-size: 11px; opacity: 0.78; }}
  .people-search {{
    width: 240px; height: 32px; padding: 0 10px; border-radius: 8px;
    border: 1px solid var(--border); background: var(--bg-surface); color: var(--text-primary);
    font-size: 12.5px; font-family: inherit; outline: none;
  }}
  .people-search:focus {{ border-color: var(--accent); box-shadow: 0 0 0 3px var(--ring); }}
  .tier-block {{ display: flex; flex-direction: column; gap: 10px; }}
  .tier-head {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; }}
  .tier-head-left {{ display: flex; align-items: center; gap: 8px; min-width: 0; }}
  .tier-badge {{
    padding: 2px 7px; border-radius: 6px; font-family: var(--font-mono);
    font-size: 11px; font-weight: 700; flex-shrink: 0;
  }}
  .tier-l1 {{ background: var(--accent-soft); color: var(--accent-text); border: 1px solid rgba(61, 108, 224, 0.28); }}
  .tier-l2 {{ background: var(--warn-bg); color: var(--warn-fg); border: 1px solid var(--warn-border); }}
  .tier-l3 {{ background: var(--bg-subtle); color: var(--text-secondary); border: 1px solid var(--border); }}
  .tier-title {{ font-size: 13px; font-weight: 600; color: var(--text-primary); }}
  .tier-connector {{
    display: flex; flex-direction: column; align-items: center; margin: 10px 0 8px;
    color: var(--border-strong);
  }}
  .tier-connector-line {{ width: 1.5px; height: 14px; background: var(--border-strong); }}
  .tier-connector svg {{ width: 14px; height: 14px; margin-top: -3px; }}
  .person-grid {{
    display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px;
  }}
  .person-card {{
    min-width: 0; display: flex; flex-direction: column; justify-content: space-between; gap: 6px;
    padding: 11px 13px; border-radius: 10px;
    background: var(--bg-subtle); border: 1px solid var(--border);
    transition: border-color 0.12s ease;
  }}
  .person-card:hover {{ border-color: var(--border-strong); }}
  .person-top {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 6px; }}
  .person-name {{ font-size: 13px; font-weight: 600; color: var(--text-primary); line-height: 1.3; }}
  .person-alias {{
    padding: 1px 6px; border-radius: 5px; background: var(--bg-surface);
    border: 1px solid var(--border); color: var(--accent-text);
    font-size: 11px; font-weight: 600; white-space: nowrap; flex-shrink: 0;
  }}
  .person-role {{ font-size: 12px; font-weight: 500; color: var(--text-secondary); }}
  .person-scope {{
    font-size: 11.5px; color: var(--text-muted); line-height: 1.4;
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
  }}
  .person-foot {{ display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-top: 2px; }}
  .email-btn {{
    max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    padding: 2px 7px; border-radius: 6px; border: 1px solid var(--border);
    background: var(--bg-surface); color: var(--text-secondary);
    font-family: var(--font-mono); font-size: 11px; cursor: pointer;
    transition: border-color 0.12s ease, color 0.12s ease;
  }}
  .email-btn:hover {{ border-color: var(--accent); color: var(--accent-text); }}

  @media (max-width: 1180px) {{
    .kpi-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    .dash-grid {{ grid-template-columns: 1fr; }}
    .pin-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .person-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  }}
  @media (max-width: 760px) {{
    .sidebar {{ position: fixed; z-index: 40; height: 100vh; }}
    .kpi-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .pin-grid {{ grid-template-columns: 1fr; }}
    .person-grid {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>
<div class="shell">
  <aside class="sidebar" id="sidebar">
    <div class="side-top">
      <div class="brand-box" id="brandHome" title="返回首页">
        {inline_logo}
        <div class="brand-meta">
          <div class="brand-title truncate">{safe_title}</div>
          <div class="brand-sub truncate" id="brandSub"></div>
        </div>
      </div>

      <label class="search-box" title="按 Ctrl+K 快速搜索全库文件与人员">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
        <input id="search" type="search" placeholder="搜索文件 / 人员..." autocomplete="off" />
        <kbd class="search-kbd">Ctrl K</kbd>
      </label>
    </div>

    <nav class="side-nav" id="sideNav"></nav>

    <div class="side-foot">
      <button class="nav-item" id="themeBtn" type="button">
        <span class="nav-left" id="themeLabel"></span>
      </button>
      <div class="foot-meta truncate" id="footMeta"></div>
    </div>
  </aside>

  <div class="main-col">
    <header class="topbar">
      <div class="topbar-left">
        <button class="icon-btn" id="toggleSidebarBtn" type="button" title="收起 / 展开侧边栏">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M9 3v18"/></svg>
        </button>
        <h1 class="page-title truncate" id="pageTitle">首页</h1>
      </div>
      <div class="topbar-right" id="topbarRight"></div>
    </header>

    <main class="content" id="mainContent"></main>
  </div>
</div>

<script>
const PORTAL = {data_json};

const ICONS = {{
  home: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/></svg>',
  files: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/></svg>',
  minutes: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/></svg>',
  mic: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" x2="12" y1="19" y2="22"/></svg>',
  book: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H19a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1H6.5a1 1 0 0 1 0-5H20"/></svg>',
  table: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v18"/><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18"/><path d="M3 15h18"/></svg>',
  slides: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3h20"/><path d="M21 3v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V3"/><path d="m7 21 5-5 5 5"/></svg>',
  link: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>',
  calendar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/></svg>',
  users: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
  pin: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/></svg>',
  moon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>',
  sun: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>',
}};

let state = {{ view: "home", q: "", peopleCamp: "all", peopleQuery: "" }};
const HAS_PEOPLE = Boolean(PORTAL.people && PORTAL.people.total > 0);

function esc(s) {{
  return String(s).replace(/[&<>"']/g, m => ({{ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }}[m]));
}}

function catIcon(cat) {{
  const c = cat.toLowerCase();
  if (c.includes("纪要") || c.includes("minute")) return ICONS.minutes;
  if (c.includes("转录") || c.includes("transcript")) return ICONS.mic;
  if (c.includes("学习") || c.includes("study") || c.includes("doc")) return ICONS.book;
  if (c.includes("表") || c.includes("table") || c.includes("sheet")) return ICONS.table;
  if (c.includes("汇报") || c.includes("report") || c.includes("slide")) return ICONS.slides;
  return ICONS.files;
}}

function findCategory(keywords) {{
  return PORTAL.categories.find(c => keywords.some(k => c.toLowerCase().includes(k))) || "";
}}

const counts = {{}};
PORTAL.files.forEach(f => {{ counts[f.cat] = (counts[f.cat] || 0) + 1; }});

const minutesCat = findCategory(["纪要", "minute"]);
const transcriptCat = findCategory(["转录", "transcript"]);
const teamsubCount = PORTAL.files.filter(f => f.teamsub_session).length;

document.getElementById("brandSub").textContent = `${{PORTAL.workspaceName}} · ${{PORTAL.files.length}} 个文件`;
document.getElementById("footMeta").textContent = `更新于 ${{PORTAL.generatedAt}}`;

function renderThemeBtn() {{
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  document.getElementById("themeLabel").innerHTML = `${{isDark ? ICONS.sun : ICONS.moon}}<span>${{isDark ? "切换亮色外观" : "切换深色外观"}}</span>`;
}}

function renderSidebar() {{
  const navItems = [
    {{ id: "home", label: "首页", icon: ICONS.home, badge: "" }},
    ...(HAS_PEOPLE ? [{{ id: "__people__", label: "人员图谱", icon: ICONS.users, badge: String(PORTAL.people.total) }}] : []),
    ...PORTAL.categories.map(c => ({{ id: c, label: c, icon: catIcon(c), badge: String(counts[c] || 0) }})),
  ];
  const allBtn = {{ id: "__all__", label: "全部文件", icon: ICONS.files, badge: String(PORTAL.files.length) }};
  const activeId = state.q ? "__search__" : state.view;
  const renderBtn = item => `
    <button class="nav-item ${{activeId === item.id ? "active" : ""}}" data-view="${{esc(item.id)}}" type="button">
      <span class="nav-left">${{item.icon}}<span class="truncate">${{esc(item.label)}}</span></span>
      ${{item.badge ? `<span class="nav-badge">${{esc(item.badge)}}</span>` : ""}}
    </button>
  `;
  document.getElementById("sideNav").innerHTML =
    navItems.map(renderBtn).join("") + `<div class="nav-sep"></div>` + renderBtn(allBtn);
}}

function renderActions(f) {{
  const ts = f.teamsub_session
    ? `<a class="copy-btn teamsub-btn" href="teamsub://open?session=${{encodeURIComponent(f.teamsub_session)}}">TeamsSub</a>`
    : "";
  return `<span class="actions">${{ts}}<button class="copy-btn" type="button" data-path="${{esc(f.abs)}}">复制路径</button></span>`;
}}

function pickHighlightEvent() {{
  const events = PORTAL.schedule || [];
  if (!events.length) return null;
  const todayList = events.filter(ev => ev.date === PORTAL.today);
  if (todayList.length) {{
    const nextToday = todayList.find(ev => ev.time >= PORTAL.nowTime);
    return {{ ev: nextToday || todayList[0], isToday: true }};
  }}
  const future = events.find(ev => ev.date > PORTAL.today);
  return {{ ev: future || events[0], isToday: false }};
}}

function renderHome() {{
  const minutesCnt = minutesCat ? (counts[minutesCat] || 0) : 0;
  const transcriptCnt = transcriptCat ? (counts[transcriptCat] || 0) : 0;
  const todaySchedCnt = (PORTAL.schedule || []).filter(e => e.date === PORTAL.today).length;

  const kpis = [
    {{ label: "总文件数", val: PORTAL.files.length, icon: ICONS.files, tone: "", target: "__all__" }},
    {{ label: "会议纪要", val: minutesCnt, icon: ICONS.minutes, tone: "accent", target: minutesCat || "__all__" }},
    {{ label: "会议转录", val: transcriptCnt, icon: ICONS.mic, tone: "", target: transcriptCat || "__all__" }},
    {{ label: "TeamsSub 联动", val: teamsubCount, icon: ICONS.link, tone: "accent", valTone: "accent", target: transcriptCat || "__all__" }},
    {{ label: "本周例会", val: (PORTAL.schedule || []).length, icon: ICONS.calendar, tone: todaySchedCnt ? "warn" : "", target: "home" }},
    HAS_PEOPLE
      ? {{ label: "人员图谱", val: PORTAL.people.total, icon: ICONS.users, tone: "ok", target: "__people__" }}
      : {{ label: "置顶快捷", val: (PORTAL.pinned || []).length, icon: ICONS.pin, tone: "ok", target: "home" }},
  ];

  const kpiHtml = `<div class="kpi-grid">${{kpis.map(k => `
    <button class="kpi-card" type="button" data-jump="${{esc(k.target)}}">
      <div class="kpi-head">
        <span class="kpi-label truncate">${{esc(k.label)}}</span>
        <span class="kpi-ico ${{k.tone}}">${{k.icon}}</span>
      </div>
      <div class="kpi-val ${{k.valTone || ""}}">${{k.val}}</div>
    </button>
  `).join("")}}</div>`;

  const pinnedHtml = (PORTAL.pinned || []).length
    ? `<div class="pin-grid">${{PORTAL.pinned.map(p => `
        <a class="quick-tile" href="${{p.href}}" target="_blank">
          <div class="quick-main">
            <div class="quick-label truncate">${{esc(p.label)}}</div>
            <div class="quick-cat truncate">${{esc(p.cat)}}</div>
          </div>
          <span class="ext ext-${{esc(p.ext)}}">${{esc(p.ext)}}</span>
        </a>
      `).join("")}}</div>`
    : `<div class="empty">暂无置顶快捷文件</div>`;

  const recentFiles = PORTAL.files.slice(0, 6);
  const recentHtml = recentFiles.length
    ? `<div class="file-list">${{recentFiles.map(f => `
        <div class="file-row">
          <div class="file-main">
            <span class="file-cat-pill">${{esc(f.cat)}}</span>
            <div class="file-name-wrap">
              <a class="file-link" href="${{f.href}}" target="_blank" title="${{esc(f.name)}}">${{esc(f.name)}}</a>
              ${{f.sub ? `<div class="file-sub truncate">${{esc(f.sub)}}</div>` : ""}}
            </div>
          </div>
          <div class="file-right">
            <span class="ext ext-${{esc(f.ext)}}">${{esc(f.ext)}}</span>
            <span class="mtime">${{esc(f.mtime.slice(5))}}</span>
            ${{renderActions(f)}}
          </div>
        </div>
      `).join("")}}</div>`
    : `<div class="empty">工作区暂无文件</div>`;

  const hi = pickHighlightEvent();
  const bannerHtml = hi
    ? `<div class="banner-info">
        <div class="truncate">
          <div class="banner-kicker">${{hi.isToday ? "今日例会" : "下一场例会"}} · ${{esc(hi.ev.date.slice(5))}} ${{esc(hi.ev.weekday)}}</div>
          <div class="banner-title truncate">${{esc(hi.ev.title)}}</div>
        </div>
        <div class="banner-right">
          <div class="banner-time">${{esc(hi.ev.time)}}</div>
          <div class="banner-tag">${{hi.isToday ? "今日" : esc(hi.ev.weekday)}}</div>
        </div>
      </div>`
    : "";

  const schedListHtml = (PORTAL.schedule || []).length
    ? `<div class="sched-list">${{PORTAL.schedule.map(ev => {{
        const isToday = ev.date === PORTAL.today;
        return `
          <div class="sched-row">
            <div class="sched-left">
              <span class="sched-badge ${{isToday ? "today" : ""}}">${{esc(ev.weekday)}}</span>
              <span class="sched-title truncate" title="${{esc(ev.title)}}">${{esc(ev.title)}}</span>
            </div>
            <span class="sched-dt">${{esc(ev.date.slice(5))}} ${{esc(ev.time)}}</span>
          </div>`;
      }}).join("")}}</div>`
    : `<div class="empty">暂无近期例会安排</div>`;

  return `
    ${{kpiHtml}}
    <div class="dash-grid">
      <section class="card">
        <div class="sec-head">
          <div class="sec-title-wrap">
            <h2 class="sec-title">高频直达</h2>
            <span class="sec-count">${{(PORTAL.pinned || []).length}}</span>
          </div>
          <button class="pmo-btn" type="button" data-jump="__all__">全部文件</button>
        </div>
        ${{pinnedHtml}}

        <div class="section-divider"></div>

        <div class="sec-head">
          <div class="sec-title-wrap">
            <h2 class="sec-title">最近更新</h2>
            <span class="sec-count">${{recentFiles.length}}</span>
          </div>
          <span class="mtime">按修改时间倒序</span>
        </div>
        ${{recentHtml}}
      </section>

      <section class="card">
        <div class="sec-head">
          <div class="sec-title-wrap">
            <h2 class="sec-title">本周例会 · 近期日程</h2>
            <span class="sec-count">${{(PORTAL.schedule || []).length}}</span>
          </div>
        </div>
        ${{bannerHtml}}
        ${{schedListHtml}}
      </section>
    </div>
  `;
}}

function renderFileTable(rows) {{
  if (!rows.length) {{
    return `<section class="card"><div class="empty">无匹配文件</div></section>`;
  }}
  return `
    <section class="card table-card">
      <table>
        <thead>
          <tr>
            <th style="width:12%">分类</th>
            <th style="width:46%">文件与目录</th>
            <th style="width:8%">类型</th>
            <th style="width:16%">更新时间</th>
            <th style="width:18%">操作</th>
          </tr>
        </thead>
        <tbody>
          ${{rows.map(f => `
            <tr>
              <td><span class="file-cat-pill">${{esc(f.cat)}}</span></td>
              <td>
                <a class="file-link" href="${{f.href}}" target="_blank">${{esc(f.name)}}</a>
                ${{f.sub ? `<div class="file-sub truncate">${{esc(f.sub)}}</div>` : ""}}
              </td>
              <td><span class="ext ext-${{esc(f.ext)}}">${{esc(f.ext)}}</span></td>
              <td class="mtime">${{esc(f.mtime)}}</td>
              <td>${{renderActions(f)}}</td>
            </tr>
          `).join("")}}
        </tbody>
      </table>
    </section>
  `;
}}

function renderPersonCard(m, campName = "") {{
  const emailBtn = m.email && m.email.includes("@")
    ? `<button class="email-btn" type="button" data-copy-email="${{esc(m.email)}}" title="点击复制邮箱：${{esc(m.email)}}">${{esc(m.email)}}</button>`
    : (m.email ? `<span class="mtime truncate">${{esc(m.email)}}</span>` : "");
  return `
    <div class="person-card">
      <div>
        <div class="person-top">
          <div class="person-name truncate" title="${{esc(m.name)}}">${{esc(m.name)}}</div>
          ${{m.alias && m.alias !== "-" ? `<span class="person-alias">${{esc(m.alias)}}</span>` : ""}}
        </div>
        ${{m.role ? `<div class="person-role truncate" title="${{esc(m.role)}}">${{esc(m.role)}}</div>` : ""}}
        ${{m.scope ? `<div class="person-scope" title="${{esc(m.scope)}}">${{esc(m.scope)}}</div>` : ""}}
      </div>
      <div class="person-foot">
        ${{emailBtn}}
        ${{campName ? `<span class="file-cat-pill">${{esc(campName)}}</span>` : ""}}
      </div>
    </div>
  `;
}}

function tierClass(level) {{
  const lv = String(level || "").toUpperCase();
  if (lv.startsWith("L1")) return "tier-l1";
  if (lv.startsWith("L2")) return "tier-l2";
  return "tier-l3";
}}

function renderPeopleView() {{
  const camps = (PORTAL.people && PORTAL.people.camps) || [];
  const q = state.peopleQuery.trim().toLowerCase();
  const segBtns = [
    `<button class="seg-btn ${{state.peopleCamp === "all" ? "active" : ""}}" type="button" data-camp="all">全部<span class="seg-cnt">${{PORTAL.people.total}}</span></button>`,
    ...camps.map(c => `<button class="seg-btn ${{state.peopleCamp === c.id ? "active" : ""}}" type="button" data-camp="${{esc(c.id)}}">${{esc(c.name)}}<span class="seg-cnt">${{c.count}}</span></button>`),
  ].join("");

  const toolbar = `
    <div class="people-toolbar">
      <div class="seg-group">${{segBtns}}</div>
      <input class="people-search" id="peopleSearch" type="search" value="${{esc(state.peopleQuery)}}" placeholder="搜姓名 / 简称 / 模块 / 邮箱..." autocomplete="off" />
    </div>
  `;

  const sections = [];
  for (const camp of camps) {{
    if (state.peopleCamp !== "all" && state.peopleCamp !== camp.id) continue;
    const matchedTiers = [];
    let campMatched = 0;
    for (const tier of (camp.tiers || [])) {{
      const members = (tier.members || []).filter(m => {{
        if (!q) return true;
        const hay = `${{m.name}} ${{m.alias}} ${{m.role}} ${{m.scope}} ${{m.email}} ${{(m.tags || []).join(" ")}} ${{camp.name}} ${{tier.title}}`.toLowerCase();
        return hay.includes(q);
      }});
      if (members.length) {{
        campMatched += members.length;
        matchedTiers.push({{ ...tier, members }});
      }}
    }}
    if (!matchedTiers.length) continue;

    const tiersHtml = matchedTiers.map((tier, idx) => `
      <div class="tier-block">
        <div class="tier-head">
          <div class="tier-head-left">
            <span class="tier-badge ${{tierClass(tier.level)}}">${{esc(tier.level)}}</span>
            <span class="tier-title">${{esc(tier.title)}}</span>
          </div>
          <span class="sec-count">${{tier.members.length}}</span>
        </div>
        <div class="person-grid">
          ${{tier.members.map(m => renderPersonCard(m)).join("")}}
        </div>
      </div>
      ${{idx < matchedTiers.length - 1 ? `<div class="tier-connector" aria-hidden="true"><div class="tier-connector-line"></div><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg></div>` : ""}}
    `).join("");

    sections.push(`
      <section class="card">
        <div class="sec-head">
          <div class="sec-title-wrap">
            <h2 class="sec-title">${{esc(camp.name)}}</h2>
            <span class="sec-count">${{campMatched}}</span>
          </div>
          <span class="mtime">自上而下层级视图</span>
        </div>
        ${{tiersHtml}}
      </section>
    `);
  }}

  return toolbar + (sections.length ? sections.join("") : `<section class="card"><div class="empty">无匹配人员</div></section>`);
}}

function searchPeople(q) {{
  if (!HAS_PEOPLE || !q) return [];
  const hits = [];
  for (const camp of (PORTAL.people.camps || [])) {{
    for (const tier of (camp.tiers || [])) {{
      for (const m of (tier.members || [])) {{
        const hay = `${{m.name}} ${{m.alias}} ${{m.role}} ${{m.scope}} ${{m.email}} ${{(m.tags || []).join(" ")}} ${{camp.name}}`.toLowerCase();
        if (hay.includes(q)) hits.push({{ member: m, camp: camp.name }});
      }}
    }}
  }}
  return hits;
}}

function renderMain() {{
  const titleEl = document.getElementById("pageTitle");
  const rightEl = document.getElementById("topbarRight");
  const mainEl = document.getElementById("mainContent");

  if (state.q) {{
    const rows = PORTAL.files.filter(f =>
      `${{f.name}} ${{f.cat}} ${{f.sub}} ${{f.ext}} ${{f.mtime}}`.toLowerCase().includes(state.q)
    );
    const pHits = searchPeople(state.q);
    titleEl.textContent = `搜索结果 · 文件 ${{rows.length}} · 人员 ${{pHits.length}}`;
    rightEl.innerHTML = `<button class="pmo-btn" type="button" id="clearSearchBtn">清空搜索</button>`;
    const peopleBlock = pHits.length
      ? `<section class="card">
          <div class="sec-head">
            <div class="sec-title-wrap"><h2 class="sec-title">匹配人员</h2><span class="sec-count">${{pHits.length}}</span></div>
            <button class="pmo-btn" type="button" data-jump="__people__">打开人员图谱</button>
          </div>
          <div class="person-grid">${{pHits.slice(0, 12).map(h => renderPersonCard(h.member, h.camp)).join("")}}</div>
        </section>`
      : "";
    mainEl.innerHTML = peopleBlock + renderFileTable(rows);
    return;
  }}

  if (state.view === "__people__" && HAS_PEOPLE) {{
    titleEl.textContent = PORTAL.people.title || "人员图谱";
    rightEl.innerHTML = `<span class="mtime">共 ${{PORTAL.people.total}} 人${{PORTAL.people.updated_at ? ` · ${{PORTAL.people.updated_at}}` : ""}}</span><button class="pmo-btn" type="button" data-jump="home">返回首页</button>`;
    mainEl.innerHTML = renderPeopleView();
    return;
  }}

  if (state.view === "home") {{
    titleEl.textContent = "首页";
    rightEl.innerHTML = `<span class="mtime">共 ${{PORTAL.files.length}} 个文件</span>`;
    mainEl.innerHTML = renderHome();
    return;
  }}

  const rows = state.view === "__all__"
    ? PORTAL.files
    : PORTAL.files.filter(f => f.cat === state.view);
  titleEl.textContent = state.view === "__all__" ? "全部文件" : state.view;
  rightEl.innerHTML = `<span class="mtime">${{rows.length}} 个文件</span><button class="pmo-btn" type="button" data-jump="home">返回首页</button>`;
  mainEl.innerHTML = renderFileTable(rows);
}}

function renderAll() {{
  renderThemeBtn();
  renderSidebar();
  renderMain();
}}

document.getElementById("brandHome").addEventListener("click", () => {{
  state.q = "";
  document.getElementById("search").value = "";
  state.view = "home";
  renderAll();
}});

document.getElementById("sideNav").addEventListener("click", e => {{
  const btn = e.target.closest("button[data-view]");
  if (!btn) return;
  state.q = "";
  document.getElementById("search").value = "";
  state.view = btn.dataset.view;
  renderAll();
}});

document.addEventListener("click", e => {{
  const jump = e.target.closest("[data-jump]");
  if (jump) {{
    state.q = "";
    document.getElementById("search").value = "";
    state.view = jump.dataset.jump;
    renderAll();
    return;
  }}
  if (e.target.closest("#clearSearchBtn")) {{
    state.q = "";
    document.getElementById("search").value = "";
    renderAll();
    return;
  }}
  const campBtn = e.target.closest("button[data-camp]");
  if (campBtn) {{
    state.peopleCamp = campBtn.dataset.camp;
    renderMain();
    return;
  }}
  const emailBtn = e.target.closest("button.email-btn[data-copy-email]");
  if (emailBtn) {{
    navigator.clipboard?.writeText(emailBtn.dataset.copyEmail);
    const old = emailBtn.textContent;
    emailBtn.textContent = "已复制邮箱";
    setTimeout(() => emailBtn.textContent = old, 1200);
    return;
  }}
  const copyBtn = e.target.closest("button.copy-btn[data-path]");
  if (copyBtn) {{
    navigator.clipboard?.writeText(copyBtn.dataset.path);
    const old = copyBtn.textContent;
    copyBtn.textContent = "已复制";
    setTimeout(() => copyBtn.textContent = old, 1200);
  }}
}});

const searchInput = document.getElementById("search");
searchInput.addEventListener("input", e => {{
  state.q = e.target.value.trim().toLowerCase();
  renderSidebar();
  renderMain();
}});

document.addEventListener("input", e => {{
  if (e.target && e.target.id === "peopleSearch") {{
    state.peopleQuery = e.target.value;
    const pos = e.target.selectionStart;
    renderMain();
    const nextInput = document.getElementById("peopleSearch");
    if (nextInput) {{
      nextInput.focus();
      try {{ nextInput.setSelectionRange(pos, pos); }} catch {{}}
    }}
  }}
}});

document.addEventListener("keydown", e => {{
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {{
    e.preventDefault();
    searchInput.focus();
    searchInput.select();
  }} else if (e.key === "Escape" && document.activeElement === searchInput) {{
    searchInput.value = "";
    state.q = "";
    searchInput.blur();
    renderAll();
  }}
}});

document.getElementById("themeBtn").addEventListener("click", () => {{
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  const next = isDark ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  try {{ localStorage.setItem("helm_portal_theme", next); }} catch {{}}
  renderThemeBtn();
}});

document.getElementById("toggleSidebarBtn").addEventListener("click", () => {{
  document.getElementById("sidebar").classList.toggle("collapsed");
}});

renderAll();
</script>
</body>
</html>
"""


def build_portal(
    root: str | Path | None = None,
    *,
    config_path: str | Path | None = None,
    schedule_path: str | Path | None = None,
    people_path: str | Path | None = None,
    output_name: str | None = None,
    title: str | None = None,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Generate the offline workspace HTML portal and return metadata."""
    cfg = load_config(config_path)
    resolved_root = str(root or cfg.get("workspace", {}).get("root") or "").strip()
    if not resolved_root:
        raise ValueError("Workspace root is not configured. Pass 'root' or configure workspace.root.")
    root_path = Path(resolved_root).expanduser().resolve()
    if not root_path.is_dir():
        raise FileNotFoundError(f"Workspace directory does not exist: {root_path}")

    portal_cfg = cfg.get("portal", {}) if isinstance(cfg.get("portal"), dict) else {}
    filename = (output_name or str(portal_cfg.get("filename") or DEFAULT_PORTAL_FILENAME)).strip()
    if not filename or "/" in filename or "\\" in filename:
        raise ValueError("Portal output filename must be a plain filename")

    portal_title = (title or str(portal_cfg.get("title") or "")).strip() or f"{root_path.name} 工作导航台"
    items = scan_workspace_files(root_path, exclude_names={filename})
    pinned = _resolve_pinned(items, portal_cfg.get("pinned"))
    schedule_events = load_schedule(schedule_path)
    people = load_people(people_path)

    html_doc = render_portal_html(
        title=portal_title,
        root=root_path,
        items=items,
        pinned=pinned,
        schedule_events=schedule_events,
        people=people,
        now=now,
    )
    out_path = root_path / filename
    out_path.write_text(html_doc, encoding="utf-8")
    return {
        "ok": True,
        "output": str(out_path),
        "workspace_root": str(root_path),
        "title": portal_title,
        "file_count": len(items),
        "pinned_count": len(pinned),
        "schedule_count": len(schedule_events),
        "teamsub_count": sum(1 for it in items if it.get("teamsub_session")),
        "people_count": people["total"],
    }

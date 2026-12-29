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

from helm.config import list_projects, load_config
from helm.people import load_people
from helm.plan import load_major_plan
from helm.schedule import expand_schedule, load_schedule_data

DEFAULT_PORTAL_FILENAME = "工作导航台.html"
ROOT_CATEGORY = "根目录"
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
TEAMSUB_SOURCE_RE = re.compile(r"^##\s*(?:来源|Source)[：:]\s*([^\s]+?)(?:\.sqlite3)?\s*$")
BIZ_DATE_RE = re.compile(r"(20\d\d-\d\d-\d\d)")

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


def _resolve_category_group(
    raw_cat: str,
    all_raw_cats: set[str],
    custom_groups: dict[str, list[str]] | None = None,
) -> str:
    """Map physical top-level folder names into logical sidebar categories (100% generic)."""
    if isinstance(custom_groups, dict):
        for group_name, members in custom_groups.items():
            if isinstance(members, list) and raw_cat in members:
                return str(group_name).strip() or raw_cat

    def _is_learning_material(name: str) -> bool:
        low = name.lower()
        if any(ex in low for ex in ("汇报", "report", "纪要", "minute", "转录", "transcript", "表", "table")):
            return False
        return any(k in low for k in ("学习", "材料", "资料", "study", "reference", "material"))

    if _is_learning_material(raw_cat):
        matching = [c for c in all_raw_cats if _is_learning_material(c)]
        if len(matching) >= 2:
            return "学习材料"
    return raw_cat


def scan_workspace_files(
    root: Path,
    exclude_names: set[str] | None = None,
    *,
    category_groups: dict[str, list[str]] | None = None,
) -> list[dict[str, Any]]:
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
            raw_cat = parts[0] if len(parts) > 1 else ROOT_CATEGORY
            sub = "/".join(parts[1:-1]) if len(parts) > 2 else ""
            stat = fpath.stat()
            mtime = dt.datetime.fromtimestamp(stat.st_mtime)
            ext = fpath.suffix.lstrip(".").upper() or "FILE"
            href = "/".join(quote(p) for p in parts)
            teamsub_session = _extract_teamsub_session(fpath) if ext == "MD" else ""
            mtime_str = mtime.strftime("%Y-%m-%d %H:%M")
            found_dates = BIZ_DATE_RE.findall(rel.as_posix())
            biz_date = found_dates[-1] if found_dates else mtime_str[:10]
            items.append(
                {
                    "name": fname,
                    "cat": raw_cat,
                    "raw_cat": raw_cat,
                    "sub": sub,
                    "rel": rel.as_posix(),
                    "abs": str(fpath),
                    "href": href,
                    "ext": ext,
                    "biz_date": biz_date,
                    "mtime": mtime_str,
                    "mtime_ts": stat.st_mtime,
                    "size_kb": round(stat.st_size / 1024, 1),
                    "teamsub_session": teamsub_session,
                }
            )

    all_raw_cats = {it["raw_cat"] for it in items if it["raw_cat"] != ROOT_CATEGORY}
    for it in items:
        if it["raw_cat"] != ROOT_CATEGORY:
            it["cat"] = _resolve_category_group(it["raw_cat"], all_raw_cats, category_groups)

    items.sort(key=lambda x: (x["biz_date"], x["mtime_ts"]), reverse=True)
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


def _ordered_categories(
    items: list[dict[str, Any]],
    pinned: list[dict[str, str]],
    root: Path | None = None,
    *,
    hide_daily: bool = False,
) -> list[str]:
    cats_set = {it["cat"] for it in items if it["cat"] != ROOT_CATEGORY}
    merged_raw_cats = {
        it.get("raw_cat")
        for it in items
        if it.get("raw_cat") and it.get("raw_cat") != it.get("cat")
    }
    if root and root.is_dir():
        for entry in root.iterdir():
            if not entry.is_dir():
                continue
            name = entry.name
            if name.startswith(".") or name in {"__pycache__", "node_modules", ".git", ".venv"} or name in merged_raw_cats:
                continue
            cats_set.add(name)
    if hide_daily:
        cats_set = {c for c in cats_set if c.lower() not in {"日报", "daily"}}

    cats = sorted(cats_set)
    canonical = ["会议纪要", "Minutes", "会议转录", "Transcripts", "周报", "Weekly", "学习材料", "Study"]
    preferred: list[str] = [c for c in canonical if c in cats]
    for p in pinned:
        c = p.get("cat", "")
        if c and c in cats and c not in preferred:
            preferred.append(c)
    ordered = preferred + [c for c in cats if c not in preferred]
    if any(it["cat"] == ROOT_CATEGORY for it in items):
        ordered.append(ROOT_CATEGORY)
    return ordered


def _scan_daily_reports(root: Path, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Discover historical daily reports under <workspace>/日报/ (with fallback to 汇报材料/日报/)."""
    candidate_dirs = [d for d in (root / "日报", root / "汇报材料" / "日报") if d.is_dir()]
    if not candidate_dirs:
        return []

    by_rel = {it["rel"].lower(): it for it in items}
    by_name: dict[str, dict[str, Any]] = {}
    for it in items:
        by_name.setdefault(it["name"].lower(), it)

    def resolve_ref(ref: Any) -> dict[str, str]:
        if isinstance(ref, dict):
            raw_path = str(ref.get("path") or ref.get("file") or "").strip()
            label = str(ref.get("label") or "").strip()
            ts = str(ref.get("teamsub_session") or "").strip()
        else:
            raw_path = str(ref or "").strip()
            label = ""
            ts = ""
        norm = raw_path.replace("\\", "/").lstrip("./")
        matched = by_rel.get(norm.lower()) or by_name.get(Path(norm).name.lower())
        if matched:
            return {
                "label": label or raw_path or matched["name"],
                "href": matched["href"],
                "abs": matched["abs"],
                "ext": matched["ext"],
                "biz_date": matched.get("biz_date") or matched["mtime"][:10],
                "teamsub_session": ts or str(matched.get("teamsub_session") or ""),
            }
        href = "/".join(quote(p) for p in Path(norm).parts) if norm else ""
        ext = Path(norm).suffix.lstrip(".").upper() if norm else ""
        abs_str = str((root / norm).resolve()) if norm else ""
        dates = BIZ_DATE_RE.findall(norm)
        return {
            "label": label or raw_path,
            "href": href,
            "abs": abs_str,
            "ext": ext,
            "biz_date": dates[-1] if dates else "",
            "teamsub_session": ts,
        }

    by_date: dict[str, dict[str, Any]] = {}
    date_re = re.compile(r"^(20\d\d-\d\d-\d\d)_工作日报\.(json|html)$", re.IGNORECASE)
    for report_dir in candidate_dirs:
        for fpath in sorted(report_dir.iterdir()):
            if not fpath.is_file():
                continue
            m = date_re.match(fpath.name)
            if not m:
                continue
            d_str, ext_l = m.group(1), m.group(2).lower()
            entry = by_date.setdefault(d_str, {"date": d_str, "html_href": "", "data": None, "resolved_outputs": []})
            if ext_l == "html" and not entry["html_href"]:
                rel = fpath.relative_to(root)
                entry["html_href"] = "/".join(quote(p) for p in rel.parts)
            elif ext_l == "json" and entry["data"] is None:
                try:
                    parsed = json.loads(fpath.read_text(encoding="utf-8-sig"))
                    if isinstance(parsed, dict):
                        entry["data"] = parsed
                        resolved_outs = [
                            resolve_ref(o) for o in (parsed.get("outputs") or []) if o
                        ]
                        resolved_outs.sort(key=lambda o: (o.get("biz_date") or d_str, o.get("label") or ""), reverse=True)
                        entry["resolved_outputs"] = resolved_outs
                except Exception:
                    continue

    reports = sorted(by_date.values(), key=lambda r: r["date"], reverse=True)
    return reports


def render_portal_html(
    *,
    title: str,
    root: Path,
    items: list[dict[str, Any]],
    pinned: list[dict[str, str]],
    schedule_events: list[dict[str, Any]],
    schedule_data: dict[str, Any] | None = None,
    projects: list[dict[str, Any]] | None = None,
    people: dict[str, Any] | None = None,
    major_plan: dict[str, Any] | None = None,
    daily_reports: list[dict[str, Any]] | None = None,
    now: dt.datetime | None = None,
) -> str:
    current = now or dt.datetime.now()
    categories = _ordered_categories(items, pinned, root=root, hide_daily=bool(daily_reports))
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
    proj_list = projects or []
    current_proj = next((p for p in proj_list if p.get("is_current")), None) or (
        proj_list[0] if proj_list else {"id": root.name, "name": title, "subtitle": "", "is_main": True, "archived": False}
    )
    data_json = json.dumps(
        {
            "title": title,
            "workspaceName": root.name,
            "generatedAt": current.strftime("%Y-%m-%d %H:%M"),
            "today": current.strftime("%Y-%m-%d"),
            "nowTime": current.strftime("%H:%M"),
            "root": str(root),
            "projects": proj_list,
            "currentProject": current_proj,
            "schedule": schedule_events,
            "scheduleData": schedule_data or {"recurring": [], "events": schedule_events},
            "people": people or {"exists": False, "title": "人员图谱", "updated_at": "", "total": 0, "camps": []},
            "majorPlan": major_plan or {"exists": False, "project_code": "", "title": "项目主计划", "updated_at": "", "milestones": [], "summary": {"total": 0, "completed": 0, "in_progress": 0, "delayed": 0, "next_p0": None, "upcoming": []}},
            "dailyReports": daily_reports or [],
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
    --shadow-float: 0 16px 48px rgba(20, 27, 45, 0.14), 0 2px 8px rgba(20, 27, 45, 0.06);
    --backdrop: rgba(20, 27, 45, 0.34);
    --ev-blue-bg: #EEF3FE; --ev-blue-bd: #3D6CE0; --ev-blue-fg: #1E40AF;
    --ev-indigo-bg: #EEF2FF; --ev-indigo-bd: #6366F1; --ev-indigo-fg: #3730A3;
    --ev-teal-bg: #ECFDF5; --ev-teal-bd: #0D9488; --ev-teal-fg: #115E59;
    --ev-amber-bg: #FFF7ED; --ev-amber-bd: #D97706; --ev-amber-fg: #9A3412;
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
    --shadow-float: 0 22px 60px rgba(0, 0, 0, 0.62);
    --backdrop: rgba(0, 0, 0, 0.58);
    --ev-blue-bg: rgba(91, 141, 239, 0.18); --ev-blue-bd: #5B8DEF; --ev-blue-fg: #BFDBFE;
    --ev-indigo-bg: rgba(129, 140, 248, 0.18); --ev-indigo-bd: #818CF8; --ev-indigo-fg: #C7D2FE;
    --ev-teal-bg: rgba(45, 212, 191, 0.16); --ev-teal-bd: #2DD4BF; --ev-teal-fg: #99F6E4;
    --ev-amber-bg: rgba(251, 191, 36, 0.16); --ev-amber-bd: #F59E0B; --ev-amber-fg: #FDE68A;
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
  .side-top {{ padding: 14px 12px 10px; display: flex; flex-direction: column; gap: 10px; position: relative; }}
  .brand-box {{
    width: 100%; border: 0; background: transparent; text-align: left; font-family: inherit;
    display: flex; align-items: center; gap: 10px; padding: 5px 6px; border-radius: 10px;
    cursor: pointer; transition: background 0.12s ease;
  }}
  .brand-box:hover {{ background: var(--bg-hover); }}
  .brand-chevron {{ width: 14px; height: 14px; color: var(--text-muted); flex-shrink: 0; }}
  .proj-popover {{
    position: absolute; top: 58px; left: 10px; right: 10px; z-index: 60;
    background: var(--bg-surface); border: 1px solid var(--border);
    border-radius: 12px; box-shadow: var(--shadow-float); padding: 6px;
    display: none; flex-direction: column; gap: 2px;
  }}
  .proj-popover.open {{ display: flex; }}
  .proj-item {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 8px 9px; border-radius: 8px; text-decoration: none; color: var(--text-primary);
    transition: background 0.12s ease;
  }}
  .proj-item:hover {{ background: var(--bg-subtle); }}
  .proj-item.current {{ background: var(--accent-soft); }}
  .proj-item-name {{ font-size: 12.5px; font-weight: 600; color: var(--text-primary); }}
  .proj-item-sub {{ font-size: 11px; color: var(--text-muted); margin-top: 1px; }}
  .proj-tag {{
    padding: 1px 6px; border-radius: 5px; font-size: 10.5px; font-weight: 600; flex-shrink: 0;
    background: var(--bg-subtle); color: var(--text-secondary); border: 1px solid var(--border);
  }}
  .proj-tag.main {{ background: var(--accent-soft); color: var(--accent-text); border-color: rgba(61, 108, 224, 0.28); }}
  .proj-tag.archived {{ background: var(--warn-bg); color: var(--warn-fg); border-color: var(--warn-border); }}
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
  .shell-win-controls {{
    display: none; align-items: center; gap: 2px;
    margin-left: 6px; padding-left: 8px; border-left: 1px solid var(--border);
  }}
  .shell-win-controls.visible {{ display: inline-flex; }}
  .win-btn {{
    width: 32px; height: 28px; border: 0; border-radius: 6px; background: transparent;
    color: var(--text-secondary); display: inline-flex; align-items: center; justify-content: center;
    cursor: pointer; transition: background 0.12s ease, color 0.12s ease;
  }}
  .win-btn:hover {{ background: var(--bg-hover); color: var(--text-primary); }}
  .win-btn.win-close:hover {{ background: #e81123; color: #ffffff; }}
  .win-btn svg {{ width: 13px; height: 13px; }}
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
    cursor: pointer; transition: border-color 0.12s ease;
  }}
  .banner-info:hover {{ border-color: var(--accent); }}
  .banner-kicker {{ font-size: 11px; font-weight: 600; opacity: 0.88; }}
  .banner-title {{ font-size: 13.5px; font-weight: 700; color: var(--text-primary); margin-top: 2px; }}
  .banner-right {{ text-align: right; flex-shrink: 0; }}
  .banner-time {{ font-family: var(--font-mono); font-size: 13px; font-weight: 700; color: var(--text-primary); }}
  .banner-tag {{ font-family: var(--font-mono); font-size: 11px; font-weight: 600; margin-top: 2px; }}

  .sched-list {{ display: flex; flex-direction: column; }}
  .sched-row {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 8px 6px; margin: 0 -6px; border-radius: 7px;
    border-bottom: 1px solid var(--border); cursor: pointer;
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
  .seg-group.sm {{ padding: 2px; border-radius: 8px; }}
  .seg-group.sm .seg-btn {{ height: 24px; padding: 0 8px; font-size: 11.5px; border-radius: 6px; }}
  th.sortable {{ cursor: pointer; user-select: none; }}
  th.sortable:hover {{ color: var(--accent-text); }}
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

  /* Calendar View (Feishu-inspired Week Timeline + Month Grid) */
  .cal-toolbar {{
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
  }}
  .cal-nav {{ display: inline-flex; align-items: center; gap: 6px; }}
  .cal-range {{ font-size: 14px; font-weight: 600; color: var(--text-primary); margin-left: 6px; }}
  .cal-card {{ padding: 0; overflow: hidden; }}
  .week-head {{
    display: grid; grid-template-columns: 56px repeat(7, minmax(0, 1fr));
    border-bottom: 1px solid var(--border); background: var(--bg-subtle);
  }}
  .week-head-cell {{
    padding: 9px 6px; text-align: center; border-left: 1px solid var(--border);
    display: flex; flex-direction: column; align-items: center; gap: 3px;
  }}
  .week-head-cell:first-child {{ border-left: 0; }}
  .week-wd {{ font-size: 11px; color: var(--text-muted); font-weight: 500; }}
  .week-daynum {{
    width: 26px; height: 26px; border-radius: 999px;
    display: inline-flex; align-items: center; justify-content: center;
    font-family: var(--font-mono); font-size: 13px; font-weight: 600; color: var(--text-primary);
  }}
  .week-head-cell.today .week-wd {{ color: var(--accent-text); font-weight: 600; }}
  .week-head-cell.today .week-daynum {{ background: var(--accent); color: #FFFFFF; }}
  .week-body {{
    display: grid; grid-template-columns: 56px repeat(7, minmax(0, 1fr));
    position: relative; background: var(--bg-surface);
  }}
  .time-col {{ display: flex; flex-direction: column; }}
  .time-slot-lbl {{
    height: 54px; padding: 3px 8px 0 0; text-align: right;
    font-family: var(--font-mono); font-size: 11px; color: var(--text-muted);
    border-bottom: 1px dashed var(--border);
  }}
  .time-slot-lbl:last-child {{ border-bottom: 0; }}
  .day-col {{
    position: relative; border-left: 1px solid var(--border); height: 594px;
    background-image: repeating-linear-gradient(to bottom, transparent 0, transparent 53px, var(--border) 53px, var(--border) 54px);
  }}
  .day-col.today {{ background-color: rgba(61, 108, 224, 0.03); }}
  .now-line {{
    position: absolute; left: 0; right: 0; height: 2px; background: #EF4444; z-index: 12; pointer-events: none;
  }}
  .now-line::before {{
    content: ""; position: absolute; left: -4px; top: -3px; width: 8px; height: 8px;
    border-radius: 50%; background: #EF4444;
  }}
  .ev-block {{
    position: absolute; padding: 4px 7px; border-radius: 7px; overflow: hidden;
    border: 0; border-left: 3px solid var(--ev-blue-bd); background: var(--ev-blue-bg); color: var(--ev-blue-fg);
    cursor: pointer; text-align: left; font-family: inherit; z-index: 5;
    box-shadow: var(--shadow-xs); transition: transform 0.1s ease, box-shadow 0.12s ease;
  }}
  .ev-block:hover {{ transform: translateY(-1px); box-shadow: var(--shadow-card-hover); z-index: 15; }}
  .ev-block.ev-indigo {{ border-left-color: var(--ev-indigo-bd); background: var(--ev-indigo-bg); color: var(--ev-indigo-fg); }}
  .ev-block.ev-teal {{ border-left-color: var(--ev-teal-bd); background: var(--ev-teal-bg); color: var(--ev-teal-fg); }}
  .ev-block.ev-amber {{ border-left-color: var(--ev-amber-bd); background: var(--ev-amber-bg); color: var(--ev-amber-fg); }}
  .ev-block.past {{ opacity: 0.56; }}
  .ev-block.next-up {{ outline: 1.5px solid var(--accent); outline-offset: 0; }}
  .ev-time {{ font-family: var(--font-mono); font-size: 10.5px; font-weight: 600; opacity: 0.9; }}
  .ev-title {{ font-size: 12px; font-weight: 600; line-height: 1.25; margin-top: 1px; }}

  /* Month Grid */
  .month-head {{
    display: grid; grid-template-columns: repeat(7, minmax(0, 1fr));
    background: var(--bg-subtle); border-bottom: 1px solid var(--border);
  }}
  .month-head div {{
    padding: 8px 10px; text-align: center; font-size: 11.5px; font-weight: 600; color: var(--text-muted);
    border-left: 1px solid var(--border);
  }}
  .month-head div:first-child {{ border-left: 0; }}
  .month-grid {{
    display: grid; grid-template-columns: repeat(7, minmax(0, 1fr));
  }}
  .month-cell {{
    min-height: 108px; padding: 6px; border-left: 1px solid var(--border); border-bottom: 1px solid var(--border);
    display: flex; flex-direction: column; gap: 4px; min-width: 0;
  }}
  .month-cell:nth-child(7n + 1) {{ border-left: 0; }}
  .month-cell.other-month {{ background: var(--bg-subtle); opacity: 0.55; }}
  .month-day {{
    font-family: var(--font-mono); font-size: 11.5px; font-weight: 600; color: var(--text-secondary);
    width: 22px; height: 22px; border-radius: 999px; display: inline-flex; align-items: center; justify-content: center;
  }}
  .month-cell.today .month-day {{ background: var(--accent); color: #FFFFFF; }}
  .month-ev {{
    display: flex; align-items: center; gap: 4px; width: 100%; border: 0; text-align: left;
    padding: 2px 5px; border-radius: 5px; font-size: 11px; font-family: inherit; cursor: pointer;
    border-left: 2.5px solid var(--ev-blue-bd); background: var(--ev-blue-bg); color: var(--ev-blue-fg);
  }}
  .month-ev.ev-indigo {{ border-left-color: var(--ev-indigo-bd); background: var(--ev-indigo-bg); color: var(--ev-indigo-fg); }}
  .month-ev.ev-teal {{ border-left-color: var(--ev-teal-bd); background: var(--ev-teal-bg); color: var(--ev-teal-fg); }}
  .month-ev.ev-amber {{ border-left-color: var(--ev-amber-bd); background: var(--ev-amber-bg); color: var(--ev-amber-fg); }}
  .month-ev:hover {{ filter: brightness(0.96); }}

  /* Read-Only Pre-Meeting Briefing Modal */
  .modal-backdrop {{
    position: fixed; inset: 0; z-index: 80; background: var(--backdrop);
    display: none; align-items: center; justify-content: center; padding: 20px;
  }}
  .modal-backdrop.open {{ display: flex; }}
  .modal-card {{
    width: 100%; max-width: 640px; max-height: 86vh; overflow-y: auto;
    background: var(--bg-surface); border: 1px solid var(--border);
    border-radius: 14px; box-shadow: var(--shadow-float); padding: 18px 20px;
    display: flex; flex-direction: column; gap: 14px;
  }}
  .modal-head {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }}
  .modal-title {{ margin: 0; font-size: 16px; font-weight: 700; color: var(--text-primary); }}
  .modal-sub {{ font-family: var(--font-mono); font-size: 12px; color: var(--text-muted); margin-top: 3px; }}
  .modal-sec-title {{ font-size: 12px; font-weight: 700; color: var(--text-secondary); margin-bottom: 7px; }}
  .join-bar {{
    display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
    padding: 10px 12px; border-radius: 10px; background: var(--bg-subtle); border: 1px solid var(--border);
  }}
  .pmo-btn-primary {{
    background: var(--accent); border-color: var(--accent); color: #FFFFFF;
  }}
  .pmo-btn-primary:hover {{ background: var(--accent-hover); border-color: var(--accent-hover); color: #FFFFFF; }}
  .att-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }}
  .att-card {{
    padding: 8px 10px; border-radius: 8px; background: var(--bg-subtle); border: 1px solid var(--border);
    display: flex; flex-direction: column; gap: 2px;
  }}
  .att-top {{ display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap; }}
  .att-call {{ font-size: 13px; font-weight: 700; color: var(--accent-text); }}
  .att-name {{ font-size: 11.5px; color: var(--text-secondary); }}
  .att-role {{ font-size: 11px; color: var(--text-muted); }}
  .topic-list {{ margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 5px; color: var(--text-primary); font-size: 12.5px; }}
  .rel-list {{ display: flex; flex-direction: column; gap: 6px; }}
  .rel-row {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 7px 10px; border-radius: 8px; background: var(--bg-subtle); border: 1px solid var(--border);
  }}

  /* Major Plan (Legacy C2 Style, Read-Only) */
  .right-stack {{ display: flex; flex-direction: column; gap: 16px; min-width: 0; }}
  .p0-grid {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; }}
  .p0-card {{
    padding: 11px 12px; border-radius: 10px; border: 1px solid var(--border);
    background: var(--bg-subtle); display: flex; flex-direction: column; gap: 4px; min-width: 0;
  }}
  .p0-card.done {{ background: var(--ok-bg); border-color: var(--ok-border); }}
  .p0-card.risk {{ background: var(--err-bg); border-color: var(--err-border); }}
  .p0-card.active {{ background: var(--accent-soft); border-color: rgba(61, 108, 224, 0.28); }}
  .p0-top {{ display: flex; align-items: center; justify-content: space-between; gap: 6px; }}
  .p0-code {{ font-family: var(--font-mono); font-size: 12px; font-weight: 700; color: var(--text-primary); }}
  .p0-cd {{ font-family: var(--font-mono); font-size: 11px; color: var(--text-muted); }}
  .p0-name {{ font-size: 11.5px; color: var(--text-secondary); }}
  .p0-date {{ font-family: var(--font-mono); font-size: 12px; font-weight: 600; color: var(--text-primary); }}
  .lvl-badge, .st-badge {{
    display: inline-flex; align-items: center; padding: 2px 7px; border-radius: 6px;
    font-size: 11px; font-weight: 600; white-space: nowrap;
  }}
  .lvl-p0, .st-risk {{ background: var(--err-bg); color: var(--err-fg); border: 1px solid var(--err-border); }}
  .lvl-p1, .st-warn {{ background: var(--warn-bg); color: var(--warn-fg); border: 1px solid var(--warn-border); }}
  .lvl-p2, .st-neutral {{ background: var(--bg-subtle); color: var(--text-secondary); border: 1px solid var(--border); }}
  .st-ok {{ background: var(--ok-bg); color: var(--ok-fg); border: 1px solid var(--ok-border); }}
  .st-info {{ background: var(--accent-soft); color: var(--accent-text); border: 1px solid rgba(61, 108, 224, 0.24); }}
  .plan-toolbar {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; }}

  /* Daily Report Board (Top-Left Date Switcher) */
  .dr-toolbar {{
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
  }}
  .dr-select-group {{ display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
  .dr-select {{
    height: 30px; min-width: 220px; max-width: 380px; padding: 0 10px; border-radius: 8px;
    border: 1px solid var(--border); background: var(--bg-surface); color: var(--text-primary);
    font-size: 12.5px; font-family: var(--font-mono); outline: none; cursor: pointer;
  }}
  .dr-select:focus {{ border-color: var(--accent); box-shadow: 0 0 0 3px var(--ring); }}
  .dr-headline {{
    padding: 12px 14px; border-radius: 10px; background: var(--accent-soft);
    border: 1px solid rgba(61, 108, 224, 0.24); color: var(--text-primary);
    font-size: 13px; font-weight: 500; line-height: 1.5;
  }}
  .dr-grid-2 {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; align-items: start; }}
  .dr-ch-grid {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }}
  .dr-box {{
    padding: 10px 12px; border-radius: 9px; background: var(--bg-subtle); border: 1px solid var(--border);
    min-width: 0;
  }}
  .dr-box-top {{ display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap; }}
  .dr-ul {{ margin: 6px 0 0; padding-left: 17px; display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--text-primary); }}
  .dr-bad {{ font-size: 12px; color: var(--err-fg); margin-top: 3px; }}
  .dr-ans {{ font-size: 12px; color: var(--ok-fg); font-weight: 500; margin-top: 2px; }}
  .dr-note {{ font-size: 12px; color: var(--text-secondary); margin-top: 3px; }}
  .dr-stack {{ display: flex; flex-direction: column; gap: 8px; }}
  .dr-iframe {{ width: 100%; height: 76vh; border: 0; border-radius: 10px; background: var(--bg-surface); }}

  @media (max-width: 1180px) {{
    .p0-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    .dr-ch-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  }}
  @media (max-width: 820px) {{
    .dr-grid-2, .dr-ch-grid {{ grid-template-columns: 1fr; }}
    .p0-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  }}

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
      <button class="brand-box" id="projectSwitcherBtn" type="button" title="切换项目">
        {inline_logo}
        <div class="brand-meta">
          <div class="brand-title truncate">{safe_title}</div>
          <div class="brand-sub truncate" id="brandSub"></div>
        </div>
        <svg class="brand-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m7 15 5 5 5-5"/><path d="m7 9 5-5 5 5"/></svg>
      </button>
      <div class="proj-popover" id="projectPopover"></div>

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
    <header class="topbar" id="portalTopbar">
      <div class="topbar-left">
        <button class="icon-btn" id="toggleSidebarBtn" type="button" title="收起 / 展开侧边栏">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M9 3v18"/></svg>
        </button>
        <h1 class="page-title truncate" id="pageTitle">首页</h1>
      </div>
      <div class="topbar-right">
        <div class="topbar-right" id="topbarRight"></div>
        <div class="shell-win-controls" id="shellWinControls">
          <button class="win-btn" type="button" data-win="minimize" title="最小化">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="5" y1="12" x2="19" y2="12"/></svg>
          </button>
          <button class="win-btn" type="button" data-win="maximize" title="最大化 / 还原">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="5" y="5" width="14" height="14" rx="1.5"/></svg>
          </button>
          <button class="win-btn win-close" type="button" data-win="close" title="最小化到系统托盘">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="6" y1="6" x2="18" y2="18"/><line x1="18" y1="6" x2="6" y2="18"/></svg>
          </button>
        </div>
      </div>
    </header>

    <main class="content" id="mainContent"></main>
  </div>
</div>

<div class="modal-backdrop" id="briefModal" role="dialog" aria-modal="true">
  <div class="modal-card" id="briefModalCard"></div>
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
  flag: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" x2="4" y1="22" y2="15"/></svg>',
  report: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" x2="8" y1="13" y2="13"/><line x1="16" x2="8" y1="17" y2="17"/><line x1="10" x2="8" y1="9" y2="9"/></svg>',
  users: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
  pin: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/></svg>',
  moon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>',
  sun: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>',
}};

let state = {{
  view: "home",
  q: "",
  fileSort: "date_desc",
  fileSource: "",
  recentSort: "date_desc",
  peopleCamp: "all",
  peopleQuery: "",
  calMode: "week",
  calAnchor: PORTAL.today,
  planLevel: "",
  planQuery: "",
  planProgram: (PORTAL.majorPlan && PORTAL.majorPlan.default_program) || ((PORTAL.majorPlan && PORTAL.majorPlan.programs && PORTAL.majorPlan.programs[0]) || ""),
  planSort: "date_asc",
  dailyDate: (PORTAL.dailyReports && PORTAL.dailyReports.length) ? PORTAL.dailyReports[0].date : "",
  dailySort: "date_desc",
}};
const HAS_PEOPLE = Boolean(PORTAL.people && PORTAL.people.total > 0);
const HAS_PLAN = Boolean(PORTAL.majorPlan && PORTAL.majorPlan.milestones && PORTAL.majorPlan.milestones.length > 0);
const HAS_DAILY = Boolean(PORTAL.dailyReports && PORTAL.dailyReports.length > 0);
const WEEKDAYS_ZH = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];

function parseIso(iso) {{
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
}}

function formatIso(d) {{
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${{y}}-${{m}}-${{day}}`;
}}

function addDays(d, n) {{
  const copy = new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
  return copy;
}}

function mondayOf(iso) {{
  const d = parseIso(iso);
  const wd = (d.getDay() + 6) % 7; // 0=Mon..6=Sun
  return addDays(d, -wd);
}}

function expandScheduleRange(startIso, endIso) {{
  const sd = PORTAL.scheduleData || {{ recurring: [], events: PORTAL.schedule || [] }};
  const recurring = sd.recurring || [];
  const events = sd.events || [];
  const byDay = {{}};
  let cur = parseIso(startIso);
  const endD = parseIso(endIso);
  while (cur <= endD) {{
    const iso = formatIso(cur);
    const isoWd = ((cur.getDay() + 6) % 7) + 1;
    const list = recurring.filter(r => Number(r.weekday) === isoWd).map(r => ({{
      date: iso,
      weekday: WEEKDAYS_ZH[isoWd - 1],
      time: r.time,
      duration_min: r.duration_min || 60,
      title: r.title,
      series: r.series || r.title,
      rule_id: r.id || "",
      color: r.color || "blue",
      is_recurring: true,
      meeting_link: r.meeting_link || "",
      meeting_id: r.meeting_id || "",
      passcode: r.passcode || "",
      expected_attendees: (r.expected_attendees || []).slice(),
      expected_topics: (r.expected_topics || []).slice(),
      agenda: [],
      notes: "",
    }}));
    if (list.length) byDay[iso] = list;
    cur = addDays(cur, 1);
  }}
  for (const ev of events) {{
    if (ev.date < startIso || ev.date > endIso) continue;
    if (!byDay[ev.date]) byDay[ev.date] = [];
    const dayList = byDay[ev.date];
    let idx = ev.rule_id ? dayList.findIndex(x => x.rule_id && x.rule_id === ev.rule_id) : -1;
    if (idx === -1) idx = dayList.findIndex(x => x.title === ev.title);
    if (idx >= 0) {{
      const base = {{ ...dayList[idx], is_override: true }};
      ["time","duration_min","title","series","color","meeting_link","meeting_id","passcode","notes"].forEach(k => {{
        if (ev[k]) base[k] = ev[k];
      }});
      ["expected_attendees","expected_topics","agenda"].forEach(k => {{
        if (ev[k] && ev[k].length) base[k] = ev[k];
      }});
      dayList[idx] = base;
    }} else {{
      const dObj = parseIso(ev.date);
      const wdIdx = (dObj.getDay() + 6) % 7;
      dayList.push({{
        date: ev.date,
        weekday: ev.weekday || WEEKDAYS_ZH[wdIdx],
        time: ev.time,
        duration_min: ev.duration_min || 60,
        title: ev.title,
        series: ev.series || ev.title,
        rule_id: ev.rule_id || "",
        color: ev.color || "blue",
        is_recurring: false,
        meeting_link: ev.meeting_link || "",
        meeting_id: ev.meeting_id || "",
        passcode: ev.passcode || "",
        expected_attendees: ev.expected_attendees || [],
        expected_topics: ev.expected_topics || [],
        agenda: ev.agenda || [],
        notes: ev.notes || "",
      }});
    }}
  }}
  const all = [];
  Object.keys(byDay).sort().forEach(k => all.push(...byDay[k]));
  all.sort((a, b) => a.date.localeCompare(b.date) || a.time.localeCompare(b.time) || a.title.localeCompare(b.title));
  return all;
}}

const THIS_WEEK_START = formatIso(mondayOf(PORTAL.today));
const THIS_WEEK_END = formatIso(addDays(mondayOf(PORTAL.today), 6));
const THIS_WEEK_EVENTS = expandScheduleRange(THIS_WEEK_START, THIS_WEEK_END);
let CURRENT_CAL_EVENTS = THIS_WEEK_EVENTS;

function esc(s) {{
  return String(s).replace(/[&<>"']/g, m => ({{ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }}[m]));
}}

function catIcon(cat) {{
  const c = cat.toLowerCase();
  if (c.includes("纪要") || c.includes("minute")) return ICONS.minutes;
  if (c.includes("转录") || c.includes("transcript")) return ICONS.mic;
  if (c.includes("学习") || c.includes("study") || c.includes("doc")) return ICONS.book;
  if (c.includes("表") || c.includes("table") || c.includes("sheet")) return ICONS.table;
  if (c.includes("汇报") || c.includes("周报") || c.includes("weekly") || c.includes("report") || c.includes("slide")) return ICONS.slides;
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

const curProj = PORTAL.currentProject || {{}};
document.getElementById("brandSub").textContent = curProj.subtitle || `${{PORTAL.workspaceName}} · ${{PORTAL.files.length}} 个文件`;
document.getElementById("footMeta").textContent = `更新于 ${{PORTAL.generatedAt}}`;

function renderProjectPopover() {{
  const list = PORTAL.projects || [];
  const pop = document.getElementById("projectPopover");
  if (!list.length) {{
    pop.innerHTML = `<div class="proj-item current"><div><div class="proj-item-name">${{esc(PORTAL.title)}}</div><div class="proj-item-sub">${{esc(PORTAL.workspaceName)}}</div></div><span class="proj-tag main">主项目</span></div>`;
    return;
  }}
  pop.innerHTML = list.map(p => {{
    const tag = p.archived
      ? `<span class="proj-tag archived">留档</span>`
      : (p.is_main ? `<span class="proj-tag main">主项目</span>` : `<span class="proj-tag">项目</span>`);
    const href = p.is_current ? "#" : esc(p.portal_uri || "#");
    return `
      <a class="proj-item ${{p.is_current ? "current" : ""}}" href="${{href}}" data-proj-current="${{p.is_current ? "1" : "0"}}">
        <div class="truncate">
          <div class="proj-item-name truncate">${{esc(p.name)}}</div>
          <div class="proj-item-sub truncate">${{esc(p.subtitle || p.root || "")}}</div>
        </div>
        ${{tag}}
      </a>
    `;
  }}).join("");
}}
renderProjectPopover();

function renderThemeBtn() {{
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  document.getElementById("themeLabel").innerHTML = `${{isDark ? ICONS.sun : ICONS.moon}}<span>${{isDark ? "切换亮色外观" : "切换深色外观"}}</span>`;
}}

function renderSidebar() {{
  const coreNav = [
    {{ id: "home", label: "首页", icon: ICONS.home, badge: "" }},
    {{ id: "__calendar__", label: "工作日程", icon: ICONS.calendar, badge: String(THIS_WEEK_EVENTS.length) }},
    ...(HAS_PLAN ? [{{ id: "__plan__", label: "项目计划", icon: ICONS.flag, badge: String(PORTAL.majorPlan.milestones.length) }}] : []),
    ...(HAS_DAILY ? [{{ id: "__daily__", label: "工作日报", icon: ICONS.report, badge: String(PORTAL.dailyReports.length) }}] : []),
    ...(HAS_PEOPLE ? [{{ id: "__people__", label: "人员图谱", icon: ICONS.users, badge: String(PORTAL.people.total) }}] : []),
  ];
  const dirNav = PORTAL.categories.map(c => ({{ id: c, label: c, icon: catIcon(c), badge: String(counts[c] || 0) }}));
  const allBtn = {{ id: "__all__", label: "全部文件", icon: ICONS.files, badge: String(PORTAL.files.length) }};
  const activeId = state.q ? "__search__" : state.view;
  const renderBtn = item => `
    <button class="nav-item ${{activeId === item.id ? "active" : ""}}" data-view="${{esc(item.id)}}" type="button">
      <span class="nav-left">${{item.icon}}<span class="truncate">${{esc(item.label)}}</span></span>
      ${{item.badge !== "" ? `<span class="nav-badge">${{esc(item.badge)}}</span>` : ""}}
    </button>
  `;
  document.getElementById("sideNav").innerHTML =
    coreNav.map(renderBtn).join("")
    + (dirNav.length ? `<div class="nav-sep"></div>` + dirNav.map(renderBtn).join("") : "")
    + `<div class="nav-sep"></div>` + renderBtn(allBtn);
}}

function renderActions(f) {{
  const ts = f.teamsub_session
    ? `<a class="copy-btn teamsub-btn" href="teamsub://open?session=${{encodeURIComponent(f.teamsub_session)}}">TeamsSub</a>`
    : "";
  return `<span class="actions">${{ts}}<button class="copy-btn" type="button" data-path="${{esc(f.abs)}}">复制路径</button></span>`;
}}

function pickHighlightEvent() {{
  const events = THIS_WEEK_EVENTS;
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
  const todaySchedCnt = THIS_WEEK_EVENTS.filter(e => e.date === PORTAL.today).length;

  const kpis = [
    {{ label: "总文件数", val: PORTAL.files.length, icon: ICONS.files, tone: "", target: "__all__" }},
    {{ label: "会议纪要", val: minutesCnt, icon: ICONS.minutes, tone: "accent", target: minutesCat || "__all__" }},
    {{ label: "会议转录", val: transcriptCnt, icon: ICONS.mic, tone: "", target: transcriptCat || "__all__" }},
    {{ label: "TeamsSub 联动", val: teamsubCount, icon: ICONS.link, tone: "accent", valTone: "accent", target: transcriptCat || "__all__" }},
    {{ label: "本周例会", val: THIS_WEEK_EVENTS.length, icon: ICONS.calendar, tone: todaySchedCnt ? "warn" : "", target: "__calendar__" }},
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

  const recentSorted = sortFiles(PORTAL.files, state.recentSort);
  const recentFiles = recentSorted.slice(0, 6);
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
            <span class="mtime" title="修改于 ${{esc(f.mtime)}}">${{esc(f.biz_date || f.mtime.slice(0, 10))}}</span>
            ${{renderActions(f)}}
          </div>
        </div>
      `).join("")}}</div>`
    : `<div class="empty">工作区暂无文件</div>`;

  const hi = pickHighlightEvent();
  const hiIdx = hi ? THIS_WEEK_EVENTS.indexOf(hi.ev) : -1;
  const bannerHtml = hi
    ? `<div class="banner-info" data-open-ev="${{hiIdx}}" data-ev-source="week">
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

  const schedListHtml = THIS_WEEK_EVENTS.length
    ? `<div class="sched-list">${{THIS_WEEK_EVENTS.map((ev, idx) => {{
        const isToday = ev.date === PORTAL.today;
        return `
          <div class="sched-row" data-open-ev="${{idx}}" data-ev-source="week">
            <div class="sched-left">
              <span class="sched-badge ${{isToday ? "today" : ""}}">${{esc(ev.weekday)}}</span>
              <span class="sched-title truncate" title="${{esc(ev.title)}}">${{esc(ev.title)}}</span>
            </div>
            <span class="sched-dt">${{esc(ev.date.slice(5))}} ${{esc(ev.time)}}</span>
          </div>`;
      }}).join("")}}</div>`
    : `<div class="empty">暂无近期例会安排</div>`;

  const planHomeCard = HAS_PLAN ? (() => {{
    const ps = PORTAL.majorPlan.summary || {{}};
    const np0 = ps.next_p0;
    const upList = (ps.upcoming || []).slice(0, 5);
    const p0Banner = np0 ? `
      <div class="banner-info" data-jump="__plan__">
        <div class="truncate">
          <div class="banner-kicker">下一 P0 门点 · ${{np0.program ? `${{esc(np0.program)}} · ` : ""}}${{esc(np0.code)}}</div>
          <div class="banner-title truncate">${{esc(np0.name)}}</div>
        </div>
        <div class="banner-right">
          <div class="banner-time">${{esc(np0.forecast_date || np0.baseline_date)}}</div>
          <div class="banner-tag">${{np0.days_to_go != null ? (np0.days_to_go < 0 ? `超期 ${{Math.abs(np0.days_to_go)}} 天` : `距今 ${{np0.days_to_go}} 天`) : ""}}</div>
        </div>
      </div>` : "";
    const upRows = upList.map(m => `
      <div class="sched-row" data-jump="__plan__">
        <div class="sched-left">
          <span class="lvl-badge ${{m.level === "P0" ? "lvl-p0" : (m.level === "P1" ? "lvl-p1" : "lvl-p2")}}">${{esc(m.level)}}</span>
          <span class="sched-title truncate" title="${{esc(m.name)}}">${{esc(m.code)}} · ${{esc(m.name)}}</span>
        </div>
        <span class="sched-dt">${{esc(m.forecast_date || m.baseline_date)}}</span>
      </div>
    `).join("");
    return `
      <section class="card">
        <div class="sec-head">
          <div class="sec-title-wrap">
            <h2 class="sec-title">项目计划 · 近期节点</h2>
            <span class="sec-count">${{PORTAL.majorPlan.milestones.length}}</span>
          </div>
          <button class="pmo-btn" type="button" data-jump="__plan__">完整计划</button>
        </div>
        ${{p0Banner}}
        <div class="sched-list">${{upRows || '<div class="empty">所有节点已完成</div>'}}</div>
      </section>`;
  }})() : "";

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
          <div class="seg-group sm">
            <button class="seg-btn ${{state.recentSort === "date_desc" ? "active" : ""}}" type="button" data-recent-sort="date_desc">最新在前</button>
            <button class="seg-btn ${{state.recentSort === "date_asc" ? "active" : ""}}" type="button" data-recent-sort="date_asc">最早在前</button>
          </div>
        </div>
        ${{recentHtml}}
      </section>

      <div class="right-stack">
        <section class="card">
          <div class="sec-head">
            <div class="sec-title-wrap">
              <h2 class="sec-title">本周例会 · 近期日程</h2>
              <span class="sec-count">${{THIS_WEEK_EVENTS.length}}</span>
            </div>
            <button class="pmo-btn" type="button" data-jump="__calendar__">日历</button>
          </div>
          ${{bannerHtml}}
          ${{schedListHtml}}
        </section>
        ${{planHomeCard}}
      </div>
    </div>
  `;
}}

function sortFiles(list, mode) {{
  const arr = list.slice();
  if (mode === "date_asc") {{
    arr.sort((a, b) => (a.biz_date || "").localeCompare(b.biz_date || "") || (a.mtime_ts - b.mtime_ts) || a.name.localeCompare(b.name));
  }} else if (mode === "name_asc") {{
    arr.sort((a, b) => a.name.localeCompare(b.name, "zh-CN") || (b.mtime_ts - a.mtime_ts));
  }} else {{
    arr.sort((a, b) => (b.biz_date || "").localeCompare(a.biz_date || "") || (b.mtime_ts - a.mtime_ts) || a.name.localeCompare(b.name));
  }}
  return arr;
}}

function renderFileSortBar() {{
  return `
    <div class="seg-group sm">
      <button class="seg-btn ${{state.fileSort === "date_desc" ? "active" : ""}}" type="button" data-file-sort="date_desc">最新日期</button>
      <button class="seg-btn ${{state.fileSort === "date_asc" ? "active" : ""}}" type="button" data-file-sort="date_asc">最早日期</button>
      <button class="seg-btn ${{state.fileSort === "name_asc" ? "active" : ""}}" type="button" data-file-sort="name_asc">按名称</button>
    </div>
  `;
}}

function renderFileTable(rows) {{
  const sorted = sortFiles(rows, state.fileSort);
  if (!sorted.length) {{
    return `<section class="card"><div class="empty">无匹配文件</div></section>`;
  }}
  const dateArrow = state.fileSort === "date_asc" ? " ↑" : (state.fileSort === "date_desc" ? " ↓" : "");
  return `
    <section class="card table-card">
      <table>
        <thead>
          <tr>
            <th style="width:12%">分类</th>
            <th style="width:45%">文件与目录</th>
            <th style="width:8%">类型</th>
            <th class="sortable" style="width:17%" data-toggle-file-date="1">日期${{dateArrow}}</th>
            <th style="width:18%">操作</th>
          </tr>
        </thead>
        <tbody>
          ${{sorted.map(f => `
            <tr>
              <td><span class="file-cat-pill">${{esc(f.raw_cat || f.cat)}}</span></td>
              <td>
                <a class="file-link" href="${{f.href}}" target="_blank">${{esc(f.name)}}</a>
                ${{f.sub ? `<div class="file-sub truncate">${{esc(f.sub)}}</div>` : ""}}
              </td>
              <td><span class="ext ext-${{esc(f.ext)}}">${{esc(f.ext)}}</span></td>
              <td class="mtime" title="修改于 ${{esc(f.mtime)}}">${{esc(f.biz_date || f.mtime.slice(0, 10))}} <span style="opacity:.6">${{esc(f.mtime.slice(11))}}</span></td>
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

function toMinutes(hhmm) {{
  const [h, m] = String(hhmm || "09:00").split(":").map(Number);
  return (h || 0) * 60 + (m || 0);
}}

function formatEndTime(hhmm, dur) {{
  const total = toMinutes(hhmm) + (dur || 60);
  const h = Math.floor(total / 60) % 24;
  const m = total % 60;
  return `${{String(h).padStart(2, "0")}}:${{String(m).padStart(2, "0")}}`;
}}

function renderCalendarView() {{
  const anchor = parseIso(state.calAnchor);
  let rangeLabel = "";
  let bodyHtml = "";

  if (state.calMode === "week") {{
    const mon = mondayOf(state.calAnchor);
    const days = Array.from({{ length: 7 }}, (_, i) => addDays(mon, i));
    const startIso = formatIso(days[0]);
    const endIso = formatIso(days[6]);
    CURRENT_CAL_EVENTS = expandScheduleRange(startIso, endIso);
    rangeLabel = `${{startIso}} ～ ${{endIso}}`;

    const nowMin = toMinutes(PORTAL.nowTime);
    const nextEvent = CURRENT_CAL_EVENTS.find(ev =>
      ev.date > PORTAL.today || (ev.date === PORTAL.today && toMinutes(ev.time) >= nowMin)
    );

    const headCells = `<div class="week-head-cell"><span class="week-wd">时间</span></div>` +
      days.map((d, i) => {{
        const iso = formatIso(d);
        const isToday = iso === PORTAL.today;
        return `<div class="week-head-cell ${{isToday ? "today" : ""}}"><span class="week-wd">${{WEEKDAYS_ZH[i]}}</span><span class="week-daynum">${{d.getDate()}}</span></div>`;
      }}).join("");

    const hours = Array.from({{ length: 11 }}, (_, i) => 8 + i); // 08:00 - 18:00 (ends 19:00)
    const timeCol = `<div class="time-col">${{hours.map(h => `<div class="time-slot-lbl">${{String(h).padStart(2, "0")}}:00</div>`).join("")}}</div>`;

    const dayCols = days.map(d => {{
      const iso = formatIso(d);
      const isToday = iso === PORTAL.today;
      const dayEvs = CURRENT_CAL_EVENTS.map((ev, idx) => ({{ ev, idx }})).filter(x => x.ev.date === iso);

      // Simple overlap columns
      const blocks = dayEvs.map((item, k) => {{
        const ev = item.ev;
        const startM = Math.max(8 * 60, Math.min(18 * 60 + 45, toMinutes(ev.time)));
        const dur = Math.max(30, ev.duration_min || 60);
        const topPx = ((startM - 8 * 60) / 60) * 54;
        const heightPx = Math.max(26, (dur / 60) * 54 - 3);
        const endM = toMinutes(ev.time) + dur;
        const isPast = ev.date < PORTAL.today || (ev.date === PORTAL.today && endM < nowMin);
        const isNext = nextEvent === ev;
        const colCls = `ev-${{ev.color || "blue"}}`;
        return `
          <button type="button" class="ev-block ${{colCls}} ${{isPast ? "past" : ""}} ${{isNext ? "next-up" : ""}}"
            style="top:${{topPx.toFixed(1)}}px;height:${{heightPx.toFixed(1)}}px;left:4px;right:4px;"
            data-open-ev="${{item.idx}}" data-ev-source="cal" title="${{esc(ev.time)}} ${{esc(ev.title)}}">
            <div class="ev-time">${{esc(ev.time)}}–${{formatEndTime(ev.time, dur)}}</div>
            <div class="ev-title truncate">${{esc(ev.title)}}</div>
          </button>
        `;
      }}).join("");

      let nowLine = "";
      if (isToday && nowMin >= 8 * 60 && nowMin <= 19 * 60) {{
        const topNow = ((nowMin - 8 * 60) / 60) * 54;
        nowLine = `<div class="now-line" style="top:${{topNow.toFixed(1)}}px"></div>`;
      }}
      return `<div class="day-col ${{isToday ? "today" : ""}}">${{nowLine}}${{blocks}}</div>`;
    }}).join("");

    bodyHtml = `<section class="card cal-card"><div class="week-head">${{headCells}}</div><div class="week-body">${{timeCol}}${{dayCols}}</div></section>`;
  }} else {{
    const y = anchor.getFullYear();
    const m = anchor.getMonth();
    const firstOfMonth = new Date(y, m, 1);
    const gridStart = mondayOf(formatIso(firstOfMonth));
    const gridCells = Array.from({{ length: 42 }}, (_, i) => addDays(gridStart, i));
    const startIso = formatIso(gridCells[0]);
    const endIso = formatIso(gridCells[41]);
    CURRENT_CAL_EVENTS = expandScheduleRange(startIso, endIso);
    rangeLabel = `${{y}} 年 ${{m + 1}} 月`;

    const cellsHtml = gridCells.map(d => {{
      const iso = formatIso(d);
      const isToday = iso === PORTAL.today;
      const otherMonth = d.getMonth() !== m;
      const dayEvs = CURRENT_CAL_EVENTS.map((ev, idx) => ({{ ev, idx }})).filter(x => x.ev.date === iso);
      const evHtml = dayEvs.map(item => `
        <button type="button" class="month-ev ev-${{item.ev.color || "blue"}}" data-open-ev="${{item.idx}}" data-ev-source="cal" title="${{esc(item.ev.time)}} ${{esc(item.ev.title)}}">
          <span class="mono">${{esc(item.ev.time)}}</span>
          <span class="truncate">${{esc(item.ev.title)}}</span>
        </button>
      `).join("");
      return `<div class="month-cell ${{isToday ? "today" : ""}} ${{otherMonth ? "other-month" : ""}}"><span class="month-day">${{d.getDate()}}</span>${{evHtml}}</div>`;
    }}).join("");

    bodyHtml = `
      <section class="card cal-card">
        <div class="month-head">${{WEEKDAYS_ZH.map(w => `<div>${{w}}</div>`).join("")}}</div>
        <div class="month-grid">${{cellsHtml}}</div>
      </section>
    `;
  }}

  const toolbar = `
    <div class="cal-toolbar">
      <div class="cal-nav">
        <button class="pmo-btn" type="button" data-cal-nav="today">今天</button>
        <button class="pmo-btn" type="button" data-cal-nav="prev" title="上一周期">‹</button>
        <button class="pmo-btn" type="button" data-cal-nav="next" title="下一周期">›</button>
        <span class="cal-range mono">${{esc(rangeLabel)}}</span>
      </div>
      <div class="seg-group">
        <button class="seg-btn ${{state.calMode === "week" ? "active" : ""}}" type="button" data-cal-mode="week">周视图</button>
        <button class="seg-btn ${{state.calMode === "month" ? "active" : ""}}" type="button" data-cal-mode="month">月视图</button>
      </div>
    </div>
  `;
  return toolbar + bodyHtml;
}}

function matchLastMinutes(ev) {{
  const raw = `${{ev.series || ""}} ${{ev.title || ""}}`.toLowerCase();
  const stop = new Set(["例会", "会议", "周会", "会", "meeting", "weekly", "sync", "discussion"]);
  const tokens = raw.split(/[\\s\\-_\\/\\\\()\\[\\]【】·,，、]+/).filter(t => t.length >= 2 && !stop.has(t));
  const stems = new Set(tokens);
  tokens.forEach(t => {{
    const s = t.replace(/(例会|周会|会议|会)$/, "");
    if (s.length >= 2) stems.add(s);
  }});
  const keys = Array.from(stems);
  if (!keys.length) return [];

  const matched = PORTAL.files.filter(f => {{
    if (f.cat !== minutesCat || f.ext !== "DOCX") return false;
    const hay = `${{f.name}} ${{f.sub}} ${{f.rel}}`.toLowerCase();
    return keys.some(k => hay.includes(k));
  }});
  if (!matched.length) return [];

  const getDate = f => {{
    const m = `${{f.sub}} ${{f.name}}`.match(/(20\\d\\d-\\d\\d-\\d\\d)/);
    return m ? m[1] : f.mtime.slice(0, 10);
  }};
  const byDate = new Map();
  matched.forEach(f => {{
    const d = getDate(f);
    if (!byDate.has(d)) byDate.set(d, []);
    byDate.get(d).push(f);
  }});
  const datesDesc = Array.from(byDate.keys()).sort((a, b) => b.localeCompare(a));
  const earlier = datesDesc.find(d => d < ev.date);
  const chosenDate = earlier || datesDesc[0];
  return (byDate.get(chosenDate) || []).slice(0, 2);
}}

function openBriefModal(ev) {{
  if (!ev) return;
  const endT = formatEndTime(ev.time, ev.duration_min || 60);
  const joinItems = [];
  if (ev.meeting_link) {{
    joinItems.push(`<a class="pmo-btn pmo-btn-primary" href="${{esc(ev.meeting_link)}}" target="_blank" rel="noopener">加入 Teams 会议</a>`);
  }}
  if (ev.meeting_id) {{
    joinItems.push(`<button class="copy-btn" type="button" data-copy-text="${{esc(ev.meeting_id)}}">会议号：${{esc(ev.meeting_id)}}</button>`);
  }}
  if (ev.passcode) {{
    joinItems.push(`<button class="copy-btn" type="button" data-copy-text="${{esc(ev.passcode)}}">密码：${{esc(ev.passcode)}}</button>`);
  }}
  const joinHtml = joinItems.length ? `<div class="join-bar">${{joinItems.join("")}}</div>` : "";

  const attendees = ev.expected_attendees || [];
  const attHtml = attendees.length
    ? `<div>
        <div class="modal-sec-title">预计参会人与怎么称呼</div>
        <div class="att-grid">${{attendees.map(a => `
          <div class="att-card">
            <div class="att-top">
              <span class="att-call">${{esc(a.call_as || a.name)}}</span>
              ${{a.name && a.name !== a.call_as ? `<span class="att-name">${{esc(a.name)}}</span>` : ""}}
            </div>
            ${{a.role ? `<div class="att-role">${{esc(a.role)}}</div>` : ""}}
          </div>
        `).join("")}}</div>
      </div>`
    : "";

  const agenda = ev.agenda || [];
  const topics = ev.expected_topics || [];
  const mergedTopics = agenda.length ? agenda : topics;
  const topicTitle = agenda.length ? "本次议程要点" : "预计涉及内容";
  const topicHtml = mergedTopics.length
    ? `<div>
        <div class="modal-sec-title">${{topicTitle}}</div>
        <ul class="topic-list">${{mergedTopics.map(t => `<li>${{esc(t)}}</li>`).join("")}}</ul>
      </div>`
    : "";

  const notesHtml = ev.notes
    ? `<div><div class="modal-sec-title">会前备注</div><div style="font-size:12.5px;color:var(--text-secondary)">${{esc(ev.notes)}}</div></div>`
    : "";

  const lastMinutes = matchLastMinutes(ev);
  const relRows = lastMinutes.map(f => `
    <div class="rel-row">
      <a class="file-link truncate" href="${{f.href}}" target="_blank">${{esc(f.name)}}</a>
      <span class="ext ext-${{esc(f.ext)}}">${{esc(f.ext)}}</span>
    </div>
  `);
  const relHtml = relRows.length
    ? `<div><div class="modal-sec-title">上次例会纪要</div><div class="rel-list">${{relRows.join("")}}</div></div>`
    : "";

  const card = document.getElementById("briefModalCard");
  card.innerHTML = `
    <div class="modal-head">
      <div class="truncate">
        <h2 class="modal-title">${{esc(ev.title)}}</h2>
        <div class="modal-sub">${{esc(ev.date)}} ${{esc(ev.weekday)}} · ${{esc(ev.time)}}–${{endT}}${{ev.series && ev.series !== ev.title ? ` · ${{esc(ev.series)}}` : ""}}</div>
      </div>
      <button class="icon-btn" type="button" id="closeBriefBtn" title="关闭 (Esc)">✕</button>
    </div>
    ${{joinHtml}}
    ${{attHtml}}
    ${{topicHtml}}
    ${{notesHtml}}
    ${{relHtml}}
  `;
  document.getElementById("briefModal").classList.add("open");
}}

function closeBriefModal() {{
  document.getElementById("briefModal").classList.remove("open");
}}

function renderPlanView() {{
  const mp = PORTAL.majorPlan || {{ milestones: [], summary: {{}}, programs: [] }};
  const all = mp.milestones || [];
  const programs = mp.programs || [];
  const inProgram = state.planProgram ? all.filter(m => m.program === state.planProgram) : all;
  const completedCnt = inProgram.filter(m => m.status === "已完成").length;
  const delayedCnt = inProgram.filter(m => m.status !== "已完成" && (m.status === "延期风险" || (m.delay_days || 0) > 0)).length;

  const p0Gates = inProgram
    .filter(m => m.level === "P0")
    .slice()
    .sort((a, b) => (a.forecast_date || a.baseline_date || "").localeCompare(b.forecast_date || b.baseline_date || ""));
  const q = state.planQuery.trim().toLowerCase();
  const rows = inProgram.filter(m => {{
    if (state.planLevel && m.level !== state.planLevel) return false;
    if (!q) return true;
    return `${{m.program}} ${{m.code}} ${{m.name}} ${{m.phase}} ${{m.status}} ${{m.notes}}`.toLowerCase().includes(q);
  }});
  const lvlRank = l => (l === "P0" ? 0 : (l === "P1" ? 1 : 2));
  const effDate = m => m.forecast_date || m.baseline_date || "9999-99-99";
  if (state.planSort === "date_desc") {{
    rows.sort((a, b) => effDate(b).localeCompare(effDate(a)) || lvlRank(a.level) - lvlRank(b.level));
  }} else if (state.planSort === "level") {{
    rows.sort((a, b) => lvlRank(a.level) - lvlRank(b.level) || effDate(a).localeCompare(effDate(b)));
  }} else {{
    rows.sort((a, b) => effDate(a).localeCompare(effDate(b)) || lvlRank(a.level) - lvlRank(b.level));
  }}

  const progBar = programs.length ? `
    <div class="seg-group">
      ${{programs.map(p => `<button class="seg-btn ${{state.planProgram === p ? "active" : ""}}" type="button" data-plan-prog="${{esc(p)}}">${{esc(p)}}</button>`).join("")}}
      <button class="seg-btn ${{state.planProgram === "" ? "active" : ""}}" type="button" data-plan-prog="">全部<span class="seg-cnt">${{all.length}}</span></button>
    </div>` : "";

  const p0Html = p0Gates.length ? `<div class="p0-grid">${{p0Gates.slice(0, 5).map(g => {{
    const isDone = g.status === "已完成";
    const isRisk = !isDone && ((g.delay_days || 0) > 0 || g.status === "延期风险");
    const isActive = !isDone && !isRisk && g.status === "进行中";
    const cls = isDone ? "done" : (isRisk ? "risk" : (isActive ? "active" : ""));
    const cd = isDone ? "已完成" : (g.days_to_go == null ? "-" : (g.days_to_go < 0 ? `已过 ${{Math.abs(g.days_to_go)}} 天` : `剩 ${{g.days_to_go}} 天`));
    return `
      <div class="p0-card ${{cls}}">
        <div class="p0-top">
          <span class="p0-code">${{state.planProgram ? esc(g.code) : esc(`${{g.program}} · ${{g.code}}`)}}</span>
          <span class="p0-cd">${{esc(cd)}}</span>
        </div>
        <div class="p0-name truncate" title="${{esc(g.name)}}">${{esc(g.name)}}</div>
        <div class="p0-date">${{esc(g.forecast_date || g.baseline_date || "-")}}</div>
      </div>`;
  }}).join("")}}</div>` : "";

  const lvlTag = lvl => lvl === "P0"
    ? `<span class="lvl-badge lvl-p0">P0 门点</span>`
    : (lvl === "P1" ? `<span class="lvl-badge lvl-p1">P1 关键</span>` : `<span class="lvl-badge lvl-p2">P2 工作</span>`);
  const stTag = st => st === "已完成"
    ? `<span class="st-badge st-ok">已完成</span>`
    : (st === "延期风险" ? `<span class="st-badge st-risk">延期风险</span>` : (st === "进行中" ? `<span class="st-badge st-info">进行中</span>` : `<span class="st-badge st-neutral">${{esc(st || "未开始")}}</span>`));
  const delayTag = d => {{
    const n = Number(d || 0);
    if (n > 0) return `<span class="mono" style="color:var(--err-fg);font-weight:600">+${{n}}天</span>`;
    if (n < 0) return `<span class="mono" style="color:var(--ok-fg);font-weight:600">${{n}}天</span>`;
    return `<span class="mtime">按期</span>`;
  }};

  const segBtns = [["", "全部"], ["P0", "P0 门点"], ["P1", "P1 关键"], ["P2", "P2 工作"]].map(([val, lbl]) =>
    `<button class="seg-btn ${{state.planLevel === val ? "active" : ""}}" type="button" data-plan-lvl="${{val}}">${{lbl}}</button>`
  ).join("");
  const sortBtns = [["date_asc", "最近到期"], ["date_desc", "最晚到期"], ["level", "按等级"]].map(([val, lbl]) =>
    `<button class="seg-btn ${{state.planSort === val ? "active" : ""}}" type="button" data-plan-sort="${{val}}">${{lbl}}</button>`
  ).join("");
  const planArrow = state.planSort === "date_desc" ? " ↓" : (state.planSort === "date_asc" ? " ↑" : "");

  const tbody = rows.length ? rows.map(m => `
    <tr>
      <td>${{m.program ? `<span class="file-cat-pill">${{esc(m.program)}}</span>` : "-"}}</td>
      <td>${{lvlTag(m.level)}}</td>
      <td class="mono" style="font-weight:600">${{esc(m.code)}}</td>
      <td>
        <div style="font-weight:500;color:var(--text-primary)">${{esc(m.name)}}</div>
        ${{m.notes ? `<div class="file-sub">${{esc(m.notes)}}</div>` : ""}}
      </td>
      <td><span class="file-cat-pill">${{esc(m.phase || "-")}}</span></td>
      <td class="mtime">${{esc(m.baseline_date || "-")}}</td>
      <td class="mono" style="font-weight:600">${{esc(m.forecast_date || "-")}}</td>
      <td>${{delayTag(m.delay_days)}}</td>
      <td>${{stTag(m.status)}}</td>
    </tr>
  `).join("") : `<tr><td colspan="9" class="empty">无匹配里程碑节点</td></tr>`;

  return `
    <section class="card" style="display:flex;flex-direction:column;gap:14px;">
      <div class="sec-head" style="margin-bottom:0;flex-wrap:wrap">
        <div class="sec-title-wrap">
          <h2 class="sec-title">${{esc(mp.title || "项目主计划")}}</h2>
          ${{mp.project_code ? `<span class="sec-count">${{esc(mp.project_code)}}</span>` : ""}}
          <span class="mtime">共 ${{inProgram.length}} 节点 · 已完成 ${{completedCnt}}${{delayedCnt ? ` · 延期 ${{delayedCnt}}` : ""}}</span>
        </div>
        ${{progBar}}
      </div>
      ${{p0Html}}
      <div class="plan-toolbar">
        <input class="people-search" id="planSearch" type="search" value="${{esc(state.planQuery)}}" placeholder="搜车型 / 代号 / 节点名称 / 阶段 / 备注..." autocomplete="off" />
        <div class="dr-select-group">
          <div class="seg-group">${{segBtns}}</div>
          <div class="seg-group">${{sortBtns}}</div>
        </div>
      </div>
    </section>
    <section class="card table-card">
      <table>
        <thead>
          <tr>
            <th style="width:9%">车型</th>
            <th style="width:8%">等级</th>
            <th style="width:9%">代号</th>
            <th style="width:32%">节点名称与说明</th>
            <th style="width:9%">阶段</th>
            <th style="width:10%">基线日期</th>
            <th class="sortable" style="width:10%" data-toggle-plan-date="1">预测日期${{planArrow}}</th>
            <th style="width:6%">偏差</th>
            <th style="width:7%">状态</th>
          </tr>
        </thead>
        <tbody>${{tbody}}</tbody>
      </table>
    </section>
  `;
}}

function getOrderedDailyReports() {{
  const arr = (PORTAL.dailyReports || []).slice();
  if (state.dailySort === "date_asc") {{
    arr.sort((a, b) => a.date.localeCompare(b.date));
  }} else {{
    arr.sort((a, b) => b.date.localeCompare(a.date));
  }}
  return arr;
}}

function renderDailyReportView() {{
  const list = getOrderedDailyReports();
  if (!list.length) return `<section class="card"><div class="empty">暂无历史工作日报</div></section>`;
  let curIdx = list.findIndex(r => r.date === state.dailyDate);
  if (curIdx < 0) {{ curIdx = 0; state.dailyDate = list[0].date; }}
  const cur = list[curIdx];
  const isDesc = state.dailySort !== "date_asc";
  const hasPrev = isDesc ? (curIdx < list.length - 1) : (curIdx > 0);
  const hasNext = isDesc ? (curIdx > 0) : (curIdx < list.length - 1);

  const opts = list.map(r => {{
    const hl = r.data && r.data.headline ? ` · ${{r.data.headline.slice(0, 26)}}` : "";
    return `<option value="${{esc(r.date)}}" ${{r.date === cur.date ? "selected" : ""}}>${{esc(r.date)}}${{esc(hl)}}</option>`;
  }}).join("");

  const toolbar = `
    <div class="dr-toolbar">
      <div class="dr-select-group">
        <button class="pmo-btn" type="button" data-dr-step="prev" ${{hasPrev ? "" : "disabled style='opacity:.45;cursor:not-allowed'"}}>‹ 前一天</button>
        <select class="dr-select" id="dailyDateSelect">${{opts}}</select>
        <button class="pmo-btn" type="button" data-dr-step="next" ${{hasNext ? "" : "disabled style='opacity:.45;cursor:not-allowed'"}}>后一天 ›</button>
        <div class="seg-group sm">
          <button class="seg-btn ${{isDesc ? "active" : ""}}" type="button" data-daily-sort="date_desc">最新优先</button>
          <button class="seg-btn ${{!isDesc ? "active" : ""}}" type="button" data-daily-sort="date_asc">最早优先</button>
        </div>
      </div>
      <div class="dr-select-group">
        ${{cur.html_href ? `<a class="pmo-btn" href="${{cur.html_href}}" target="_blank">独立网页打开</a>` : ""}}
      </div>
    </div>
  `;

  if (!cur.data) {{
    const frame = cur.html_href
      ? `<section class="card" style="padding:8px"><iframe class="dr-iframe" src="${{cur.html_href}}" title="${{esc(cur.date)}} 工作日报"></iframe></section>`
      : `<section class="card"><div class="empty">该日期无可用日报内容</div></section>`;
    return toolbar + frame;
  }}

  const d = cur.data;
  const perf = d.performance || {{}};
  const hls = perf.highlights || [];
  const mks = perf.mistakes || [];
  const chs = d.channels || [];
  const progs = d.project_progress || [];
  const tasks = d.tomorrow_tasks || [];
  const meets = d.tomorrow_meetings || [];
  const outs = cur.resolved_outputs || [];

  const headlineHtml = d.headline ? `<div class="dr-headline">${{esc(d.headline)}}</div>` : "";

  const chHtml = chs.length ? `
    <section class="card">
      <div class="sec-head"><div class="sec-title-wrap"><h2 class="sec-title">四通道动态</h2><span class="sec-count">${{chs.length}}</span></div></div>
      <div class="dr-ch-grid">${{chs.map(c => {{
        const ok = String(c.status || "ok").toLowerCase() === "ok";
        return `
          <div class="dr-box">
            <div class="dr-box-top">
              <strong style="font-size:12.5px">${{esc(c.name)}}</strong>
              <span class="st-badge ${{ok ? "st-ok" : "st-warn"}}">${{ok ? "已扫描" : "已跳过"}}</span>
            </div>
            ${{c.note ? `<div class="dr-note">${{esc(c.note)}}</div>` : ""}}
            ${{(c.items && c.items.length) ? `<ul class="dr-ul">${{c.items.map(x => `<li>${{esc(x)}}</li>`).join("")}}</ul>` : ""}}
          </div>`;
      }}).join("")}}</div>
    </section>` : "";

  const perfHtml = (hls.length || mks.length) ? `
    <section class="card">
      <div class="sec-head"><div class="sec-title-wrap"><h2 class="sec-title">今日表现与会议复盘</h2><span class="sec-count">${{hls.length}} 亮点 · ${{mks.length}} 错题</span></div></div>
      ${{hls.length ? `<ul class="dr-ul" style="margin-top:0">${{hls.map(h => `<li>${{esc(h)}}</li>`).join("")}}</ul>` : ""}}
      ${{(hls.length && mks.length) ? `<div class="section-divider"></div>` : ""}}
      ${{mks.length ? `<div class="dr-stack">${{mks.map(m => `
        <div class="dr-box">
          <div class="dr-box-top">
            <span class="st-badge st-info">${{m.dir === "zh2en" ? "中→英" : "英→中"}}</span>
            <strong style="font-size:12.5px;flex:1">${{esc(m.src)}}</strong>
          </div>
          ${{m.bad ? `<div class="dr-bad">误：${{esc(m.bad)}}</div>` : ""}}
          ${{m.ans ? `<div class="dr-ans">正：${{esc(m.ans)}}</div>` : ""}}
          ${{m.note ? `<div class="dr-note">${{esc(m.note)}}</div>` : ""}}
        </div>`).join("")}}</div>` : ""}}
    </section>` : "";

  const tasksHtml = tasks.length ? `
    <section class="card">
      <div class="sec-head"><div class="sec-title-wrap"><h2 class="sec-title">明日及后续待办</h2><span class="sec-count">${{tasks.length}}</span></div></div>
      <div class="dr-stack">${{tasks.map(t => {{
        const pr = String(t.priority || "P1").toUpperCase();
        const cls = pr === "P0" ? "lvl-p0" : (pr === "P1" ? "lvl-p1" : "st-info");
        const meta = [t.owner, t.due].filter(Boolean).join(" · ");
        return `
          <div class="rel-row">
            <div class="sched-left"><span class="lvl-badge ${{cls}}">${{esc(pr)}}</span><span style="font-size:12.5px;font-weight:500">${{esc(t.title)}}</span></div>
            ${{meta ? `<span class="mtime">${{esc(meta)}}</span>` : ""}}
          </div>`;
      }}).join("")}}</div>
    </section>` : "";

  const progHtml = progs.length ? `
    <section class="card">
      <div class="sec-head"><div class="sec-title-wrap"><h2 class="sec-title">分模块项目进度</h2><span class="sec-count">${{progs.length}}</span></div></div>
      <div class="dr-stack">${{progs.map(p => {{
        const st = String(p.status || "");
        const stL = st.toLowerCase();
        const cls = (stL.includes("风险") || stL.includes("阻塞") || stL.includes("risk")) ? "st-risk" : ((stL.includes("闭环") || stL.includes("完成") || stL.includes("正常")) ? "st-ok" : "st-info");
        return `
          <div class="dr-box">
            <div class="dr-box-top"><strong style="font-size:12.5px">${{esc(p.module)}}</strong>${{st ? `<span class="st-badge ${{cls}}">${{esc(st)}}</span>` : ""}}</div>
            <div class="dr-note">${{esc(p.detail)}}</div>
          </div>`;
      }}).join("")}}</div>
    </section>` : "";

  const meetHtml = meets.length ? `
    <section class="card">
      <div class="sec-head"><div class="sec-title-wrap"><h2 class="sec-title">明日会议预览</h2><span class="sec-count">${{meets.length}}</span></div></div>
      <div class="dr-stack">${{meets.map(m => `
        <div class="dr-box">
          <div class="dr-box-top"><span class="st-badge st-info mono">${{esc(m.time)}}</span><strong style="font-size:12.5px;flex:1">${{esc(m.title)}}</strong></div>
          ${{m.call_as ? `<div class="dr-note">参会称呼：${{esc(m.call_as)}}</div>` : ""}}
          ${{m.focus ? `<div class="dr-note">${{esc(m.focus)}}</div>` : ""}}
        </div>`).join("")}}</div>
    </section>` : "";

  const outHtml = outs.length ? `
    <section class="card">
      <div class="sec-head"><div class="sec-title-wrap"><h2 class="sec-title">今日产出与留档</h2><span class="sec-count">${{outs.length}}</span></div></div>
      <div class="dr-stack">${{outs.map(o => `
        <div class="rel-row">
          <div class="sched-left">
            ${{o.ext ? `<span class="ext ext-${{esc(o.ext)}}">${{esc(o.ext)}}</span>` : ""}}
            <a class="file-link truncate" href="${{o.href}}" target="_blank">${{esc(o.label)}}</a>
          </div>
          <span class="actions">
            ${{o.teamsub_session ? `<a class="copy-btn teamsub-btn" href="teamsub://open?session=${{encodeURIComponent(o.teamsub_session)}}">TeamsSub</a>` : ""}}
            ${{o.abs ? `<button class="copy-btn" type="button" data-path="${{esc(o.abs)}}">复制路径</button>` : ""}}
          </span>
        </div>`).join("")}}</div>
    </section>` : "";

  return toolbar + headlineHtml + chHtml
    + ((perfHtml || tasksHtml) ? `<div class="dr-grid-2">${{perfHtml}}${{tasksHtml}}</div>` : "")
    + ((progHtml || meetHtml) ? `<div class="dr-grid-2">${{progHtml}}${{meetHtml}}</div>` : "")
    + outHtml;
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
    rightEl.innerHTML = `${{renderFileSortBar()}}<button class="pmo-btn" type="button" id="clearSearchBtn">清空搜索</button>`;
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

  if (state.view === "__calendar__") {{
    titleEl.textContent = "日历";
    rightEl.innerHTML = `<span class="mtime">本周 ${{THIS_WEEK_EVENTS.length}} 场例会</span><button class="pmo-btn" type="button" data-jump="home">返回首页</button>`;
    mainEl.innerHTML = renderCalendarView();
    return;
  }}

  if (state.view === "__daily__" && HAS_DAILY) {{
    titleEl.textContent = `工作日报 · ${{state.dailyDate || PORTAL.dailyReports[0].date}}`;
    rightEl.innerHTML = `<span class="mtime">共 ${{PORTAL.dailyReports.length}} 篇日报</span><button class="pmo-btn" type="button" data-jump="home">返回首页</button>`;
    mainEl.innerHTML = renderDailyReportView();
    return;
  }}

  if (state.view === "__plan__" && HAS_PLAN) {{
    titleEl.textContent = PORTAL.majorPlan.title || "项目计划";
    rightEl.innerHTML = `<span class="mtime">${{PORTAL.majorPlan.milestones.length}} 个节点</span><button class="pmo-btn" type="button" data-jump="home">返回首页</button>`;
    mainEl.innerHTML = renderPlanView();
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

  const baseRows = state.view === "__all__"
    ? PORTAL.files
    : PORTAL.files.filter(f => f.cat === state.view);
  const sources = Array.from(new Set(baseRows.map(f => f.raw_cat || f.cat))).sort((a, b) => a.localeCompare(b, "zh-CN"));
  const hasMultiSources = state.view !== "__all__" && sources.length >= 2;
  if (state.fileSource && !sources.includes(state.fileSource)) state.fileSource = "";
  const rows = (hasMultiSources && state.fileSource)
    ? baseRows.filter(f => (f.raw_cat || f.cat) === state.fileSource)
    : baseRows;
  const sourceBar = hasMultiSources ? `
    <div class="people-toolbar">
      <div class="seg-group">
        <button class="seg-btn ${{state.fileSource === "" ? "active" : ""}}" type="button" data-file-src="">全部<span class="seg-cnt">${{baseRows.length}}</span></button>
        ${{sources.map(s => {{
          const cnt = baseRows.filter(f => (f.raw_cat || f.cat) === s).length;
          return `<button class="seg-btn ${{state.fileSource === s ? "active" : ""}}" type="button" data-file-src="${{esc(s)}}">${{esc(s)}}<span class="seg-cnt">${{cnt}}</span></button>`;
        }}).join("")}}
      </div>
    </div>` : "";
  titleEl.textContent = state.view === "__all__" ? "全部文件" : state.view;
  rightEl.innerHTML = `<span class="mtime">${{rows.length}} 个文件</span>${{renderFileSortBar()}}<button class="pmo-btn" type="button" data-jump="home">返回首页</button>`;
  mainEl.innerHTML = sourceBar + renderFileTable(rows);
}}

function renderAll() {{
  renderThemeBtn();
  renderSidebar();
  renderMain();
}}

const projBtn = document.getElementById("projectSwitcherBtn");
const projPop = document.getElementById("projectPopover");
projBtn.addEventListener("click", e => {{
  e.stopPropagation();
  projPop.classList.toggle("open");
}});
projPop.addEventListener("click", e => {{
  const item = e.target.closest("a.proj-item");
  if (!item) return;
  if (item.dataset.projCurrent === "1") {{
    e.preventDefault();
    projPop.classList.remove("open");
    state.q = "";
    document.getElementById("search").value = "";
    state.view = "home";
    renderAll();
  }}
}});

document.getElementById("sideNav").addEventListener("click", e => {{
  const btn = e.target.closest("button[data-view]");
  if (!btn) return;
  projPop.classList.remove("open");
  state.q = "";
  state.fileSource = "";
  document.getElementById("search").value = "";
  state.view = btn.dataset.view;
  renderAll();
}});

document.addEventListener("click", e => {{
  if (!e.target.closest("#projectSwitcherBtn") && !e.target.closest("#projectPopover")) {{
    projPop.classList.remove("open");
  }}
  if (e.target.id === "briefModal" || e.target.closest("#closeBriefBtn")) {{
    closeBriefModal();
    return;
  }}
  const openEv = e.target.closest("[data-open-ev]");
  if (openEv) {{
    const idx = Number(openEv.dataset.openEv);
    const src = openEv.dataset.evSource === "cal" ? CURRENT_CAL_EVENTS : THIS_WEEK_EVENTS;
    openBriefModal(src[idx]);
    return;
  }}
  const calModeBtn = e.target.closest("button[data-cal-mode]");
  if (calModeBtn) {{
    state.calMode = calModeBtn.dataset.calMode;
    renderMain();
    return;
  }}
  const calNavBtn = e.target.closest("button[data-cal-nav]");
  if (calNavBtn) {{
    const act = calNavBtn.dataset.calNav;
    const anchor = parseIso(state.calAnchor);
    if (act === "today") {{
      state.calAnchor = PORTAL.today;
    }} else if (state.calMode === "week") {{
      state.calAnchor = formatIso(addDays(anchor, act === "next" ? 7 : -7));
    }} else {{
      const nextM = new Date(anchor.getFullYear(), anchor.getMonth() + (act === "next" ? 1 : -1), 1);
      state.calAnchor = formatIso(nextM);
    }}
    renderMain();
    return;
  }}
  const copyTextBtn = e.target.closest("button[data-copy-text]");
  if (copyTextBtn) {{
    navigator.clipboard?.writeText(copyTextBtn.dataset.copyText);
    const old = copyTextBtn.textContent;
    copyTextBtn.textContent = "已复制";
    setTimeout(() => copyTextBtn.textContent = old, 1200);
    return;
  }}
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
  const planProgBtn = e.target.closest("button[data-plan-prog]");
  if (planProgBtn) {{
    state.planProgram = planProgBtn.dataset.planProg;
    renderMain();
    return;
  }}
  const planLvlBtn = e.target.closest("button[data-plan-lvl]");
  if (planLvlBtn) {{
    state.planLevel = planLvlBtn.dataset.planLvl;
    renderMain();
    return;
  }}
  const fileSrcBtn = e.target.closest("button[data-file-src]");
  if (fileSrcBtn) {{
    state.fileSource = fileSrcBtn.dataset.fileSrc;
    renderMain();
    return;
  }}
  const fileSortBtn = e.target.closest("button[data-file-sort]");
  if (fileSortBtn) {{
    state.fileSort = fileSortBtn.dataset.fileSort;
    renderMain();
    return;
  }}
  if (e.target.closest("[data-toggle-file-date]")) {{
    state.fileSort = state.fileSort === "date_desc" ? "date_asc" : "date_desc";
    renderMain();
    return;
  }}
  const recentSortBtn = e.target.closest("button[data-recent-sort]");
  if (recentSortBtn) {{
    state.recentSort = recentSortBtn.dataset.recentSort;
    renderMain();
    return;
  }}
  const planSortBtn = e.target.closest("button[data-plan-sort]");
  if (planSortBtn) {{
    state.planSort = planSortBtn.dataset.planSort;
    renderMain();
    return;
  }}
  if (e.target.closest("[data-toggle-plan-date]")) {{
    state.planSort = state.planSort === "date_asc" ? "date_desc" : "date_asc";
    renderMain();
    return;
  }}
  const dailySortBtn = e.target.closest("button[data-daily-sort]");
  if (dailySortBtn) {{
    state.dailySort = dailySortBtn.dataset.dailySort;
    renderMain();
    return;
  }}
  const drStepBtn = e.target.closest("button[data-dr-step]");
  if (drStepBtn && HAS_DAILY) {{
    const list = getOrderedDailyReports();
    const idx = list.findIndex(r => r.date === state.dailyDate);
    const isDesc = state.dailySort !== "date_asc";
    const step = drStepBtn.dataset.drStep === "prev" ? (isDesc ? 1 : -1) : (isDesc ? -1 : 1);
    const nextIdx = idx + step;
    if (idx >= 0 && nextIdx >= 0 && nextIdx < list.length) {{
      state.dailyDate = list[nextIdx].date;
      renderMain();
    }}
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
  }} else if (e.target && e.target.id === "planSearch") {{
    state.planQuery = e.target.value;
    const pos = e.target.selectionStart;
    renderMain();
    const nextInput = document.getElementById("planSearch");
    if (nextInput) {{
      nextInput.focus();
      try {{ nextInput.setSelectionRange(pos, pos); }} catch {{}}
    }}
  }}
}});

document.addEventListener("change", e => {{
  if (e.target && e.target.id === "dailyDateSelect") {{
    state.dailyDate = e.target.value;
    renderMain();
  }}
}});

document.addEventListener("keydown", e => {{
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {{
    e.preventDefault();
    searchInput.focus();
    searchInput.select();
  }} else if (e.key === "Escape") {{
    closeBriefModal();
    projPop.classList.remove("open");
    if (document.activeElement === searchInput) {{
      searchInput.value = "";
      state.q = "";
      searchInput.blur();
      renderAll();
    }}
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

// Native WebView2 Desktop Shell integration (only active inside Helm Desktop Shell)
if (window.__HELM_SHELL__ || (window.ipc && typeof window.ipc.postMessage === "function")) {{
  const winCtrls = document.getElementById("shellWinControls");
  if (winCtrls) winCtrls.classList.add("visible");
  const postWin = msg => {{
    try {{
      if (window.ipc && typeof window.ipc.postMessage === "function") window.ipc.postMessage(msg);
      else if (window.chrome && window.chrome.webview) window.chrome.webview.postMessage(msg);
    }} catch {{}}
  }};
  winCtrls?.addEventListener("click", e => {{
    const btn = e.target.closest("button[data-win]");
    if (!btn) return;
    postWin(`win:${{btn.dataset.win}}`);
  }});
  const topbar = document.getElementById("portalTopbar");
  topbar?.addEventListener("mousedown", e => {{
    if (e.button !== 0 || e.detail > 1) return;
    if (e.target.closest("button, a, input, select, textarea, #projectPopover")) return;
    e.preventDefault();
    postWin("win:drag");
  }});
  topbar?.addEventListener("dblclick", e => {{
    if (e.target.closest("button, a, input, select, textarea, #projectPopover")) return;
    e.preventDefault();
    postWin("win:maximize");
  }});
}}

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
    plan_path: str | Path | None = None,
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
    custom_groups = portal_cfg.get("category_groups") if isinstance(portal_cfg.get("category_groups"), dict) else None
    items = scan_workspace_files(root_path, exclude_names={filename}, category_groups=custom_groups)
    pinned = _resolve_pinned(items, portal_cfg.get("pinned"))
    current = now or dt.datetime.now()
    week_start = current.date() - dt.timedelta(days=current.date().weekday())
    week_end = week_start + dt.timedelta(days=6)
    schedule_data = load_schedule_data(schedule_path)
    schedule_events = expand_schedule(week_start, week_end, schedule_path=schedule_path)
    projects = list_projects(cfg)
    people = load_people(people_path)
    major_plan = load_major_plan(plan_path, today=current.date())
    daily_reports = _scan_daily_reports(root_path, items)

    html_doc = render_portal_html(
        title=portal_title,
        root=root_path,
        items=items,
        pinned=pinned,
        schedule_events=schedule_events,
        schedule_data=schedule_data,
        projects=projects,
        people=people,
        major_plan=major_plan,
        daily_reports=daily_reports,
        now=current,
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
        "plan_count": len(major_plan["milestones"]),
        "daily_report_count": len(daily_reports),
    }

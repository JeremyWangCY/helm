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
    # Keep pinned categories prioritized if present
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
    now: dt.datetime | None = None,
) -> str:
    current = now or dt.datetime.now()
    categories = _ordered_categories(items, pinned)
    safe_title = html.escape(title)
    icon_svg = _load_icon_svg()
    favicon_b64 = base64.b64encode(icon_svg.encode("utf-8")).decode("ascii")
    inline_logo = icon_svg.replace('width="512" height="512"', 'class="brand-logo" width="28" height="28" aria-hidden="true"')
    if 'class="brand-logo"' not in inline_logo:
        inline_logo = inline_logo.replace("<svg ", '<svg class="brand-logo" width="28" height="28" aria-hidden="true" ', 1)
    data_json = json.dumps(
        {
            "generatedAt": current.strftime("%Y-%m-%d %H:%M"),
            "today": current.strftime("%Y-%m-%d"),
            "root": str(root),
            "schedule": schedule_events,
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
<style>
  /* Helm — C2 Warm Sail & Morning Sun Design System */
  :root,
  [data-theme="light"] {{
    --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    --font-mono: "JetBrains Mono", Consolas, ui-monospace, SFMono-Regular, Menlo, monospace;
    --bg-app: #F8F9FC;
    --bg-surface: #FFFFFF;
    --bg-subtle: #F2F5FA;
    --bg-hover: #E6ECF5;
    --border: #E3E8F2;
    --border-strong: #CBD5E6;
    --text-primary: #141B2D;
    --text-secondary: #4A556E;
    --text-muted: #76839B;
    --accent: #3D6CE0;
    --accent-hover: #2F58C4;
    --accent-soft: #EEF3FE;
    --accent-text: #2F58C4;
    --ok-bg: #ECFDF5;
    --ok-fg: #15803D;
    --warn-bg: #FFF7ED;
    --warn-fg: #C25E24;
    --err-bg: #FEF2F2;
    --err-fg: #DC2626;
    --shadow-card: 0 1px 2px rgba(20, 27, 45, 0.04), 0 0 0 1px rgba(20, 27, 45, 0.01);
    --shadow-card-hover: 0 4px 12px rgba(20, 27, 45, 0.06);
  }}
  [data-theme="dark"] {{
    --bg-app: #0E121A;
    --bg-surface: #19202E;
    --bg-subtle: #222B3D;
    --bg-hover: #29344A;
    --border: #263145;
    --border-strong: #374663;
    --text-primary: #F4F7FC;
    --text-secondary: #A3B1C9;
    --text-muted: #7484A0;
    --accent: #5B8DEF;
    --accent-hover: #7AA5F8;
    --accent-soft: rgba(91, 141, 239, 0.16);
    --accent-text: #93B8FA;
    --ok-bg: rgba(34, 197, 94, 0.14);
    --ok-fg: #4ADE80;
    --warn-bg: rgba(245, 147, 91, 0.16);
    --warn-fg: #FDBA8C;
    --err-bg: rgba(239, 68, 68, 0.14);
    --err-fg: #F87171;
    --shadow-card: 0 1px 2px rgba(0, 0, 0, 0.32);
    --shadow-card-hover: 0 6px 18px rgba(0, 0, 0, 0.42);
  }}
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0; padding: 0;
    background: var(--bg-app); color: var(--text-primary);
    font-family: var(--font-sans); font-size: 13.5px; line-height: 1.45;
    font-variant-numeric: tabular-nums;
    -webkit-font-smoothing: antialiased;
    text-rendering: optimizeLegibility;
  }}
  .wrap {{ max-width: 1260px; margin: 0 auto; padding: 16px 20px 32px; }}
  .topbar {{
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 10px; padding-bottom: 12px; margin-bottom: 14px;
    border-bottom: 1px solid var(--border);
  }}
  .brand {{ display: flex; align-items: center; gap: 10px; }}
  .brand-logo {{ width: 28px; height: 28px; flex: 0 0 28px; display: block; }}
  .brand-text {{ display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }}
  h1 {{ margin: 0; font-size: 18px; font-weight: 700; letter-spacing: -0.01em; }}
  .meta {{ font-family: var(--font-mono); font-size: 12px; color: var(--text-muted); }}
  .controls {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }}
  .search {{
    height: 32px; width: 256px; padding: 0 10px;
    border-radius: 8px; border: 1px solid var(--border);
    background: var(--bg-surface); color: var(--text-primary); font-size: 13px; outline: none;
  }}
  .search:focus {{ border-color: var(--accent); }}
  .btn {{
    height: 32px; padding: 0 11px; border-radius: 8px;
    border: 1px solid var(--border); background: var(--bg-surface);
    color: var(--text-secondary); font-size: 13px; font-weight: 500; cursor: pointer;
  }}
  .btn:hover {{ border-color: var(--border-strong); background: var(--bg-hover); color: var(--text-primary); }}

  .sched-bar {{
    display: flex; flex-wrap: wrap; align-items: center; gap: 6px;
    padding: 9px 12px; margin-bottom: 12px; border-radius: 10px;
    background: var(--bg-surface); border: 1px solid var(--border);
    box-shadow: var(--shadow-card);
  }}
  .sched-label {{ font-size: 12px; font-weight: 700; color: var(--text-muted); margin-right: 4px; }}
  .sched-item {{
    display: inline-flex; align-items: center; gap: 5px;
    padding: 3px 8px; border-radius: 6px; font-size: 12.5px;
    background: var(--bg-subtle); color: var(--text-primary); border: 1px solid var(--border);
  }}
  .sched-item.today {{
    background: var(--accent-soft); border-color: var(--accent); color: var(--accent-text); font-weight: 600;
  }}
  .sched-time {{ font-family: var(--font-mono); font-size: 11.5px; }}

  .pinned {{
    display: grid; grid-template-columns: repeat(auto-fill, minmax(195px, 1fr));
    gap: 8px; margin-bottom: 14px;
  }}
  .pin-card {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 10px 12px; border-radius: 10px; text-decoration: none; color: var(--text-primary);
    background: var(--bg-surface); border: 1px solid var(--border);
    box-shadow: var(--shadow-card); transition: border-color .15s, box-shadow .15s;
  }}
  .pin-card:hover {{ border-color: var(--accent); box-shadow: var(--shadow-card-hover); }}
  .pin-label {{ font-weight: 600; font-size: 13px; }}
  .pin-cat {{ font-size: 11.5px; color: var(--text-muted); margin-top: 2px; }}

  .tabs {{
    display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px;
  }}
  .tab {{
    border: 1px solid var(--border); background: var(--bg-surface);
    color: var(--text-secondary); border-radius: 8px; padding: 5px 11px;
    font-size: 13px; font-weight: 500; cursor: pointer;
  }}
  .tab:hover:not(.active) {{ background: var(--bg-hover); color: var(--text-primary); }}
  .tab.active {{
    background: var(--accent-soft); border-color: var(--accent); color: var(--accent-text); font-weight: 600;
  }}
  .tab span {{ font-family: var(--font-mono); font-size: 11.5px; margin-left: 4px; opacity: .82; }}

  .table-box {{
    background: var(--bg-surface); border: 1px solid var(--border);
    border-radius: 12px; overflow: hidden; box-shadow: var(--shadow-card);
  }}
  table {{ width: 100%; border-collapse: collapse; }}
  thead th {{
    text-align: left; font-size: 12px; font-weight: 600; color: var(--text-muted);
    background: var(--bg-subtle); padding: 9px 12px; border-bottom: 1px solid var(--border);
  }}
  tbody td {{
    padding: 9px 12px; border-bottom: 1px solid var(--border); vertical-align: middle;
  }}
  tbody tr:last-child td {{ border-bottom: 0; }}
  tbody tr:hover {{ background: var(--bg-subtle); }}
  a.file-link {{
    color: var(--text-primary); text-decoration: none; font-weight: 500;
  }}
  a.file-link:hover {{ color: var(--accent-text); text-decoration: underline; }}
  .subpath {{ font-size: 12px; color: var(--text-muted); display: block; margin-top: 1px; }}
  .ext {{
    display: inline-block; font-family: var(--font-mono); font-size: 11px; font-weight: 700;
    padding: 1px 6px; border-radius: 5px; background: var(--bg-subtle); color: var(--text-muted);
  }}
  .ext-HTML {{ background: var(--accent-soft); color: var(--accent-text); }}
  .ext-DOCX {{ background: var(--accent-soft); color: var(--accent-text); }}
  .ext-XLSX {{ background: var(--ok-bg); color: var(--ok-fg); }}
  .ext-PDF {{ background: var(--err-bg); color: var(--err-fg); }}
  .ext-PPTX {{ background: var(--warn-bg); color: var(--warn-fg); }}
  .mono {{ font-family: var(--font-mono); font-size: 12px; color: var(--text-muted); white-space: nowrap; }}
  .actions {{ display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }}
  .copy-btn {{
    display: inline-flex; align-items: center; text-decoration: none;
    border: 1px solid var(--border); background: var(--bg-surface); color: var(--text-secondary);
    border-radius: 6px; padding: 3px 8px; font-size: 11.5px; cursor: pointer;
  }}
  .copy-btn:hover {{ border-color: var(--accent); color: var(--accent-text); }}
  .teamsub-btn {{
    border-color: var(--accent); background: var(--accent-soft); color: var(--accent-text); font-weight: 600;
  }}
  .teamsub-btn:hover {{ background: var(--accent); color: #FFFFFF; }}
  .empty {{ text-align: center; padding: 32px; color: var(--text-muted); }}
</style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div class="brand">
      {inline_logo}
      <div class="brand-text">
        <h1>{safe_title}</h1>
        <span class="meta" id="meta"></span>
      </div>
    </div>
    <div class="controls">
      <input class="search" id="search" type="search" placeholder="搜文件名 / 分类 / 日期 / 扩展名..." />
      <button class="btn" id="themeBtn">暗色</button>
    </div>
  </div>

  <div class="sched-bar" id="schedBar"></div>
  <div class="pinned" id="pinned"></div>
  <div class="tabs" id="tabs"></div>

  <div class="table-box">
    <table>
      <thead>
        <tr>
          <th style="width:12%">分类</th>
          <th style="width:48%">文件与目录</th>
          <th style="width:8%">类型</th>
          <th style="width:16%">更新时间</th>
          <th style="width:16%">操作</th>
        </tr>
      </thead>
      <tbody id="tbody"></tbody>
    </table>
  </div>
</div>

<script>
const PORTAL = {data_json};
let state = {{ cat: "全部", q: "" }};

function esc(s) {{
  return String(s).replace(/[&<>"']/g, m => ({{ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }}[m]));
}}

document.getElementById("meta").textContent = `共 ${{PORTAL.files.length}} 个文件 · 更新于 ${{PORTAL.generatedAt}}`;

const schedBar = document.getElementById("schedBar");
if (PORTAL.schedule && PORTAL.schedule.length) {{
  schedBar.innerHTML = `<span class="sched-label">本周例会</span>` + PORTAL.schedule.map(ev => {{
    const isToday = ev.date === PORTAL.today;
    const d = ev.date.slice(5);
    return `<span class="sched-item ${{isToday ? "today" : ""}}"><span class="sched-time">${{esc(d)}} ${{esc(ev.weekday)}} ${{esc(ev.time)}}</span>${{esc(ev.title)}}</span>`;
  }}).join("");
}} else {{
  schedBar.style.display = "none";
}}

const pinnedEl = document.getElementById("pinned");
if (PORTAL.pinned && PORTAL.pinned.length) {{
  pinnedEl.innerHTML = PORTAL.pinned.map(p => `
    <a class="pin-card" href="${{p.href}}" target="_blank">
      <div>
        <div class="pin-label">${{esc(p.label)}}</div>
        <div class="pin-cat">${{esc(p.cat)}}</div>
      </div>
      <span class="ext ext-${{esc(p.ext)}}">${{esc(p.ext)}}</span>
    </a>
  `).join("");
}} else {{
  pinnedEl.style.display = "none";
}}

function renderTabs() {{
  const counts = {{ "全部": PORTAL.files.length }};
  PORTAL.files.forEach(f => {{ counts[f.cat] = (counts[f.cat] || 0) + 1; }});
  const cats = ["全部", ...PORTAL.categories.filter(c => counts[c])];
  document.getElementById("tabs").innerHTML = cats.map(c => `
    <button class="tab ${{state.cat === c ? "active" : ""}}" data-cat="${{esc(c)}}">${{esc(c)}}<span>${{counts[c] || 0}}</span></button>
  `).join("");
}}

function renderTable() {{
  const rows = PORTAL.files.filter(f => {{
    if (state.cat !== "全部" && f.cat !== state.cat) return false;
    if (!state.q) return true;
    return `${{f.name}} ${{f.cat}} ${{f.sub}} ${{f.ext}} ${{f.mtime}}`.toLowerCase().includes(state.q);
  }});
  const tbody = document.getElementById("tbody");
  if (!rows.length) {{
    tbody.innerHTML = `<tr><td colspan="5" class="empty">无匹配文件</td></tr>`;
    return;
  }}
  tbody.innerHTML = rows.map(f => `
    <tr>
      <td><span class="mono">${{esc(f.cat)}}</span></td>
      <td>
        <a class="file-link" href="${{f.href}}" target="_blank">${{esc(f.name)}}</a>
        ${{f.sub ? `<span class="subpath">${{esc(f.sub)}}</span>` : ""}}
      </td>
      <td><span class="ext ext-${{esc(f.ext)}}">${{esc(f.ext)}}</span></td>
      <td class="mono">${{esc(f.mtime)}}</td>
      <td>
        <span class="actions">
          ${{f.teamsub_session ? `<a class="copy-btn teamsub-btn" href="teamsub://open?session=${{encodeURIComponent(f.teamsub_session)}}">TeamsSub</a>` : ""}}
          <button class="copy-btn" data-path="${{esc(f.abs)}}">复制路径</button>
        </span>
      </td>
    </tr>
  `).join("");
}}

document.getElementById("tabs").addEventListener("click", e => {{
  const b = e.target.closest("button[data-cat]");
  if (!b) return;
  state.cat = b.dataset.cat;
  renderTabs();
  renderTable();
}});

document.getElementById("search").addEventListener("input", e => {{
  state.q = e.target.value.trim().toLowerCase();
  renderTable();
}});

document.getElementById("tbody").addEventListener("click", e => {{
  const b = e.target.closest("button.copy-btn");
  if (!b) return;
  navigator.clipboard?.writeText(b.dataset.path);
  const old = b.textContent;
  b.textContent = "已复制";
  setTimeout(() => b.textContent = old, 1200);
}});

const themeBtn = document.getElementById("themeBtn");
themeBtn.addEventListener("click", () => {{
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  document.documentElement.setAttribute("data-theme", isDark ? "light" : "dark");
  themeBtn.textContent = isDark ? "暗色" : "亮色";
}});

renderTabs();
renderTable();
</script>
</body>
</html>
"""


def build_portal(
    root: str | Path | None = None,
    *,
    config_path: str | Path | None = None,
    schedule_path: str | Path | None = None,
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

    html_doc = render_portal_html(
        title=portal_title,
        root=root_path,
        items=items,
        pinned=pinned,
        schedule_events=schedule_events,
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
    }

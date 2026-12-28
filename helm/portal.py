"""Offline single-file workspace HTML portal generator for Helm (pure Python stdlib)."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

from helm.config import load_config
from helm.schedule import load_schedule

DEFAULT_PORTAL_FILENAME = "工作导航台.html"
ROOT_CATEGORY = "根目录"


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
<title>{safe_title}</title>
<style>
  :root {{
    --bg: #f6f4ef;
    --surface: #ffffff;
    --surface-2: #f1eee7;
    --border: #e2ddd3;
    --text: #1c1b18;
    --muted: #6b675e;
    --accent: #c2410c;
    --accent-soft: #fff1e8;
    --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;
  }}
  [data-theme="dark"] {{
    --bg: #161513;
    --surface: #1f1e1b;
    --surface-2: #282622;
    --border: #33302a;
    --text: #f3f1ec;
    --muted: #a19c92;
    --accent: #ea580c;
    --accent-soft: #2e1f17;
  }}
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0; padding: 0;
    background: var(--bg); color: var(--text);
    font-family: var(--sans); font-size: 14px; line-height: 1.45;
  }}
  .wrap {{ max-width: 1260px; margin: 0 auto; padding: 16px 20px 32px; }}
  .topbar {{
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 10px; padding-bottom: 12px; margin-bottom: 14px;
    border-bottom: 1px solid var(--border);
  }}
  .brand {{ display: flex; align-items: baseline; gap: 10px; }}
  h1 {{ margin: 0; font-size: 18px; font-weight: 700; }}
  .meta {{ font-family: var(--mono); font-size: 12px; color: var(--muted); }}
  .controls {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }}
  .search {{
    height: 32px; width: 250px; padding: 0 10px;
    border-radius: 8px; border: 1px solid var(--border);
    background: var(--surface); color: var(--text); font-size: 13px; outline: none;
  }}
  .search:focus {{ border-color: var(--accent); }}
  .btn {{
    height: 32px; padding: 0 10px; border-radius: 8px;
    border: 1px solid var(--border); background: var(--surface);
    color: var(--text); font-size: 13px; cursor: pointer;
  }}
  .btn:hover {{ border-color: var(--accent); color: var(--accent); }}

  .sched-bar {{
    display: flex; flex-wrap: wrap; align-items: center; gap: 6px;
    padding: 9px 12px; margin-bottom: 12px; border-radius: 9px;
    background: var(--surface); border: 1px solid var(--border);
  }}
  .sched-label {{ font-size: 12px; font-weight: 700; color: var(--muted); margin-right: 4px; }}
  .sched-item {{
    display: inline-flex; align-items: center; gap: 5px;
    padding: 3px 8px; border-radius: 6px; font-size: 12.5px;
    background: var(--surface-2); color: var(--text); border: 1px solid var(--border);
  }}
  .sched-item.today {{
    background: var(--accent-soft); border-color: var(--accent); color: var(--accent); font-weight: 600;
  }}
  .sched-time {{ font-family: var(--mono); font-size: 11.5px; }}

  .pinned {{
    display: grid; grid-template-columns: repeat(auto-fill, minmax(195px, 1fr));
    gap: 8px; margin-bottom: 14px;
  }}
  .pin-card {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 10px 12px; border-radius: 9px; text-decoration: none; color: var(--text);
    background: var(--surface); border: 1px solid var(--border);
    box-shadow: 0 1px 2px rgba(0,0,0,.04); transition: border-color .15s;
  }}
  .pin-card:hover {{ border-color: var(--accent); }}
  .pin-label {{ font-weight: 600; font-size: 13.5px; }}
  .pin-cat {{ font-size: 11.5px; color: var(--muted); }}

  .tabs {{
    display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px;
  }}
  .tab {{
    border: 1px solid var(--border); background: var(--surface);
    color: var(--muted); border-radius: 8px; padding: 5px 11px;
    font-size: 13px; font-weight: 500; cursor: pointer;
  }}
  .tab.active {{
    background: var(--accent-soft); border-color: var(--accent); color: var(--accent); font-weight: 600;
  }}
  .tab span {{ font-family: var(--mono); font-size: 11.5px; margin-left: 4px; opacity: .8; }}

  .table-box {{
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 10px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,.04);
  }}
  table {{ width: 100%; border-collapse: collapse; }}
  thead th {{
    text-align: left; font-size: 12px; font-weight: 600; color: var(--muted);
    background: var(--surface-2); padding: 9px 12px; border-bottom: 1px solid var(--border);
  }}
  tbody td {{
    padding: 9px 12px; border-bottom: 1px solid var(--border); vertical-align: middle;
  }}
  tbody tr:last-child td {{ border-bottom: 0; }}
  tbody tr:hover {{ background: var(--surface-2); }}
  a.file-link {{
    color: var(--text); text-decoration: none; font-weight: 500;
  }}
  a.file-link:hover {{ color: var(--accent); text-decoration: underline; }}
  .subpath {{ font-size: 12px; color: var(--muted); display: block; margin-top: 1px; }}
  .ext {{
    display: inline-block; font-family: var(--mono); font-size: 11px; font-weight: 700;
    padding: 1px 6px; border-radius: 5px; background: var(--surface-2); color: var(--muted);
  }}
  .ext-HTML {{ background: var(--accent-soft); color: var(--accent); }}
  .ext-DOCX {{ background: rgba(37,99,235,.12); color: #2563eb; }}
  .ext-XLSX {{ background: rgba(22,163,74,.12); color: #16a34a; }}
  .ext-PDF {{ background: rgba(220,38,38,.12); color: #dc2626; }}
  .ext-PPTX {{ background: rgba(217,119,6,.14); color: #d97706; }}
  .mono {{ font-family: var(--mono); font-size: 12px; color: var(--muted); white-space: nowrap; }}
  .copy-btn {{
    border: 1px solid var(--border); background: var(--surface); color: var(--muted);
    border-radius: 5px; padding: 2px 7px; font-size: 11.5px; cursor: pointer;
  }}
  .copy-btn:hover {{ border-color: var(--accent); color: var(--accent); }}
  .empty {{ text-align: center; padding: 32px; color: var(--muted); }}
</style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div class="brand">
      <h1>{safe_title}</h1>
      <span class="meta" id="meta"></span>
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
          <th style="width:52%">文件与目录</th>
          <th style="width:8%">类型</th>
          <th style="width:16%">更新时间</th>
          <th style="width:12%">操作</th>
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
      <td><button class="copy-btn" data-path="${{esc(f.abs)}}">复制路径</button></td>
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
    }

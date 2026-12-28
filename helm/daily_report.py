"""Structured daily work report renderer for Helm (pure Python stdlib).

Separates data from view: AI fills a clean JSON payload, and this module
renders a consistent offline single-file HTML report using Helm's
C2 Warm Sail & Morning Sun light/dark design system, with automatic
clickable relative links to workspace files, TeamsSub deep-links,
and a back-link to the workspace portal.
"""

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
from helm.portal import DEFAULT_PORTAL_FILENAME, _extract_teamsub_session, _load_icon_svg, scan_workspace_files

INLINE_PATH_RE = re.compile(
    r"(?P<ref>(?:[\w\u4e00-\u9fff.\-+\[\]()（）]+[/\\])*[\w\u4e00-\u9fff.\-+\[\]()（）]+\.(?:docx|xlsx|pptx|pdf|html|md|csv|txt))",
    re.IGNORECASE,
)


def _esc(val: Any) -> str:
    return html.escape(str(val or "").strip())


def _normalize_date(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return dt.date.today().isoformat()
    try:
        return dt.date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise ValueError(f"Invalid report date '{text}', expected YYYY-MM-DD") from exc


def _rel_href(target: Path, out_dir: Path) -> str:
    rel = os.path.relpath(target, out_dir)
    parts = Path(rel).parts
    encoded = [p if p in (".", "..") else quote(p) for p in parts]
    return "/".join(encoded)


class _WorkspaceLinker:
    """Resolve workspace file references into clickable relative links + TeamsSub sessions."""

    def __init__(self, workspace_root: Path | None, out_dir: Path | None) -> None:
        self.root = workspace_root.expanduser().resolve() if workspace_root else None
        self.out_dir = out_dir.expanduser().resolve() if out_dir else None
        self.by_rel: dict[str, dict[str, Any]] = {}
        self.by_name: dict[str, dict[str, Any]] = {}
        if self.root and self.root.is_dir():
            for item in scan_workspace_files(self.root):
                self.by_rel[item["rel"].lower()] = item
                self.by_name.setdefault(item["name"].lower(), item)

    def resolve(self, ref: Any) -> dict[str, str]:
        if isinstance(ref, dict):
            raw_path = str(ref.get("path") or ref.get("file") or "").strip()
            label = str(ref.get("label") or "").strip()
            explicit_ts = str(ref.get("teamsub_session") or "").strip()
        else:
            raw_path = str(ref or "").strip()
            label = ""
            explicit_ts = ""

        norm = raw_path.replace("\\", "/").lstrip("./")
        matched = self.by_rel.get(norm.lower()) or self.by_name.get(Path(norm).name.lower())

        target_path: Path | None = None
        teamsub = explicit_ts
        ext = ""
        if matched:
            target_path = Path(matched["abs"])
            teamsub = teamsub or str(matched.get("teamsub_session") or "")
            ext = str(matched.get("ext") or "")
            if not label:
                label = raw_path or matched["name"]
        elif raw_path:
            p = Path(raw_path)
            if p.is_absolute():
                target_path = p
            elif self.root:
                target_path = self.root / norm
            if target_path and target_path.is_file() and not teamsub and target_path.suffix.lower() == ".md":
                teamsub = _extract_teamsub_session(target_path)
            ext = p.suffix.lstrip(".").upper()
            if not label:
                label = raw_path

        href = ""
        abs_str = str(target_path) if target_path else raw_path
        if target_path and self.out_dir:
            href = _rel_href(target_path, self.out_dir)
        elif raw_path:
            href = "/".join(p if p in (".", "..") else quote(p) for p in Path(norm).parts)

        return {
            "label": label or raw_path,
            "href": href,
            "abs": abs_str,
            "ext": ext,
            "teamsub_session": teamsub,
        }

    def portal_href(self, portal_filename: str = DEFAULT_PORTAL_FILENAME) -> str:
        if self.root and self.out_dir:
            return _rel_href(self.root / portal_filename, self.out_dir)
        return f"../../{quote(portal_filename)}"

    def linkify_text(self, text: Any) -> str:
        raw = str(text or "").strip()
        if not raw:
            return ""
        parts: list[str] = []
        last = 0
        for match in INLINE_PATH_RE.finditer(raw):
            start, end = match.span("ref")
            token = match.group("ref")
            norm = token.replace("\\", "/").lstrip("./")
            # Linkify if it matches a workspace file or looks like an explicit relative path
            is_known = norm.lower() in self.by_rel or Path(norm).name.lower() in self.by_name
            has_sep = "/" in norm
            if not is_known and not has_sep:
                continue
            parts.append(html.escape(raw[last:start]))
            info = self.resolve(token)
            parts.append(
                f'<a class="inline-file" href="{_esc(info["href"])}" target="_blank" '
                f'title="打开文件：{_esc(info["abs"])}">{_esc(token)}</a>'
            )
            last = end
        parts.append(html.escape(raw[last:]))
        return "".join(parts)


def _render_file_row(info: dict[str, str]) -> str:
    ext_badge = f'<span class="ext ext-{_esc(info["ext"])}">{_esc(info["ext"])}</span>' if info["ext"] else ""
    ts_btn = (
        f'<a class="copy-btn teamsub-btn" href="teamsub://open?session={quote(info["teamsub_session"])}">TeamsSub</a>'
        if info["teamsub_session"]
        else ""
    )
    copy_btn = (
        f'<button class="copy-btn" type="button" data-path="{_esc(info["abs"])}">复制路径</button>'
        if info["abs"]
        else ""
    )
    return (
        '<div class="file-row">'
        f'<div class="file-left">{ext_badge}'
        f'<a class="file-link" href="{_esc(info["href"])}" target="_blank">{_esc(info["label"])}</a></div>'
        f'<span class="actions">{ts_btn}{copy_btn}</span>'
        "</div>"
    )


def render_daily_report_html(
    payload: dict[str, Any],
    *,
    workspace_root: str | Path | None = None,
    output_dir: str | Path | None = None,
    portal_filename: str = DEFAULT_PORTAL_FILENAME,
) -> str:
    """Render a structured daily report JSON payload into a single-file offline HTML page."""
    if not isinstance(payload, dict):
        raise ValueError("Daily report payload must be a JSON object")

    date_str = _normalize_date(payload.get("date"))
    headline = str(payload.get("headline", "")).strip()
    perf = payload.get("performance") if isinstance(payload.get("performance"), dict) else {}
    highlights = [str(x).strip() for x in (perf.get("highlights") or []) if str(x).strip()]
    mistakes = [m for m in (perf.get("mistakes") or []) if isinstance(m, dict)]
    channels = [c for c in (payload.get("channels") or []) if isinstance(c, dict)]
    progress = [p for p in (payload.get("project_progress") or []) if isinstance(p, dict)]
    tasks = [t for t in (payload.get("tomorrow_tasks") or []) if isinstance(t, dict)]
    meetings = [m for m in (payload.get("tomorrow_meetings") or []) if isinstance(m, dict)]
    outputs = [x for x in (payload.get("outputs") or []) if x]

    linker = _WorkspaceLinker(
        Path(workspace_root) if workspace_root else None,
        Path(output_dir) if output_dir else None,
    )
    portal_href = linker.portal_href(portal_filename)

    icon_svg = _load_icon_svg()
    favicon_b64 = base64.b64encode(icon_svg.encode("utf-8")).decode("ascii")
    inline_logo = icon_svg.replace(
        'width="512" height="512"',
        'class="brand-logo" width="28" height="28" aria-hidden="true"',
    )
    if 'class="brand-logo"' not in inline_logo:
        inline_logo = inline_logo.replace(
            "<svg ",
            '<svg class="brand-logo" width="28" height="28" aria-hidden="true" ',
            1,
        )

    # 1. Performance & Mistakes
    hl_html = (
        '<ul class="bullet-list">'
        + "".join(f"<li>{linker.linkify_text(h)}</li>" for h in highlights)
        + "</ul>"
        if highlights
        else ""
    )
    mk_cards = []
    for m in mistakes:
        direction = str(m.get("dir", "")).strip().lower()
        dir_label = "中→英" if direction == "zh2en" else "英→中"
        src = _esc(m.get("src"))
        ans = _esc(m.get("ans"))
        bad = _esc(m.get("bad"))
        note = linker.linkify_text(m.get("note"))
        mk_cards.append(
            '<div class="mistake-item">'
            f'<div class="mistake-top"><span class="pill pill-accent">{dir_label}</span>'
            f'<span class="mistake-src">{src}</span></div>'
            + (f'<div class="mistake-bad">误：{bad}</div>' if bad else "")
            + (f'<div class="mistake-ans">正：{ans}</div>' if ans else "")
            + (f'<div class="mistake-note">{note}</div>' if note else "")
            + "</div>"
        )
    mk_html = '<div class="mistake-list">' + "".join(mk_cards) + "</div>" if mk_cards else ""
    perf_section = (
        '<section class="card">'
        '<div class="sec-head"><h2 class="sec-title">今日表现与会议复盘</h2>'
        f'<span class="sec-count">{len(highlights)} 亮点 · {len(mistakes)} 错题</span></div>'
        + hl_html
        + ('<div class="sec-sep"></div>' if hl_html and mk_html else "")
        + mk_html
        + "</section>"
        if (hl_html or mk_html)
        else ""
    )

    # 2. Tomorrow Tasks
    task_rows = []
    for t in tasks:
        prio = str(t.get("priority", "P1")).strip().upper()
        p_cls = "prio-p0" if prio == "P0" else ("prio-p1" if prio == "P1" else "prio-p2")
        meta_parts = [p for p in (_esc(t.get("owner")), _esc(t.get("due"))) if p]
        meta_html = f'<span class="mono muted">{" · ".join(meta_parts)}</span>' if meta_parts else ""
        ref_html = ""
        if t.get("file"):
            info = linker.resolve(t["file"])
            ref_html = f'<div class="sub-files">{_render_file_row(info)}</div>'
        task_rows.append(
            '<div class="row-wrap">'
            '<div class="row-item">'
            f'<div class="row-left"><span class="prio {p_cls}">{_esc(prio)}</span>'
            f'<span class="row-title">{linker.linkify_text(t.get("title"))}</span></div>'
            f"{meta_html}</div>{ref_html}</div>"
        )
    tasks_section = (
        '<section class="card">'
        '<div class="sec-head"><h2 class="sec-title">明日及后续待办</h2>'
        f'<span class="sec-count">{len(tasks)}</span></div>'
        '<div class="row-list">'
        + "".join(task_rows)
        + "</div></section>"
        if task_rows
        else ""
    )

    # 3. Project Progress
    prog_rows = []
    for p in progress:
        st = str(p.get("status", "")).strip()
        st_l = st.lower()
        st_cls = (
            "st-risk"
            if any(k in st_l for k in ("风险", "阻塞", "延期", "risk", "blocked"))
            else ("st-ok" if any(k in st_l for k in ("闭环", "完成", "正常", "done", "ok")) else "st-info")
        )
        p_files = [linker.resolve(f) for f in (p.get("files") or []) if f]
        files_html = (
            '<div class="sub-files">' + "".join(_render_file_row(fi) for fi in p_files) + "</div>"
            if p_files
            else ""
        )
        prog_rows.append(
            '<div class="prog-item">'
            f'<div class="prog-top"><span class="prog-mod">{_esc(p.get("module"))}</span>'
            + (f'<span class="st-badge {st_cls}">{_esc(st)}</span>' if st else "")
            + "</div>"
            f'<div class="prog-detail">{linker.linkify_text(p.get("detail"))}</div>{files_html}</div>'
        )
    prog_section = (
        '<section class="card">'
        '<div class="sec-head"><h2 class="sec-title">分模块项目进度</h2>'
        f'<span class="sec-count">{len(progress)}</span></div>'
        '<div class="prog-list">'
        + "".join(prog_rows)
        + "</div></section>"
        if prog_rows
        else ""
    )

    # 4. Tomorrow Meetings
    meet_rows = []
    for m in meetings:
        call_as = _esc(m.get("call_as"))
        focus = linker.linkify_text(m.get("focus"))
        m_files = [linker.resolve(f) for f in (m.get("files") or []) if f]
        files_html = (
            '<div class="sub-files">' + "".join(_render_file_row(fi) for fi in m_files) + "</div>"
            if m_files
            else ""
        )
        meet_rows.append(
            '<div class="meet-item">'
            f'<div class="meet-top"><span class="mono meet-time">{_esc(m.get("time"))}</span>'
            f'<span class="meet-title">{_esc(m.get("title"))}</span></div>'
            + (f'<div class="meet-meta">参会称呼：{call_as}</div>' if call_as else "")
            + (f'<div class="meet-focus">{focus}</div>' if focus else "")
            + files_html
            + "</div>"
        )
    meet_section = (
        '<section class="card">'
        '<div class="sec-head"><h2 class="sec-title">明日会议预览</h2>'
        f'<span class="sec-count">{len(meetings)}</span></div>'
        '<div class="meet-list">'
        + "".join(meet_rows)
        + "</div></section>"
        if meet_rows
        else ""
    )

    # 5. Channels (4-column strip)
    ch_cards = []
    for c in channels:
        status = str(c.get("status", "ok")).strip().lower()
        ok = status == "ok"
        st_lbl = "已扫描" if ok else "已跳过"
        st_cls = "st-ok" if ok else "st-warn"
        c_items = [str(x).strip() for x in (c.get("items") or []) if str(x).strip()]
        c_note = linker.linkify_text(c.get("note"))
        ch_cards.append(
            '<div class="ch-card">'
            f'<div class="ch-top"><span class="ch-name">{_esc(c.get("name"))}</span>'
            f'<span class="st-badge {st_cls}">{st_lbl}</span></div>'
            + (f'<div class="ch-note">{c_note}</div>' if c_note else "")
            + (
                '<ul class="bullet-list compact">'
                + "".join(f"<li>{linker.linkify_text(x)}</li>" for x in c_items)
                + "</ul>"
                if c_items
                else ""
            )
            + "</div>"
        )
    ch_section = (
        '<section class="card">'
        '<div class="sec-head"><h2 class="sec-title">四通道动态</h2>'
        f'<span class="sec-count">{len(channels)}</span></div>'
        '<div class="ch-grid">'
        + "".join(ch_cards)
        + "</div></section>"
        if ch_cards
        else ""
    )

    # 6. Outputs (clickable relative links + TeamsSub + copy path)
    out_rows = [_render_file_row(linker.resolve(o)) for o in outputs]
    out_section = (
        '<section class="card">'
        '<div class="sec-head"><h2 class="sec-title">今日产出与留档</h2>'
        f'<span class="sec-count">{len(out_rows)}</span></div>'
        '<div class="file-list">'
        + "".join(out_rows)
        + "</div></section>"
        if out_rows
        else ""
    )

    return f"""<!doctype html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,{favicon_b64}" />
<title>{_esc(date_str)} 工作日报 · Helm</title>
<script>
  try {{
    const t = localStorage.getItem("helm_portal_theme");
    if (t === "dark" || t === "light") document.documentElement.dataset.theme = t;
  }} catch {{}}
</script>
<style>
  :root,
  [data-theme="light"] {{
    color-scheme: light;
    --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    --font-mono: "JetBrains Mono", Consolas, ui-monospace, SFMono-Regular, Menlo, monospace;
    --bg-app: #F8F9FC;
    --bg-surface: #FFFFFF;
    --bg-subtle: #F2F5FA;
    --border: #E3E8F2;
    --border-strong: #CBD5E6;
    --text-primary: #141B2D;
    --text-secondary: #4A556E;
    --text-muted: #76839B;
    --accent: #3D6CE0;
    --accent-soft: #EEF3FE;
    --accent-text: #2F58C4;
    --ok-bg: #ECFDF5; --ok-fg: #15803D; --ok-bd: #BBF7D0;
    --warn-bg: #FFF7ED; --warn-fg: #C25E24; --warn-bd: #FDE0C2;
    --err-bg: #FEF2F2; --err-fg: #DC2626; --err-bd: #FECACA;
    --shadow-card: 0 1px 2px rgba(20, 27, 45, 0.04), 0 0 0 1px rgba(20, 27, 45, 0.01);
  }}
  [data-theme="dark"] {{
    color-scheme: dark;
    --bg-app: #0E121A;
    --bg-surface: #19202E;
    --bg-subtle: #222B3D;
    --border: #263145;
    --border-strong: #374663;
    --text-primary: #F4F7FC;
    --text-secondary: #A3B1C9;
    --text-muted: #7484A0;
    --accent: #5B8DEF;
    --accent-soft: rgba(91, 141, 239, 0.16);
    --accent-text: #93B8FA;
    --ok-bg: rgba(34, 197, 94, 0.14); --ok-fg: #4ADE80; --ok-bd: rgba(74, 222, 128, 0.25);
    --warn-bg: rgba(245, 147, 91, 0.16); --warn-fg: #FDBA8C; --warn-bd: rgba(245, 147, 91, 0.30);
    --err-bg: rgba(239, 68, 68, 0.14); --err-fg: #F87171; --err-bd: rgba(248, 113, 113, 0.28);
    --shadow-card: 0 1px 2px rgba(0, 0, 0, 0.32);
  }}
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0; padding: 0;
    background: var(--bg-app); color: var(--text-primary);
    font-family: var(--font-sans); font-size: 13px; line-height: 1.5;
    font-variant-numeric: tabular-nums;
    -webkit-font-smoothing: antialiased;
  }}
  .mono, code {{ font-family: var(--font-mono); font-size: 12px; }}
  .muted {{ color: var(--text-muted); }}
  .wrap {{ max-width: 1240px; margin: 0 auto; padding: 18px 22px 36px; display: flex; flex-direction: column; gap: 14px; }}
  .topbar {{
    display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    padding: 12px 16px; border-radius: 12px; background: var(--bg-surface);
    border: 1px solid var(--border); box-shadow: var(--shadow-card);
  }}
  .brand {{ display: flex; align-items: center; gap: 11px; min-width: 0; flex: 1; }}
  .brand-logo {{ width: 28px; height: 28px; flex: 0 0 28px; display: block; border-radius: 7px; }}
  h1 {{ margin: 0; font-size: 16px; font-weight: 700; line-height: 1.25; }}
  .headline {{ font-size: 12.5px; color: var(--text-secondary); margin-top: 2px; }}
  .top-actions {{ display: inline-flex; align-items: center; gap: 8px; flex-shrink: 0; }}
  .btn {{
    display: inline-flex; align-items: center; gap: 5px; text-decoration: none;
    height: 30px; padding: 0 11px; border-radius: 8px; border: 1px solid var(--border);
    background: var(--bg-surface); color: var(--text-secondary); font-size: 12px; font-weight: 500;
    cursor: pointer; font-family: inherit; white-space: nowrap;
  }}
  .btn:hover {{ border-color: var(--accent); color: var(--accent-text); }}

  .grid-2 {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; align-items: start; }}
  .card {{
    min-width: 0; background: var(--bg-surface); border: 1px solid var(--border);
    border-radius: 12px; box-shadow: var(--shadow-card); padding: 15px 16px;
  }}
  .sec-head {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 11px; }}
  .sec-title {{ margin: 0; font-size: 14px; font-weight: 600; color: var(--text-primary); }}
  .sec-count {{
    padding: 1px 7px; border-radius: 6px; background: var(--bg-subtle);
    color: var(--text-muted); font-family: var(--font-mono); font-size: 11px;
  }}
  .sec-sep {{ height: 1px; background: var(--border); margin: 12px 0; }}
  .bullet-list {{ margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 5px; color: var(--text-primary); }}
  .bullet-list.compact {{ margin-top: 6px; font-size: 12px; gap: 3px; }}

  .mistake-list, .row-list, .prog-list, .meet-list, .file-list {{ display: flex; flex-direction: column; gap: 8px; }}
  .mistake-item, .prog-item, .meet-item {{
    padding: 9px 11px; border-radius: 9px; background: var(--bg-subtle); border: 1px solid var(--border);
  }}
  .mistake-top, .prog-top, .meet-top {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .mistake-src, .prog-mod, .meet-title {{ font-weight: 600; font-size: 12.5px; color: var(--text-primary); }}
  .mistake-bad {{ font-size: 12px; color: var(--err-fg); margin-top: 3px; }}
  .mistake-ans {{ font-size: 12px; color: var(--ok-fg); font-weight: 500; margin-top: 2px; }}
  .mistake-note, .prog-detail, .meet-meta, .meet-focus, .ch-note {{ font-size: 12px; color: var(--text-secondary); margin-top: 3px; }}
  .meet-time {{
    padding: 1px 6px; border-radius: 5px; background: var(--accent-soft); color: var(--accent-text); font-weight: 600;
  }}

  .row-wrap {{ display: flex; flex-direction: column; gap: 4px; }}
  .row-item {{
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 8px 10px; border-radius: 8px; background: var(--bg-subtle); border: 1px solid var(--border);
  }}
  .row-left {{ display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1; }}
  .row-title {{ font-size: 12.5px; font-weight: 500; color: var(--text-primary); }}
  .prio, .pill, .st-badge {{
    padding: 1px 6px; border-radius: 5px; font-size: 11px; font-weight: 600; flex-shrink: 0;
  }}
  .prio {{ font-family: var(--font-mono); }}
  .prio-p0, .st-risk {{ background: var(--err-bg); color: var(--err-fg); border: 1px solid var(--err-bd); }}
  .prio-p1, .st-warn {{ background: var(--warn-bg); color: var(--warn-fg); border: 1px solid var(--warn-bd); }}
  .prio-p2, .st-info, .pill-accent {{ background: var(--accent-soft); color: var(--accent-text); }}
  .st-ok {{ background: var(--ok-bg); color: var(--ok-fg); border: 1px solid var(--ok-bd); }}

  .ch-grid {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }}
  .ch-card {{
    min-width: 0; padding: 10px 12px; border-radius: 9px;
    background: var(--bg-subtle); border: 1px solid var(--border);
  }}
  .ch-top {{ display: flex; align-items: center; justify-content: space-between; gap: 6px; }}
  .ch-name {{ font-weight: 600; font-size: 12.5px; color: var(--text-primary); }}

  .sub-files {{ margin-top: 6px; display: flex; flex-direction: column; gap: 5px; }}
  .file-row {{
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 7px 10px; border-radius: 8px; background: var(--bg-subtle); border: 1px solid var(--border);
  }}
  .file-left {{ display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1; }}
  .file-link {{
    color: var(--text-primary); text-decoration: none; font-weight: 500; font-size: 12.5px;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }}
  .file-link:hover {{ color: var(--accent-text); text-decoration: underline; }}
  .inline-file {{
    color: var(--accent-text); text-decoration: none; font-family: var(--font-mono); font-size: 11.5px;
    padding: 0 4px; border-radius: 4px; background: var(--accent-soft);
  }}
  .inline-file:hover {{ text-decoration: underline; }}
  .ext {{
    display: inline-block; font-family: var(--font-mono); font-size: 10.5px; font-weight: 700;
    padding: 1px 6px; border-radius: 5px; background: var(--bg-surface); color: var(--text-muted);
    border: 1px solid var(--border); flex-shrink: 0;
  }}
  .ext-HTML, .ext-DOCX {{ background: var(--accent-soft); color: var(--accent-text); border-color: transparent; }}
  .ext-XLSX {{ background: var(--ok-bg); color: var(--ok-fg); border-color: transparent; }}
  .ext-PDF {{ background: var(--err-bg); color: var(--err-fg); border-color: transparent; }}
  .ext-PPTX {{ background: var(--warn-bg); color: var(--warn-fg); border-color: transparent; }}
  .actions {{ display: inline-flex; align-items: center; gap: 6px; flex-shrink: 0; }}
  .copy-btn {{
    display: inline-flex; align-items: center; text-decoration: none;
    border: 1px solid var(--border); background: var(--bg-surface); color: var(--text-secondary);
    border-radius: 6px; padding: 2px 8px; font-size: 11.5px; font-family: inherit; cursor: pointer;
  }}
  .copy-btn:hover {{ border-color: var(--accent); color: var(--accent-text); }}
  .teamsub-btn {{
    border-color: var(--accent); background: var(--accent-soft); color: var(--accent-text); font-weight: 600;
  }}
  .teamsub-btn:hover {{ background: var(--accent); color: #FFFFFF; }}

  @media (max-width: 1080px) {{
    .ch-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  }}
  @media (max-width: 820px) {{
    .grid-2, .ch-grid {{ grid-template-columns: 1fr; }}
  }}
</style>
</head>
<body>
<div class="wrap">
  <header class="topbar">
    <div class="brand">
      {inline_logo}
      <div>
        <h1>{_esc(date_str)} 工作日报</h1>
        {f'<div class="headline">{linker.linkify_text(headline)}</div>' if headline else ''}
      </div>
    </div>
    <div class="top-actions">
      <a class="btn" href="{_esc(portal_href)}">← 返回工作导航台</a>
      <button class="btn" id="themeBtn" type="button">切换外观</button>
    </div>
  </header>

  {ch_section}

  <div class="grid-2">
    {perf_section}
    {tasks_section}
  </div>

  <div class="grid-2">
    {prog_section}
    {meet_section}
  </div>

  {out_section}
</div>
<script>
  const btn = document.getElementById("themeBtn");
  function syncBtn() {{
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    btn.textContent = isDark ? "亮色" : "暗色";
  }}
  btn.addEventListener("click", () => {{
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try {{ localStorage.setItem("helm_portal_theme", next); }} catch {{}}
    syncBtn();
  }});
  document.addEventListener("click", e => {{
    const copyBtn = e.target.closest("button.copy-btn[data-path]");
    if (!copyBtn) return;
    navigator.clipboard?.writeText(copyBtn.dataset.path);
    const old = copyBtn.textContent;
    copyBtn.textContent = "已复制";
    setTimeout(() => copyBtn.textContent = old, 1200);
  }});
  syncBtn();
</script>
</body>
</html>
"""


def build_daily_report(
    payload: dict[str, Any],
    output_dir: str | Path | None = None,
    *,
    config_path: str | Path | None = None,
    workspace_root: str | Path | None = None,
) -> dict[str, Any]:
    """Write <date>_工作日报.html and <date>_工作日报.json from a structured payload."""
    date_str = _normalize_date(payload.get("date"))
    normalized = dict(payload)
    normalized["date"] = date_str

    cfg = load_config(config_path)
    ws_root_str = str(workspace_root or cfg.get("workspace", {}).get("root") or "").strip()
    ws_root = Path(ws_root_str).expanduser().resolve() if ws_root_str else None
    portal_filename = str(cfg.get("portal", {}).get("filename") or DEFAULT_PORTAL_FILENAME).strip() or DEFAULT_PORTAL_FILENAME

    if output_dir:
        out_dir = Path(output_dir).expanduser().resolve()
    else:
        if not ws_root:
            raise ValueError("Workspace root is not configured. Pass output_dir or configure workspace.root.")
        out_dir = ws_root / "汇报材料" / "日报"

    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / f"{date_str}_工作日报.html"
    json_path = out_dir / f"{date_str}_工作日报.json"

    html_doc = render_daily_report_html(
        normalized,
        workspace_root=ws_root,
        output_dir=out_dir,
        portal_filename=portal_filename,
    )
    html_path.write_text(html_doc, encoding="utf-8")
    json_path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "date": date_str,
        "html": str(html_path),
        "json": str(json_path),
        "output_dir": str(out_dir),
    }

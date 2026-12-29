"""Structured daily work report renderer for Helm (pure Python stdlib).

Separates data from view: AI fills a clean JSON payload, and this module
renders a consistent offline single-file HTML report using Helm's
Clean Sheet (Linear-inspired) layout with C2 Warm Sail & Morning Sun
light/dark tokens, 3px accent-bar action titles with monochrome linear SVG
icons, one-click plain-text copy, clickable workspace links, TeamsSub
deep-links, and a back-link to the workspace portal.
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

SVG_ICONS = {
    "radio": '<svg class="sec-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="2"/><path d="M16.24 7.76a6 6 0 0 1 0 8.49m-8.48-.01a6 6 0 0 1 0-8.49m11.31-2.82a10 10 0 0 1 0 14.14m-14.14 0a10 10 0 0 1 0-14.14"/></svg>',
    "check": '<svg class="sec-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>',
    "calendar": '<svg class="sec-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/></svg>',
    "layers": '<svg class="sec-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>',
    "spark": '<svg class="sec-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v18"/><path d="M3 12h18"/><path d="m6 6 12 12"/><path d="m18 6-12 12"/></svg>',
    "file": '<svg class="sec-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/></svg>',
    "send": '<svg class="sec-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/></svg>',
}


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
        return f"../{quote(portal_filename)}"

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


def format_daily_plain_text(payload: dict[str, Any]) -> str:
    """Format a structured daily report payload as concise plain text for chat/email."""
    date_str = _normalize_date(payload.get("date"))
    lines = [f"【{date_str} 工作日报】"]
    headline = str(payload.get("headline") or "").strip()
    if headline:
        lines.append(f"总览：{headline}")

    tasks = [t for t in (payload.get("tomorrow_tasks") or []) if isinstance(t, dict)]
    if tasks:
        lines.append("")
        lines.append("一、明日及后续待办")
        for idx, t in enumerate(tasks, 1):
            prio = str(t.get("priority", "P1")).strip().upper()
            meta = " · ".join(x for x in (str(t.get("owner") or "").strip(), str(t.get("due") or "").strip()) if x)
            lines.append(f"{idx:02d}. [{prio}] {str(t.get('title') or '').strip()}" + (f"（{meta}）" if meta else ""))

    progress = [p for p in (payload.get("project_progress") or []) if isinstance(p, dict)]
    if progress:
        lines.append("")
        lines.append("二、分模块项目进度")
        for p in progress:
            st = str(p.get("status") or "").strip()
            lines.append(f"- [{st}] {str(p.get('module') or '').strip()}：{str(p.get('detail') or '').strip()}")

    meetings = [m for m in (payload.get("tomorrow_meetings") or []) if isinstance(m, dict)]
    if meetings:
        lines.append("")
        lines.append("三、明日会议预览")
        for m in meetings:
            call_as = str(m.get("call_as") or "").strip()
            focus = str(m.get("focus") or "").strip()
            lines.append(
                f"- {str(m.get('time') or '').strip()} {str(m.get('title') or '').strip()}"
                + (f"｜称呼：{call_as}" if call_as else "")
                + (f"｜{focus}" if focus else "")
            )

    perf = payload.get("performance") if isinstance(payload.get("performance"), dict) else {}
    highlights = [str(x).strip() for x in (perf.get("highlights") or []) if str(x).strip()]
    mistakes = [m for m in (perf.get("mistakes") or []) if isinstance(m, dict)]
    if highlights or mistakes:
        lines.append("")
        lines.append("四、今日表现与复盘")
        for h in highlights:
            lines.append(f"- {h}")
        for m in mistakes:
            lines.append(f"- 错词：{str(m.get('src') or '').strip()} → {str(m.get('ans') or '').strip()}")

    return "\n".join(lines).strip()


def _sec_head(icon_key: str, title: str, count_text: str) -> str:
    return (
        '<div class="sec-head">'
        f'<h2 class="sec-title"><span class="sec-bar"></span>{SVG_ICONS[icon_key]}<span>{_esc(title)}</span></h2>'
        f'<span class="mono muted">{_esc(count_text)}</span>'
        "</div>"
    )


def render_daily_report_html(
    payload: dict[str, Any],
    *,
    workspace_root: str | Path | None = None,
    output_dir: str | Path | None = None,
    portal_filename: str = DEFAULT_PORTAL_FILENAME,
) -> str:
    """Render a structured daily report JSON payload into a Clean Sheet offline HTML page."""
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
    followups = [f for f in (payload.get("followups") or []) if isinstance(f, dict) and str(f.get("message") or "").strip()]
    meetings = [m for m in (payload.get("tomorrow_meetings") or []) if isinstance(m, dict)]
    outputs = [x for x in (payload.get("outputs") or []) if x]

    linker = _WorkspaceLinker(
        Path(workspace_root) if workspace_root else None,
        Path(output_dir) if output_dir else None,
    )
    portal_href = linker.portal_href(portal_filename)
    plain_text_json = json.dumps(format_daily_plain_text(payload), ensure_ascii=False).replace("</", "<\\/")
    followups_json = json.dumps(
        [
            {
                "recipient": str(f.get("recipient") or "").strip(),
                "message": str(f.get("message") or "").strip(),
            }
            for f in followups
        ],
        ensure_ascii=False,
    ).replace("</", "<\\/")

    icon_svg = _load_icon_svg()
    favicon_b64 = base64.b64encode(icon_svg.encode("utf-8")).decode("ascii")
    inline_logo = icon_svg.replace(
        'width="512" height="512"',
        'class="brand-logo" width="26" height="26" aria-hidden="true"',
    )
    if 'class="brand-logo"' not in inline_logo:
        inline_logo = inline_logo.replace(
            "<svg ",
            '<svg class="brand-logo" width="26" height="26" aria-hidden="true" ',
            1,
        )

    # 1. Numbered Tomorrow Tasks (01 / 02 / 03)
    task_rows = []
    for idx, t in enumerate(tasks, 1):
        prio = str(t.get("priority", "P1")).strip().upper()
        p_cls = "prio-p0" if prio == "P0" else ("prio-p1" if prio == "P1" else "prio-p2")
        meta_parts = [p for p in (_esc(t.get("owner")), _esc(t.get("due"))) if p]
        meta_html = f'<span class="mono muted">{" · ".join(meta_parts)}</span>' if meta_parts else ""
        ref_html = ""
        if t.get("file"):
            ref_html = f'<div class="sub-files">{_render_file_row(linker.resolve(t["file"]))}</div>'
        task_rows.append(
            '<div class="sheet-row task-grid">'
            f'<span class="mono num-idx">{idx:02d}</span>'
            f'<span class="prio {p_cls}">{_esc(prio)}</span>'
            f'<div class="cell-main"><div class="row-title">{linker.linkify_text(t.get("title"))}</div>{ref_html}</div>'
            f'<div class="cell-right">{meta_html}</div>'
            "</div>"
        )
    tasks_section = (
        '<section class="sheet-sec">'
        + _sec_head("check", "明日及后续待办", f"{len(tasks)} 项")
        + "".join(task_rows)
        + "</section>"
        if task_rows
        else ""
    )

    # 1b. Next-day WeChat Follow-ups (one-click copy message only + verifiable sources)
    fu_cards = []
    for idx, fu in enumerate(followups):
        recip = str(fu.get("recipient") or "").strip()
        ch = str(fu.get("channel") or "微信").strip()
        msg = str(fu.get("message") or "").strip()
        srcs = [s for s in (fu.get("sources") or []) if isinstance(s, dict)]
        src_items = []
        for s in srcs:
            s_path = str(s.get("path") or "").strip()
            s_info = linker.resolve(s_path) if s_path else None
            link_html = (
                f'<a class="inline-file" href="{_esc(s_info["href"])}" target="_blank">查看原文</a>'
                if s_info and s_info["href"]
                else ""
            )
            src_items.append(
                '<div class="fu-src-item">'
                f'<div class="fu-src-top"><span class="mono muted">{_esc(s.get("time"))}</span>'
                f'<span class="fu-src-meet">{_esc(s.get("meeting"))}</span>{link_html}</div>'
                + (f'<div class="fu-src-quote">“{_esc(s.get("quote"))}”</div>' if s.get("quote") else "")
                + "</div>"
            )
        src_block = (
            '<div class="fu-sources"><div class="fu-src-hdr">核验依据（不随复制）</div>'
            + "".join(src_items)
            + "</div>"
            if src_items
            else ""
        )
        fu_cards.append(
            '<div class="fu-card">'
            '<div class="fu-head">'
            f'<div class="fu-title"><span class="strong">{_esc(recip)}</span><span class="pill pill-accent">{_esc(ch)}</span></div>'
            f'<button class="copy-btn fu-copy-btn" type="button" data-copy-followup="{idx}">一键复制微信</button>'
            "</div>"
            f'<pre class="fu-msg">{_esc(msg)}</pre>'
            f"{src_block}"
            "</div>"
        )
    followups_section = (
        '<section class="sheet-sec">'
        + _sec_head("send", "次日催办微信（一键复制）", f"{len(fu_cards)} 位")
        + '<div class="fu-list">'
        + "".join(fu_cards)
        + "</div></section>"
        if fu_cards
        else ""
    )

    # 2. Tomorrow Meetings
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
            '<div class="sheet-row meta-grid">'
            f'<span class="mono time-tag">{_esc(m.get("time"))}</span>'
            f'<div class="cell-main"><span class="strong">{_esc(m.get("title"))}</span>'
            + (f' <span class="muted">（{call_as}）</span>' if call_as else "")
            + (f' — <span class="sec-text">{focus}</span>' if focus else "")
            + files_html
            + "</div>"
            "</div>"
        )
    meet_section = (
        '<section class="sheet-sec">'
        + _sec_head("calendar", "明日会议预览", f"{len(meetings)} 场")
        + "".join(meet_rows)
        + "</section>"
        if meet_rows
        else ""
    )

    # 3. Project Progress (supports optional risk/action two-column contrast)
    prog_rows = []
    for p in progress:
        st = str(p.get("status", "")).strip()
        st_l = st.lower()
        is_risk = any(k in st_l for k in ("风险", "阻塞", "延期", "红灯", "risk", "blocked"))
        st_cls = "st-risk" if is_risk else ("st-ok" if any(k in st_l for k in ("闭环", "完成", "正常", "done", "ok")) else "st-info")
        p_files = [linker.resolve(f) for f in (p.get("files") or []) if f]
        files_html = (
            '<div class="sub-files">' + "".join(_render_file_row(fi) for fi in p_files) + "</div>"
            if p_files
            else ""
        )
        action = str(p.get("action") or "").strip()
        if action:
            body_html = (
                '<div class="dual-col">'
                f'<div><span class="dual-lbl">事实与影响</span><div class="sec-text">{linker.linkify_text(p.get("detail"))}</div></div>'
                f'<div><span class="dual-lbl dual-act">处置动作</span><div class="sec-text">{linker.linkify_text(action)}</div></div>'
                "</div>"
            )
        else:
            body_html = f'<span class="sec-text">{linker.linkify_text(p.get("detail"))}</span>'
        prog_rows.append(
            '<div class="sheet-row meta-grid">'
            f'<span><span class="st-badge {st_cls}">{_esc(st or "推进中")}</span></span>'
            f'<div class="cell-main"><span class="strong">{_esc(p.get("module"))}</span>'
            + ("" if action else " — ")
            + body_html
            + files_html
            + "</div>"
            "</div>"
        )
    prog_section = (
        '<section class="sheet-sec">'
        + _sec_head("layers", "分模块项目进度", f"{len(progress)} 项")
        + "".join(prog_rows)
        + "</section>"
        if prog_rows
        else ""
    )

    # 4. Channels
    ch_rows = []
    for c in channels:
        status = str(c.get("status", "ok")).strip().lower()
        ok = status == "ok"
        st_lbl = "已扫描" if ok else "已跳过"
        st_cls = "st-ok" if ok else "st-warn"
        c_items = [linker.linkify_text(x) for x in (c.get("items") or []) if str(x).strip()]
        c_note = linker.linkify_text(c.get("note"))
        detail = "；".join(c_items) if c_items else c_note
        ch_rows.append(
            '<div class="sheet-row ch-grid">'
            f'<span class="strong">{_esc(c.get("name"))}</span>'
            f'<div class="cell-main sec-text">{detail}</div>'
            f'<span class="st-badge {st_cls}">{st_lbl}</span>'
            "</div>"
        )
    ch_section = (
        '<section class="sheet-sec">'
        + _sec_head("radio", "四通道动态", f"{len(channels)} 通道")
        + "".join(ch_rows)
        + "</section>"
        if ch_rows
        else ""
    )

    # 5. Performance & Mistakes
    hl_html = (
        '<ul class="bullet-list">'
        + "".join(f"<li>{linker.linkify_text(h)}</li>" for h in highlights)
        + "</ul>"
        if highlights
        else ""
    )
    mk_rows = []
    for m in mistakes:
        direction = str(m.get("dir", "")).strip().lower()
        dir_label = "中→英" if direction == "zh2en" else "英→中"
        src = _esc(m.get("src"))
        ans = _esc(m.get("ans"))
        bad = _esc(m.get("bad"))
        note = linker.linkify_text(m.get("note"))
        mk_rows.append(
            '<div class="sheet-row meta-grid">'
            f'<span><span class="pill pill-accent">{dir_label}</span></span>'
            f'<div class="cell-main"><span class="strong">{src}</span>'
            + (f' <span class="bad-txt">[误: {bad}]</span>' if bad else "")
            + (f' → <span class="ok-txt">{ans}</span>' if ans else "")
            + (f'<div class="note-txt">{note}</div>' if note else "")
            + "</div>"
            "</div>"
        )
    perf_section = (
        '<section class="sheet-sec">'
        + _sec_head("spark", "今日表现与会议复盘", f"{len(highlights)} 亮点 · {len(mistakes)} 错词")
        + hl_html
        + "".join(mk_rows)
        + "</section>"
        if (hl_html or mk_rows)
        else ""
    )

    # 6. Outputs
    out_rows = [_render_file_row(linker.resolve(o)) for o in outputs]
    out_section = (
        '<section class="sheet-sec">'
        + _sec_head("file", "今日产出与留档", f"{len(out_rows)} 份")
        + "".join(out_rows)
        + "</section>"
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
    --bg-app: #F7F7F5;
    --bg-sheet: #FFFFFF;
    --bg-subtle: #F2F3F0;
    --border: #E5E7EB;
    --text-primary: #161B26;
    --text-secondary: #475467;
    --text-muted: #717D91;
    --accent: #3D6CE0;
    --accent-soft: #EEF3FE;
    --accent-text: #2B54BF;
    --ok-bg: #ECFDF3; --ok-fg: #15803D; --ok-bd: #C6F0D5;
    --warn-bg: #FFF7ED; --warn-fg: #C25E24; --warn-bd: #FBD9B8;
    --err-bg: #FEF2F2; --err-fg: #C82829; --err-bd: #FACACA;
    --shadow-card: 0 1px 2px rgba(16, 24, 40, 0.04);
    --shadow-float: 0 10px 28px rgba(16, 24, 40, 0.14);
  }}
  [data-theme="dark"] {{
    color-scheme: dark;
    --bg-app: #101319;
    --bg-sheet: #161B24;
    --bg-subtle: #202633;
    --border: #283040;
    --text-primary: #F2F4F8;
    --text-secondary: #A6B2C6;
    --text-muted: #76849C;
    --accent: #5B8DEF;
    --accent-soft: rgba(91, 141, 239, 0.16);
    --accent-text: #94B8FA;
    --ok-bg: rgba(34, 197, 94, 0.14); --ok-fg: #4ADE80; --ok-bd: rgba(74, 222, 128, 0.28);
    --warn-bg: rgba(245, 147, 91, 0.15); --warn-fg: #FDBA8C; --warn-bd: rgba(245, 147, 91, 0.30);
    --err-bg: rgba(239, 68, 68, 0.14); --err-fg: #F87171; --err-bd: rgba(248, 113, 113, 0.28);
    --shadow-card: 0 1px 2px rgba(0, 0, 0, 0.30);
    --shadow-float: 0 12px 30px rgba(0, 0, 0, 0.48);
  }}
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0; padding: 0;
    background: var(--bg-app); color: var(--text-primary);
    font-family: var(--font-sans); font-size: 13px; line-height: 1.55;
    font-variant-numeric: tabular-nums; -webkit-font-smoothing: antialiased;
  }}
  .mono {{ font-family: var(--font-mono); font-size: 11.5px; }}
  .muted {{ color: var(--text-muted); }}
  .strong {{ font-weight: 600; color: var(--text-primary); }}
  .sec-text {{ color: var(--text-secondary); }}
  .wrap {{ max-width: 960px; margin: 0 auto; padding: 20px 20px 44px; }}
  .sheet {{
    background: var(--bg-sheet); border: 1px solid var(--border);
    border-radius: 12px; padding: 24px 30px; box-shadow: var(--shadow-card);
  }}
  .sheet-head {{
    display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; flex-wrap: wrap;
    padding-bottom: 16px; border-bottom: 1px solid var(--border);
  }}
  .brand {{ display: flex; align-items: flex-start; gap: 11px; min-width: 0; flex: 1; }}
  .brand-logo {{ width: 26px; height: 26px; flex: 0 0 26px; display: block; margin-top: 2px; }}
  .kicker {{ display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }}
  h1 {{ margin: 0; font-size: 20px; font-weight: 700; line-height: 1.25; }}
  .headline {{ margin: 6px 0 0; font-size: 13px; color: var(--text-secondary); }}
  .top-actions {{ display: inline-flex; align-items: center; gap: 8px; flex-shrink: 0; flex-wrap: wrap; }}
  .btn {{
    display: inline-flex; align-items: center; gap: 5px; text-decoration: none;
    height: 30px; padding: 0 11px; border-radius: 8px; border: 1px solid var(--border);
    background: var(--bg-sheet); color: var(--text-secondary); font-size: 12px; font-weight: 500;
    cursor: pointer; font-family: inherit; white-space: nowrap;
  }}
  .btn:hover {{ border-color: var(--accent); color: var(--accent-text); }}
  .btn-primary {{ background: var(--accent); border-color: var(--accent); color: #FFFFFF; }}
  .btn-primary:hover {{ opacity: 0.92; color: #FFFFFF; }}

  .sheet-sec {{ padding: 17px 0; border-bottom: 1px solid var(--border); }}
  .sheet-sec:last-child {{ border-bottom: 0; padding-bottom: 0; }}
  .sec-head {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 10px; }}
  .sec-title {{
    margin: 0; font-size: 14px; font-weight: 700; color: var(--text-primary);
    display: inline-flex; align-items: center; gap: 8px;
  }}
  .sec-bar {{ width: 3px; height: 14px; border-radius: 2px; background: var(--accent); flex-shrink: 0; }}
  .sec-ico {{ width: 15px; height: 15px; color: var(--text-muted); flex-shrink: 0; }}

  .sheet-row {{ padding: 8px 0; border-top: 1px solid var(--border); }}
  .sheet-row:first-of-type {{ border-top: 0; padding-top: 2px; }}
  .task-grid {{ display: grid; grid-template-columns: 24px 40px minmax(0, 1fr) auto; gap: 10px; align-items: baseline; }}
  .meta-grid {{ display: grid; grid-template-columns: 84px minmax(0, 1fr); gap: 12px; align-items: baseline; }}
  .ch-grid {{ display: grid; grid-template-columns: 76px minmax(0, 1fr) auto; gap: 12px; align-items: baseline; }}
  .num-idx {{ color: var(--text-muted); font-weight: 600; }}
  .cell-main {{ min-width: 0; }}
  .cell-right {{ text-align: right; white-space: nowrap; }}
  .row-title {{ color: var(--text-primary); font-weight: 500; }}
  .time-tag {{ color: var(--accent-text); font-weight: 600; }}

  .dual-col {{
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin-top: 6px;
    padding: 8px 10px; border-radius: 8px; background: var(--bg-subtle);
  }}
  .dual-lbl {{ display: block; font-size: 11px; font-weight: 600; color: var(--text-muted); margin-bottom: 2px; }}
  .dual-act {{ color: var(--accent-text); }}

  .prio, .pill, .st-badge {{
    display: inline-flex; align-items: center; padding: 1px 6px; border-radius: 5px;
    font-size: 11px; font-weight: 600; white-space: nowrap;
  }}
  .prio {{ font-family: var(--font-mono); }}
  .prio-p0, .st-risk {{ background: var(--err-bg); color: var(--err-fg); border: 1px solid var(--err-bd); }}
  .prio-p1, .st-warn {{ background: var(--warn-bg); color: var(--warn-fg); border: 1px solid var(--warn-bd); }}
  .prio-p2, .st-info, .pill-accent {{ background: var(--accent-soft); color: var(--accent-text); }}
  .st-ok {{ background: var(--ok-bg); color: var(--ok-fg); border: 1px solid var(--ok-bd); }}

  .bullet-list {{ margin: 0 0 10px; padding-left: 18px; display: flex; flex-direction: column; gap: 4px; }}
  .bad-txt {{ color: var(--err-fg); font-size: 12px; }}
  .ok-txt {{ color: var(--ok-fg); font-weight: 500; }}
  .note-txt {{ color: var(--text-muted); font-size: 12px; margin-top: 2px; }}

  .sub-files {{ margin-top: 6px; }}
  .file-row {{
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 6px 0; border-top: 1px solid var(--border);
  }}
  .file-row:first-of-type {{ border-top: 0; }}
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
    padding: 1px 6px; border-radius: 5px; background: var(--bg-subtle); color: var(--text-muted); flex-shrink: 0;
  }}
  .ext-HTML, .ext-DOCX {{ background: var(--accent-soft); color: var(--accent-text); }}
  .ext-XLSX {{ background: var(--ok-bg); color: var(--ok-fg); }}
  .ext-PDF {{ background: var(--err-bg); color: var(--err-fg); }}
  .ext-PPTX {{ background: var(--warn-bg); color: var(--warn-fg); }}
  .actions {{ display: inline-flex; align-items: center; gap: 6px; flex-shrink: 0; }}
  .copy-btn {{
    display: inline-flex; align-items: center; text-decoration: none;
    border: 1px solid var(--border); background: var(--bg-sheet); color: var(--text-secondary);
    border-radius: 6px; padding: 2px 8px; font-size: 11.5px; font-family: inherit; cursor: pointer;
  }}
  .copy-btn:hover {{ border-color: var(--accent); color: var(--accent-text); }}
  .teamsub-btn {{ border-color: var(--accent); background: var(--accent-soft); color: var(--accent-text); font-weight: 600; }}
  .teamsub-btn:hover {{ background: var(--accent); color: #FFFFFF; }}

  .fu-list {{ display: flex; flex-direction: column; gap: 12px; }}
  .fu-card {{ border: 1px solid var(--border); border-radius: 10px; overflow: hidden; background: var(--bg-sheet); }}
  .fu-head {{
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 9px 13px; border-bottom: 1px solid var(--border); background: var(--bg-subtle);
  }}
  .fu-title {{ display: inline-flex; align-items: center; gap: 8px; }}
  .fu-copy-btn {{ border-color: var(--accent); background: var(--accent-soft); color: var(--accent-text); font-weight: 600; }}
  .fu-copy-btn:hover {{ background: var(--accent); color: #FFFFFF; }}
  .fu-msg {{
    margin: 0; padding: 12px 14px; font-family: var(--font-sans); font-size: 13px; line-height: 1.65;
    color: var(--text-primary); white-space: pre-wrap; word-break: break-word;
  }}
  .fu-sources {{
    padding: 9px 14px 11px; border-top: 1px dashed var(--border); background: var(--bg-subtle);
    display: flex; flex-direction: column; gap: 6px;
  }}
  .fu-src-hdr {{ font-size: 11px; font-weight: 600; color: var(--text-muted); }}
  .fu-src-item {{ display: flex; flex-direction: column; gap: 2px; }}
  .fu-src-top {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .fu-src-meet {{ font-size: 12px; font-weight: 500; color: var(--text-secondary); }}
  .fu-src-quote {{ font-size: 12px; color: var(--text-muted); padding-left: 8px; border-left: 2px solid var(--border); }}

  .toast {{
    position: fixed; right: 20px; bottom: 20px; z-index: 60;
    background: var(--text-primary); color: var(--bg-sheet);
    padding: 8px 14px; border-radius: 8px; font-size: 12px; font-weight: 500;
    box-shadow: var(--shadow-float); opacity: 0; transform: translateY(6px);
    pointer-events: none; transition: opacity 0.16s ease, transform 0.16s ease;
  }}
  .toast.show {{ opacity: 1; transform: translateY(0); }}

  @media (max-width: 720px) {{
    .sheet {{ padding: 18px 16px; }}
    .task-grid, .meta-grid, .ch-grid, .dual-col {{ grid-template-columns: 1fr; gap: 4px; }}
    .cell-right {{ text-align: left; }}
  }}
</style>
</head>
<body>
<div class="wrap">
  <article class="sheet">
    <header class="sheet-head">
      <div class="brand">
        {inline_logo}
        <div>
          <div class="kicker"><span class="pill pill-accent">工作日报</span><span class="mono muted">{_esc(date_str)}</span></div>
          <h1>{_esc(date_str)} 工作日报</h1>
          {f'<p class="headline">{linker.linkify_text(headline)}</p>' if headline else ''}
        </div>
      </div>
      <div class="top-actions">
        <button class="btn btn-primary" id="copyPlainBtn" type="button">复制纯文本</button>
        <a class="btn" href="{_esc(portal_href)}">← 返回工作导航台</a>
        <button class="btn" id="themeBtn" type="button">暗色</button>
      </div>
    </header>

    {tasks_section}
    {followups_section}
    {meet_section}
    {prog_section}
    {ch_section}
    {perf_section}
    {out_section}
  </article>
</div>
<div class="toast" id="toast"></div>
<script>
  const PLAIN_TEXT = {plain_text_json};
  const FOLLOWUP_MSGS = {followups_json};
  const toastEl = document.getElementById("toast");
  function showToast(msg) {{
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => toastEl.classList.remove("show"), 1800);
  }}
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
  document.getElementById("copyPlainBtn").addEventListener("click", async () => {{
    try {{ await navigator.clipboard.writeText(PLAIN_TEXT); }} catch {{}}
    showToast(`已复制日报纯文本（${{PLAIN_TEXT.length}} 字）`);
  }});
  document.addEventListener("click", async e => {{
    const fuBtn = e.target.closest("button[data-copy-followup]");
    if (fuBtn) {{
      const item = FOLLOWUP_MSGS[Number(fuBtn.dataset.copyFollowup)];
      if (!item) return;
      try {{ await navigator.clipboard.writeText(item.message); }} catch {{}}
      showToast(`已复制发给 ${{item.recipient || "对方"}} 的微信`);
      return;
    }}
    const copyBtn = e.target.closest("button.copy-btn[data-path]");
    if (!copyBtn) return;
    try {{ await navigator.clipboard.writeText(copyBtn.dataset.path); }} catch {{}}
    showToast("已复制文件路径");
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
        out_dir = ws_root / "日报"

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

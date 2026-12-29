"""Structured weekly work report renderer for Helm (pure Python stdlib).

Uses Helm's Clean Sheet (Linear-inspired) layout enhanced with 4 restrained
high-signal engineering report patterns:
1. 3px accent-bar action titles with monochrome linear SVG icons
2. Critical Path Milestone Strip highlighting the nearest hard gate
3. Risk two-column contrast (Fact & Impact vs Mitigation Action)
4. Numbered action checklist (01 / 02 / 03) + one-click plain-text copy
"""

from __future__ import annotations

import base64
import datetime as dt
import html
import json
from pathlib import Path
import re
from typing import Any

from helm.config import load_config
from helm.daily_report import _WorkspaceLinker, _render_file_row
from helm.portal import DEFAULT_PORTAL_FILENAME, _load_icon_svg

WEEK_RE = re.compile(r"^(20\d\d)-W(0[1-9]|[1-4]\d|5[0-3])$", re.IGNORECASE)

SVG_ICONS = {
    "flag": '<svg class="sec-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" x2="4" y1="22" y2="15"/></svg>',
    "check": '<svg class="sec-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>',
    "calendar": '<svg class="sec-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/></svg>',
    "alert": '<svg class="sec-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/></svg>',
    "spark": '<svg class="sec-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v18"/><path d="M3 12h18"/><path d="m6 6 12 12"/><path d="m18 6-12 12"/></svg>',
    "file": '<svg class="sec-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/></svg>',
}


def _esc(val: Any) -> str:
    return html.escape(str(val or "").strip())


def _normalize_week(raw: Any) -> str:
    text = str(raw or "").strip().upper()
    if not text:
        iso = dt.date.today().isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    if not WEEK_RE.match(text):
        raise ValueError(f"Invalid week identifier '{text}', expected YYYY-Wxx (e.g. 2027-W01)")
    return text


def format_weekly_plain_text(payload: dict[str, Any]) -> str:
    """Format a structured weekly report payload as concise plain text for chat/email."""
    week_str = _normalize_week(payload.get("week"))
    period = str(payload.get("period") or "").strip()
    title = str(payload.get("title") or f"{week_str} 工作周报").strip()
    lines = [f"【{title}】" + (f" ({period})" if period else "")]
    headline = str(payload.get("headline") or "").strip()
    if headline:
        lines.append(f"总览：{headline}")

    redlines = [r for r in (payload.get("redlines") or []) if isinstance(r, dict)]
    if redlines:
        lines.append("")
        lines.append("一、下周门点与硬红线")
        for r in redlines:
            days = str(r.get("days") or "").strip()
            lvl = str(r.get("level") or "P1").strip().upper()
            lines.append(
                f"- {str(r.get('date') or '').strip()}"
                + (f"（{days}）" if days else "")
                + f" [{lvl}] {str(r.get('code') or '').strip()} {str(r.get('name') or '').strip()}：{str(r.get('note') or '').strip()}"
            )

    actions = [a for a in (payload.get("next_week_plan") or []) if isinstance(a, dict)]
    if actions:
        lines.append("")
        lines.append("二、下周核心动作")
        for idx, a in enumerate(actions, 1):
            prio = str(a.get("priority") or "P1").strip().upper()
            meta = " · ".join(x for x in (str(a.get("day") or "").strip(), str(a.get("owner") or "").strip()) if x)
            lines.append(f"{idx:02d}. [{prio}] {str(a.get('title') or '').strip()}" + (f"（{meta}）" if meta else ""))

    meetings = [m for m in (payload.get("next_week_meetings") or []) if isinstance(m, dict)]
    if meetings:
        lines.append("")
        lines.append("三、下周会议预告")
        for m in meetings:
            call_as = str(m.get("call_as") or "").strip()
            focus = str(m.get("focus") or "").strip()
            lines.append(
                f"- {str(m.get('time') or '').strip()} {str(m.get('title') or '').strip()}"
                + (f"｜称呼：{call_as}" if call_as else "")
                + (f"｜{focus}" if focus else "")
            )

    risks = [r for r in (payload.get("risks") or []) if isinstance(r, dict)]
    if risks:
        lines.append("")
        lines.append("四、红灯风险与处置动作")
        for r in risks:
            lines.append(
                f"- [{str(r.get('status') or '关注风险').strip()}] {str(r.get('module') or '').strip()}："
                f"影响={str(r.get('impact') or '').strip()}｜处置={str(r.get('action') or '').strip()}"
                + (f"（{str(r.get('owner') or '').strip()} {str(r.get('due') or '').strip()}）" if r.get("owner") or r.get("due") else "")
            )

    progress = [p for p in (payload.get("progress") or []) if isinstance(p, dict)]
    if progress:
        lines.append("")
        lines.append("五、本周模块进展")
        for p in progress:
            lines.append(f"- [{str(p.get('status') or '').strip()}] {str(p.get('module') or '').strip()}：{str(p.get('detail') or '').strip()}")

    perf = payload.get("performance") if isinstance(payload.get("performance"), dict) else {}
    highlights = [str(x).strip() for x in (perf.get("highlights") or []) if str(x).strip()]
    mistakes = [m for m in (perf.get("mistakes") or []) if isinstance(m, dict)]
    if highlights or mistakes:
        lines.append("")
        lines.append("六、本周表现与高频错词")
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


def render_weekly_report_html(
    payload: dict[str, Any],
    *,
    workspace_root: str | Path | None = None,
    output_dir: str | Path | None = None,
    portal_filename: str = DEFAULT_PORTAL_FILENAME,
) -> str:
    """Render a structured weekly report JSON payload into a Clean Sheet offline HTML page."""
    if not isinstance(payload, dict):
        raise ValueError("Weekly report payload must be a JSON object")

    week_str = _normalize_week(payload.get("week"))
    period = str(payload.get("period") or "").strip()
    title = str(payload.get("title") or f"{week_str} 工作周报").strip()
    headline = str(payload.get("headline") or "").strip()
    redlines = [r for r in (payload.get("redlines") or []) if isinstance(r, dict)]
    actions = [a for a in (payload.get("next_week_plan") or []) if isinstance(a, dict)]
    meetings = [m for m in (payload.get("next_week_meetings") or []) if isinstance(m, dict)]
    risks = [r for r in (payload.get("risks") or []) if isinstance(r, dict)]
    progress = [p for p in (payload.get("progress") or []) if isinstance(p, dict)]
    perf = payload.get("performance") if isinstance(payload.get("performance"), dict) else {}
    highlights = [str(x).strip() for x in (perf.get("highlights") or []) if str(x).strip()]
    mistakes = [m for m in (perf.get("mistakes") or []) if isinstance(m, dict)]
    outputs = [x for x in (payload.get("outputs") or []) if x]
    section_titles = payload.get("section_titles") if isinstance(payload.get("section_titles"), dict) else {}

    linker = _WorkspaceLinker(
        Path(workspace_root) if workspace_root else None,
        Path(output_dir) if output_dir else None,
    )
    portal_href = linker.portal_href(portal_filename)
    plain_text_json = json.dumps(format_weekly_plain_text(payload), ensure_ascii=False).replace("</", "<\\/")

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

    # 1. Critical Path Milestone Strip + Redline Rows
    cp_nodes = []
    for idx, r in enumerate(redlines):
        is_hot = bool(r.get("highlight")) or idx == 0
        lvl = str(r.get("level") or "P1").strip().upper()
        cp_nodes.append(
            f'<div class="cp-node{" cp-hot" if is_hot else ""}">'
            f'<div class="cp-top"><span class="mono cp-date">{_esc(r.get("date"))}</span>'
            + (f'<span class="cp-days mono">{_esc(r.get("days"))}</span>' if r.get("days") else "")
            + "</div>"
            f'<div class="cp-code">{_esc(r.get("code") or r.get("name"))}</div>'
            f'<div class="cp-sub">{_esc(r.get("short") or r.get("name"))}</div>'
            + (f'<span class="cp-lvl mono">{_esc(lvl)}</span>' if lvl else "")
            + "</div>"
        )
    cp_strip_html = (
        '<div class="cp-strip">' + '<span class="cp-arrow" aria-hidden="true">→</span>'.join(cp_nodes) + "</div>"
        if cp_nodes
        else ""
    )
    redline_rows = []
    for r in redlines:
        lvl = str(r.get("level") or "P1").strip().upper()
        lvl_cls = "prio-p0" if lvl == "P0" else ("prio-p1" if lvl == "P1" else "prio-p2")
        redline_rows.append(
            '<div class="sheet-row red-grid">'
            f'<span class="mono strong">{_esc(r.get("date"))}</span>'
            f'<div class="cell-main"><span class="strong">{_esc(r.get("name"))}</span>'
            + (f' <span class="muted">· {linker.linkify_text(r.get("note"))}</span>' if r.get("note") else "")
            + "</div>"
            f'<span class="prio {lvl_cls}">{_esc(r.get("days") or lvl)}</span>'
            "</div>"
        )
    redlines_section = (
        '<section class="sheet-sec">'
        + _sec_head("flag", str(section_titles.get("redlines") or "下周门点与关键路径"), f"{len(redlines)} 节点")
        + cp_strip_html
        + "".join(redline_rows)
        + "</section>"
        if redlines
        else ""
    )

    # 2. Numbered Action Checklist (01 / 02 / 03)
    action_rows = []
    for idx, a in enumerate(actions, 1):
        prio = str(a.get("priority") or "P1").strip().upper()
        p_cls = "prio-p0" if prio == "P0" else ("prio-p1" if prio == "P1" else "prio-p2")
        meta = " · ".join(x for x in (_esc(a.get("day")), _esc(a.get("owner"))) if x)
        deliverable = linker.linkify_text(a.get("deliverable"))
        action_rows.append(
            '<div class="sheet-row task-grid">'
            f'<span class="mono num-idx">{idx:02d}</span>'
            f'<span class="prio {p_cls}">{_esc(prio)}</span>'
            f'<div class="cell-main"><div class="row-title">{linker.linkify_text(a.get("title"))}</div>'
            + (f'<div class="note-txt">验收：{deliverable}</div>' if deliverable else "")
            + "</div>"
            f'<div class="cell-right"><span class="mono muted">{meta}</span></div>'
            "</div>"
        )
    actions_section = (
        '<section class="sheet-sec">'
        + _sec_head("check", str(section_titles.get("actions") or "下周核心动作清单"), f"{len(actions)} 项")
        + "".join(action_rows)
        + "</section>"
        if actions
        else ""
    )

    # 3. Next Week Meetings
    meet_rows = []
    for m in meetings:
        call_as = _esc(m.get("call_as"))
        focus = linker.linkify_text(m.get("focus"))
        meet_rows.append(
            '<div class="sheet-row meta-grid">'
            f'<span class="mono time-tag">{_esc(m.get("time"))}</span>'
            f'<div class="cell-main"><span class="strong">{_esc(m.get("title"))}</span>'
            + (f' <span class="muted">（{call_as}）</span>' if call_as else "")
            + (f' — <span class="sec-text">{focus}</span>' if focus else "")
            + "</div>"
            "</div>"
        )
    meet_section = (
        '<section class="sheet-sec">'
        + _sec_head("calendar", str(section_titles.get("meetings") or "下周会议预告"), f"{len(meetings)} 场")
        + "".join(meet_rows)
        + "</section>"
        if meetings
        else ""
    )

    # 4. Red-Light Risks (Fact & Impact vs Mitigation Action) + Progress
    risk_cards = []
    for r in risks:
        st = str(r.get("status") or "关注风险").strip()
        st_cls = "st-risk" if any(k in st for k in ("红", "风险", "阻塞", "延期")) else "st-warn"
        owner_due = " · ".join(x for x in (_esc(r.get("owner")), _esc(r.get("due"))) if x)
        risk_cards.append(
            '<div class="risk-row">'
            '<div class="risk-head">'
            f'<span class="strong">{_esc(r.get("module"))}</span>'
            f'<span class="risk-meta"><span class="st-badge {st_cls}">{_esc(st)}</span>'
            + (f'<span class="mono muted">{owner_due}</span>' if owner_due else "")
            + "</span></div>"
            '<div class="dual-col">'
            f'<div><span class="dual-lbl">事实与影响</span><div class="sec-text">{linker.linkify_text(r.get("impact"))}</div></div>'
            f'<div><span class="dual-lbl dual-act">处置动作</span><div class="sec-text">{linker.linkify_text(r.get("action"))}</div></div>'
            "</div>"
            "</div>"
        )
    prog_rows = []
    for p in progress:
        st = str(p.get("status") or "正常推进").strip()
        st_cls = "st-ok" if any(k in st for k in ("完成", "闭环", "正常")) else ("st-risk" if "风险" in st else "st-info")
        prog_rows.append(
            '<div class="sheet-row meta-grid">'
            f'<span><span class="st-badge {st_cls}">{_esc(st)}</span></span>'
            f'<div class="cell-main"><span class="strong">{_esc(p.get("module"))}</span> — <span class="sec-text">{linker.linkify_text(p.get("detail"))}</span></div>'
            "</div>"
        )
    risks_section = (
        '<section class="sheet-sec">'
        + _sec_head("alert", str(section_titles.get("risks") or "本周进展与红灯处置"), f"{len(risks)} 风险 · {len(progress)} 进展")
        + "".join(risk_cards)
        + "".join(prog_rows)
        + "</section>"
        if (risk_cards or prog_rows)
        else ""
    )

    # 5. Performance & High-Frequency Mistakes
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
        mk_rows.append(
            '<div class="sheet-row meta-grid">'
            f'<span><span class="pill pill-accent">{dir_label}</span></span>'
            f'<div class="cell-main"><span class="strong">{_esc(m.get("src"))}</span>'
            + (f' <span class="bad-txt">[误: {_esc(m.get("bad"))}]</span>' if m.get("bad") else "")
            + (f' → <span class="ok-txt">{_esc(m.get("ans"))}</span>' if m.get("ans") else "")
            + (f'<div class="note-txt">{linker.linkify_text(m.get("note"))}</div>' if m.get("note") else "")
            + "</div>"
            "</div>"
        )
    perf_section = (
        '<section class="sheet-sec">'
        + _sec_head("spark", str(section_titles.get("performance") or "本周表现与高频错词"), f"{len(highlights)} 亮点 · {len(mistakes)} 错词")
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
        + _sec_head("file", "本周核心产出与留档", f"{len(out_rows)} 份")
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
<title>{_esc(title)} · Helm</title>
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
  .sec-head {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 11px; }}
  .sec-title {{
    margin: 0; font-size: 14px; font-weight: 700; color: var(--text-primary);
    display: inline-flex; align-items: center; gap: 8px;
  }}
  .sec-bar {{ width: 3px; height: 14px; border-radius: 2px; background: var(--accent); flex-shrink: 0; }}
  .sec-ico {{ width: 15px; height: 15px; color: var(--text-muted); flex-shrink: 0; }}

  /* Critical Path Strip */
  .cp-strip {{
    display: flex; align-items: stretch; gap: 8px; margin-bottom: 12px; flex-wrap: wrap;
  }}
  .cp-node {{
    flex: 1 1 150px; min-width: 0; padding: 9px 11px; border-radius: 9px;
    background: var(--bg-subtle); border: 1px solid var(--border);
    display: flex; flex-direction: column; gap: 3px; position: relative;
  }}
  .cp-node.cp-hot {{
    border-color: var(--accent); background: var(--accent-soft);
  }}
  .cp-top {{ display: flex; align-items: center; justify-content: space-between; gap: 6px; }}
  .cp-date {{ color: var(--text-muted); font-weight: 600; }}
  .cp-days {{ color: var(--accent-text); font-weight: 700; }}
  .cp-code {{ font-size: 13px; font-weight: 700; color: var(--text-primary); }}
  .cp-sub {{ font-size: 11.5px; color: var(--text-secondary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  .cp-lvl {{ font-size: 10.5px; color: var(--text-muted); margin-top: 2px; }}
  .cp-arrow {{ align-self: center; color: var(--text-muted); font-weight: 600; flex-shrink: 0; }}

  .sheet-row {{ padding: 8px 0; border-top: 1px solid var(--border); }}
  .sheet-row:first-of-type {{ border-top: 0; padding-top: 2px; }}
  .red-grid {{ display: grid; grid-template-columns: 88px minmax(0, 1fr) auto; gap: 12px; align-items: baseline; }}
  .task-grid {{ display: grid; grid-template-columns: 24px 40px minmax(0, 1fr) auto; gap: 10px; align-items: baseline; }}
  .meta-grid {{ display: grid; grid-template-columns: 98px minmax(0, 1fr); gap: 12px; align-items: baseline; }}
  .num-idx {{ color: var(--text-muted); font-weight: 600; }}
  .cell-main {{ min-width: 0; }}
  .cell-right {{ text-align: right; white-space: nowrap; }}
  .row-title {{ color: var(--text-primary); font-weight: 500; }}
  .time-tag {{ color: var(--accent-text); font-weight: 600; }}

  .risk-row {{ padding: 10px 0; border-top: 1px solid var(--border); }}
  .risk-row:first-of-type {{ border-top: 0; padding-top: 2px; }}
  .risk-head {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 6px; }}
  .risk-meta {{ display: inline-flex; align-items: center; gap: 8px; }}
  .dual-col {{
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px;
    padding: 9px 11px; border-radius: 8px; background: var(--bg-subtle);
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
    .red-grid, .task-grid, .meta-grid, .dual-col {{ grid-template-columns: 1fr; gap: 4px; }}
    .cell-right {{ text-align: left; }}
    .cp-arrow {{ display: none; }}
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
          <div class="kicker"><span class="pill pill-accent">工作周报</span><span class="mono muted">{_esc(week_str)}{f' · {_esc(period)}' if period else ''}</span></div>
          <h1>{_esc(title)}</h1>
          {f'<p class="headline">{linker.linkify_text(headline)}</p>' if headline else ''}
        </div>
      </div>
      <div class="top-actions">
        <button class="btn btn-primary" id="copyPlainBtn" type="button">复制纯文本</button>
        <a class="btn" href="{_esc(portal_href)}">← 返回工作导航台</a>
        <button class="btn" id="themeBtn" type="button">暗色</button>
      </div>
    </header>

    {redlines_section}
    {actions_section}
    {meet_section}
    {risks_section}
    {perf_section}
    {out_section}
  </article>
</div>
<div class="toast" id="toast"></div>
<script>
  const PLAIN_TEXT = {plain_text_json};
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
    showToast(`已复制周报纯文本（${{PLAIN_TEXT.length}} 字）`);
  }});
  document.addEventListener("click", async e => {{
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


def build_weekly_report(
    payload: dict[str, Any],
    output_dir: str | Path | None = None,
    *,
    config_path: str | Path | None = None,
    workspace_root: str | Path | None = None,
) -> dict[str, Any]:
    """Write <week>_工作周报.html and <week>_工作周报.json from a structured payload."""
    week_str = _normalize_week(payload.get("week"))
    normalized = dict(payload)
    normalized["week"] = week_str

    cfg = load_config(config_path)
    ws_root_str = str(workspace_root or cfg.get("workspace", {}).get("root") or "").strip()
    ws_root = Path(ws_root_str).expanduser().resolve() if ws_root_str else None
    portal_filename = str(cfg.get("portal", {}).get("filename") or DEFAULT_PORTAL_FILENAME).strip() or DEFAULT_PORTAL_FILENAME

    if output_dir:
        out_dir = Path(output_dir).expanduser().resolve()
    else:
        if not ws_root:
            raise ValueError("Workspace root is not configured. Pass output_dir or configure workspace.root.")
        out_dir = ws_root / "周报"

    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / f"{week_str}_工作周报.html"
    json_path = out_dir / f"{week_str}_工作周报.json"

    html_doc = render_weekly_report_html(
        normalized,
        workspace_root=ws_root,
        output_dir=out_dir,
        portal_filename=portal_filename,
    )
    html_path.write_text(html_doc, encoding="utf-8")
    json_path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "week": week_str,
        "html": str(html_path),
        "json": str(json_path),
        "output_dir": str(out_dir),
    }

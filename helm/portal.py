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
import xml.etree.ElementTree as ET
import zipfile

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
                    "rel": match["rel"],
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
                "rel": it["rel"],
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


def _extract_docx_text(fpath: Path) -> str:
    """Extract DOCX body paragraphs and tables in original document order (pure stdlib)."""
    with zipfile.ZipFile(fpath, "r") as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    body = root.find(f"{w_ns}body")
    if body is None:
        return ""

    def para_text(p_el: ET.Element) -> str:
        parts: list[str] = []
        for node in p_el.iter():
            if node.tag == f"{w_ns}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{w_ns}tab":
                parts.append("\t")
            elif node.tag in (f"{w_ns}br", f"{w_ns}cr"):
                parts.append("\n")
        return "".join(parts).strip()

    blocks: list[str] = []
    for child in body:
        if child.tag == f"{w_ns}p":
            txt = para_text(child)
            if txt:
                blocks.append(txt)
        elif child.tag == f"{w_ns}tbl":
            tbl_lines: list[str] = []
            for tr in child.findall(f".//{w_ns}tr"):
                cells = []
                for tc in tr.findall(f"{w_ns}tc"):
                    cell_paras = [para_text(p) for p in tc.findall(f"{w_ns}p")]
                    cells.append(" / ".join(x for x in cell_paras if x))
                if any(cells):
                    tbl_lines.append(" | ".join(cells))
            if tbl_lines:
                blocks.append("\n".join(tbl_lines))
    return "\n\n".join(blocks)


def _extract_preview_text(fpath: Path, ext: str, max_chars: int = 120000) -> str:
    """Extract clean readable text for in-app preview (DOCX / MD / TXT / JSON / CSV)."""
    try:
        if ext == "DOCX":
            content = _extract_docx_text(fpath)
        elif ext in {"MD", "TXT", "JSON", "CSV"}:
            if fpath.stat().st_size > 500_000:
                with fpath.open("r", encoding="utf-8", errors="replace") as fh:
                    content = fh.read(max_chars) + "\n\n...(文件较大，已截断，请点击「外部程序打开」查看完整内容)"
                return content
            content = fpath.read_text(encoding="utf-8-sig", errors="replace")
        else:
            return ""
    except Exception:
        return ""
    if len(content) > max_chars:
        return content[:max_chars] + "\n\n...(内容较长，已截断，请点击「外部程序打开」查看完整内容)"
    return content


def _collect_previews(items: list[dict[str, Any]]) -> dict[str, str]:
    previews: dict[str, str] = {}
    for it in items:
        ext = str(it.get("ext") or "").upper()
        if ext not in {"DOCX", "MD", "TXT", "JSON", "CSV"}:
            continue
        text = _extract_preview_text(Path(it["abs"]), ext)
        if text:
            previews[it["rel"]] = text
    return previews


def _ordered_categories(
    items: list[dict[str, Any]],
    pinned: list[dict[str, str]],
    root: Path | None = None,
    *,
    hide_daily: bool = False,
    hide_weekly: bool = False,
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
    if hide_weekly:
        cats_set = {c for c in cats_set if c.lower() not in {"周报", "weekly"}}

    cats = sorted(cats_set)
    canonical = ["会议转录", "Transcripts", "会议纪要", "Minutes", "学习材料", "Study"]
    preferred: list[str] = [c for c in canonical if c in cats]
    for p in pinned:
        c = p.get("cat", "")
        if c and c in cats and c not in preferred:
            preferred.append(c)
    ordered = preferred + [c for c in cats if c not in preferred]
    if any(it["cat"] == ROOT_CATEGORY for it in items):
        ordered.append(ROOT_CATEGORY)
    return ordered


def _scan_weekly_reports(root: Path, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Discover historical weekly reports under <workspace>/周报/."""
    report_dir = root / "周报"
    if not report_dir.is_dir():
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
                "rel": matched["rel"],
                "abs": matched["abs"],
                "ext": matched["ext"],
                "teamsub_session": ts or str(matched.get("teamsub_session") or ""),
            }
        href = "/".join(quote(p) for p in Path(norm).parts) if norm else ""
        ext = Path(norm).suffix.lstrip(".").upper() if norm else ""
        abs_str = str((root / norm).resolve()) if norm else ""
        return {
            "label": label or raw_path,
            "href": href,
            "rel": norm,
            "abs": abs_str,
            "ext": ext,
            "teamsub_session": ts,
        }

    by_week: dict[str, dict[str, Any]] = {}
    week_re = re.compile(r"^(20\d\d-W\d\d)_工作周报\.(json|html)$", re.IGNORECASE)
    for fpath in sorted(report_dir.iterdir()):
        if not fpath.is_file():
            continue
        m = week_re.match(fpath.name)
        if not m:
            continue
        w_str, ext_l = m.group(1).upper(), m.group(2).lower()
        entry = by_week.setdefault(w_str, {"week": w_str, "html_href": "", "data": None, "resolved_outputs": []})
        if ext_l == "html" and not entry["html_href"]:
            rel = fpath.relative_to(root)
            entry["html_href"] = "/".join(quote(p) for p in rel.parts)
        elif ext_l == "json" and entry["data"] is None:
            try:
                parsed = json.loads(fpath.read_text(encoding="utf-8-sig"))
                if isinstance(parsed, dict):
                    entry["data"] = parsed
                    entry["resolved_outputs"] = [resolve_ref(o) for o in (parsed.get("outputs") or []) if o]
            except Exception:
                continue

    return sorted(by_week.values(), key=lambda r: r["week"], reverse=True)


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
                "rel": matched["rel"],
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
                        resolved_fus = []
                        for fu in (parsed.get("followups") or []):
                            if not isinstance(fu, dict) or not str(fu.get("message") or "").strip():
                                continue
                            srcs = []
                            for s in (fu.get("sources") or []):
                                if not isinstance(s, dict):
                                    continue
                                s_path = str(s.get("path") or "").strip()
                                info = resolve_ref(s_path) if s_path else {}
                                srcs.append(
                                    {
                                        "meeting": str(s.get("meeting") or "").strip(),
                                        "time": str(s.get("time") or "").strip(),
                                        "quote": str(s.get("quote") or "").strip(),
                                        "href": info.get("href", ""),
                                        "rel": info.get("rel", ""),
                                        "ext": info.get("ext", ""),
                                    }
                                )
                            resolved_fus.append(
                                {
                                    "recipient": str(fu.get("recipient") or "").strip(),
                                    "channel": str(fu.get("channel") or "微信").strip(),
                                    "message": str(fu.get("message") or "").strip(),
                                    "sources": srcs,
                                }
                            )
                        entry["resolved_followups"] = resolved_fus
                except Exception:
                    continue

    reports = sorted(by_date.values(), key=lambda r: r["date"], reverse=True)
    return reports


def _find_missing_minutes(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compare transcripts and minutes (supporting both nested <meeting>/<date>/ and flat layouts)."""
    def _is_transcript(it: dict[str, Any]) -> bool:
        c = str(it.get("raw_cat") or it.get("cat") or "").lower()
        return ("转录" in c or "transcript" in c) and str(it.get("ext") or "").upper() in {"MD", "TXT"}

    def _is_minute(it: dict[str, Any]) -> bool:
        c = str(it.get("raw_cat") or it.get("cat") or "").lower()
        return ("纪要" in c or "minute" in c) and str(it.get("ext") or "").upper() in {"DOCX", "MD", "PDF"}

    def _series_key(it: dict[str, Any]) -> str:
        sub = str(it.get("sub") or "").strip()
        if sub:
            return sub.split("/")[0].strip().lower()
        stem = Path(str(it.get("name") or "")).stem
        stem = re.sub(r"_(?:中文纪要|英文纪要|cn|en)$", "", stem, flags=re.I)
        stem = re.sub(r"_20\d\d-\d\d-\d\d(?:_\d{4})?$", "", stem)
        return stem.strip().lower()

    def _minute_lang(name: str) -> str:
        low = name.lower()
        if "中文" in low or "_cn" in low or "_zh" in low:
            return "cn"
        if "英文" in low or "_en" in low:
            return "en"
        return "both"

    minute_langs: dict[tuple[str, str], set[str]] = {}
    for it in items:
        if not _is_minute(it):
            continue
        key = (_series_key(it), str(it.get("biz_date") or ""))
        lang = _minute_lang(str(it.get("name") or ""))
        bucket = minute_langs.setdefault(key, set())
        if lang == "both":
            bucket.update({"cn", "en"})
        else:
            bucket.add(lang)

    seen_sessions: dict[tuple[str, str], dict[str, Any]] = {}
    for it in items:
        if not _is_transcript(it):
            continue
        s_key = _series_key(it)
        b_date = str(it.get("biz_date") or "")
        key = (s_key, b_date)
        if key in seen_sessions:
            continue
        sub = str(it.get("sub") or "").strip()
        meeting_label = sub.split("/")[0].strip() if sub else Path(str(it.get("name") or "")).stem
        seen_sessions[key] = {
            "meeting": meeting_label,
            "date": b_date,
            "transcript": str(it.get("name") or ""),
            "rel": str(it.get("rel") or ""),
        }

    missing: list[dict[str, Any]] = []
    for key, info in sorted(seen_sessions.items(), key=lambda kv: (kv[1]["date"], kv[1]["meeting"]), reverse=True):
        langs = minute_langs.get(key, set())
        miss_cn = "cn" not in langs
        miss_en = "en" not in langs
        if miss_cn or miss_en:
            missing.append(
                {
                    **info,
                    "missing_cn": miss_cn,
                    "missing_en": miss_en,
                }
            )
    return missing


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
    weekly_reports: list[dict[str, Any]] | None = None,
    previews: dict[str, str] | None = None,
    missing_minutes: list[dict[str, Any]] | None = None,
    now: dt.datetime | None = None,
) -> str:
    current = now or dt.datetime.now()
    categories = _ordered_categories(
        items,
        pinned,
        root=root,
        hide_daily=bool(daily_reports),
        hide_weekly=bool(weekly_reports),
    )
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
            "weeklyReports": weekly_reports or [],
            "previews": previews or {},
            "missingMinutes": missing_minutes or [],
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

  /* Clean Sheet (Daily & Weekly Reports in Portal) */
  .cs-sheet {{
    max-width: 960px; width: 100%; margin: 0 auto;
    background: var(--bg-surface); border: 1px solid var(--border);
    border-radius: 12px; padding: 22px 26px; box-shadow: var(--shadow-card);
  }}
  .cs-head {{ padding-bottom: 14px; border-bottom: 1px solid var(--border); }}
  .cs-kicker {{ display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }}
  .cs-h1 {{ margin: 0; font-size: 18px; font-weight: 700; color: var(--text-primary); }}
  .cs-lead {{ margin: 5px 0 0; font-size: 13px; color: var(--text-secondary); }}
  .cs-sec {{ padding: 15px 0; border-bottom: 1px solid var(--border); }}
  .cs-sec:last-child {{ border-bottom: 0; padding-bottom: 0; }}
  .cs-sec-head {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 10px; }}
  .cs-sec-title {{
    margin: 0; font-size: 14px; font-weight: 700; color: var(--text-primary);
    display: inline-flex; align-items: center; gap: 8px;
  }}
  .cs-bar {{ width: 3px; height: 14px; border-radius: 2px; background: var(--accent); flex-shrink: 0; }}
  .cs-ico, .cs-sec-title svg {{ width: 15px; height: 15px; color: var(--text-muted); flex-shrink: 0; }}
  .cs-row {{ padding: 8px 0; border-top: 1px solid var(--border); }}
  .cs-row:first-of-type {{ border-top: 0; padding-top: 2px; }}
  .cs-task-grid {{ display: grid; grid-template-columns: 24px 40px minmax(0, 1fr) auto; gap: 10px; align-items: baseline; }}
  .cs-red-grid {{ display: grid; grid-template-columns: 88px minmax(0, 1fr) auto; gap: 12px; align-items: baseline; }}
  .cs-meta-grid {{ display: grid; grid-template-columns: 92px minmax(0, 1fr); gap: 12px; align-items: baseline; }}
  .cs-ch-grid {{ display: grid; grid-template-columns: 74px minmax(0, 1fr) auto; gap: 12px; align-items: baseline; }}
  .cs-num {{ font-family: var(--font-mono); font-size: 11.5px; color: var(--text-muted); font-weight: 600; }}
  .cs-cp-strip {{ display: flex; align-items: stretch; gap: 8px; margin-bottom: 11px; flex-wrap: wrap; }}
  .cs-cp-node {{
    flex: 1 1 145px; min-width: 0; padding: 9px 11px; border-radius: 9px;
    background: var(--bg-subtle); border: 1px solid var(--border);
    display: flex; flex-direction: column; gap: 2px;
  }}
  .cs-cp-node.hot {{ border-color: var(--accent); background: var(--accent-soft); }}
  .cs-cp-top {{ display: flex; align-items: center; justify-content: space-between; gap: 6px; }}
  .cs-cp-code {{ font-size: 13px; font-weight: 700; color: var(--text-primary); }}
  .cs-cp-sub {{ font-size: 11.5px; color: var(--text-secondary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  .cs-cp-arrow {{ align-self: center; color: var(--text-muted); font-weight: 600; flex-shrink: 0; }}
  .cs-dual {{
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin-top: 6px;
    padding: 8px 10px; border-radius: 8px; background: var(--bg-subtle);
  }}
  .cs-dual-lbl {{ display: block; font-size: 11px; font-weight: 600; color: var(--text-muted); margin-bottom: 2px; }}
  .cs-dual-act {{ color: var(--accent-text); }}
  .fu-list {{ display: flex; flex-direction: column; gap: 11px; }}
  .fu-card {{ border: 1px solid var(--border); border-radius: 10px; overflow: hidden; background: var(--bg-surface); }}
  .fu-head {{
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 8px 13px; border-bottom: 1px solid var(--border); background: var(--bg-subtle);
  }}
  .fu-title {{ display: inline-flex; align-items: center; gap: 8px; }}
  .fu-msg {{
    margin: 0; padding: 11px 14px; font-family: var(--font-sans); font-size: 13px; line-height: 1.65;
    color: var(--text-primary); white-space: pre-wrap; word-break: break-word;
  }}
  .fu-sources {{
    padding: 8px 14px 10px; border-top: 1px dashed var(--border); background: var(--bg-subtle);
    display: flex; flex-direction: column; gap: 6px;
  }}
  .fu-src-hdr {{ font-size: 11px; font-weight: 600; color: var(--text-muted); }}
  .fu-src-item {{ display: flex; flex-direction: column; gap: 2px; }}
  .fu-src-top {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .fu-src-meet {{ font-size: 12px; font-weight: 500; color: var(--text-secondary); }}
  .fu-src-quote {{ font-size: 12px; color: var(--text-muted); padding-left: 8px; border-left: 2px solid var(--border); }}

  /* Mini Calendar Date Picker Popover (Daily Report) */
  .dp-wrap {{ position: relative; display: inline-flex; align-items: center; }}
  .dp-trigger {{
    display: inline-flex; align-items: center; gap: 6px; height: 30px; padding: 0 11px;
    border-radius: 8px; border: 1px solid var(--border); background: var(--bg-surface);
    color: var(--text-primary); font-family: var(--font-mono); font-size: 12.5px; font-weight: 600;
    cursor: pointer; white-space: nowrap;
  }}
  .dp-trigger svg {{ width: 14px; height: 14px; color: var(--accent); flex-shrink: 0; }}
  .dp-trigger:hover {{ border-color: var(--accent); color: var(--accent-text); }}
  .dp-pop {{
    position: absolute; top: calc(100% + 6px); left: 0; z-index: 55; width: 272px;
    background: var(--bg-surface); border: 1px solid var(--border); border-radius: 12px;
    box-shadow: var(--shadow-float); padding: 12px; display: none; flex-direction: column; gap: 8px;
  }}
  .dp-pop.open {{ display: flex; }}
  .dp-head {{ display: flex; align-items: center; justify-content: space-between; gap: 6px; }}
  .dp-month {{ font-size: 13px; font-weight: 700; color: var(--text-primary); font-family: var(--font-mono); }}
  .dp-nav {{
    width: 26px; height: 26px; border-radius: 6px; border: 1px solid var(--border);
    background: var(--bg-surface); color: var(--text-secondary); cursor: pointer;
    display: inline-flex; align-items: center; justify-content: center; font-size: 13px;
  }}
  .dp-nav:hover {{ border-color: var(--accent); color: var(--accent-text); }}
  .dp-grid {{ display: grid; grid-template-columns: repeat(7, 1fr); gap: 3px; text-align: center; }}
  .dp-wd {{ font-size: 11px; font-weight: 600; color: var(--text-muted); padding: 3px 0; }}
  .dp-day {{
    position: relative; height: 32px; border-radius: 7px; border: 1px solid transparent;
    background: transparent; color: var(--text-muted); opacity: 0.42;
    font-family: var(--font-mono); font-size: 12px; cursor: default;
    display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 1px;
  }}
  .dp-day.out {{ opacity: 0.18; }}
  .dp-day.has-report {{
    opacity: 1; color: var(--text-primary); font-weight: 600; cursor: pointer;
    background: var(--bg-subtle); border-color: var(--border);
  }}
  .dp-day.has-report:hover {{ border-color: var(--accent); color: var(--accent-text); }}
  .dp-day.has-report::after {{
    content: ""; width: 4px; height: 4px; border-radius: 50%; background: var(--accent);
  }}
  .dp-day.selected {{
    opacity: 1; background: var(--accent); border-color: var(--accent); color: #FFFFFF;
  }}
  .dp-day.selected::after {{ background: #FFFFFF; }}
  .dp-foot {{
    display: flex; align-items: center; justify-content: space-between;
    padding-top: 8px; border-top: 1px solid var(--border);
  }}

  /* Table Column Sorting & Minimal Arrow Button */
  th.sortable {{ cursor: pointer; user-select: none; white-space: nowrap; }}
  th.sortable:hover {{ color: var(--accent-text); }}
  .sort-ind {{ font-family: var(--font-mono); font-size: 11px; margin-left: 3px; opacity: 0.45; }}
  th.sortable.sort-active {{ color: var(--accent-text); }}
  th.sortable.sort-active .sort-ind {{ opacity: 1; color: var(--accent-text); }}
  .sort-arrow-btn {{
    display: inline-flex; align-items: center; justify-content: center;
    width: 28px; height: 28px; border-radius: 7px; border: 1px solid var(--border);
    background: var(--bg-surface); color: var(--text-secondary); cursor: pointer;
    font-family: var(--font-mono); font-size: 12px; font-weight: 700;
  }}
  .sort-arrow-btn:hover {{ border-color: var(--accent); color: var(--accent-text); }}

  /* Trash button (Desktop Shell only) */
  .trash-btn {{
    display: inline-flex; align-items: center; justify-content: center;
    width: 24px; height: 24px; padding: 0; border-radius: 6px;
    border: 1px solid transparent; background: transparent; color: var(--text-muted); cursor: pointer;
  }}
  .trash-btn svg {{ width: 13px; height: 13px; }}
  .trash-btn:hover {{ border-color: rgba(239,68,68,0.35); background: var(--err-bg); color: var(--err-fg); }}

  /* In-App File Preview Modal */
  .preview-card {{
    width: min(1060px, 94vw); height: min(88vh, 880px); max-height: 88vh;
    background: var(--bg-surface); border: 1px solid var(--border); border-radius: 14px;
    box-shadow: var(--shadow-float); display: flex; flex-direction: column; overflow: hidden;
  }}
  .preview-head {{
    display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-shrink: 0;
    padding: 12px 16px; border-bottom: 1px solid var(--border); background: var(--bg-subtle);
  }}
  .preview-title-wrap {{ display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1; }}
  .preview-title {{ font-size: 13.5px; font-weight: 700; color: var(--text-primary); }}
  .preview-body {{
    flex: 1; min-height: 0; overflow-y: auto; overflow-x: hidden;
    overscroll-behavior: contain; background: var(--bg-surface);
  }}
  .preview-iframe {{ width: 100%; height: 100%; border: 0; display: block; background: #FFFFFF; }}
  .preview-img-wrap {{ width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; padding: 18px; background: var(--bg-subtle); }}
  .preview-img {{ max-width: 100%; max-height: 100%; object-fit: contain; border-radius: 8px; }}
  .preview-text {{
    margin: 0; padding: 20px 24px; font-family: var(--font-sans); font-size: 13px; line-height: 1.7;
    color: var(--text-primary); white-space: pre-wrap; word-break: break-word;
  }}
  .preview-text.mono-view {{ font-family: var(--font-mono); font-size: 12px; line-height: 1.55; }}

  /* Trash Confirm Dialog */
  .confirm-card {{
    width: min(440px, 92vw); background: var(--bg-surface); border: 1px solid var(--border);
    border-radius: 14px; box-shadow: var(--shadow-float); padding: 20px 22px;
    display: flex; flex-direction: column; gap: 12px;
  }}
  .confirm-title {{ margin: 0; font-size: 15px; font-weight: 700; color: var(--text-primary); }}
  .confirm-path {{
    padding: 8px 10px; border-radius: 8px; background: var(--bg-subtle); border: 1px solid var(--border);
    font-family: var(--font-mono); font-size: 11.5px; color: var(--text-secondary); word-break: break-all;
  }}
  .confirm-note {{ font-size: 12.5px; color: var(--text-secondary); margin: 0; }}
  .confirm-actions {{ display: flex; align-items: center; justify-content: flex-end; gap: 8px; margin-top: 4px; }}
  .btn-danger {{
    border: 1px solid var(--err-fg); background: var(--err-fg); color: #FFFFFF;
    border-radius: 8px; height: 32px; padding: 0 13px; font-size: 12.5px; font-weight: 600;
    font-family: inherit; cursor: pointer;
  }}
  .btn-danger:hover {{ opacity: 0.9; }}

  /* Global Toast */
  .portal-toast {{
    position: fixed; right: 20px; bottom: 20px; z-index: 90;
    background: var(--text-primary); color: var(--bg-surface);
    padding: 8px 14px; border-radius: 8px; font-size: 12px; font-weight: 500;
    box-shadow: var(--shadow-float); opacity: 0; transform: translateY(6px);
    pointer-events: none; transition: opacity 0.16s ease, transform 0.16s ease;
  }}
  .portal-toast.show {{ opacity: 1; transform: translateY(0); }}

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

<div class="modal-backdrop" id="previewModal" role="dialog" aria-modal="true">
  <div class="preview-card" id="previewModalCard"></div>
</div>

<div class="modal-backdrop" id="trashModal" role="dialog" aria-modal="true">
  <div class="confirm-card" id="trashModalCard"></div>
</div>

<div class="portal-toast" id="portalToast"></div>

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
  trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>',
  check: '<svg class="cs-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>',
  alert: '<svg class="cs-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/></svg>',
  layers: '<svg class="cs-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>',
  radio: '<svg class="cs-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="2"/><path d="M16.24 7.76a6 6 0 0 1 0 8.49m-8.48-.01a6 6 0 0 1 0-8.49"/></svg>',
  spark: '<svg class="cs-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v18"/><path d="M3 12h18"/></svg>',
  send: '<svg class="cs-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/></svg>',
}};

const IN_SHELL = Boolean(window.__HELM_SHELL__ || (window.ipc && typeof window.ipc.postMessage === "function"));
const PREVIEW_IFRAME_EXTS = new Set(["HTML", "HTM", "PDF"]);
const PREVIEW_IMG_EXTS = new Set(["PNG", "JPG", "JPEG", "WEBP", "SVG", "GIF"]);
const PREVIEW_TEXT_EXTS = new Set(["DOCX", "MD", "TXT", "JSON", "CSV"]);

function isPreviewableExt(ext) {{
  const u = String(ext || "").toUpperCase();
  return PREVIEW_IFRAME_EXTS.has(u) || PREVIEW_IMG_EXTS.has(u) || PREVIEW_TEXT_EXTS.has(u);
}}

function showToast(msg) {{
  const el = document.getElementById("portalToast");
  if (!el) return;
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.remove("show"), 1800);
}}

async function copyToClipboard(text, toastMsg) {{
  try {{ await navigator.clipboard.writeText(String(text || "")); }} catch {{}}
  showToast(toastMsg || "已复制");
}}

function postShellMsg(msg) {{
  try {{
    if (window.ipc && typeof window.ipc.postMessage === "function") window.ipc.postMessage(msg);
    else if (window.chrome && window.chrome.webview) window.chrome.webview.postMessage(msg);
  }} catch {{}}
}}

let state = {{
  view: "home",
  q: "",
  fileSortCol: "date",
  fileSortDir: "desc",
  fileSource: "",
  recentSortDir: "desc",
  peopleCamp: "all",
  peopleQuery: "",
  calMode: "week",
  calAnchor: PORTAL.today,
  planLevel: "",
  planQuery: "",
  planProgram: (PORTAL.majorPlan && PORTAL.majorPlan.default_program) || ((PORTAL.majorPlan && PORTAL.majorPlan.programs && PORTAL.majorPlan.programs[0]) || ""),
  planSortCol: "forecast",
  planSortDir: "asc",
  dailyDate: (PORTAL.dailyReports && PORTAL.dailyReports.length) ? PORTAL.dailyReports[0].date : "",
  dailyCalOpen: false,
  dailyCalYear: 0,
  dailyCalMonth: 0,
  weeklyWeek: (PORTAL.weeklyReports && PORTAL.weeklyReports.length) ? PORTAL.weeklyReports[0].week : "",
  weeklySortDir: "desc",
  minutesQuery: "",
  minutesSeries: "",
  minutesDate: "",
  minutesLang: "all",
}};
const HAS_PEOPLE = Boolean(PORTAL.people && PORTAL.people.total > 0);
const HAS_PLAN = Boolean(PORTAL.majorPlan && PORTAL.majorPlan.milestones && PORTAL.majorPlan.milestones.length > 0);
const HAS_DAILY = Boolean(PORTAL.dailyReports && PORTAL.dailyReports.length > 0);
const HAS_WEEKLY = Boolean(PORTAL.weeklyReports && PORTAL.weeklyReports.length > 0);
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

function computeCounts() {{
  const map = {{}};
  PORTAL.files.forEach(f => {{ map[f.cat] = (map[f.cat] || 0) + 1; }});
  return map;
}}

let counts = computeCounts();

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
  counts = computeCounts();
  const coreNav = [
    {{ id: "home", label: "首页", icon: ICONS.home, badge: "" }},
    {{ id: "__calendar__", label: "工作日程", icon: ICONS.calendar, badge: String(THIS_WEEK_EVENTS.length) }},
    ...(HAS_PLAN ? [{{ id: "__plan__", label: "项目计划", icon: ICONS.flag, badge: String(PORTAL.majorPlan.milestones.length) }}] : []),
    ...(HAS_DAILY ? [{{ id: "__daily__", label: "工作日报", icon: ICONS.report, badge: String(PORTAL.dailyReports.length) }}] : []),
    ...(HAS_WEEKLY ? [{{ id: "__weekly__", label: "工作周报", icon: ICONS.slides, badge: String(PORTAL.weeklyReports.length) }}] : []),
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
  const trash = IN_SHELL && f.rel
    ? `<button class="trash-btn" type="button" data-trash-rel="${{esc(f.rel)}}" title="移入回收站">${{ICONS.trash}}</button>`
    : "";
  return `<span class="actions">${{ts}}<button class="copy-btn" type="button" data-path="${{esc(f.abs)}}">复制路径</button>${{trash}}</span>`;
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
        <a class="quick-tile" href="${{p.href}}" target="_blank" ${{isPreviewableExt(p.ext) && p.rel ? `data-preview-rel="${{esc(p.rel)}}"` : ""}}>
          <div class="quick-main">
            <div class="quick-label truncate">${{esc(p.label)}}</div>
            <div class="quick-cat truncate">${{esc(p.cat)}}</div>
          </div>
          <span class="ext ext-${{esc(p.ext)}}">${{esc(p.ext)}}</span>
        </a>
      `).join("")}}</div>`
    : `<div class="empty">暂无置顶快捷文件</div>`;

  const recentSorted = sortFiles(PORTAL.files, "date", state.recentSortDir);
  const recentFiles = recentSorted.slice(0, 6);
  const recentHtml = recentFiles.length
    ? `<div class="file-list">${{recentFiles.map(f => `
        <div class="file-row">
          <div class="file-main">
            <span class="file-cat-pill">${{esc(f.cat)}}</span>
            <div class="file-name-wrap">
              <a class="file-link" href="${{f.href}}" target="_blank" ${{isPreviewableExt(f.ext) ? `data-preview-rel="${{esc(f.rel)}}"` : ""}} title="${{esc(f.name)}}">${{esc(f.name)}}</a>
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
          <button class="sort-arrow-btn" type="button" data-toggle-recent-sort="1" title="${{state.recentSortDir === "desc" ? "当前：最新在前，点击切换最早在前" : "当前：最早在前，点击切换最新在前"}}">${{state.recentSortDir === "desc" ? "↓" : "↑"}}</button>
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

function sortFiles(list, col, dir) {{
  const arr = list.slice();
  const mult = dir === "asc" ? 1 : -1;
  if (col === "name") {{
    arr.sort((a, b) => mult * a.name.localeCompare(b.name, "zh-CN") || (b.mtime_ts - a.mtime_ts));
  }} else if (col === "ext") {{
    arr.sort((a, b) => mult * (a.ext || "").localeCompare(b.ext || "") || a.name.localeCompare(b.name, "zh-CN"));
  }} else {{
    arr.sort((a, b) => mult * ((a.biz_date || "").localeCompare(b.biz_date || "") || (a.mtime_ts - b.mtime_ts)) || a.name.localeCompare(b.name, "zh-CN"));
  }}
  return arr;
}}

function sortInd(activeCol, activeDir, col) {{
  if (activeCol !== col) return `<span class="sort-ind">↕</span>`;
  return `<span class="sort-ind">${{activeDir === "asc" ? "↑" : "↓"}}</span>`;
}}

function renderFileTable(rows) {{
  const sorted = sortFiles(rows, state.fileSortCol, state.fileSortDir);
  if (!sorted.length) {{
    return `<section class="card"><div class="empty">无匹配文件</div></section>`;
  }}
  const thCls = col => `sortable${{state.fileSortCol === col ? " sort-active" : ""}}`;
  return `
    <section class="card table-card">
      <table>
        <thead>
          <tr>
            <th style="width:12%">分类</th>
            <th class="${{thCls("name")}}" style="width:45%" data-file-col="name">名称${{sortInd(state.fileSortCol, state.fileSortDir, "name")}}</th>
            <th class="${{thCls("ext")}}" style="width:8%" data-file-col="ext">类型${{sortInd(state.fileSortCol, state.fileSortDir, "ext")}}</th>
            <th class="${{thCls("date")}}" style="width:17%" data-file-col="date">日期${{sortInd(state.fileSortCol, state.fileSortDir, "date")}}</th>
            <th style="width:18%">操作</th>
          </tr>
        </thead>
        <tbody>
          ${{sorted.map(f => `
            <tr>
              <td><span class="file-cat-pill">${{esc(f.raw_cat || f.cat)}}</span></td>
              <td>
                <a class="file-link" href="${{f.href}}" target="_blank" ${{isPreviewableExt(f.ext) ? `data-preview-rel="${{esc(f.rel)}}"` : ""}}>${{esc(f.name)}}</a>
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
  const stRank = s => (s === "延期风险" ? 0 : (s === "进行中" ? 1 : (s === "未开始" ? 2 : 3)));
  const effDate = m => m.forecast_date || m.baseline_date || "9999-99-99";
  const mult = state.planSortDir === "desc" ? -1 : 1;
  rows.sort((a, b) => {{
    if (state.planSortCol === "level") return mult * (lvlRank(a.level) - lvlRank(b.level)) || effDate(a).localeCompare(effDate(b));
    if (state.planSortCol === "baseline") return mult * (a.baseline_date || "9999-99-99").localeCompare(b.baseline_date || "9999-99-99") || lvlRank(a.level) - lvlRank(b.level);
    if (state.planSortCol === "delay") return mult * (Number(a.delay_days || 0) - Number(b.delay_days || 0)) || effDate(a).localeCompare(effDate(b));
    if (state.planSortCol === "status") return mult * (stRank(a.status) - stRank(b.status)) || effDate(a).localeCompare(effDate(b));
    return mult * effDate(a).localeCompare(effDate(b)) || lvlRank(a.level) - lvlRank(b.level);
  }});
  window.__CURRENT_PLAN_ROWS__ = rows;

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
  const pThCls = col => `sortable${{state.planSortCol === col ? " sort-active" : ""}}`;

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
          <button class="pmo-btn" type="button" id="copyPlanSummaryBtn">复制门点摘要</button>
        </div>
      </div>
    </section>
    <section class="card table-card">
      <table>
        <thead>
          <tr>
            <th style="width:9%">车型</th>
            <th class="${{pThCls("level")}}" style="width:8%" data-plan-col="level">等级${{sortInd(state.planSortCol, state.planSortDir, "level")}}</th>
            <th style="width:9%">代号</th>
            <th style="width:32%">节点名称与说明</th>
            <th style="width:9%">阶段</th>
            <th class="${{pThCls("baseline")}}" style="width:10%" data-plan-col="baseline">基线日期${{sortInd(state.planSortCol, state.planSortDir, "baseline")}}</th>
            <th class="${{pThCls("forecast")}}" style="width:10%" data-plan-col="forecast">预测日期${{sortInd(state.planSortCol, state.planSortDir, "forecast")}}</th>
            <th class="${{pThCls("delay")}}" style="width:6%" data-plan-col="delay">偏差${{sortInd(state.planSortCol, state.planSortDir, "delay")}}</th>
            <th class="${{pThCls("status")}}" style="width:7%" data-plan-col="status">状态${{sortInd(state.planSortCol, state.planSortDir, "status")}}</th>
          </tr>
        </thead>
        <tbody>${{tbody}}</tbody>
      </table>
    </section>
  `;
}}

function getOrderedDailyReports() {{
  return (PORTAL.dailyReports || []).slice().sort((a, b) => b.date.localeCompare(a.date));
}}

function renderDailyCalPopover(list, selectedDate) {{
  const byDate = {{}};
  list.forEach(r => {{ byDate[r.date] = r; }});
  const baseD = parseIso(selectedDate || PORTAL.today);
  const year = state.dailyCalYear || baseD.getFullYear();
  const month = state.dailyCalMonth || (baseD.getMonth() + 1); // 1..12
  const first = new Date(year, month - 1, 1);
  const startWd = (first.getDay() + 6) % 7; // 0=Mon..6=Sun
  const startDate = addDays(first, -startWd);
  const cells = [];
  for (let i = 0; i < 42; i++) {{
    const d = addDays(startDate, i);
    const iso = formatIso(d);
    const inMonth = (d.getMonth() + 1) === month;
    const rep = byDate[iso];
    const isSel = iso === selectedDate;
    const cls = ["dp-day", inMonth ? "" : "out", rep ? "has-report" : "", isSel ? "selected" : ""].filter(Boolean).join(" ");
    const tip = rep && rep.data && rep.data.headline ? `${{iso}} · ${{rep.data.headline}}` : iso;
    cells.push(
      rep
        ? `<button class="${{cls}}" type="button" data-dp-pick="${{iso}}" title="${{esc(tip)}}">${{d.getDate()}}</button>`
        : `<span class="${{cls}}" title="${{esc(iso)}}">${{d.getDate()}}</span>`
    );
  }}
  return `
    <div class="dp-pop ${{state.dailyCalOpen ? "open" : ""}}" id="dailyCalPopover">
      <div class="dp-head">
        <button class="dp-nav" type="button" data-dp-month="-1" title="上个月">‹</button>
        <span class="dp-month">${{year}} 年 ${{String(month).padStart(2, "0")}} 月</span>
        <button class="dp-nav" type="button" data-dp-month="1" title="下个月">›</button>
      </div>
      <div class="dp-grid">
        ${{["一","二","三","四","五","六","日"].map(w => `<span class="dp-wd">${{w}}</span>`).join("")}}
        ${{cells.join("")}}
      </div>
      <div class="dp-foot">
        <span class="mtime">共 ${{list.length}} 篇日报</span>
        <button class="copy-btn teamsub-btn" type="button" data-dp-latest="1">最新日报</button>
      </div>
    </div>
  `;
}}

function formatDailyPlainText(cur) {{
  const d = cur.data || {{}};
  const lines = [`【${{cur.date}} 工作日报】`];
  if (d.headline) lines.push(`总览：${{d.headline}}`);
  const tasks = d.tomorrow_tasks || [];
  if (tasks.length) {{
    lines.push("", "一、明日及后续待办");
    tasks.forEach((t, i) => {{
      const meta = [t.owner, t.due].filter(Boolean).join(" · ");
      lines.push(`${{String(i + 1).padStart(2, "0")}}. [${{(t.priority || "P1").toUpperCase()}}] ${{t.title}}${{meta ? `（${{meta}}）` : ""}}`);
    }});
  }}
  const progs = d.project_progress || [];
  if (progs.length) {{
    lines.push("", "二、分模块项目进度");
    progs.forEach(p => lines.push(`- [${{p.status || "推进中"}}] ${{p.module}}：${{p.detail}}`));
  }}
  const meets = d.tomorrow_meetings || [];
  if (meets.length) {{
    lines.push("", "三、明日会议预览");
    meets.forEach(m => lines.push(`- ${{m.time}} ${{m.title}}${{m.call_as ? `｜称呼：${{m.call_as}}` : ""}}${{m.focus ? `｜${{m.focus}}` : ""}}`));
  }}
  const perf = d.performance || {{}};
  const hls = perf.highlights || [];
  const mks = perf.mistakes || [];
  if (hls.length || mks.length) {{
    lines.push("", "四、今日表现与复盘");
    hls.forEach(h => lines.push(`- ${{h}}`));
    mks.forEach(m => lines.push(`- 错词：${{m.src}} → ${{m.ans}}`));
  }}
  return lines.join("\\n");
}}

function csSecHead(iconHtml, title, countText) {{
  return `<div class="cs-sec-head"><h2 class="cs-sec-title"><span class="cs-bar"></span>${{iconHtml}}<span>${{esc(title)}}</span></h2><span class="mtime">${{esc(countText)}}</span></div>`;
}}

function renderDailyReportView() {{
  const list = getOrderedDailyReports();
  if (!list.length) return `<section class="card"><div class="empty">暂无历史工作日报</div></section>`;
  let curIdx = list.findIndex(r => r.date === state.dailyDate);
  if (curIdx < 0) {{ curIdx = 0; state.dailyDate = list[0].date; }}
  const cur = list[curIdx];
  window.__CURRENT_DAILY_REPORT__ = cur;
  const hasPrev = curIdx < list.length - 1;
  const hasNext = curIdx > 0;

  const toolbar = `
    <div class="dr-toolbar">
      <div class="dr-select-group">
        <button class="pmo-btn" type="button" data-dr-step="prev" ${{hasPrev ? "" : "disabled style='opacity:.45;cursor:not-allowed'"}}>‹ 前一天</button>
        <div class="dp-wrap">
          <button class="dp-trigger" type="button" id="dailyDateBtn">${{ICONS.calendar}}<span>${{esc(cur.date)}}</span><span style="opacity:.6">▾</span></button>
          ${{renderDailyCalPopover(list, cur.date)}}
        </div>
        <button class="pmo-btn" type="button" data-dr-step="next" ${{hasNext ? "" : "disabled style='opacity:.45;cursor:not-allowed'"}}>后一天 ›</button>
      </div>
      <div class="dr-select-group">
        ${{cur.data ? `<button class="pmo-btn" type="button" id="copyDailyPlainBtn">复制纯文本</button>` : ""}}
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
  const followups = cur.resolved_followups || d.followups || [];
  window.__CURRENT_DAILY_FOLLOWUPS__ = followups;
  const meets = d.tomorrow_meetings || [];
  const outs = cur.resolved_outputs || [];

  const tasksHtml = tasks.length ? `
    <section class="cs-sec">
      ${{csSecHead(ICONS.check, "明日及后续待办", `${{tasks.length}} 项`)}}
      ${{tasks.map((t, i) => {{
        const pr = String(t.priority || "P1").toUpperCase();
        const cls = pr === "P0" ? "lvl-p0" : (pr === "P1" ? "lvl-p1" : "st-info");
        const meta = [t.owner, t.due].filter(Boolean).join(" · ");
        return `
          <div class="cs-row cs-task-grid">
            <span class="cs-num">${{String(i + 1).padStart(2, "0")}}</span>
            <span class="lvl-badge ${{cls}}">${{esc(pr)}}</span>
            <div style="font-weight:500">${{esc(t.title)}}</div>
            <span class="mtime">${{esc(meta)}}</span>
          </div>`;
      }}).join("")}}
    </section>` : "";

  const followupsHtml = followups.length ? `
    <section class="cs-sec">
      ${{csSecHead(ICONS.send, "次日催办微信（一键复制）", `${{followups.length}} 位`)}}
      <div class="fu-list">${{followups.map((fu, idx) => {{
        const srcs = fu.sources || [];
        const srcHtml = srcs.length ? `
          <div class="fu-sources">
            <div class="fu-src-hdr">核验依据（不随复制）</div>
            ${{srcs.map(s => `
              <div class="fu-src-item">
                <div class="fu-src-top">
                  <span class="mtime">${{esc(s.time || "")}}</span>
                  <span class="fu-src-meet">${{esc(s.meeting || "")}}</span>
                  ${{s.href ? `<a class="copy-btn" href="${{s.href}}" target="_blank" ${{isPreviewableExt(s.ext) && s.rel ? `data-preview-rel="${{esc(s.rel)}}"` : ""}}>查看原文</a>` : ""}}
                </div>
                ${{s.quote ? `<div class="fu-src-quote">“${{esc(s.quote)}}”</div>` : ""}}
              </div>`).join("")}}
          </div>` : "";
        return `
          <div class="fu-card">
            <div class="fu-head">
              <div class="fu-title"><strong>${{esc(fu.recipient || "")}}</strong><span class="st-badge st-info">${{esc(fu.channel || "微信")}}</span></div>
              <button class="copy-btn teamsub-btn" type="button" data-copy-followup="${{idx}}">一键复制微信</button>
            </div>
            <pre class="fu-msg">${{esc(fu.message || "")}}</pre>
            ${{srcHtml}}
          </div>`;
      }}).join("")}}</div>
    </section>` : "";

  const meetHtml = meets.length ? `
    <section class="cs-sec">
      ${{csSecHead(ICONS.calendar, "明日会议预览", `${{meets.length}} 场`)}}
      ${{meets.map(m => `
        <div class="cs-row cs-meta-grid">
          <span class="mono" style="color:var(--accent-text);font-weight:600">${{esc(m.time)}}</span>
          <div><strong>${{esc(m.title)}}</strong>${{m.call_as ? ` <span class="mtime">（${{esc(m.call_as)}}）</span>` : ""}}${{m.focus ? ` — <span style="color:var(--text-secondary)">${{esc(m.focus)}}</span>` : ""}}</div>
        </div>`).join("")}}
    </section>` : "";

  const progHtml = progs.length ? `
    <section class="cs-sec">
      ${{csSecHead(ICONS.layers, "分模块项目进度", `${{progs.length}} 项`)}}
      ${{progs.map(p => {{
        const st = String(p.status || "");
        const stL = st.toLowerCase();
        const cls = (stL.includes("风险") || stL.includes("阻塞") || stL.includes("risk")) ? "st-risk" : ((stL.includes("闭环") || stL.includes("完成") || stL.includes("正常")) ? "st-ok" : "st-info");
        return `
          <div class="cs-row cs-meta-grid">
            <span><span class="st-badge ${{cls}}">${{esc(st || "推进中")}}</span></span>
            <div><strong>${{esc(p.module)}}</strong> — <span style="color:var(--text-secondary)">${{esc(p.detail)}}</span></div>
          </div>`;
      }}).join("")}}
    </section>` : "";

  const chHtml = chs.length ? `
    <section class="cs-sec">
      ${{csSecHead(ICONS.radio, "四通道动态", `${{chs.length}} 通道`)}}
      ${{chs.map(c => {{
        const ok = String(c.status || "ok").toLowerCase() === "ok";
        const detail = (c.items && c.items.length) ? c.items.join("；") : (c.note || "");
        return `
          <div class="cs-row cs-ch-grid">
            <strong>${{esc(c.name)}}</strong>
            <div style="color:var(--text-secondary)">${{esc(detail)}}</div>
            <span class="st-badge ${{ok ? "st-ok" : "st-warn"}}">${{ok ? "已扫描" : "已跳过"}}</span>
          </div>`;
      }}).join("")}}
    </section>` : "";

  const perfHtml = (hls.length || mks.length) ? `
    <section class="cs-sec">
      ${{csSecHead(ICONS.spark, "今日表现与会议复盘", `${{hls.length}} 亮点 · ${{mks.length}} 错词`)}}
      ${{hls.length ? `<ul class="dr-ul" style="margin:0 0 10px">${{hls.map(h => `<li>${{esc(h)}}</li>`).join("")}}</ul>` : ""}}
      ${{mks.map(m => `
        <div class="cs-row cs-meta-grid">
          <span><span class="st-badge st-info">${{m.dir === "zh2en" ? "中→英" : "英→中"}}</span></span>
          <div><strong>${{esc(m.src)}}</strong>${{m.bad ? ` <span class="dr-bad">[误: ${{esc(m.bad)}}]</span>` : ""}}${{m.ans ? ` → <span class="dr-ans">${{esc(m.ans)}}</span>` : ""}}</div>
        </div>`).join("")}}
    </section>` : "";

  const outHtml = outs.length ? `
    <section class="cs-sec">
      ${{csSecHead(ICONS.minutes, "今日产出与留档", `${{outs.length}} 份`)}}
      ${{outs.map(o => `
        <div class="cs-row" style="display:flex;align-items:center;justify-content:space-between;gap:10px">
          <div class="sched-left">
            ${{o.ext ? `<span class="ext ext-${{esc(o.ext)}}">${{esc(o.ext)}}</span>` : ""}}
            <a class="file-link truncate" href="${{o.href}}" target="_blank" ${{isPreviewableExt(o.ext) && o.rel ? `data-preview-rel="${{esc(o.rel)}}"` : ""}}>${{esc(o.label)}}</a>
          </div>
          <span class="actions">
            ${{o.teamsub_session ? `<a class="copy-btn teamsub-btn" href="teamsub://open?session=${{encodeURIComponent(o.teamsub_session)}}">TeamsSub</a>` : ""}}
            ${{o.abs ? `<button class="copy-btn" type="button" data-path="${{esc(o.abs)}}">复制路径</button>` : ""}}
          </span>
        </div>`).join("")}}
    </section>` : "";

  return toolbar + `
    <article class="cs-sheet">
      <header class="cs-head">
        <div class="cs-kicker"><span class="st-badge st-info">工作日报</span><span class="mtime">${{esc(cur.date)}}</span></div>
        <h2 class="cs-h1">${{esc(cur.date)}} 工作日报</h2>
        ${{d.headline ? `<p class="cs-lead">${{esc(d.headline)}}</p>` : ""}}
      </header>
      ${{tasksHtml}}${{followupsHtml}}${{meetHtml}}${{progHtml}}${{chHtml}}${{perfHtml}}${{outHtml}}
    </article>`;
}}

function getOrderedWeeklyReports() {{
  const arr = (PORTAL.weeklyReports || []).slice();
  if (state.weeklySortDir === "asc") {{
    arr.sort((a, b) => a.week.localeCompare(b.week));
  }} else {{
    arr.sort((a, b) => b.week.localeCompare(a.week));
  }}
  return arr;
}}

function formatWeeklyPlainText(cur) {{
  const d = cur.data || {{}};
  const title = d.title || `${{cur.week}} 工作周报`;
  const lines = [`【${{title}}】${{d.period ? ` (${{d.period}})` : ""}}`];
  if (d.headline) lines.push(`总览：${{d.headline}}`);
  const redlines = d.redlines || [];
  if (redlines.length) {{
    lines.push("", "一、下周门点与硬红线");
    redlines.forEach(r => lines.push(`- ${{r.date}}${{r.days ? `（${{r.days}}）` : ""}} [${{(r.level || "P1").toUpperCase()}}] ${{r.code || ""}} ${{r.name}}：${{r.note || ""}}`));
  }}
  const actions = d.next_week_plan || [];
  if (actions.length) {{
    lines.push("", "二、下周核心动作");
    actions.forEach((a, i) => {{
      const meta = [a.day, a.owner].filter(Boolean).join(" · ");
      lines.push(`${{String(i + 1).padStart(2, "0")}}. [${{(a.priority || "P1").toUpperCase()}}] ${{a.title}}${{meta ? `（${{meta}}）` : ""}}`);
    }});
  }}
  const meets = d.next_week_meetings || [];
  if (meets.length) {{
    lines.push("", "三、下周会议预告");
    meets.forEach(m => lines.push(`- ${{m.time}} ${{m.title}}${{m.call_as ? `｜称呼：${{m.call_as}}` : ""}}${{m.focus ? `｜${{m.focus}}` : ""}}`));
  }}
  const risks = d.risks || [];
  if (risks.length) {{
    lines.push("", "四、红灯风险与处置");
    risks.forEach(r => lines.push(`- [${{r.status || "关注风险"}}] ${{r.module}}：影响=${{r.impact}}｜处置=${{r.action}}`));
  }}
  const progs = d.progress || [];
  if (progs.length) {{
    lines.push("", "五、本周模块进展");
    progs.forEach(p => lines.push(`- [${{p.status || ""}}] ${{p.module}}：${{p.detail}}`));
  }}
  return lines.join("\\n");
}}

function renderWeeklyReportView() {{
  const list = getOrderedWeeklyReports();
  if (!list.length) return `<section class="card"><div class="empty">暂无历史工作周报</div></section>`;
  let curIdx = list.findIndex(r => r.week === state.weeklyWeek);
  if (curIdx < 0) {{ curIdx = 0; state.weeklyWeek = list[0].week; }}
  const cur = list[curIdx];
  window.__CURRENT_WEEKLY_REPORT__ = cur;
  const isDesc = state.weeklySortDir !== "asc";
  const hasPrev = isDesc ? (curIdx < list.length - 1) : (curIdx > 0);
  const hasNext = isDesc ? (curIdx > 0) : (curIdx < list.length - 1);

  const opts = list.map(r => {{
    const hl = r.data && r.data.headline ? ` · ${{r.data.headline.slice(0, 26)}}` : "";
    return `<option value="${{esc(r.week)}}" ${{r.week === cur.week ? "selected" : ""}}>${{esc(r.week)}}${{esc(hl)}}</option>`;
  }}).join("");

  const toolbar = `
    <div class="dr-toolbar">
      <div class="dr-select-group">
        <button class="pmo-btn" type="button" data-wr-step="prev" ${{hasPrev ? "" : "disabled style='opacity:.45;cursor:not-allowed'"}}>‹ 上一周</button>
        <select class="dr-select" id="weeklySelect">${{opts}}</select>
        <button class="pmo-btn" type="button" data-wr-step="next" ${{hasNext ? "" : "disabled style='opacity:.45;cursor:not-allowed'"}}>下一周 ›</button>
        <button class="sort-arrow-btn" type="button" data-toggle-weekly-sort="1" title="${{isDesc ? "当前：最新优先，点击切换最早优先" : "当前：最早优先，点击切换最新优先"}}">${{isDesc ? "↓" : "↑"}}</button>
      </div>
      <div class="dr-select-group">
        ${{cur.data ? `<button class="pmo-btn" type="button" id="copyWeeklyPlainBtn">复制纯文本</button>` : ""}}
        ${{cur.html_href ? `<a class="pmo-btn" href="${{cur.html_href}}" target="_blank">独立网页打开</a>` : ""}}
      </div>
    </div>
  `;

  if (!cur.data) {{
    const frame = cur.html_href
      ? `<section class="card" style="padding:8px"><iframe class="dr-iframe" src="${{cur.html_href}}" title="${{esc(cur.week)}} 工作周报"></iframe></section>`
      : `<section class="card"><div class="empty">该周次无可用周报内容</div></section>`;
    return toolbar + frame;
  }}

  const d = cur.data;
  const stitles = d.section_titles || {{}};
  const redlines = d.redlines || [];
  const actions = d.next_week_plan || [];
  const meets = d.next_week_meetings || [];
  const risks = d.risks || [];
  const progs = d.progress || [];
  const perf = d.performance || {{}};
  const hls = perf.highlights || [];
  const mks = perf.mistakes || [];
  const outs = cur.resolved_outputs || [];

  const cpStrip = redlines.length ? `
    <div class="cs-cp-strip">${{redlines.map((r, i) => `
      <div class="cs-cp-node ${{(r.highlight || i === 0) ? "hot" : ""}}">
        <div class="cs-cp-top"><span class="mtime">${{esc(r.date)}}</span><span class="mono" style="color:var(--accent-text);font-weight:700">${{esc(r.days || "")}}</span></div>
        <div class="cs-cp-code">${{esc(r.code || r.name)}}</div>
        <div class="cs-cp-sub">${{esc(r.short || r.name)}}</div>
      </div>`).join('<span class="cs-cp-arrow">→</span>')}}</div>` : "";

  const redHtml = redlines.length ? `
    <section class="cs-sec">
      ${{csSecHead(ICONS.flag, stitles.redlines || "下周门点与关键路径", `${{redlines.length}} 节点`)}}
      ${{cpStrip}}
      ${{redlines.map(r => {{
        const lvl = String(r.level || "P1").toUpperCase();
        const cls = lvl === "P0" ? "lvl-p0" : "lvl-p1";
        return `
          <div class="cs-row cs-red-grid">
            <span class="mono" style="font-weight:600">${{esc(r.date)}}</span>
            <div><strong>${{esc(r.name)}}</strong>${{r.note ? ` <span style="color:var(--text-secondary)">· ${{esc(r.note)}}</span>` : ""}}</div>
            <span class="lvl-badge ${{cls}}">${{esc(r.days || lvl)}}</span>
          </div>`;
      }}).join("")}}
    </section>` : "";

  const actHtml = actions.length ? `
    <section class="cs-sec">
      ${{csSecHead(ICONS.check, stitles.actions || "下周核心动作清单", `${{actions.length}} 项`)}}
      ${{actions.map((a, i) => {{
        const pr = String(a.priority || "P1").toUpperCase();
        const cls = pr === "P0" ? "lvl-p0" : (pr === "P1" ? "lvl-p1" : "st-info");
        const meta = [a.day, a.owner].filter(Boolean).join(" · ");
        return `
          <div class="cs-row cs-task-grid">
            <span class="cs-num">${{String(i + 1).padStart(2, "0")}}</span>
            <span class="lvl-badge ${{cls}}">${{esc(pr)}}</span>
            <div><div style="font-weight:500">${{esc(a.title)}}</div>${{a.deliverable ? `<div class="file-sub">验收：${{esc(a.deliverable)}}</div>` : ""}}</div>
            <span class="mtime">${{esc(meta)}}</span>
          </div>`;
      }}).join("")}}
    </section>` : "";

  const meetHtml = meets.length ? `
    <section class="cs-sec">
      ${{csSecHead(ICONS.calendar, stitles.meetings || "下周会议预告", `${{meets.length}} 场`)}}
      ${{meets.map(m => `
        <div class="cs-row cs-meta-grid">
          <span class="mono" style="color:var(--accent-text);font-weight:600">${{esc(m.time)}}</span>
          <div><strong>${{esc(m.title)}}</strong>${{m.call_as ? ` <span class="mtime">（${{esc(m.call_as)}}）</span>` : ""}}${{m.focus ? ` — <span style="color:var(--text-secondary)">${{esc(m.focus)}}</span>` : ""}}</div>
        </div>`).join("")}}
    </section>` : "";

  const riskHtml = (risks.length || progs.length) ? `
    <section class="cs-sec">
      ${{csSecHead(ICONS.alert, stitles.risks || "本周进展与红灯处置", `${{risks.length}} 风险 · ${{progs.length}} 进展`)}}
      ${{risks.map(r => `
        <div class="cs-row">
          <div class="dr-box-top">
            <strong>${{esc(r.module)}}</strong>
            <span class="dr-select-group"><span class="st-badge st-risk">${{esc(r.status || "红灯风险")}}</span><span class="mtime">${{esc([r.owner, r.due].filter(Boolean).join(" · "))}}</span></span>
          </div>
          <div class="cs-dual">
            <div><span class="cs-dual-lbl">事实与影响</span><div style="color:var(--text-secondary)">${{esc(r.impact)}}</div></div>
            <div><span class="cs-dual-lbl cs-dual-act">处置动作</span><div style="color:var(--text-secondary)">${{esc(r.action)}}</div></div>
          </div>
        </div>`).join("")}}
      ${{progs.map(p => {{
        const st = String(p.status || "正常推进");
        const cls = (st.includes("完成") || st.includes("正常")) ? "st-ok" : "st-info";
        return `
          <div class="cs-row cs-meta-grid">
            <span><span class="st-badge ${{cls}}">${{esc(st)}}</span></span>
            <div><strong>${{esc(p.module)}}</strong> — <span style="color:var(--text-secondary)">${{esc(p.detail)}}</span></div>
          </div>`;
      }}).join("")}}
    </section>` : "";

  const perfHtml = (hls.length || mks.length) ? `
    <section class="cs-sec">
      ${{csSecHead(ICONS.spark, stitles.performance || "本周表现与高频错词", `${{hls.length}} 亮点 · ${{mks.length}} 错词`)}}
      ${{hls.length ? `<ul class="dr-ul" style="margin:0 0 10px">${{hls.map(h => `<li>${{esc(h)}}</li>`).join("")}}</ul>` : ""}}
      ${{mks.map(m => `
        <div class="cs-row cs-meta-grid">
          <span><span class="st-badge st-info">${{m.dir === "zh2en" ? "中→英" : "英→中"}}</span></span>
          <div><strong>${{esc(m.src)}}</strong>${{m.bad ? ` <span class="dr-bad">[误: ${{esc(m.bad)}}]</span>` : ""}}${{m.ans ? ` → <span class="dr-ans">${{esc(m.ans)}}</span>` : ""}}</div>
        </div>`).join("")}}
    </section>` : "";

  const outHtml = outs.length ? `
    <section class="cs-sec">
      ${{csSecHead(ICONS.minutes, "本周核心产出与留档", `${{outs.length}} 份`)}}
      ${{outs.map(o => `
        <div class="cs-row" style="display:flex;align-items:center;justify-content:space-between;gap:10px">
          <div class="sched-left">
            ${{o.ext ? `<span class="ext ext-${{esc(o.ext)}}">${{esc(o.ext)}}</span>` : ""}}
            <a class="file-link truncate" href="${{o.href}}" target="_blank" ${{isPreviewableExt(o.ext) && o.rel ? `data-preview-rel="${{esc(o.rel)}}"` : ""}}>${{esc(o.label)}}</a>
          </div>
          <span class="actions">
            ${{o.abs ? `<button class="copy-btn" type="button" data-path="${{esc(o.abs)}}">复制路径</button>` : ""}}
          </span>
        </div>`).join("")}}
    </section>` : "";

  return toolbar + `
    <article class="cs-sheet">
      <header class="cs-head">
        <div class="cs-kicker"><span class="st-badge st-info">工作周报</span><span class="mtime">${{esc(cur.week)}}${{d.period ? ` · ${{esc(d.period)}}` : ""}}</span></div>
        <h2 class="cs-h1">${{esc(d.title || `${{cur.week}} 工作周报`)}}</h2>
        ${{d.headline ? `<p class="cs-lead">${{esc(d.headline)}}</p>` : ""}}
      </header>
      ${{redHtml}}${{actHtml}}${{meetHtml}}${{riskHtml}}${{perfHtml}}${{outHtml}}
    </article>`;
}}

function openPreviewModal(rel) {{
  const f = PORTAL.files.find(x => x.rel === rel);
  if (!f) return;
  const ext = String(f.ext || "").toUpperCase();
  const modal = document.getElementById("previewModal");
  const card = document.getElementById("previewModalCard");
  let bodyHtml = "";
  let copyText = "";

  if (PREVIEW_IFRAME_EXTS.has(ext)) {{
    bodyHtml = `<iframe class="preview-iframe" src="${{f.href}}" title="${{esc(f.name)}}"></iframe>`;
  }} else if (PREVIEW_IMG_EXTS.has(ext)) {{
    bodyHtml = `<div class="preview-img-wrap"><img class="preview-img" src="${{f.href}}" alt="${{esc(f.name)}}" /></div>`;
  }} else if (PREVIEW_TEXT_EXTS.has(ext)) {{
    copyText = (PORTAL.previews && PORTAL.previews[f.rel]) || "";
    const monoCls = (ext === "JSON" || ext === "CSV") ? " mono-view" : "";
    bodyHtml = `<pre class="preview-text${{monoCls}}" id="previewTextBody">${{esc(copyText || "未能加载内置文本预览，请点击右上角「外部程序打开」。")}}</pre>`;
  }} else {{
    return;
  }}

  window.__CURRENT_PREVIEW_TEXT__ = copyText;
  const extOpenBtn = IN_SHELL
    ? `<button class="pmo-btn" type="button" data-open-external="${{esc(f.abs)}}">外部程序打开</button>`
    : `<a class="pmo-btn" href="${{f.href}}" target="_blank">新标签打开</a>`;

  card.innerHTML = `
    <div class="preview-head">
      <div class="preview-title-wrap">
        <span class="ext ext-${{esc(ext)}}">${{esc(ext)}}</span>
        <span class="preview-title truncate" title="${{esc(f.rel)}}">${{esc(f.name)}}</span>
      </div>
      <div class="actions">
        ${{copyText ? `<button class="pmo-btn" type="button" id="copyPreviewTextBtn">复制全文</button>` : ""}}
        <button class="pmo-btn" type="button" data-path="${{esc(f.abs)}}">复制路径</button>
        ${{extOpenBtn}}
        <button class="pmo-btn" type="button" id="closePreviewBtn">关闭</button>
      </div>
    </div>
    <div class="preview-body">${{bodyHtml}}</div>
  `;
  modal.classList.add("open");
}}

function closePreviewModal() {{
  const modal = document.getElementById("previewModal");
  if (modal) {{
    modal.classList.remove("open");
    document.getElementById("previewModalCard").innerHTML = "";
  }}
}}

let pendingTrashRel = "";
function openTrashModal(rel) {{
  const f = PORTAL.files.find(x => x.rel === rel);
  if (!f) return;
  pendingTrashRel = rel;
  const modal = document.getElementById("trashModal");
  document.getElementById("trashModalCard").innerHTML = `
    <h3 class="confirm-title">确认移入 Windows 回收站？</h3>
    <div class="confirm-path">${{esc(f.rel)}}</div>
    <p class="confirm-note">文件 <strong>${{esc(f.name)}}</strong> 将安全移入系统回收站，可随时还原，不会永久删除。</p>
    <div class="confirm-actions">
      <button class="pmo-btn" type="button" id="cancelTrashBtn">取消</button>
      <button class="btn-danger" type="button" id="confirmTrashBtn">确认移入回收站</button>
    </div>
  `;
  modal.classList.add("open");
}}

function closeTrashModal() {{
  pendingTrashRel = "";
  const modal = document.getElementById("trashModal");
  if (modal) modal.classList.remove("open");
}}

window.__helmOnTrashResult = function(ok, rel) {{
  closeTrashModal();
  if (ok) {{
    PORTAL.files = PORTAL.files.filter(f => f.rel !== rel);
    if (PORTAL.previews) delete PORTAL.previews[rel];
    renderAll();
    showToast("已移入 Windows 回收站");
  }} else {{
    showToast("移入回收站失败，请检查文件是否被占用");
  }}
}};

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

  if (state.view === "__calendar__") {{
    titleEl.textContent = "工作日程";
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

  if (state.view === "__weekly__" && HAS_WEEKLY) {{
    titleEl.textContent = `工作周报 · ${{state.weeklyWeek || PORTAL.weeklyReports[0].week}}`;
    rightEl.innerHTML = `<span class="mtime">共 ${{PORTAL.weeklyReports.length}} 篇周报</span><button class="pmo-btn" type="button" data-jump="home">返回首页</button>`;
    mainEl.innerHTML = renderWeeklyReportView();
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
  let rows = (hasMultiSources && state.fileSource)
    ? baseRows.filter(f => (f.raw_cat || f.cat) === state.fileSource)
    : baseRows.slice();

  const isMinutesView = state.view === minutesCat && Boolean(minutesCat);
  const isTranscriptView = state.view === transcriptCat && Boolean(transcriptCat);
  let topBar = "";

  if (isMinutesView || isTranscriptView) {{
    const allSeries = Array.from(new Set(baseRows.map(f => (f.sub || "").split("/")[0]).filter(Boolean))).sort((a, b) => a.localeCompare(b, "zh-CN"));
    if (state.minutesSeries && !allSeries.includes(state.minutesSeries)) state.minutesSeries = "";
    const mq = state.minutesQuery.trim().toLowerCase();
    if (mq) {{
      rows = rows.filter(f => {{
        const pv = (PORTAL.previews && PORTAL.previews[f.rel]) || "";
        return `${{f.name}} ${{f.sub}} ${{f.biz_date}} ${{pv.slice(0, 6000)}}`.toLowerCase().includes(mq);
      }});
    }}
    if (state.minutesSeries) {{
      rows = rows.filter(f => (f.sub || "").split("/")[0] === state.minutesSeries);
    }}
    if (state.minutesDate) {{
      rows = rows.filter(f => (f.biz_date || (f.mtime || "").slice(0, 10)) === state.minutesDate);
    }}
    if (isMinutesView && state.minutesLang !== "all") {{
      rows = rows.filter(f => {{
        const low = f.name.toLowerCase();
        return state.minutesLang === "zh"
          ? (low.includes("中文") || low.includes("_cn") || low.includes("_zh"))
          : (low.includes("英文") || low.includes("_en"));
      }});
    }}

    let missingBanner = "";
    if (isMinutesView) {{
      const miss = PORTAL.missingMinutes || [];
      if (!miss.length) {{
        missingBanner = `<div class="dr-toolbar" style="padding:8px 12px;border-radius:10px;background:var(--ok-bg);border:1px solid var(--ok-bd);color:var(--ok-fg);font-size:12.5px;font-weight:600"><span>✓ 全部转录均已补齐中英文纪要</span></div>`;
      }} else {{
        const cmd = "请帮我补齐以下会议纪要：\\n" + miss.map(x => `- ${{x.date}} ${{x.meeting}}（${{[x.missing_cn ? "缺中文" : "", x.missing_en ? "缺英文" : ""].filter(Boolean).join("/")}}，转录：${{x.transcript}}）`).join("\\n");
        const tags = miss.slice(0, 4).map(x => `
          <span style="display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:6px;background:var(--bg-surface);border:1px solid var(--warn-bd);font-size:12px">
            <span class="mono">${{esc(x.date)}}</span>
            <strong>${{esc(x.meeting)}}</strong>
            ${{x.missing_cn ? `<span class="st-badge st-risk">缺中文</span>` : ""}}
            ${{x.missing_en ? `<span class="st-badge st-warn">缺英文</span>` : ""}}
          </span>`).join("");
        missingBanner = `
          <div class="dr-toolbar" style="padding:10px 13px;border-radius:10px;background:var(--warn-bg);border:1px solid var(--warn-bd);color:var(--warn-fg);gap:10px;align-items:center">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;flex:1;min-width:0">
              <strong style="font-size:12.5px;white-space:nowrap">查漏补缺 · 发现 ${{miss.length}} 场缺失纪要</strong>
              ${{tags}}
              ${{miss.length > 4 ? `<span class="mtime">等共 ${{miss.length}} 场</span>` : ""}}
            </div>
            <button class="copy-btn" type="button" data-copy-text="${{esc(cmd)}}" style="border-color:var(--warn-bd);color:var(--warn-fg);font-weight:600">复制补齐指令</button>
          </div>`;
      }}
    }}

    const seriesOpts = `<option value="">全部会议 (${{allSeries.length}})</option>`
      + allSeries.map(s => `<option value="${{esc(s)}}" ${{state.minutesSeries === s ? "selected" : ""}}>${{esc(s)}}</option>`).join("");
    const langSeg = isMinutesView ? `
      <div class="seg-group sm">
        <button class="seg-btn ${{state.minutesLang === "all" ? "active" : ""}}" type="button" data-min-lang="all">全部</button>
        <button class="seg-btn ${{state.minutesLang === "zh" ? "active" : ""}}" type="button" data-min-lang="zh">中文</button>
        <button class="seg-btn ${{state.minutesLang === "en" ? "active" : ""}}" type="button" data-min-lang="en">英文</button>
      </div>` : "";
    const hasFilter = Boolean(state.minutesQuery || state.minutesSeries || state.minutesDate || (isMinutesView && state.minutesLang !== "all"));

    topBar = `
      ${{missingBanner}}
      <div class="plan-toolbar">
        <input class="people-search" id="minutesSearch" type="search" value="${{esc(state.minutesQuery)}}" placeholder="搜会议名 / 文件名 / 纪要正文关键词..." autocomplete="off" />
        <div class="dr-select-group">
          <select class="dr-select" id="minutesSeriesSelect" style="max-width:220px">${{seriesOpts}}</select>
          <input class="dr-select" id="minutesDateInput" type="date" value="${{esc(state.minutesDate)}}" style="width:142px;font-family:var(--font-mono)" title="按日期筛选" />
          ${{langSeg}}
          ${{hasFilter ? `<button class="pmo-btn" type="button" id="clearMinutesFilterBtn">清空筛选</button>` : ""}}
        </div>
      </div>`;
  }} else if (hasMultiSources) {{
    topBar = `
      <div class="people-toolbar">
        <div class="seg-group">
          <button class="seg-btn ${{state.fileSource === "" ? "active" : ""}}" type="button" data-file-src="">全部<span class="seg-cnt">${{baseRows.length}}</span></button>
          ${{sources.map(s => {{
            const cnt = baseRows.filter(f => (f.raw_cat || f.cat) === s).length;
            return `<button class="seg-btn ${{state.fileSource === s ? "active" : ""}}" type="button" data-file-src="${{esc(s)}}">${{esc(s)}}<span class="seg-cnt">${{cnt}}</span></button>`;
          }}).join("")}}
        </div>
      </div>`;
  }}
  titleEl.textContent = state.view === "__all__" ? "全部文件" : state.view;
  rightEl.innerHTML = `<span class="mtime">${{rows.length}} 个文件</span><button class="pmo-btn" type="button" data-jump="home">返回首页</button>`;
  mainEl.innerHTML = topBar + renderFileTable(rows);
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
  state.minutesQuery = "";
  state.minutesSeries = "";
  state.minutesDate = "";
  state.minutesLang = "all";
  document.getElementById("search").value = "";
  state.view = btn.dataset.view;
  renderAll();
}});

document.addEventListener("click", e => {{
  if (!e.target.closest("#projectSwitcherBtn") && !e.target.closest("#projectPopover")) {{
    projPop.classList.remove("open");
  }}
  if (state.dailyCalOpen && !e.target.closest(".dp-wrap")) {{
    state.dailyCalOpen = false;
    const pop = document.getElementById("dailyCalPopover");
    if (pop) pop.classList.remove("open");
  }}
  if (e.target.id === "briefModal" || e.target.closest("#closeBriefBtn")) {{
    closeBriefModal();
    return;
  }}
  if (e.target.id === "previewModal" || e.target.closest("#closePreviewBtn")) {{
    closePreviewModal();
    return;
  }}
  if (e.target.id === "trashModal" || e.target.closest("#cancelTrashBtn")) {{
    closeTrashModal();
    return;
  }}
  if (e.target.closest("#confirmTrashBtn") && pendingTrashRel) {{
    postShellMsg(`file:trash:${{pendingTrashRel}}`);
    return;
  }}
  const previewLink = e.target.closest("[data-preview-rel]");
  if (previewLink && !e.ctrlKey && !e.metaKey && !e.shiftKey) {{
    e.preventDefault();
    openPreviewModal(previewLink.dataset.previewRel);
    return;
  }}
  const extBtn = e.target.closest("[data-open-external]");
  if (extBtn) {{
    postShellMsg(`open:external:${{extBtn.dataset.openExternal}}`);
    return;
  }}
  const trashBtn = e.target.closest("button[data-trash-rel]");
  if (trashBtn) {{
    openTrashModal(trashBtn.dataset.trashRel);
    return;
  }}
  if (e.target.closest("#copyPreviewTextBtn")) {{
    copyToClipboard(window.__CURRENT_PREVIEW_TEXT__ || "", `已复制全文（${{(window.__CURRENT_PREVIEW_TEXT__ || "").length}} 字）`);
    return;
  }}
  const fuCopyBtn = e.target.closest("button[data-copy-followup]");
  if (fuCopyBtn) {{
    const list = window.__CURRENT_DAILY_FOLLOWUPS__ || [];
    const item = list[Number(fuCopyBtn.dataset.copyFollowup)];
    if (item && item.message) {{
      copyToClipboard(item.message, `已复制发给 ${{item.recipient || "对方"}} 的微信`);
    }}
    return;
  }}
  if (e.target.closest("#copyDailyPlainBtn") && window.__CURRENT_DAILY_REPORT__) {{
    const txt = formatDailyPlainText(window.__CURRENT_DAILY_REPORT__);
    copyToClipboard(txt, `已复制日报纯文本（${{txt.length}} 字）`);
    return;
  }}
  if (e.target.closest("#copyWeeklyPlainBtn") && window.__CURRENT_WEEKLY_REPORT__) {{
    const txt = formatWeeklyPlainText(window.__CURRENT_WEEKLY_REPORT__);
    copyToClipboard(txt, `已复制周报纯文本（${{txt.length}} 字）`);
    return;
  }}
  if (e.target.closest("#copyPlanSummaryBtn")) {{
    const rows = window.__CURRENT_PLAN_ROWS__ || [];
    const lines = [`【${{PORTAL.majorPlan.title || "项目计划"}}${{state.planProgram ? ` · ${{state.planProgram}}` : ""}}】`];
    rows.forEach(m => lines.push(`- [${{m.level}}] ${{m.program ? `${{m.program}} ` : ""}}${{m.code}} ${{m.name}}｜预测：${{m.forecast_date || m.baseline_date || "-"}}｜${{m.status || ""}}`));
    copyToClipboard(lines.join("\\n"), `已复制 ${{rows.length}} 条门点摘要`);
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
  const fileColTh = e.target.closest("th[data-file-col]");
  if (fileColTh) {{
    const col = fileColTh.dataset.fileCol;
    if (state.fileSortCol === col) {{
      state.fileSortDir = state.fileSortDir === "asc" ? "desc" : "asc";
    }} else {{
      state.fileSortCol = col;
      state.fileSortDir = col === "date" ? "desc" : "asc";
    }}
    renderMain();
    return;
  }}
  if (e.target.closest("[data-toggle-recent-sort]")) {{
    state.recentSortDir = state.recentSortDir === "desc" ? "asc" : "desc";
    renderMain();
    return;
  }}
  const planColTh = e.target.closest("th[data-plan-col]");
  if (planColTh) {{
    const col = planColTh.dataset.planCol;
    if (state.planSortCol === col) {{
      state.planSortDir = state.planSortDir === "asc" ? "desc" : "asc";
    }} else {{
      state.planSortCol = col;
      state.planSortDir = "asc";
    }}
    renderMain();
    return;
  }}
  if (e.target.closest("#dailyDateBtn")) {{
    state.dailyCalOpen = !state.dailyCalOpen;
    if (state.dailyCalOpen) {{
      const d = parseIso(state.dailyDate || PORTAL.today);
      state.dailyCalYear = d.getFullYear();
      state.dailyCalMonth = d.getMonth() + 1;
    }}
    renderMain();
    return;
  }}
  const dpMonthBtn = e.target.closest("button[data-dp-month]");
  if (dpMonthBtn) {{
    const delta = Number(dpMonthBtn.dataset.dpMonth);
    const curD = new Date((state.dailyCalYear || parseIso(state.dailyDate || PORTAL.today).getFullYear()), ((state.dailyCalMonth || (parseIso(state.dailyDate || PORTAL.today).getMonth() + 1)) - 1) + delta, 1);
    state.dailyCalYear = curD.getFullYear();
    state.dailyCalMonth = curD.getMonth() + 1;
    state.dailyCalOpen = true;
    renderMain();
    return;
  }}
  const dpPickBtn = e.target.closest("button[data-dp-pick]");
  if (dpPickBtn) {{
    state.dailyDate = dpPickBtn.dataset.dpPick;
    state.dailyCalOpen = false;
    renderMain();
    return;
  }}
  const minLangBtn = e.target.closest("button[data-min-lang]");
  if (minLangBtn) {{
    state.minutesLang = minLangBtn.dataset.minLang;
    renderMain();
    return;
  }}
  if (e.target.closest("#clearMinutesFilterBtn")) {{
    state.minutesQuery = "";
    state.minutesSeries = "";
    state.minutesDate = "";
    state.minutesLang = "all";
    renderMain();
    return;
  }}
  if (e.target.closest("button[data-dp-latest]") && HAS_DAILY) {{
    const list = getOrderedDailyReports();
    state.dailyDate = list[0].date;
    state.dailyCalOpen = false;
    renderMain();
    return;
  }}
  if (e.target.closest("[data-toggle-weekly-sort]")) {{
    state.weeklySortDir = state.weeklySortDir === "desc" ? "asc" : "desc";
    renderMain();
    return;
  }}
  const drStepBtn = e.target.closest("button[data-dr-step]");
  if (drStepBtn && HAS_DAILY) {{
    const list = getOrderedDailyReports();
    const idx = list.findIndex(r => r.date === state.dailyDate);
    const step = drStepBtn.dataset.drStep === "prev" ? 1 : -1;
    const nextIdx = idx + step;
    if (idx >= 0 && nextIdx >= 0 && nextIdx < list.length) {{
      state.dailyDate = list[nextIdx].date;
      state.dailyCalOpen = false;
      renderMain();
    }}
    return;
  }}
  const wrStepBtn = e.target.closest("button[data-wr-step]");
  if (wrStepBtn && HAS_WEEKLY) {{
    const list = getOrderedWeeklyReports();
    const idx = list.findIndex(r => r.week === state.weeklyWeek);
    const isDesc = state.weeklySortDir !== "asc";
    const step = wrStepBtn.dataset.wrStep === "prev" ? (isDesc ? 1 : -1) : (isDesc ? -1 : 1);
    const nextIdx = idx + step;
    if (idx >= 0 && nextIdx >= 0 && nextIdx < list.length) {{
      state.weeklyWeek = list[nextIdx].week;
      renderMain();
    }}
    return;
  }}
  const emailBtn = e.target.closest("button.email-btn[data-copy-email]");
  if (emailBtn) {{
    copyToClipboard(emailBtn.dataset.copyEmail, "已复制邮箱");
    return;
  }}
  const copyBtn = e.target.closest("button.copy-btn[data-path], button.pmo-btn[data-path]");
  if (copyBtn) {{
    copyToClipboard(copyBtn.dataset.path, "已复制文件路径");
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
  }} else if (e.target && e.target.id === "minutesSearch") {{
    state.minutesQuery = e.target.value;
    const pos = e.target.selectionStart;
    renderMain();
    const nextInput = document.getElementById("minutesSearch");
    if (nextInput) {{
      nextInput.focus();
      try {{ nextInput.setSelectionRange(pos, pos); }} catch {{}}
    }}
  }}
}});

document.addEventListener("change", e => {{
  if (e.target && e.target.id === "weeklySelect") {{
    state.weeklyWeek = e.target.value;
    renderMain();
  }} else if (e.target && e.target.id === "minutesSeriesSelect") {{
    state.minutesSeries = e.target.value;
    renderMain();
  }} else if (e.target && e.target.id === "minutesDateInput") {{
    state.minutesDate = e.target.value;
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
    closePreviewModal();
    closeTrashModal();
    state.dailyCalOpen = false;
    const dpPop = document.getElementById("dailyCalPopover");
    if (dpPop) dpPop.classList.remove("open");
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
    weekly_reports = _scan_weekly_reports(root_path, items)
    previews = _collect_previews(items)
    missing_minutes = _find_missing_minutes(items)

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
        weekly_reports=weekly_reports,
        previews=previews,
        missing_minutes=missing_minutes,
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
        "weekly_report_count": len(weekly_reports),
    }

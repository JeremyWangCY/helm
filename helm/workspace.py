"""Workspace initialization, changelog maintenance, and missing minutes scanner."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

STANDARD_DIRS: tuple[str, ...] = (
    "会议转录",
    "会议纪要",
    "项目表格",
    "汇报材料",
    "学习资料",
)

TRANSCRIPT_EXTENSIONS: tuple[str, ...] = (".md", ".txt")
CN_MINUTES_SUFFIX = "_中文纪要.md"
EN_MINUTES_SUFFIX = "_英文纪要.md"


def _escape_md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\r\n", " ").replace("\n", " ").strip()


LAYOUT = ".helm-workspace.json"
KEYS = ("transcripts", "minutes", "tables", "reports", "study")
EN_DIRS = ("Transcripts", "Minutes", "Tables", "Reports", "Study")
OUTPUTS = ("both", "zh", "en")


def layout(root: str | Path, language=None, output=None, folders=None) -> dict:
    path = Path(root).expanduser().resolve()
    marker = path / LAYOUT
    existing = marker.is_file()
    saved = json.loads(marker.read_text(encoding="utf-8-sig")) if existing else {}
    if not isinstance(saved, dict):
        raise ValueError("Invalid workspace metadata")
    lang = language or saved.get("language", "zh")
    mode = output or saved.get("output", "both")
    if lang not in ("zh", "en") or mode not in OUTPUTS:
        raise ValueError("Invalid workspace language or output")
    names = dict(zip(KEYS, EN_DIRS if lang == "en" else STANDARD_DIRS))
    for mapping in (saved.get("folders", {}), folders or {}):
        if not isinstance(mapping, dict) or mapping.keys() - names.keys():
            raise ValueError(f"Folder keys must be one of {KEYS}")
        names.update(mapping)
    for name in names.values():
        if (not isinstance(name, str) or not name.strip(" .") or name != name.strip()
                or any(c in name for c in '/\\:*?"<>|\r\n') or name.endswith(".")
                or (path / name).resolve().parent != path):
            raise ValueError("Use a single folder name inside the workspace")
    reserved = {LAYOUT, "readme.md", "changelog.md", "变更日志.md"}
    if len(reserved | {v.casefold() for v in names.values()}) != len(reserved) + len(names):
        raise ValueError("Workspace folder names must be distinct")
    result = {"language": lang, "output": mode, "folders": names}
    if existing and (language or output or folders) and result != saved:
        raise ValueError(f"Existing layout preserved. Review {marker} before changing settings.")
    return result


def init_project(root: str | Path, project_name: str, *, language=None, output=None, folders=None) -> dict:
    """Create missing files only. A project name never adds a path component."""
    base = Path(root).expanduser().resolve()
    settings = layout(base, language, output, folders)
    names = settings["folders"]
    en = settings["language"] == "en"
    log = "CHANGELOG.md" if en else "变更日志.md"
    if not (base / LAYOUT).exists():
        other = STANDARD_DIRS if en else EN_DIRS
        if any((base / name).is_dir() and name not in names.values() for name in other[:2]):
            raise ValueError("Existing folders detected. Match their language or supply explicit folder names.")
    base.mkdir(parents=True, exist_ok=True)
    created_dirs, created_files = [], []
    for name in names.values():
        if not (base / name).is_dir():
            (base / name).mkdir()
            created_dirs.append(name)
    heading = "Workspace" if en else "目录结构"
    labels = KEYS if en else STANDARD_DIRS
    rows = [f"- {label} → `{names[key]}/`" for label, key in zip(labels, KEYS)]
    title = "Change log" if en else "变更日志"
    files = {
        LAYOUT: json.dumps(settings, ensure_ascii=False, indent=2) + "\n",
        "README.md": f"# {project_name}\n\n## {heading}\n\n" + "\n".join(rows + [f"- {log}"]) + "\n",
        log: f"# {project_name} · {title}\n",
    }
    for name, content in files.items():
        dest = base / name
        if dest.is_symlink():
            raise ValueError(f"Refusing symlink: {name}")
        if not dest.exists():
            with dest.open("x", encoding="utf-8") as stream:
                stream.write(content)
            created_files.append(name)
    if log in created_files:
        append_changelog(base, "Init" if en else "初始化", ", ".join(created_dirs + created_files),
                         "Workspace initialized" if en else "初始化工作空间")
    return {"root": str(base), "project_name": project_name, "created_dirs": created_dirs,
            "created_files": created_files, **settings}


def append_changelog(
    root: str | Path,
    category: str,
    targets: str,
    summary: str,
    note: str = "",
    date_str: str | None = None,
    time_str: str | None = None,
) -> dict[str, Any]:
    """Prepend a concise entry to 变更日志.md in reverse chronological order."""
    root_path = Path(root).expanduser().resolve()
    root_path.mkdir(parents=True, exist_ok=True)
    en = layout(root_path)["language"] == "en"
    changelog_path = root_path / ("CHANGELOG.md" if en else "变更日志.md")
    if changelog_path.is_symlink():
        raise ValueError("Refusing to write through a changelog symlink")
    header = "| Time | Type | Files | Summary | Note |" if en else "| 时间 | 类型 | 涉及文件 / 目录 | 变更摘要与来源 | 备注 |"

    now = datetime.now()
    date_val = date_str or now.strftime("%Y-%m-%d")
    time_val = time_str or now.strftime("%H:%M")

    row = (
        f"| {_escape_md_cell(time_val)} "
        f"| {_escape_md_cell(category)} "
        f"| {_escape_md_cell(targets)} "
        f"| {_escape_md_cell(summary)} "
        f"| {_escape_md_cell(note)} |"
    )

    lines = (changelog_path.read_text(encoding="utf-8-sig").splitlines()
             if changelog_path.exists() else ["# Change log" if en else "# 变更日志"])
    date_heading = f"## {date_val}"

    # Case 1: Today's date section already exists -> insert right after table separator row.
    heading_idx = None
    for idx, line in enumerate(lines):
        if line.strip() == date_heading:
            heading_idx = idx
            break

    if heading_idx is not None:
        insert_idx = None
        for idx in range(heading_idx + 1, len(lines)):
            stripped = lines[idx].strip()
            if stripped.startswith("## "):
                break
            if stripped.startswith("|") and "---" in stripped:
                insert_idx = idx + 1
                break
        if insert_idx is not None:
            lines.insert(insert_idx, row)
        else:
            lines.insert(heading_idx + 1, "")
            lines.insert(heading_idx + 2, header)
            lines.insert(heading_idx + 3, "| :--- | :--- | :--- | :--- | :--- |")
            lines.insert(heading_idx + 4, row)
    else:
        # Case 2: Insert new date section before the first existing ## heading (or at end).
        first_section_idx = None
        for idx, line in enumerate(lines):
            if line.strip().startswith("## "):
                first_section_idx = idx
                break

        new_block = [
            date_heading,
            "",
            header,
            "| :--- | :--- | :--- | :--- | :--- |",
            row,
            "",
        ]
        if first_section_idx is not None:
            lines[first_section_idx:first_section_idx] = new_block
        else:
            if lines and lines[-1].strip() != "":
                lines.append("")
            lines.extend(new_block[:-1])

    changelog_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return {
        "path": str(changelog_path),
        "date": date_val,
        "time": time_val,
        "row": row,
    }


def list_missing_minutes(root: str | Path) -> dict[str, Any]:
    """Scan 会议转录/ and identify transcripts missing Chinese or English minutes."""
    root_path = Path(root).expanduser().resolve()
    settings = layout(root_path)
    transcripts_dir = root_path / settings["folders"]["transcripts"]
    minutes_dir = root_path / settings["folders"]["minutes"]

    if not transcripts_dir.is_dir():
        return {
            "root": str(root_path),
            "transcripts_dir_exists": False, "ok": False, "error": "Missing transcripts directory",
            "total_transcripts": 0,
            "missing": [],
        }

    transcript_files = sorted(
        p
        for p in transcripts_dir.iterdir()
        if p.is_file() and p.suffix.lower() in TRANSCRIPT_EXTENSIONS
    )

    missing: list[dict[str, Any]] = []
    for tf in transcript_files:
        stem = tf.stem
        cn_path = minutes_dir / f"{stem}{CN_MINUTES_SUFFIX}"
        en_path = minutes_dir / f"{stem}{EN_MINUTES_SUFFIX}"
        missing_cn = settings["output"] != "en" and not cn_path.is_file()
        missing_en = settings["output"] != "zh" and not en_path.is_file()
        if missing_cn or missing_en:
            missing.append(
                {
                    "transcript": tf.name,
                    "transcript_path": str(tf),
                    "missing_cn": missing_cn,
                    "missing_en": missing_en,
                    "expected_cn": str(cn_path),
                    "expected_en": str(en_path),
                }
            )

    return {
        "root": str(root_path),
        "transcripts_dir_exists": True,
        "output": settings["output"],
        "total_transcripts": len(transcript_files),
        "missing_count": len(missing),
        "missing": missing,
    }

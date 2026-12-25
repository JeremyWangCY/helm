"""Workspace initialization, changelog maintenance, and missing minutes scanner."""

from __future__ import annotations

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


def init_project(root: str | Path, project_name: str) -> dict[str, Any]:
    """Create standard workspace directories, README.md, and 变更日志.md."""
    root_path = Path(root).expanduser().resolve()
    root_path.mkdir(parents=True, exist_ok=True)

    created_dirs: list[str] = []
    for name in STANDARD_DIRS:
        target = root_path / name
        if not target.exists():
            target.mkdir(parents=True, exist_ok=True)
            created_dirs.append(name)

    created_files: list[str] = []
    readme_path = root_path / "README.md"
    if not readme_path.exists():
        readme_content = f"""# {project_name}

## 目录结构

| 目录 / 文件 | 用途 |
| :--- | :--- |
| `会议转录/` | 原始会议转录文件，命名 `<会议名>_YYYY-MM-DD.md` |
| `会议纪要/` | 双语分文件纪要：`<会议名>_YYYY-MM-DD_中文纪要.md` 与 `_英文纪要.md` |
| `项目表格/` | 进度计划、问题清单、BOM 与追踪台账 |
| `汇报材料/` | 周报、评审 PPT 与对外汇报文件 |
| `学习资料/` | 术语表、系统图解与复盘笔记 |
| `变更日志.md` | 按时间倒序记录全部文件新增、修改、归位与纪要产出 |
"""
        readme_path.write_text(readme_content, encoding="utf-8")
        created_files.append("README.md")

    changelog_path = root_path / "变更日志.md"
    if not changelog_path.exists():
        now = datetime.now()
        date_str = now.strftime("%Y-%m-%d")
        time_str = now.strftime("%H:%M")
        changelog_content = f"""# {project_name} 变更与文件留档日志

> 凡经手的新增、修改、移动/重命名、交付文件归档及自动生成的会议纪要，均按时间倒序记录于此。

## {date_str}

| 时间 | 类型 | 涉及文件 / 目录 | 变更摘要与来源 | 备注 |
| :--- | :--- | :--- | :--- | :--- |
| {time_str} | 初始化 | `会议转录/`、`会议纪要/`、`项目表格/`、`汇报材料/`、`学习资料/`、`README.md` | 初始化标准工作区目录与留档规范 | 由 Helm 自动生成 |
"""
        changelog_path.write_text(changelog_content, encoding="utf-8")
        created_files.append("变更日志.md")

    return {
        "root": str(root_path),
        "project_name": project_name,
        "created_dirs": created_dirs,
        "created_files": created_files,
    }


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
    changelog_path = root_path / "变更日志.md"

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

    if not changelog_path.exists():
        content = (
            "# 变更与文件留档日志\n\n"
            "> 凡经手的新增、修改、移动/重命名、交付文件归档及自动生成的会议纪要，均按时间倒序记录于此。\n\n"
            f"## {date_val}\n\n"
            "| 时间 | 类型 | 涉及文件 / 目录 | 变更摘要与来源 | 备注 |\n"
            "| :--- | :--- | :--- | :--- | :--- |\n"
            f"{row}\n"
        )
        changelog_path.write_text(content, encoding="utf-8")
        return {
            "path": str(changelog_path),
            "date": date_val,
            "time": time_val,
            "row": row,
        }

    lines = changelog_path.read_text(encoding="utf-8-sig").splitlines()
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
            lines.insert(heading_idx + 2, "| 时间 | 类型 | 涉及文件 / 目录 | 变更摘要与来源 | 备注 |")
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
            "| 时间 | 类型 | 涉及文件 / 目录 | 变更摘要与来源 | 备注 |",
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
    transcripts_dir = root_path / "会议转录"
    minutes_dir = root_path / "会议纪要"

    if not transcripts_dir.is_dir():
        return {
            "root": str(root_path),
            "transcripts_dir_exists": False,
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
        missing_cn = not cn_path.is_file()
        missing_en = not en_path.is_file()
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
        "total_transcripts": len(transcript_files),
        "missing_count": len(missing),
        "missing": missing,
    }

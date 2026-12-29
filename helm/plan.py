"""AI-driven Major Plan (project milestones) storage for Helm (pure Python stdlib).

Stores milestone entries in ~/.helm/major_plan.json (UTF-8 without BOM)
and supports HELM_MAJOR_PLAN environment variable override.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
from pathlib import Path
import tempfile
from typing import Any

VALID_LEVELS = ("P0", "P1", "P2")


def get_plan_path(explicit_path: str | Path | None = None) -> Path:
    if explicit_path:
        return Path(explicit_path).expanduser()
    env_path = os.environ.get("HELM_MAJOR_PLAN", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".helm" / "major_plan.json"


def _parse_optional_date(val: Any) -> dt.date | None:
    text = str(val or "").strip()
    if not text:
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def _normalize_level(val: Any) -> str:
    lvl = str(val or "").strip().upper()
    return lvl if lvl in VALID_LEVELS else "P1"


def _normalize_milestone(raw: dict[str, Any], idx: int = 0) -> dict[str, Any]:
    name = str(raw.get("name", "")).strip()
    if not name:
        raise ValueError("Milestone name must not be empty")
    code = str(raw.get("code", "")).strip() or f"M{idx + 1}"
    baseline = str(raw.get("baseline_date", "")).strip()
    forecast = str(raw.get("forecast_date", "")).strip() or baseline
    status = str(raw.get("status", "")).strip() or "未开始"
    return {
        "program": str(raw.get("program", "")).strip(),
        "code": code,
        "name": name,
        "level": _normalize_level(raw.get("level")),
        "phase": str(raw.get("phase", "")).strip(),
        "baseline_date": baseline,
        "forecast_date": forecast,
        "status": status,
        "notes": str(raw.get("notes", "")).strip(),
    }


def _enrich_plan(data: dict[str, Any], today: dt.date) -> dict[str, Any]:
    raw_items = data.get("milestones", [])
    if not isinstance(raw_items, list):
        raw_items = []

    programs: list[str] = []
    milestones: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        try:
            m = _normalize_milestone(item, idx)
        except ValueError:
            continue
        if m["program"] and m["program"] not in programs:
            programs.append(m["program"])
        b_date = _parse_optional_date(m["baseline_date"])
        f_date = _parse_optional_date(m["forecast_date"]) or b_date
        delay_days = (f_date - b_date).days if (b_date and f_date) else 0
        days_to_go = (f_date - today).days if f_date else None
        m["delay_days"] = delay_days
        m["days_to_go"] = days_to_go
        milestones.append(m)

    milestones.sort(key=lambda m: (m["forecast_date"] or m["baseline_date"] or "9999-99-99", m["level"], m["program"], m["code"]))

    default_program = str(data.get("default_program", "")).strip()
    if default_program and default_program not in programs:
        default_program = programs[0] if programs else ""
    elif not default_program and programs:
        default_program = programs[0]

    completed = sum(1 for m in milestones if m["status"] == "已完成")
    in_progress = sum(1 for m in milestones if m["status"] == "进行中")
    delayed = sum(
        1
        for m in milestones
        if m["status"] != "已完成" and (m["status"] == "延期风险" or (m["delay_days"] or 0) > 0)
    )
    open_items = [m for m in milestones if m["status"] != "已完成"]
    primary_open = [m for m in open_items if m["program"] == default_program] if default_program else open_items
    next_p0 = next((m for m in primary_open if m["level"] == "P0"), None) or next(
        (m for m in open_items if m["level"] == "P0"), None
    )
    upcoming = (primary_open or open_items)[:6]

    return {
        "project_code": str(data.get("project_code", "")).strip(),
        "title": str(data.get("title", "")).strip() or "项目主计划",
        "updated_at": str(data.get("updated_at", "")).strip(),
        "default_program": default_program,
        "programs": programs,
        "milestones": milestones,
        "summary": {
            "total": len(milestones),
            "completed": completed,
            "in_progress": in_progress,
            "delayed": delayed,
            "next_p0": copy.deepcopy(next_p0),
            "upcoming": copy.deepcopy(upcoming),
        },
    }


def load_major_plan(
    plan_path: str | Path | None = None,
    *,
    today: dt.date | None = None,
) -> dict[str, Any]:
    """Load and enrich major plan milestones from ~/.helm/major_plan.json."""
    path = get_plan_path(plan_path)
    ref_day = today or dt.date.today()
    if not path.is_file():
        empty = _enrich_plan({}, ref_day)
        empty["exists"] = False
        empty["path"] = str(path)
        return empty
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        empty = _enrich_plan({}, ref_day)
        empty["exists"] = True
        empty["path"] = str(path)
        return empty
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Expected major plan JSON to be an object")
    enriched = _enrich_plan(data, ref_day)
    enriched["exists"] = True
    enriched["path"] = str(path)
    return enriched


def save_major_plan(data: dict[str, Any], plan_path: str | Path | None = None) -> Path:
    """Persist major plan as UTF-8 (no BOM) JSON."""
    path = get_plan_path(plan_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw_items = data.get("milestones", [])
    norm_items = [_normalize_milestone(m, i) for i, m in enumerate(raw_items) if isinstance(m, dict)]
    norm_items.sort(key=lambda m: (m["forecast_date"] or m["baseline_date"] or "9999-99-99", m["level"], m["program"], m["code"]))

    payload: dict[str, Any] = {
        "project_code": str(data.get("project_code", "")).strip(),
        "title": str(data.get("title", "")).strip() or "项目主计划",
        "updated_at": str(data.get("updated_at", "")).strip() or dt.date.today().isoformat(),
    }
    if str(data.get("default_program", "")).strip():
        payload["default_program"] = str(data["default_program"]).strip()
    payload["milestones"] = norm_items

    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
    temp = Path(stream.name)
    try:
        with stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def upsert_milestone(
    milestone_data: dict[str, Any],
    plan_path: str | Path | None = None,
) -> dict[str, Any]:
    """Insert or update a milestone entry by (program, code) in ~/.helm/major_plan.json."""
    loaded = load_major_plan(plan_path)
    existing_items = [
        {
            "program": m["program"],
            "code": m["code"],
            "name": m["name"],
            "level": m["level"],
            "phase": m["phase"],
            "baseline_date": m["baseline_date"],
            "forecast_date": m["forecast_date"],
            "status": m["status"],
            "notes": m["notes"],
        }
        for m in loaded["milestones"]
    ]
    new_item = _normalize_milestone(milestone_data, len(existing_items))
    updated = False
    for idx, item in enumerate(existing_items):
        if (
            item["code"].lower() == new_item["code"].lower()
            and item["program"].lower() == new_item["program"].lower()
        ):
            existing_items[idx] = new_item
            updated = True
            break
    if not updated:
        existing_items.append(new_item)

    path = save_major_plan(
        {
            "project_code": loaded["project_code"],
            "title": loaded["title"],
            "default_program": loaded["default_program"],
            "updated_at": dt.date.today().isoformat(),
            "milestones": existing_items,
        },
        plan_path=plan_path,
    )
    return {
        "ok": True,
        "milestone": new_item,
        "updated": updated,
        "total": len(existing_items),
        "path": str(path),
    }

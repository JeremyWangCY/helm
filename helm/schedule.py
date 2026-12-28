"""Lightweight meeting schedule storage for Helm (pure Python stdlib).

Stores schedule events in ~/.helm/schedule.json (UTF-8 without BOM)
and supports HELM_SCHEDULE environment variable override.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
import tempfile
from typing import Any

WEEKDAYS_ZH = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def get_schedule_path(explicit_path: str | Path | None = None) -> Path:
    if explicit_path:
        return Path(explicit_path).expanduser()
    env_path = os.environ.get("HELM_SCHEDULE", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".helm" / "schedule.json"


def _parse_date(date_str: str) -> dt.date:
    text = date_str.strip()
    try:
        return dt.date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"Invalid date '{date_str}', expected YYYY-MM-DD") from exc


def _parse_time(time_str: str) -> dt.time:
    text = time_str.strip()
    try:
        parsed = dt.datetime.strptime(text, "%H:%M").time()
        return parsed
    except ValueError as exc:
        raise ValueError(f"Invalid time '{time_str}', expected HH:MM (24-hour)") from exc


def _normalize_event(raw: dict[str, Any]) -> dict[str, str]:
    date_obj = _parse_date(str(raw.get("date", "")))
    time_obj = _parse_time(str(raw.get("time", "")))
    title = str(raw.get("title", "")).strip()
    if not title:
        raise ValueError("Event title must not be empty")
    weekday = str(raw.get("weekday", "")).strip() or WEEKDAYS_ZH[date_obj.weekday()]
    return {
        "date": date_obj.isoformat(),
        "weekday": weekday,
        "time": time_obj.strftime("%H:%M"),
        "title": title,
    }


def load_schedule(schedule_path: str | Path | None = None) -> list[dict[str, str]]:
    """Load and return schedule events sorted chronologically."""
    path = get_schedule_path(schedule_path)
    if not path.is_file():
        return []
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        return []
    data = json.loads(raw)
    if isinstance(data, dict):
        items = data.get("events", [])
    elif isinstance(data, list):
        items = data
    else:
        raise ValueError("Expected schedule JSON to be an object with 'events' or a list")
    if not isinstance(items, list):
        raise ValueError("Expected 'events' to be a list")

    events: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            events.append(_normalize_event(item))
        except ValueError:
            continue
    events.sort(key=lambda ev: (ev["date"], ev["time"], ev["title"]))
    return events


def save_schedule(events: list[dict[str, str]], schedule_path: str | Path | None = None) -> Path:
    """Persist schedule events as UTF-8 (no BOM) JSON."""
    path = get_schedule_path(schedule_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = [_normalize_event(ev) for ev in events]
    normalized.sort(key=lambda ev: (ev["date"], ev["time"], ev["title"]))

    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
    temp = Path(stream.name)
    try:
        with stream:
            json.dump({"events": normalized}, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def add_event(
    date: str,
    time: str,
    title: str,
    weekday: str = "",
    schedule_path: str | Path | None = None,
) -> dict[str, Any]:
    """Add or update a meeting event in ~/.helm/schedule.json."""
    event = _normalize_event({"date": date, "time": time, "title": title, "weekday": weekday})
    events = load_schedule(schedule_path)

    updated = False
    for idx, existing in enumerate(events):
        if (
            existing["date"] == event["date"]
            and existing["time"] == event["time"]
            and existing["title"] == event["title"]
        ):
            events[idx] = event
            updated = True
            break
    if not updated:
        events.append(event)

    path = save_schedule(events, schedule_path)
    return {
        "ok": True,
        "event": event,
        "updated": updated,
        "total": len(events),
        "path": str(path),
    }


def upcoming_events(
    lead_minutes: int = 15,
    now: dt.datetime | None = None,
    schedule_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return events starting within [0, lead_minutes] minutes from now."""
    if lead_minutes < 0:
        raise ValueError("lead_minutes must be non-negative")
    current = now or dt.datetime.now()
    events = load_schedule(schedule_path)
    matches: list[tuple[dt.datetime, dict[str, Any]]] = []

    for ev in events:
        start = dt.datetime.strptime(f"{ev['date']} {ev['time']}", "%Y-%m-%d %H:%M")
        delta_minutes = (start - current).total_seconds() / 60.0
        if 0.0 <= delta_minutes <= float(lead_minutes):
            enriched = dict(ev)
            enriched["minutes_until"] = max(0, int(round(delta_minutes)))
            enriched["key"] = f"{ev['date']}|{ev['time']}|{ev['title']}"
            matches.append((start, enriched))

    matches.sort(key=lambda pair: (pair[0], pair[1]["title"]))
    return [item for _, item in matches]

"""Hybrid meeting schedule storage (recurring rules + single-day events/overrides) for Helm.

Stores schedule data in ~/.helm/schedule.json (UTF-8 without BOM)
and supports HELM_SCHEDULE environment variable override.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
from pathlib import Path
import tempfile
from typing import Any

WEEKDAYS_ZH = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
VALID_COLORS = ("blue", "indigo", "teal", "amber")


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
        return dt.datetime.strptime(text, "%H:%M").time()
    except ValueError as exc:
        raise ValueError(f"Invalid time '{time_str}', expected HH:MM (24-hour)") from exc


def _normalize_color(val: Any) -> str:
    c = str(val or "").strip().lower()
    return c if c in VALID_COLORS else "blue"


def _normalize_duration(val: Any, default: int = 60) -> int:
    try:
        mins = int(val)
        return mins if mins > 0 else default
    except (TypeError, ValueError):
        return default


def _normalize_attendees(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, str]] = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            out.append({"name": item.strip(), "call_as": item.strip(), "role": ""})
        elif isinstance(item, dict):
            name = str(item.get("name", "")).strip()
            call_as = str(item.get("call_as", "")).strip() or name
            role = str(item.get("role", "")).strip()
            if name or call_as:
                out.append({"name": name or call_as, "call_as": call_as, "role": role})
    return out


def _normalize_str_list(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [str(x).strip() for x in raw if str(x).strip()]


def _normalize_recurring_rule(raw: dict[str, Any], idx: int = 0) -> dict[str, Any]:
    title = str(raw.get("title", "")).strip()
    if not title:
        raise ValueError("Recurring rule title must not be empty")
    try:
        weekday = int(raw.get("weekday", 0))
    except (TypeError, ValueError) as exc:
        raise ValueError("Recurring weekday must be integer 1..7") from exc
    if weekday < 1 or weekday > 7:
        raise ValueError("Recurring weekday must be integer 1..7")
    time_obj = _parse_time(str(raw.get("time", "")))
    rule_id = str(raw.get("id", "")).strip() or f"rule-{idx + 1}"
    return {
        "id": rule_id,
        "title": title,
        "series": str(raw.get("series", "")).strip() or title,
        "weekday": weekday,
        "time": time_obj.strftime("%H:%M"),
        "duration_min": _normalize_duration(raw.get("duration_min"), 60),
        "color": _normalize_color(raw.get("color")),
        "meeting_link": str(raw.get("meeting_link", "")).strip(),
        "meeting_id": str(raw.get("meeting_id", "")).strip(),
        "passcode": str(raw.get("passcode", "")).strip(),
        "expected_attendees": _normalize_attendees(raw.get("expected_attendees")),
        "expected_topics": _normalize_str_list(raw.get("expected_topics")),
    }


def _normalize_event(raw: dict[str, Any]) -> dict[str, Any]:
    date_obj = _parse_date(str(raw.get("date", "")))
    time_obj = _parse_time(str(raw.get("time", "")))
    title = str(raw.get("title", "")).strip()
    if not title:
        raise ValueError("Event title must not be empty")
    weekday = str(raw.get("weekday", "")).strip() or WEEKDAYS_ZH[date_obj.weekday()]
    ev: dict[str, Any] = {
        "date": date_obj.isoformat(),
        "weekday": weekday,
        "time": time_obj.strftime("%H:%M"),
        "title": title,
    }
    if raw.get("rule_id"):
        ev["rule_id"] = str(raw["rule_id"]).strip()
    if raw.get("series"):
        ev["series"] = str(raw["series"]).strip()
    if raw.get("duration_min") is not None:
        ev["duration_min"] = _normalize_duration(raw.get("duration_min"), 60)
    if raw.get("color"):
        ev["color"] = _normalize_color(raw.get("color"))
    for key in ("meeting_link", "meeting_id", "passcode", "notes"):
        val = str(raw.get(key, "")).strip()
        if val:
            ev[key] = val
    attendees = _normalize_attendees(raw.get("expected_attendees"))
    if attendees:
        ev["expected_attendees"] = attendees
    topics = _normalize_str_list(raw.get("expected_topics"))
    if topics:
        ev["expected_topics"] = topics
    agenda = _normalize_str_list(raw.get("agenda"))
    if agenda:
        ev["agenda"] = agenda
    return ev


def load_schedule_data(schedule_path: str | Path | None = None) -> dict[str, Any]:
    """Load both recurring rules and explicit events from ~/.helm/schedule.json."""
    path = get_schedule_path(schedule_path)
    if not path.is_file():
        return {"recurring": [], "events": []}
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        return {"recurring": [], "events": []}
    data = json.loads(raw)
    if isinstance(data, list):
        raw_recurring: list[Any] = []
        raw_events = data
    elif isinstance(data, dict):
        raw_recurring = data.get("recurring", [])
        raw_events = data.get("events", [])
    else:
        raise ValueError("Expected schedule JSON to be an object or a list")

    recurring: list[dict[str, Any]] = []
    if isinstance(raw_recurring, list):
        for idx, item in enumerate(raw_recurring):
            if not isinstance(item, dict):
                continue
            try:
                recurring.append(_normalize_recurring_rule(item, idx))
            except ValueError:
                continue

    events: list[dict[str, Any]] = []
    if isinstance(raw_events, list):
        for item in raw_events:
            if not isinstance(item, dict):
                continue
            try:
                events.append(_normalize_event(item))
            except ValueError:
                continue

    recurring.sort(key=lambda r: (r["weekday"], r["time"], r["title"]))
    events.sort(key=lambda ev: (ev["date"], ev["time"], ev["title"]))
    return {"recurring": recurring, "events": events}


def load_schedule(schedule_path: str | Path | None = None) -> list[dict[str, Any]]:
    """Load and return explicit schedule events sorted chronologically."""
    return load_schedule_data(schedule_path)["events"]


def save_schedule_data(
    recurring: list[dict[str, Any]],
    events: list[dict[str, Any]],
    schedule_path: str | Path | None = None,
) -> Path:
    """Persist hybrid schedule (recurring + events) as UTF-8 (no BOM) JSON."""
    path = get_schedule_path(schedule_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    norm_recurring = [_normalize_recurring_rule(r, i) for i, r in enumerate(recurring)]
    norm_recurring.sort(key=lambda r: (r["weekday"], r["time"], r["title"]))
    norm_events = [_normalize_event(ev) for ev in events]
    norm_events.sort(key=lambda ev: (ev["date"], ev["time"], ev["title"]))

    payload: dict[str, Any] = {}
    if norm_recurring:
        payload["recurring"] = norm_recurring
    payload["events"] = norm_events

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


def save_schedule(events: list[dict[str, Any]], schedule_path: str | Path | None = None) -> Path:
    """Persist schedule events while preserving existing recurring rules."""
    existing = load_schedule_data(schedule_path)
    return save_schedule_data(existing["recurring"], events, schedule_path)


def upsert_event(
    event_data: dict[str, Any],
    schedule_path: str | Path | None = None,
) -> dict[str, Any]:
    """Insert or update a single-day event or recurring-day override in ~/.helm/schedule.json."""
    event = _normalize_event(event_data)
    data = load_schedule_data(schedule_path)
    events = data["events"]

    updated = False
    for idx, existing in enumerate(events):
        same_rule = (
            bool(event.get("rule_id"))
            and existing.get("rule_id") == event.get("rule_id")
            and existing["date"] == event["date"]
        )
        same_slot = (
            existing["date"] == event["date"]
            and existing["title"] == event["title"]
            and (existing["time"] == event["time"] or bool(event.get("rule_id")))
        )
        if same_rule or same_slot:
            merged = copy.deepcopy(existing)
            merged.update(event)
            events[idx] = _normalize_event(merged)
            event = events[idx]
            updated = True
            break
    if not updated:
        events.append(event)

    path = save_schedule_data(data["recurring"], events, schedule_path)
    return {
        "ok": True,
        "event": event,
        "updated": updated,
        "total": len(events),
        "recurring_total": len(data["recurring"]),
        "path": str(path),
    }


def add_event(
    date: str,
    time: str,
    title: str,
    weekday: str = "",
    schedule_path: str | Path | None = None,
) -> dict[str, Any]:
    """Add or update a meeting event in ~/.helm/schedule.json."""
    return upsert_event(
        {"date": date, "time": time, "title": title, "weekday": weekday},
        schedule_path=schedule_path,
    )


def _rule_to_instance(rule: dict[str, Any], date_obj: dt.date) -> dict[str, Any]:
    return {
        "date": date_obj.isoformat(),
        "weekday": WEEKDAYS_ZH[date_obj.weekday()],
        "time": rule["time"],
        "duration_min": rule["duration_min"],
        "title": rule["title"],
        "series": rule["series"],
        "rule_id": rule["id"],
        "color": rule["color"],
        "is_recurring": True,
        "meeting_link": rule["meeting_link"],
        "meeting_id": rule["meeting_id"],
        "passcode": rule["passcode"],
        "expected_attendees": copy.deepcopy(rule["expected_attendees"]),
        "expected_topics": list(rule["expected_topics"]),
        "agenda": [],
        "notes": "",
    }


def _event_to_instance(ev: dict[str, Any]) -> dict[str, Any]:
    return {
        "date": ev["date"],
        "weekday": ev["weekday"],
        "time": ev["time"],
        "duration_min": _normalize_duration(ev.get("duration_min"), 60),
        "title": ev["title"],
        "series": str(ev.get("series") or ev["title"]),
        "rule_id": str(ev.get("rule_id") or ""),
        "color": _normalize_color(ev.get("color")),
        "is_recurring": False,
        "meeting_link": str(ev.get("meeting_link") or ""),
        "meeting_id": str(ev.get("meeting_id") or ""),
        "passcode": str(ev.get("passcode") or ""),
        "expected_attendees": copy.deepcopy(ev.get("expected_attendees", [])),
        "expected_topics": list(ev.get("expected_topics", [])),
        "agenda": list(ev.get("agenda", [])),
        "notes": str(ev.get("notes") or ""),
    }


def expand_schedule(
    start_date: str | dt.date,
    end_date: str | dt.date,
    schedule_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Expand recurring rules across [start_date, end_date] and apply single-day overrides."""
    s_date = start_date if isinstance(start_date, dt.date) else _parse_date(start_date)
    e_date = end_date if isinstance(end_date, dt.date) else _parse_date(end_date)
    if e_date < s_date:
        return []

    data = load_schedule_data(schedule_path)
    by_day: dict[str, list[dict[str, Any]]] = {}

    cur = s_date
    while cur <= e_date:
        iso = cur.isoformat()
        iso_wd = cur.isoweekday()
        day_items = [
            _rule_to_instance(rule, cur)
            for rule in data["recurring"]
            if rule["weekday"] == iso_wd
        ]
        if day_items:
            by_day[iso] = day_items
        cur += dt.timedelta(days=1)

    for ev in data["events"]:
        ev_date = _parse_date(ev["date"])
        if ev_date < s_date or ev_date > e_date:
            continue
        iso = ev["date"]
        day_items = by_day.setdefault(iso, [])

        # Match existing recurring instance by rule_id (preferred) or title
        target_idx = -1
        for idx, inst in enumerate(day_items):
            if ev.get("rule_id") and inst.get("rule_id") == ev.get("rule_id"):
                target_idx = idx
                break
        if target_idx == -1:
            for idx, inst in enumerate(day_items):
                if inst["title"] == ev["title"]:
                    target_idx = idx
                    break

        if target_idx >= 0:
            merged = copy.deepcopy(day_items[target_idx])
            merged["is_override"] = True
            for field in (
                "time",
                "duration_min",
                "title",
                "series",
                "color",
                "meeting_link",
                "meeting_id",
                "passcode",
                "notes",
            ):
                if ev.get(field):
                    merged[field] = ev[field]
            for list_field in ("expected_attendees", "expected_topics", "agenda"):
                if ev.get(list_field):
                    merged[list_field] = copy.deepcopy(ev[list_field])
            day_items[target_idx] = merged
        else:
            day_items.append(_event_to_instance(ev))

    result: list[dict[str, Any]] = []
    for iso in sorted(by_day.keys()):
        result.extend(by_day[iso])
    result.sort(key=lambda ev: (ev["date"], ev["time"], ev["title"]))
    return result


def upcoming_events(
    lead_minutes: int = 15,
    now: dt.datetime | None = None,
    schedule_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return expanded events starting within [0, lead_minutes] minutes from now."""
    if lead_minutes < 0:
        raise ValueError("lead_minutes must be non-negative")
    current = now or dt.datetime.now()
    today = current.date()
    events = expand_schedule(today, today + dt.timedelta(days=1), schedule_path=schedule_path)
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

"""Lightweight hierarchical people directory for Helm (pure Python stdlib).

Stores tiered org/contact entries in ~/.helm/people.json (UTF-8 without BOM)
and supports HELM_PEOPLE environment variable override.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from typing import Any


def get_people_path(explicit_path: str | Path | None = None) -> Path:
    if explicit_path:
        return Path(explicit_path).expanduser()
    env_path = os.environ.get("HELM_PEOPLE", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".helm" / "people.json"


def _normalize_member(raw: dict[str, Any]) -> dict[str, Any]:
    name = str(raw.get("name", "")).strip()
    if not name:
        raise ValueError("Member name must not be empty")
    tags_raw = raw.get("tags", [])
    tags = [str(t).strip() for t in tags_raw if str(t).strip()] if isinstance(tags_raw, list) else []
    return {
        "name": name,
        "alias": str(raw.get("alias", "")).strip(),
        "role": str(raw.get("role", "")).strip(),
        "scope": str(raw.get("scope", "")).strip(),
        "email": str(raw.get("email", "")).strip(),
        "tags": tags,
    }


def _normalize_people_payload(data: dict[str, Any]) -> dict[str, Any]:
    raw_camps = data.get("camps", [])
    if not isinstance(raw_camps, list):
        raise ValueError("Expected 'camps' to be a list")

    camps: list[dict[str, Any]] = []
    total = 0
    for idx, raw_camp in enumerate(raw_camps):
        if not isinstance(raw_camp, dict):
            continue
        camp_name = str(raw_camp.get("name", "")).strip()
        if not camp_name:
            continue
        camp_id = str(raw_camp.get("id", "")).strip() or f"camp-{idx + 1}"
        raw_tiers = raw_camp.get("tiers", [])
        if not isinstance(raw_tiers, list):
            raw_tiers = []

        tiers: list[dict[str, Any]] = []
        camp_count = 0
        for t_idx, raw_tier in enumerate(raw_tiers):
            if not isinstance(raw_tier, dict):
                continue
            level = str(raw_tier.get("level", "")).strip() or f"L{t_idx + 1}"
            title = str(raw_tier.get("title", "")).strip() or level
            raw_members = raw_tier.get("members", [])
            members: list[dict[str, Any]] = []
            if isinstance(raw_members, list):
                for m in raw_members:
                    if not isinstance(m, dict):
                        continue
                    try:
                        members.append(_normalize_member(m))
                    except ValueError:
                        continue
            if not members:
                continue
            camp_count += len(members)
            tiers.append(
                {
                    "level": level,
                    "title": title,
                    "count": len(members),
                    "members": members,
                }
            )
        total += camp_count
        camps.append(
            {
                "id": camp_id,
                "name": camp_name,
                "count": camp_count,
                "tiers": tiers,
            }
        )

    return {
        "title": str(data.get("title", "")).strip() or "人员图谱",
        "updated_at": str(data.get("updated_at", "")).strip(),
        "total": total,
        "camps": camps,
    }


def load_people(people_path: str | Path | None = None) -> dict[str, Any]:
    """Load hierarchical people directory from ~/.helm/people.json."""
    path = get_people_path(people_path)
    if not path.is_file():
        return {
            "exists": False,
            "path": str(path),
            "title": "人员图谱",
            "updated_at": "",
            "total": 0,
            "camps": [],
        }
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        return {
            "exists": True,
            "path": str(path),
            "title": "人员图谱",
            "updated_at": "",
            "total": 0,
            "camps": [],
        }
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Expected people JSON to be an object")
    normalized = _normalize_people_payload(data)
    normalized["exists"] = True
    normalized["path"] = str(path)
    return normalized


def save_people(data: dict[str, Any], people_path: str | Path | None = None) -> Path:
    """Persist hierarchical people directory as UTF-8 (no BOM) JSON."""
    path = get_people_path(people_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = _normalize_people_payload(data)
    payload = {
        "title": normalized["title"],
        "updated_at": normalized["updated_at"],
        "camps": [
            {
                "id": c["id"],
                "name": c["name"],
                "tiers": [
                    {
                        "level": t["level"],
                        "title": t["title"],
                        "members": t["members"],
                    }
                    for t in c["tiers"]
                ],
            }
            for c in normalized["camps"]
        ],
    }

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


def list_people(
    camp: str = "",
    query: str = "",
    people_path: str | Path | None = None,
) -> dict[str, Any]:
    """Filter hierarchical people directory by camp and/or keyword."""
    loaded = load_people(people_path)
    camp_filter = camp.strip().lower()
    q = query.strip().lower()

    filtered_camps: list[dict[str, Any]] = []
    matched_total = 0
    for c in loaded["camps"]:
        if camp_filter and camp_filter not in (c["id"].lower(), c["name"].lower()):
            continue
        tiers_out: list[dict[str, Any]] = []
        camp_count = 0
        for t in c["tiers"]:
            members_out = []
            for m in t["members"]:
                if q:
                    hay = " ".join(
                        [m["name"], m["alias"], m["role"], m["scope"], m["email"], " ".join(m["tags"])]
                    ).lower()
                    if q not in hay:
                        continue
                members_out.append(m)
            if members_out:
                camp_count += len(members_out)
                tiers_out.append(
                    {
                        "level": t["level"],
                        "title": t["title"],
                        "count": len(members_out),
                        "members": members_out,
                    }
                )
        if tiers_out:
            matched_total += camp_count
            filtered_camps.append(
                {
                    "id": c["id"],
                    "name": c["name"],
                    "count": camp_count,
                    "tiers": tiers_out,
                }
            )

    return {
        "ok": True,
        "exists": loaded["exists"],
        "path": loaded["path"],
        "title": loaded["title"],
        "updated_at": loaded["updated_at"],
        "total": matched_total,
        "camps": filtered_camps,
    }

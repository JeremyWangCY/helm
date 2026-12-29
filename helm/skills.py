"""Skill guide output and multi-agent skill installation for Helm."""

from __future__ import annotations

from pathlib import Path
import shutil
from typing import Any

from helm import __version__

KNOWN_AGENT_DIRS = (
    ".claude",
    ".codex",
    ".cursor",
    ".opencode",
)


def default_skills_source() -> Path:
    return Path(__file__).resolve().parent.parent / "skills"


def discover_skill_targets(home: Path | None = None) -> list[Path]:
    """Return skill install directories: always ~/.agents/skills plus existing agent host dirs."""
    base = (home or Path.home()).expanduser()
    targets: list[Path] = [base / ".agents" / "skills"]
    for host_dir in KNOWN_AGENT_DIRS:
        parent = base / host_dir
        if parent.is_dir():
            candidate = parent / "skills"
            if candidate not in targets:
                targets.append(candidate)
    return targets


def install_skills(
    source_dir: str | Path | None = None,
    targets: list[str | Path] | None = None,
    *,
    overwrite: bool = False,
    home: Path | None = None,
) -> dict[str, Any]:
    """Install Helm skills (skills/helm-*) into discovered or explicit agent skill directories."""
    src = Path(source_dir).expanduser().resolve() if source_dir else default_skills_source()
    if not src.is_dir():
        return {"ok": False, "error": f"Skills source directory not found: {src}", "targets": []}

    skill_folders = [
        folder for folder in sorted(src.glob("helm-*")) if (folder / "SKILL.md").is_file()
    ]
    if not skill_folders:
        return {"ok": False, "error": f"No helm-* skills found in {src}", "targets": []}

    dest_dirs = (
        [Path(t).expanduser() for t in targets]
        if targets
        else discover_skill_targets(home=home)
    )

    report: list[dict[str, Any]] = []
    for dest_root in dest_dirs:
        dest_root.mkdir(parents=True, exist_ok=True)
        installed: list[str] = []
        updated: list[str] = []
        skipped: list[str] = []
        for folder in skill_folders:
            dest = dest_root / folder.name
            if dest.exists() or dest.is_symlink():
                if not overwrite:
                    skipped.append(folder.name)
                    continue
                if dest.is_symlink() or dest.is_file():
                    dest.unlink()
                else:
                    shutil.rmtree(dest)
                shutil.copytree(folder, dest)
                updated.append(folder.name)
            else:
                shutil.copytree(folder, dest)
                installed.append(folder.name)
        report.append(
            {
                "target": str(dest_root),
                "installed": installed,
                "updated": updated,
                "skipped": skipped,
            }
        )

    return {
        "ok": True,
        "version": __version__,
        "source": str(src),
        "skills": [f.name for f in skill_folders],
        "targets": report,
    }


def render_skill_guide() -> str:
    """Return a concise, agent-ready CLI/MCP/workflow guide for the current Helm version."""
    return f"""[helm:skill] Helm usage guide v{__version__}

# Helm — Personal Work Hub & PMO Workflow Kit

Pure Python 3.10+ stdlib runtime. Shared config: `~/.helm/config.json` (`HELM_CONFIG`), schedule: `~/.helm/schedule.json` (`HELM_SCHEDULE`), people: `~/.helm/people.json` (`HELM_PEOPLE`), major plan: `~/.helm/major_plan.json` (`HELM_MAJOR_PLAN`), reminder dedup: `~/.helm/reminded.json` (`HELM_REMINDED`).

## CLI Quick Reference

- `python -m helm.cli doctor [--verify-email]` — Inspect config, workspace layout, email/Feishu/WeChat status.
- `python -m helm.cli setup [--offer-skills]` — Interactive 4-stage setup wizard.
- `python -m helm.cli init <Project> --root <Dir> [--language zh|en] [--output both|zh|en] [--activate]` — Initialize standard workspace folders and changelog.
- `python -m helm.cli workspace list | use <Name>` — List or switch active project.
- `python -m helm.cli log --type <Type> --files <Paths> --summary <Text> [--note <Note>]` — Prepend reverse-chronological changelog entry.
- `python -m helm.cli minutes missing [--root <Dir>]` — Scan transcripts missing bilingual minutes.
- `python -m helm.cli portal [--root <Dir>] [--output <File>] [--title <Title>]` — Build offline single-file HTML workspace portal (light/dark theme, schedule bar, pinned cards, search, copy path).
- `python -m helm.cli schedule list [--upcoming --lead-minutes 15] [--expand --days 7]` — List scheduled meetings or expand recurring rules + single-day overrides.
- `python -m helm.cli schedule add --date YYYY-MM-DD --time HH:MM --title <Title> [--weekday <Label>]` — Add or update a meeting event.
- `python -m helm.cli schedule upsert --json '<JSON>'` — Upsert a structured single-day event or recurring-day pre-meeting briefing override.
- `python -m helm.cli projects list` — List configured projects from `~/.helm/config.json`.
- `python -m helm.cli report build --input <report.json> [--output-dir <Dir>]` — Render standard offline HTML daily report from structured JSON.
- `python -m helm.cli report weekly --input <weekly.json> [--output-dir <Dir>]` — Render standard offline HTML weekly report from structured JSON.
- `python -m helm.cli plan list | upsert --json '<JSON>'` — Inspect or update Major Plan milestones in `~/.helm/major_plan.json`.
- `python -m helm.cli people list [--camp <Camp>] [--query <Q>]` — List tiered people/contacts from `~/.helm/people.json`.
- `python -m helm.cli remind check [--lead-minutes 15]` — Send deduplicated Windows toast reminders for upcoming meetings.
- `python -m helm.cli remind test` — Send a test Windows desktop notification.
- `python -m helm.cli remind install [--repo-root <Dir>] [--lead-minutes 15] [--interval 5]` — Register silent user-level `HelmMeetingReminder` Windows task.
- `python -m helm.cli email status [--offline] | inbox [--limit 10] [--keyword <Q>] [--unread]` — Check IMAP status and list inbox headers.
- `python -m helm.cli skill [show]` — Print this guide.
- `python -m helm.cli skill install [--force] [--target <Dir>]` — Sync `skills/helm-*` to `~/.agents/skills` and all detected local agent skill directories.

## MCP Tools (stdio JSON-RPC 2.0 via `helm/mcp_server.py`)

1. `helm_doctor` — Config & connector diagnostics.
2. `helm_init_project` — Create missing workspace files/dirs (never switches active project).
3. `helm_append_changelog` — Prepend changelog row (ask user before write).
4. `helm_list_missing_minutes` — Detect transcripts missing minutes.
5. `helm_email_status` — Email config & optional live IMAP check.
6. `helm_email_list_inbox` — Read recent IMAP headers.
7. `helm_email_send` — Dry-run preview by default; requires explicit user confirmation + `confirm: true`.
8. `helm_feishu_status` — Check `lark-cli` availability and auth status.
9. `helm_build_portal` — Refresh offline HTML workspace portal.
10. `helm_schedule_list` — Read schedule (all or upcoming within `lead_minutes`).
11. `helm_schedule_add` — Add or update a scheduled meeting.
12. `helm_people_list` — Query tiered people/contacts from `~/.helm/people.json`.
13. `helm_schedule_upsert` — Upsert a single-day meeting event or recurring-day briefing override.
14. `helm_project_list` — List configured projects from `~/.helm/config.json`.
15. `helm_build_daily_report` — Render standard offline HTML daily report from structured JSON.
16. `helm_build_weekly_report` — Render standard offline HTML weekly report from structured JSON.
17. `helm_plan_list` — Read Major Plan milestones and summary from `~/.helm/major_plan.json`.
18. `helm_plan_upsert` — Upsert a Major Plan milestone by code in `~/.helm/major_plan.json`.

## Bundled Skills (`skills/helm-*`)

- `helm-setup` — Guided workspace initialization and connector check.
- `helm-meeting-minutes` — Bilingual meeting minutes (CN chat notes + EN email MoM).
- `helm-inbox-triage` — Cross-channel action-item triage grouped by deadline.
- `helm-workspace-log` — File organization & reverse-chronological changelog maintenance.
- `helm-meeting-coach` — Transcript-backed English/communication coaching.
- `helm-reports` — Structured daily and weekly report generation in Clean Sheet format.

[helm:skill] end of guide v{__version__}
"""

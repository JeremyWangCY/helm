**English** · [简体中文](README.zh-CN.md)

<img src="assets/readme/helm.svg" width="100%" alt="Helm turns one transcript into Chinese and English meeting minutes with your agent">

# Helm · A personal work hub for AI agents

Keep transcripts, minutes and change logs in one local project folder. Switch agents and pick up the same files. Helm finds gaps, your agent drafts the missing minutes, and you decide what gets saved or sent.

**v1.7.1** · Python 3.10+ · Standard library runtime · [MIT](LICENSE)

## Find a missing pair of minutes

Run these commands from a fresh checkout. The demo creates a local folder and one empty transcript. No account, model or package installation is needed. Use `python3` or `py -3` if needed.

```bash
python -m helm.cli init Demo --root ./helm-demo --language en
python -c "from pathlib import Path; Path('helm-demo/Transcripts/weekly.md').touch(exist_ok=False)"
python -m helm.cli minutes missing --root ./helm-demo
```

The scan reports **`missing_count: 1`**. One transcript needs attention. Both `missing_cn` and `missing_en` are true. The scanner checks filenames only, so an empty file counts as present.

For a real meeting, put your notes in `weekly.md`. With the [minutes skill](skills/helm-meeting-minutes/SKILL.md) loaded, ask your agent:

> Draft Chinese and English minutes from weekly.md in helm-demo. Keep speaker names unchanged, flag missing owners and show me both drafts before saving.

The expected files are `Minutes/weekly_中文纪要.md` and `Minutes/weekly_英文纪要.md`. After approval and saving, repeat the scan to see `missing_count: 0`.

## Set up your own workspace

```bash
python -m helm.cli setup
python -m helm.cli doctor
```

Choose a project directory, folder language, minutes language and agent language. Skip all connectors for local use. The wizard prints MCP configuration for your host. For optional skill installation run `pwsh -File ./setup.ps1` on Windows or `bash setup.sh` on macOS/Linux instead of the Python setup command. Existing skill folders are skipped.

Already installed the setup skill? Ask your agent to **initialize Helm for this project and show the planned changes first**.

### Switch projects

```bash
python -m helm.cli init Atlas --root ~/Work/Atlas --language en --output both --activate
python -m helm.cli init Orion --root ~/Work/Orion --language zh --output zh --activate
python -m helm.cli workspace list
python -m helm.cli workspace use Atlas
python -m helm.cli minutes missing
```

`--root` is the project directory itself. `--activate` registers it and selects it for subsequent commands. Existing files stay in place. For custom folder names, pass options such as `--folder transcripts=Calls` on first initialization.

## Five workflows

| Skill | What you get |
| --- | --- |
| [Setup](skills/helm-setup/SKILL.md) | A project folder and checks for optional connections |
| [Meeting minutes](skills/helm-meeting-minutes/SKILL.md) | Chinese chat notes, English email minutes or both |
| [Inbox triage](skills/helm-inbox-triage/SKILL.md) | Follow-ups grouped by deadline, with duplicate sources linked |
| [Workspace log](skills/helm-workspace-log/SKILL.md) | A file plan and a newest-first change log |
| [Meeting coach](skills/helm-meeting-coach/SKILL.md) | Feedback tied to transcript excerpts and a practice plan |

## Offline portal, Major Plan, daily report switcher, desktop shell & reminders (v1.7.1)

```bash
python -m helm.cli schedule add --date 2026-06-01 --time 15:00 --title "Weekly Sync"
python -m helm.cli schedule list
python -m helm.cli people list
python -m helm.cli portal
python -m helm.cli remind test
python -m helm.cli remind install --lead-minutes 15
python -m helm.cli skill
python -m helm.cli skill install
```

- `helm portal` generates a single-file offline HTML workspace index (`工作导航台.html`) with light/dark theme, pinned cards (`portal.pinned` in `~/.helm/config.json`), schedule bar, category tabs, instant search (`Ctrl+K`), and copy-path buttons.
- **AI-Driven Major Plan (`helm/plan.py`)**: Read-only P0 gate countdown cards and milestone table backed by `~/.helm/major_plan.json` (see [Example major plan](templates/major-plan.example.json)), shared between the Home upcoming card and the dedicated `项目计划` sidebar tab.
- **Built-In Daily Report Board**: Dedicated `工作日报` sidebar tab with a top-left date selector (`<select>` + previous/next day) auto-discovering `<workspace>/汇报材料/日报/YYYY-MM-DD_工作日报.json`, rendering structured daily reports inline with clickable output links and one-click standalone view.
- **Lightweight Native Desktop Shell (`desktop_shell/`)**: ~1 MB zero-backend Rust WebView2 borderless shell with native drag/minimize/maximize/tray-close controls (`— □ ×`), system tray menu, and native OS handling for `teamsub://` and local `.docx`/`.xlsx`/`.pdf` links.
- **Structured Daily Report Template**: AI fills a clean JSON payload (see [Example daily report](templates/daily-report.example.json)) and calls `helm report build` or `helm_build_daily_report` to render a standard offline light/dark HTML report (`<date>_工作日报.html` + `.json`) with zero hand-coded HTML.
- **Calendar & Pre-Meeting Briefing**: Supports hybrid recurring rules + single-day overrides (`~/.helm/schedule.json`). Renders a Feishu-style weekly timeline and monthly grid in the portal with read-only pre-meeting briefing modals (how to address attendees, agenda/topics, Teams meeting ID/passcode, and auto-linked historical minutes + TeamsSub deep-links).
- **Project Switcher**: Top-left workspace card switches across configured `projects` in `~/.helm/config.json` with main/archived badges.
- **Tiered People Map**: Place your contacts in `~/.helm/people.json` (see [Example people directory](templates/people.example.json)) to unlock a native top-down `L1 → L2 → L3` org/contact map in the portal sidebar and `Ctrl+K` search.
- **TeamsSub deep-link**: Markdown transcripts whose header includes `## 来源：<session>.sqlite3` (or `## Source: <session>.sqlite3`) automatically render a `TeamsSub` button (`teamsub://open?session=<session>`) to jump straight into the corresponding meeting detail view in TeamsSub.
- `helm remind` sends native Windows toast notifications (WinRT with balloon fallback), deduplicated via `~/.helm/reminded.json`, and registers a silent user-level `HelmMeetingReminder` task via `schtasks`.

## Connect an agent

Skills tell the agent how to work. The CLI and seventeen stdio MCP tools share the same local settings. Built-in email reads headers and can send plain text. Feishu and WeChat status checks do not supply message history.

**Review before sending.** Skills ask before writes and require fresh approval for every send. The SMTP tool defaults to preview. A caller can send with JSON `confirm: true`, so keep host approval controls enabled. Passwords entered in setup are stored in plain JSON. Prefer `HELM_EMAIL_PASSWORD` at runtime.

[Host configuration, tools and troubleshooting](docs/guide.md) · [Example configuration](templates/config.example.json) · [Example schedule](templates/schedule.example.json) · [License](LICENSE)

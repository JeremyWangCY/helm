---
name: helm-reports
description: Generate structured daily and weekly work reports in Helm's Clean Sheet format (JSON + offline HTML) using verified workspace evidence only. 日报与周报生成。
---

# Helm Reports (Daily & Weekly)

Generate clean, scannable, data-separated daily (`日报/YYYY-MM-DD_工作日报.html`) and weekly (`周报/YYYY-Wxx_工作周报.html`) reports in Helm's **Clean Sheet** layout.

## Core Principles

1. **Data separated from view**: Never hand-write full HTML. Populate structured JSON following `templates/daily-report.example.json` or `templates/weekly-report.example.json`, then call Helm's renderer.
2. **Evidence only — zero fabricated metrics**: Never invent man-hours, budget burn, completion percentages, or synthetic charts when no verified source exists.
3. **Every referenced file must be clickable**: Pass relative workspace paths (e.g. `会议纪要/...docx`, `会议转录/...md`, `变更日志.md`) in `outputs` and inline text so Helm automatically generates clickable `../` links and `TeamsSub` deep-links.

## Four High-Signal Engineering Report Patterns

Use these four restrained visual patterns consistently:

1. **Action Titles (结论式竖条标题)**: Section headers carry a 3px accent bar + 16px monochrome linear icon. Write concise conclusion-first titles where helpful (e.g. `下周关键路径与硬红线（紧盯 EP 样车交付）`).
2. **Critical Path Milestone Strip (倒排里程碑关键路径条)**: In weekly reports, populate `redlines` in chronological order (`date`, `days`, `code`, `short`, `level`, `highlight: true` on the nearest hard gate) so the horizontal arrow strip surfaces the exact next bottleneck.
3. **Red-Light Two-Column Contrast (红灯双栏对照)**: For active risks in weekly reports (`risks[]`) or daily reports (`project_progress[]` with optional `action`), separate **Fact & Impact (`impact`/`detail`)** on the left from **Mitigation Action (`action`) + Owner + Due Date** on the right.
4. **Numbered Action Checklist (`01 / 02 / 03`)**: Put concrete tasks in `tomorrow_tasks` (daily) or `next_week_plan` (weekly) with priority (`P0` / `P1` / `P2`), owner, due date/day, and optional `deliverable` acceptance criteria.

## Commands & Python API

### Daily Report (`<workspace>/日报/YYYY-MM-DD_工作日报.html/.json`)

```bash
python -m helm.cli report build --input daily.json
```

```python
from helm.daily_report import build_daily_report
result = build_daily_report(payload)
```

### Weekly Report (`<workspace>/周报/YYYY-Wxx_工作周报.html/.json`)

```bash
python -m helm.cli report weekly --input weekly.json
```

```python
from helm.weekly_report import build_weekly_report
result = build_weekly_report(payload)
```

### Refresh Portal After Generating Reports

Always refresh the workspace portal so the built-in **工作日报** and **工作周报** boards pick up the new report immediately:

```bash
python -m helm.cli portal
```

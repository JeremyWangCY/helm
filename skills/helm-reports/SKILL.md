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

## Next-Day Follow-Up Messages (`followups[]` in Daily Reports)

Daily reports support a `followups` array so the user can one-click copy ready-to-send WeChat/IM follow-up messages for each engineer, paired with verifiable meeting evidence right below (excluded from clipboard copy):

```json
"followups": [
  {
    "recipient": "张工（系统主责）",
    "channel": "微信",
    "message": "张工早上好，我们确认下今天要发给客户的几件事：\n\n1. 剩余 2 路保险丝选型定版结果\n2. 原理图基线 v1.2 更新时间",
    "sources": [
      {
        "meeting": "Weekly Architecture Sync",
        "time": "2026-06-01 15:12",
        "quote": "Verbatim quote from transcript or minutes",
        "path": "会议转录/Weekly_Sync_2026-06-01.md"
      }
    ]
  }
]
```

### Mandatory Drafting & Traceability Rules

- **Direct, equal, zero-fluff tone**: Open directly after greeting (e.g. `XX 早上好，我们确认下……`). Never use `您`, softening particles (`啦 / 哦 / 哈 / 呀`), filler preambles (`方便下午对齐`), or polite closings (`辛苦 XX / 感谢支持`).
- **Concise numbered items**: Use `1. / 2. / 3.` bullets, stripping parenthetical explanations the recipient already knows and any tangential items.
- **100% traceability redline**: Every follow-up point MUST include a verified `sources` entry (`meeting`, exact `time`, verbatim `quote`, and relative `path`). If no verified transcript or minutes evidence exists, **omit the item** — never fabricate commitments.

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

---
name: helm-workspace-log
description: Maintain clean project workspace organization, standard file naming, and reverse-chronological 变更日志.md entries after creating, editing, moving, or archiving files.
---

# Helm Workspace Log

Keep the project workspace predictable, searchable, and strictly audited with zero clutter.

## Standard Directory Layout

- `会议转录/` — Raw transcripts named `<会议名>_YYYY-MM-DD.md`
- `会议纪要/` — Split minutes named `<会议名>_YYYY-MM-DD_中文纪要.md` and `_英文纪要.md`
- `项目表格/` — Schedules, trackers, issue lists, and BOM spreadsheets
- `汇报材料/` — Weekly reports, review decks, and executive briefs
- `学习资料/` — Glossaries (`术语表.md`), architecture notes, and study guides
- `变更日志.md` — Reverse-chronological log of all workspace changes

## Rules

1. **Route files to the right folder**: Move misplaced transcripts, minutes, tables, or reports into their matching standard directory instead of leaving them at the root.
2. **Never overwrite originals silently**: When renaming or migrating an existing deliverable, preserve original versions or note the exact source path in `变更日志.md`.
3. **One-line changelog discipline**: After every create, edit, move, archive, or minutes generation, call `helm_append_changelog` with:
   - `category`: `新建` / `修改` / `移动/重命名` / `归档` / `纪要生成` / `配置接入`
   - `targets`: relative path(s)
   - `summary`: one clear sentence stating what changed and why
   - `note`: verification status or follow-up reminder (optional)

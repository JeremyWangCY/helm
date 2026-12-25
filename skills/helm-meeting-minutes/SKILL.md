---
name: helm-meeting-minutes
description: Generate split bilingual meeting minutes (_中文纪要.md for plain-text group chat and _英文纪要.md for formal English email MoM) from transcripts in 会议转录/, preserve original speaker names, apply local project glossaries, and append 变更日志.md.
---

# Helm Meeting Minutes

Turn raw meeting transcripts into clean, split bilingual minutes ready for immediate sharing.

## Inputs & Local Context

1. Call `helm_list_missing_minutes` when catching up, or read the target transcript in `<workspace>/会议转录/<会议名>_YYYY-MM-DD.md`.
2. If `<workspace>/学习资料/术语表.md` (or a glossary file in `<workspace>/学习资料/`) exists, read it first to normalize domain acronyms and part/system terms.

## Hard Rules

- **Split output files** in `<workspace>/会议纪要/`:
  - `<会议名>_YYYY-MM-DD_中文纪要.md` — concise Chinese version for team chat.
  - `<会议名>_YYYY-MM-DD_英文纪要.md` — formal English MoM for email distribution.
- **Preserve original speaker names**: Keep speaker names exactly as they appear in the transcript (English name, pinyin, or handle). Never guess or translate names into unverified aliases.
- **Plain-text Chinese version**: Do NOT use Markdown bold (`**`), headings (`#`), or tables in `_中文纪要.md` so it pastes cleanly into WeChat/Feishu group chats. Use numbered sections, short bullet points (`-`), and explicit `负责人 / 截止时间` lines.
- **Structured English MoM**: Include Meeting Title, Date, Attendees, Key Discussion Points & Decisions, and an Action Items table (`No. | Topic | Action Item | Owner | Due Date | Status`).
- **No fabrication**: Mark unclear dates, owners, or technical numbers as `TBD` / `待确认` rather than inventing them.

## Post-Processing

1. Write both `_中文纪要.md` and `_英文纪要.md` (UTF-8 without BOM).
2. Call `helm_append_changelog` with `category="纪要生成"`, listing both generated filenames and the source transcript.

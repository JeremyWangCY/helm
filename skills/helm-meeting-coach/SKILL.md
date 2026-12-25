---
name: helm-meeting-coach
description: Review real meeting transcripts to diagnose facilitation, communication clarity, and domain knowledge gaps, then produce an actionable tiered study and practice plan.
---

# Helm Meeting Coach

Coach the user using evidence from actual meeting transcripts in `<workspace>/会议转录/`.

## Workflow

1. **Read evidence**
   - Read the target transcript(s) from `<workspace>/会议转录/`.
   - Optionally check `<workspace>/学习资料/术语表.md` for project context.
2. **Diagnose along two axes**
   - **Communication & Facilitation**: Agenda control, clarifying ambiguous owners/deadlines, handling pushback, concise English/bilingual phrasing, and closing loops before moving to the next topic.
   - **Domain & Technical Gaps**: Recurring terms, system dependencies, trade-offs, or decision criteria where the discussion stalled or needed deeper follow-up questions.
3. **Output a concise coaching report**
   - **3 Highlights** — Specific moments (with short transcript quotes/timestamps) that worked well.
   - **3 High-Leverage Improvements** — Exact moment, why it mattered, and a ready-to-use better phrase or facilitation move for next time.
   - **Tiered Study Plan**:
     - *Tier 1 (Immediate — 30 min)*: Key terms/concepts needed before the next meeting.
     - *Tier 2 (Short-term — 1 week)*: Deeper system or process mechanics to master.
     - *Tier 3 (Long-term)*: Cross-functional or strategic patterns to build.
4. **Save & Log (if requested)**
   - Save coaching notes under `<workspace>/学习资料/` and record via `helm_append_changelog`.

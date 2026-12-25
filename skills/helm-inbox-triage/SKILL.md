---
name: helm-inbox-triage
description: Scan email, Feishu, and optional WeChat channels to extract pending action items, prioritize by deadline and urgency, and clearly distinguish closed items from open follow-ups.
---

# Helm Inbox Triage

Consolidate scattered work messages across Email, Feishu, and WeChat into a single prioritized action list.

## Workflow

1. **Collect signals across available channels**
   - **Email**: Call `helm_email_list_inbox` (default recent 15–20 headers, optionally filter by `unread_only=true` or project keywords).
   - **Feishu**: If `lark-cli` or Feishu tools are available, check recent messages in active project chats and mentions.
   - **WeChat (optional)**: If a read-only WeChat MCP is connected, check recent active sessions and unread/key group threads.
   - Skip any unconfigured channel cleanly and note it in one line.
2. **Classify status (Closed vs. Open)**
   - Cross-check later replies across channels before flagging an item as pending.
   - Separate items into:
     - **需立即处理 (P0 — Today / Overdue)**
     - **待跟进催办 (P1 — This Week / Waiting on Others)**
     - **已知悉 / 已闭环 (Closed / FYI)**
3. **Output format**
   - Keep each item to one concise line: `[优先级] 事项摘要 — 来源渠道 / 关键人 / 截止时间 / 下一步动作`.
   - For external replies or emails, draft the text and wait for explicit human confirmation before sending (`helm_email_send` requires `confirm=true`).

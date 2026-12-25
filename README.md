# Helm

Agent-neutral personal work hub & PMO workflow kit for **Antigravity**, **Claude Code**, **Codex**, and **Cursor**.

- **Zero frontend, zero third-party runtime dependencies** — pure Python `>= 3.10` standard library.
- **Single local config** — `~/.helm/config.json` (with `HELM_*` environment variable overrides), shared across all AI hosts.
- **5 portable workflow skills** — drop into `~/.agents/skills/` for setup, bilingual meeting minutes, cross-channel inbox triage, workspace logging, and meeting coaching.
- **Lightweight CLI + stdio MCP Server** — workspace init, reverse-chronological changelog, missing minutes scanner, IMAP/SMTP email, Feishu (`lark-cli`), and optional WeChat read-only bridge status.

## Architecture

```text
~/.helm/config.json          <- Private local config (workspace, email, Feishu, WeChat)
├── helm (CLI)               <- Interactive setup, project init, changelog, inbox, doctor
├── helm-mcp (stdio MCP)     <- JSON-RPC 2.0 MCP server for any AI host
└── skills/                  <- 5 host-agnostic Agent Skills
    ├── helm-setup
    ├── helm-meeting-minutes
    ├── helm-inbox-triage
    ├── helm-workspace-log
    └── helm-meeting-coach
```

## Quick Start

### Windows (PowerShell)

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

### macOS / Linux

```bash
chmod +x ./setup.sh && ./setup.sh
```

### Pure Python (any OS)

```bash
python -m helm.cli setup
python -m helm.cli doctor
```

Optionally install CLI entry points (`helm` and `helm-mcp`):

```bash
pip install -e .
```

## Workflow Skills

Copy `skills/*` into `~/.agents/skills/` (or let `setup.ps1` / `setup.sh` do it in Stage 4):

| Skill | Purpose |
| :--- | :--- |
| `helm-setup` | Guided first-time setup for workspace folders, email, Feishu, and optional WeChat bridge |
| `helm-meeting-minutes` | Generate split bilingual minutes (`_中文纪要.md` + `_英文纪要.md`), preserve speaker names, read local glossary, and update `变更日志.md` |
| `helm-inbox-triage` | Scan email, Feishu, and WeChat for action items, prioritize by deadline/urgency, and separate closed vs. pending follow-ups |
| `helm-workspace-log` | Enforce standard workspace directory hygiene, file naming, and concise reverse-chronological `变更日志.md` entries |
| `helm-meeting-coach` | Review real meeting transcripts for facilitation, communication clarity, and domain gaps with a tiered study plan |

## Cross-Host MCP Configuration

Point your AI host to `helm/mcp_server.py` (no virtualenv required):

### Antigravity (`~/.gemini/config/mcp_config.json`) / Cursor (`.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "helm": {
      "command": "python",
      "args": ["/path/to/helm/helm/mcp_server.py"]
    }
  }
}
```

### Claude Code

```bash
claude mcp add helm -- python /path/to/helm/helm/mcp_server.py
```

### Codex (`~/.codex/config.toml`)

```toml
[mcp_servers.helm]
command = "python"
args = ["/path/to/helm/helm/mcp_server.py"]
```

## Exposed MCP Tools

- `helm_doctor` — Check config, workspace, email, Feishu, and WeChat bridge health
- `helm_init_project` — Create standard project folders (`会议转录/`, `会议纪要/`, `项目表格/`, `汇报材料/`, `学习资料/`), `README.md`, and `变更日志.md`
- `helm_append_changelog` — Prepend a concise entry to `变更日志.md`
- `helm_list_missing_minutes` — Find transcripts in `会议转录/` missing `_中文纪要.md` or `_英文纪要.md`
- `helm_email_status` — Verify email config and IMAP connectivity
- `helm_email_list_inbox` — List recent inbox headers with optional keyword/unread filtering
- `helm_email_send` — Draft or send plain-text email (requires explicit `confirm=true`)
- `helm_feishu_status` — Check `lark-cli` availability and login status

## CLI Commands

```bash
python -m helm.cli doctor
python -m helm.cli init "My Project" --root ./workspace
python -m helm.cli log --type 修改 --files "README.md" --summary "Updated project overview"
python -m helm.cli minutes missing
python -m helm.cli email status
python -m helm.cli email inbox --limit 10 --keyword "weekly"
```

## License

MIT

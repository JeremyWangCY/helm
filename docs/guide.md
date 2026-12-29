[Helm](../README.md) · [简体中文](guide.zh-CN.md)

# Connect your agent

Run `python -m helm.cli setup` in the checkout for snippets with absolute paths. Merge the Helm entry into your existing configuration. Use the Python interpreter that runs Helm. If you install with `python -m pip install -e .`, the commands are `helm` and `helm-mcp`. Use the module form if another program owns `helm`.

**Cursor / Antigravity** · JSON example for hosts accepting `mcpServers`

```json
{
  "mcpServers": {
    "helm": {
      "command": "python",
      "args": ["/absolute/path/to/helm/helm/mcp_server.py"]
    }
  }
}
```

**Codex** · `~/.codex/config.toml`

```toml
[mcp_servers.helm]
command = "python"
args = ["/absolute/path/to/helm/helm/mcp_server.py"]
```

**Claude Code**

```bash
claude mcp add helm -- python /absolute/path/to/helm/helm/mcp_server.py
```

Local tests exercise the stdio handshake and tool calls. Host examples are unverified. For OpenCode or another stdio client, use the same command and arguments in its own format. Restart the host, list tools and call `helm_doctor`. The CLI's `hosts` field only detects executables on PATH. Load the five [skill directories](../skills) separately in your host's skill search path.

## Workspace settings

- Resolution order is explicit root, `HELM_WORKSPACE`, then `workspace.root` in `~/.helm/config.json`. `HELM_CONFIG` selects another config file. Use absolute paths across hosts. `workspace list` shows `effective_root`.
- `workspace.interaction` accepts `auto`, `zh` or `en` and guides the agent. CLI prompts are in English. Each project's `.helm-workspace.json` stores `language`, `output` and `folders`. Older workspaces default to Chinese folders and bilingual minutes.
- For custom names, repeat `--folder KEY=NAME` with `transcripts`, `minutes`, `tables`, `reports` or `study`. Use distinct single directory names. To change minutes later, edit only `output` (`zh`, `en` or `both`) in the marker. Changing names does not migrate files.
- The scanner reads top-level `.md` and `.txt` transcripts. Use a unique stem per meeting. If the folder is missing, check the root and layout before assuming all minutes are complete.

## MCP tools

| Tool | Scope |
| --- | --- |
| `helm_doctor` | Workspace, CLI discovery and connector checks. Set `verify_email_login` to test IMAP. |
| `helm_init_project` | Create missing files and folders. Use CLI `--activate` to register. |
| `helm_append_changelog` | Write to `变更日志.md` or `CHANGELOG.md`. |
| `helm_list_missing_minutes` | Find gaps for the configured languages. |
| `helm_email_status` | Live IMAP check unless `verify_login` is false. |
| `helm_email_list_inbox` | Read recent headers, optionally filtering subject, sender or unread state. |
| `helm_email_send` | Preview or send. On partial delivery, check `refused` before retrying. |
| `helm_feishu_status` | Check the local `lark-cli auth status` exit code. |
| `helm_build_portal` | Generate or refresh the offline searchable HTML workspace portal. |
| `helm_schedule_list` | List scheduled meetings from `~/.helm/schedule.json` (optionally upcoming only). |
| `helm_schedule_add` | Add or update a meeting entry in `~/.helm/schedule.json`. |
| `helm_people_list` | List hierarchical project people/contacts from `~/.helm/people.json`. |
| `helm_schedule_upsert` | Upsert a single-day meeting event or recurring-day briefing override. |
| `helm_project_list` | List configured projects from `~/.helm/config.json`. |
| `helm_build_daily_report` | Render a standard offline HTML daily work report from structured JSON. |
| `helm_plan_list` | Read the AI-maintained Major Plan milestones and summary from `~/.helm/major_plan.json`. |
| `helm_plan_upsert` | Insert or update a Major Plan milestone by code in `~/.helm/major_plan.json`. |

## Diagnostics and privacy

The first command writes a log entry. The final two contact your mail server.

```bash
python -m helm.cli log --type Update --files README.md --summary "Updated overview"
python -m helm.cli email status --offline
python -m helm.cli email status
python -m helm.cli email inbox --limit 10 --keyword weekly --unread
```

Use a trusted host. The tools can access paths available to the process. Local data may be sent to the host's model. Keep config, transcripts and diagnostics private. To avoid persisting a secret, leave the password blank on a new account and supply `HELM_EMAIL_PASSWORD` to the running process. Enter keeps an existing password for the same account. Remove an old password from JSON explicitly.

If login fails, check TLS settings, ports and provider support for app passwords. WeChat checks only inspect the configured bridge path and local database directory. Reading chat messages requires a separate authorized integration.

Run `python -m unittest discover -s tests` from the repository root to test locally.

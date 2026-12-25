---
name: helm-setup
description: Interactive first-time setup for Helm workspace directories, email (IMAP/SMTP), Feishu CLI, optional WeChat read-only bridge, and cross-host MCP configuration. Use when onboarding a new machine or initializing a new project workspace.
---

# Helm Setup

Guide the user through initializing their local Helm work hub without hardcoding paths or secrets into any repository.

## Workflow

1. **Inspect current state**
   - Call `helm_doctor` (or run `python -m helm.cli doctor`) to check `~/.helm/config.json`, workspace path, email, Feishu CLI, and WeChat bridge status.
2. **Initialize workspace**
   - Ask for the workspace root path and initial project name if not configured.
   - Call `helm_init_project` (or `python -m helm.cli init "<project>" --root "<path>"`) to create `会议转录/`, `会议纪要/`, `项目表格/`, `汇报材料/`, `学习资料/`, `README.md`, and `变更日志.md`.
3. **Configure connectors**
   - **Email**: Direct the user to run `./setup.ps1` (Windows), `./setup.sh` (macOS/Linux), or `python -m helm.cli setup` so passwords/auth codes are entered via hidden terminal prompt into `~/.helm/config.json`. Never ask the user to paste passwords into chat.
   - **Feishu**: If `lark-cli` is installed but not authenticated, give the user `lark-cli auth login --domain im,calendar,docs,drive`.
   - **WeChat (optional)**: Explain that WeChat integration is strictly read-only and requires local `wechat.cli_entry` and `wechat.data_dir` paths.
4. **Verify**
   - Run `helm_doctor` and `helm_email_status` (if email configured) to confirm connectivity.
   - Share the exact MCP config snippet for the user's host (Antigravity, Claude Code, Codex, or Cursor).

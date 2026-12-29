[Helm](../README.zh-CN.md) · [English](guide.md)

# 连接 Agent

在仓库根目录运行 `python -m helm.cli setup`，获取带绝对路径的配置。把 Helm 条目合并到已有配置，选用能运行 Helm 的 Python 解释器。通过 `python -m pip install -e .` 安装后，可使用 `helm` 和 `helm-mcp` 命令。若已有其他同名程序，请继续用 Python 模块命令。

**Cursor / Antigravity** · 适用于接受 `mcpServers` 的宿主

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

本地已测试标准输入输出协议握手和工具调用。以上宿主示例尚未逐一实机验证。使用 OpenCode 等其他宿主时，按宿主格式填写同样的命令与参数。重启宿主，列出工具并调用 `helm_doctor`。CLI 的 `hosts` 字段只表示在 PATH 中找到了命令。请另行将[五个技能目录](../skills)放入宿主的技能搜索路径。

## 工作空间设置

- 根目录按显式参数、`HELM_WORKSPACE`、`~/.helm/config.json` 中的 `workspace.root` 依次选择。用 `HELM_CONFIG` 可指定其他配置文件。跨宿主建议使用绝对路径。执行 `workspace list` 可查看实际生效的 `effective_root`。
- `workspace.interaction` 可选 `auto`、`zh` 或 `en`，指导 Agent 使用哪种语言。命令行提示为英文。各项目的 `.helm-workspace.json` 保存 `language`、`output` 和 `folders`。旧工作空间默认使用中文目录和双语纪要。
- 自定义目录可重复传入 `--folder KEY=NAME`。可用键为 `transcripts`、`minutes`、`tables`、`reports` 和 `study`。每个值为单层目录名，不能重名。以后如需调整纪要语言，只需修改项目配置中的 `output`，可选 `zh`、`en` 或 `both`。更改目录名不会自动迁移文件。
- 扫描器只读取转录目录第一层的 `.md` 和 `.txt` 文件。每场会议请使用不同的文件主名。若转录目录缺失，请先检查项目路径和目录配置。

## MCP 工具

| 工具 | 范围 |
| --- | --- |
| `helm_doctor` | 检查工作空间、宿主命令和连接器。开启 `verify_email_login` 可验证 IMAP 登录。 |
| `helm_init_project` | 补齐目录与文件。注册项目请用 CLI 的 `--activate`。 |
| `helm_append_changelog` | 写入 `变更日志.md` 或 `CHANGELOG.md`。 |
| `helm_list_missing_minutes` | 按配置的语言查找缺失纪要。 |
| `helm_email_status` | 默认验证 IMAP 登录。设 `verify_login` 为假可离线检查。 |
| `helm_email_list_inbox` | 获取近期邮件头，可按主题、发件人或未读状态筛选。 |
| `helm_email_send` | 预览或发送。部分投递失败时，先核对 `refused` 再决定是否重试。 |
| `helm_feishu_status` | 检查本机 `lark-cli auth status` 的退出码。 |
| `helm_build_portal` | 生成或刷新离线可搜索 HTML 工作导航台。 |
| `helm_schedule_list` | 列出 `~/.helm/schedule.json` 中的会议日程（可选仅看即将开始的会议）。 |
| `helm_schedule_add` | 向 `~/.helm/schedule.json` 新增或更新会议日程。 |
| `helm_people_list` | 查询 `~/.helm/people.json` 中的分层人员图谱。 |
| `helm_schedule_upsert` | 写入或更新单次会议或某天周期例会的会前简报覆盖。 |
| `helm_project_list` | 列出 `~/.helm/config.json` 中的项目清单。 |
| `helm_build_daily_report` | 基于结构化 JSON 一键渲染标准离线 HTML 工作日报（数据与视图分离）。 |
| `helm_plan_list` | 读取 `~/.helm/major_plan.json` 中的项目主计划里程碑与摘要。 |
| `helm_plan_upsert` | 按代号向 `~/.helm/major_plan.json` 写入或更新项目里程碑。 |

## 诊断与隐私

第一条命令会写入日志，最后两条会连接邮件服务器。

```bash
python -m helm.cli log --type Update --files README.md --summary "Updated overview"
python -m helm.cli email status --offline
python -m helm.cli email status
python -m helm.cli email inbox --limit 10 --keyword weekly --unread
```

请使用可信的宿主。工具可访问当前进程有权访问的路径，宿主也可能把本地内容发给模型。请妥善保管配置文件、转录和诊断信息。新账号如不希望保存密码，请在向导中留空，运行时提供 `HELM_EMAIL_PASSWORD`。同一账号再次设置时，回车会保留已有密码。如需清除，请手动从 JSON 中移除旧密码。

登录失败时，请核对 TLS 设置、端口和服务商是否支持应用专用密码。微信检查只查看本地桥接路径和数据库目录。读取聊天内容需要另行授权的集成工具。

在仓库根目录运行 `python -m unittest discover -s tests` 可执行本地测试。

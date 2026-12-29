[English](README.md) · **简体中文**

<img src="assets/readme/helm.svg" width="100%" alt="Helm 与你的 Agent 协作，将一份会议转录整理成中英文纪要">

# Helm · AI Agent 的个人工作中枢

把会议转录、纪要和变更日志放在同一个本地项目目录，换个 Agent 也能接着工作。Helm 找出缺失的纪要，Agent 起草内容，保存和发送由你决定。

**v1.6.2** · Python 3.10+ · 运行时仅依赖标准库 · [MIT 许可](LICENSE)

## 试一试，找出缺失的双语纪要

在刚下载的仓库根目录运行以下命令。示例会创建一个本地目录和一份空白转录，无需账号、模型或安装依赖。根据你的环境，可将 `python` 换成 `python3` 或 `py -3`。

```bash
python -m helm.cli init Demo --root ./helm-demo --language en
python -c "from pathlib import Path; Path('helm-demo/Transcripts/weekly.md').touch(exist_ok=False)"
python -m helm.cli minutes missing --root ./helm-demo
```

扫描结果会显示 **`missing_count: 1`**，表示有一场会议需要处理。`missing_cn` 和 `missing_en` 都为真，说明两个版本都缺失。扫描只检查文件名，空白纪要文件也算已存在。

处理真实会议时，把转录内容放进 `weekly.md`。加载[会议纪要技能](skills/helm-meeting-minutes/SKILL.md) 后，可以这样告诉 Agent：

> 根据 helm-demo 里的 weekly.md 起草中英文纪要。保留发言人原名，没明确负责人的地方标注“待确认”。先给我看两份草稿，确认后再保存。

目标文件是 `Minutes/weekly_中文纪要.md` 和 `Minutes/weekly_英文纪要.md`。确认保存后再次扫描，应看到 `missing_count: 0`。

## 设置自己的工作空间

```bash
python -m helm.cli setup
python -m helm.cli doctor
```

按提示选择项目目录、目录语言、纪要语言和 Agent 交互语言。仅在本地使用时，可以跳过所有外部服务。向导最后会生成宿主所需的 MCP 配置。如需同时安装技能，Windows 可用 `pwsh -File ./setup.ps1`，macOS 或 Linux 可用 `bash setup.sh` 代替上面的 Python 初始化命令。已有的同名技能目录会跳过。

如果已安装初始化技能，也可以直接告诉 Agent **“帮我初始化这个项目的 Helm 工作空间，先列出准备做的改动。”**

### 切换项目

```bash
python -m helm.cli init Atlas --root ~/Work/Atlas --language en --output both --activate
python -m helm.cli init Orion --root ~/Work/Orion --language zh --output zh --activate
python -m helm.cli workspace list
python -m helm.cli workspace use Atlas
python -m helm.cli minutes missing
```

`--root` 就是项目目录。加上 `--activate` 会注册该项目，后续命令默认使用它。初始化会保留已有文件。首次初始化还可用 `--folder transcripts=Calls` 等参数自定义目录名。

## 五个常用工作流

| 技能 | 产出 |
| --- | --- |
| [初始化](skills/helm-setup/SKILL.md) | 项目目录和可选连接器的检查结果 |
| [会议纪要](skills/helm-meeting-minutes/SKILL.md) | 适合群聊的中文纪要、英文邮件纪要或两者 |
| [收件箱整理](skills/helm-inbox-triage/SKILL.md) | 按期限排列的待办，合并重复事项并保留来源 |
| [工作空间日志](skills/helm-workspace-log/SKILL.md) | 文件整理方案和按时间倒序排列的变更记录 |
| [会议复盘](skills/helm-meeting-coach/SKILL.md) | 对照原文的沟通建议和练习计划 |

## 离线导航台、项目主计划、日报切日期看板、轻量原生壳与提醒（v1.6.2）

```bash
python -m helm.cli schedule add --date 2026-06-01 --time 15:00 --title "项目周会"
python -m helm.cli schedule list
python -m helm.cli people list
python -m helm.cli portal
python -m helm.cli remind test
python -m helm.cli remind install --lead-minutes 15
python -m helm.cli skill
python -m helm.cli skill install
```

- `helm portal` 扫描工作区全部非隐藏文件，结合 `~/.helm/schedule.json` 与 `~/.helm/config.json` 中的 `portal.pinned` 生成离线单文件 `工作导航台.html`（双栏 App 布局、明暗双主题、置顶卡片、`Ctrl+K` 即时搜索、一键复制路径）。
- **AI 驱动项目主计划（`helm/plan.py`）**：纯只读 P0 门点倒计时卡片与分级里程碑表，数据存于 `~/.helm/major_plan.json`（参考[主计划示例](templates/major-plan.example.json)），首页近期节点卡片与侧栏「项目计划」页共用同一数据源。
- **内置工作日报看板（左上切日期）**：侧栏「工作日报」Tab 自动发现 `<workspace>/汇报材料/日报/YYYY-MM-DD_工作日报.json`，左上角提供日期 `<select>` 与前/后一天切换，在导航台内直接渲染完整结构化日报与可点击产出链接，并支持右上角独立网页打开。
- **约 1 MB 轻量无边框原生桌面壳（`desktop_shell/`）**：零后端纯 Rust WebView2 壳，直接加载离线 `工作导航台.html`，支持无边框拖动、`— □ ×` 原生顶栏控制、关闭最小化到系统托盘，以及 `teamsub://` / `.docx` / `.xlsx` / `.pdf` 系统默认程序直达；Windows Toast 通知注册自定义 AUMID `Helm.WorkHub`（顶部直接显示「领航台 · Helm」）。
- **固定网页日报模板（数据与视图分离）**：AI 只需填写结构化 JSON（参考[日报示例](templates/daily-report.example.json)），调用 `helm report build` 或 `helm_build_daily_report` 一键渲染标准明暗双主题 HTML 日报（`<date>_工作日报.html` + 同源 `.json`），无需手拼 HTML。
- **日历与会前简报**：支持周期例会规则 + 单日专属覆盖（`~/.helm/schedule.json`）；导航台内置仿飞书周视图时间轴与月视图，点击任意会议弹出只读「会前简报」卡片（怎么称呼、预计议题、会议号一键复制、自动关联历史纪要与 TeamsSub 跳转）。
- **左上角项目切换器**：支持在 `~/.helm/config.json` 的 `projects` 之间一键切换（标识主项目 / 留档）。
- **人员图谱（自上而下层级流）**：在 `~/.helm/people.json` 维护多阵营与 `L1 → L2 → L3` 分层联系人（参考[人员图谱示例](templates/people.example.json)），导航台左侧栏自动出现原生「人员图谱」视图并支持 `Ctrl+K` 搜人。
- **TeamsSub 联动**：当会议转录 `.md` 前 15 行包含 `## 来源：<session>.sqlite3`（或 `## Source: <session>.sqlite3`）时，导航台操作列自动生成 `TeamsSub` 按钮（`teamsub://open?session=<session>`），点击直达 TeamsSub 对应历史会议详情页。
- `helm remind` 通过 Windows 原生 WinRT Toast（含气球回退）在会前弹窗提醒，经由 `~/.helm/reminded.json` 去重，并可用 `schtasks` 注册静默用户级定时任务 `HelmMeetingReminder`。

## 连接 Agent

技能提供工作步骤，CLI 和 17 个标准输入输出模式的 MCP 工具共用本地配置。内置邮箱功能可读取邮件头、发送纯文本邮件。飞书和微信的状态检查不提供聊天记录。

**发送前请核对内容。** 技能要求写入前获得授权，每次发送都需单独确认。SMTP 工具默认只预览，但调用方传入 JSON 布尔值 `confirm: true` 即可发送，请保留宿主的审批机制。向导中手动输入的密码会以明文保存在 JSON 文件中，建议运行时通过 `HELM_EMAIL_PASSWORD` 提供。

[宿主配置、工具与排障指南](docs/guide.zh-CN.md) · [配置示例](templates/config.example.json) · [日程示例](templates/schedule.example.json) · [许可证](LICENSE)

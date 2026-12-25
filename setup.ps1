<#
.SYNOPSIS
    Helm 4-stage interactive setup wizard for Windows (PowerShell 7+ / Windows PowerShell).
.DESCRIPTION
    Stage 1: Workspace root & initial project folders
    Stage 2: Email (IMAP/SMTP) with built-in presets and hidden password input
    Stage 3: Feishu (lark-cli) check & optional WeChat read-only bridge paths
    Stage 4: Cross-host MCP snippets & optional installation of skills into ~/.agents/skills
#>

[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$ConfigDir = Join-Path $HOME ".helm"
$ConfigPath = Join-Path $ConfigDir "config.json"

function Write-Stage([string]$Title) {
    Write-Host ""
    Write-Host "==================================================" -ForegroundColor Cyan
    Write-Host "  $Title" -ForegroundColor Cyan
    Write-Host "==================================================" -ForegroundColor Cyan
}

function Read-Default([string]$Prompt, [string]$DefaultValue = "") {
    if ($DefaultValue) {
        $val = Read-Host "$Prompt [$DefaultValue]"
        if ([string]::IsNullOrWhiteSpace($val)) { return $DefaultValue }
        return $val.Trim()
    }
    $val = Read-Host $Prompt
    return $val.Trim()
}

function Read-SecretPlain([string]$Prompt) {
    $sec = Read-Host $Prompt -AsSecureString
    if ($null -eq $sec -or $sec.Length -eq 0) { return "" }
    $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
    try {
        return [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    } finally {
        [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

# Load existing config if present
$cfg = @{
    workspace = @{ root = "" }
    email     = @{
        address   = ""
        password  = ""
        imap_host = ""
        imap_port = 993
        smtp_host = ""
        smtp_port = 465
        use_ssl   = $true
    }
    feishu    = @{ cli = "lark-cli" }
    wechat    = @{ data_dir = ""; cli_entry = "" }
}

if (Test-Path $ConfigPath) {
    try {
        $existing = Get-Content -Path $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($existing.workspace.root) { $cfg.workspace.root = [string]$existing.workspace.root }
        if ($existing.email.address) { $cfg.email.address = [string]$existing.email.address }
        if ($existing.email.password) { $cfg.email.password = [string]$existing.email.password }
        if ($existing.email.imap_host) { $cfg.email.imap_host = [string]$existing.email.imap_host }
        if ($existing.email.imap_port) { $cfg.email.imap_port = [int]$existing.email.imap_port }
        if ($existing.email.smtp_host) { $cfg.email.smtp_host = [string]$existing.email.smtp_host }
        if ($existing.email.smtp_port) { $cfg.email.smtp_port = [int]$existing.email.smtp_port }
        if ($null -ne $existing.email.use_ssl) { $cfg.email.use_ssl = [bool]$existing.email.use_ssl }
        if ($existing.feishu.cli) { $cfg.feishu.cli = [string]$existing.feishu.cli }
        if ($existing.wechat.data_dir) { $cfg.wechat.data_dir = [string]$existing.wechat.data_dir }
        if ($existing.wechat.cli_entry) { $cfg.wechat.cli_entry = [string]$existing.wechat.cli_entry }
    } catch {
        Write-Warning "Existing config could not be parsed; starting with defaults."
    }
}

Write-Host "Helm Setup Wizard" -ForegroundColor Green

# ------------------------------------------------------------------
# Stage 1: Workspace & Initial Project
# ------------------------------------------------------------------
Write-Stage "Stage 1/4: Workspace & Initial Project"
$defaultRoot = if ($cfg.workspace.root) { $cfg.workspace.root } else { Join-Path $HOME "Work" }
$wsRoot = Read-Default "Workspace root directory" $defaultRoot
$cfg.workspace.root = $wsRoot

$projectName = Read-Default "Initial project name (leave blank to skip folder init)" ""
if (-not [string]::IsNullOrWhiteSpace($projectName)) {
    $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCmd) {
        & python (Join-Path $RepoRoot "helm\cli.py") init $projectName --root $wsRoot
    } else {
        New-Item -ItemType Directory -Force -Path $wsRoot | Out-Null
        foreach ($d in @("会议转录", "会议纪要", "项目表格", "汇报材料", "学习资料")) {
            New-Item -ItemType Directory -Force -Path (Join-Path $wsRoot $d) | Out-Null
        }
        Write-Host "Created standard directories under $wsRoot" -ForegroundColor Green
    }
}

# ------------------------------------------------------------------
# Stage 2: Email (IMAP / SMTP)
# ------------------------------------------------------------------
Write-Stage "Stage 2/4: Email Configuration (IMAP / SMTP)"
Write-Host "  1. 网易灵犀 / 网易企业邮 (imaphz.qiye.163.com)"
Write-Host "  2. 网易 163 邮箱 (imap.163.com)"
Write-Host "  3. QQ 邮箱 (imap.qq.com)"
Write-Host "  4. Gmail (imap.gmail.com)"
Write-Host "  5. Outlook / Office 365 (outlook.office365.com)"
Write-Host "  6. 飞书企业邮箱 (imap.feishu.cn)"
Write-Host "  7. Custom IMAP / SMTP"
Write-Host "  0. Skip / keep current"

$emailChoice = Read-Default "Choose email provider" "0"
$presets = @{
    "1" = @{ imap_host = "imaphz.qiye.163.com"; imap_port = 993; smtp_host = "smtphz.qiye.163.com"; smtp_port = 465; use_ssl = $true }
    "2" = @{ imap_host = "imap.163.com";        imap_port = 993; smtp_host = "smtp.163.com";        smtp_port = 465; use_ssl = $true }
    "3" = @{ imap_host = "imap.qq.com";         imap_port = 993; smtp_host = "smtp.qq.com";         smtp_port = 465; use_ssl = $true }
    "4" = @{ imap_host = "imap.gmail.com";      imap_port = 993; smtp_host = "smtp.gmail.com";      smtp_port = 465; use_ssl = $true }
    "5" = @{ imap_host = "outlook.office365.com"; imap_port = 993; smtp_host = "smtp.office365.com"; smtp_port = 587; use_ssl = $false }
    "6" = @{ imap_host = "imap.feishu.cn";      imap_port = 993; smtp_host = "smtp.feishu.cn";      smtp_port = 465; use_ssl = $true }
}

if ($presets.ContainsKey($emailChoice)) {
    $p = $presets[$emailChoice]
    $cfg.email.imap_host = $p.imap_host
    $cfg.email.imap_port = $p.imap_port
    $cfg.email.smtp_host = $p.smtp_host
    $cfg.email.smtp_port = $p.smtp_port
    $cfg.email.use_ssl = $p.use_ssl
    $cfg.email.address = Read-Default "Email address" $cfg.email.address
    $pwdInput = Read-SecretPlain "Auth code / app password (hidden, press Enter to keep current)"
    if ($pwdInput) { $cfg.email.password = $pwdInput }
} elseif ($emailChoice -eq "7") {
    $cfg.email.address = Read-Default "Email address" $cfg.email.address
    $cfg.email.imap_host = Read-Default "IMAP host" $cfg.email.imap_host
    $cfg.email.imap_port = [int](Read-Default "IMAP port" ([string]$cfg.email.imap_port))
    $cfg.email.smtp_host = Read-Default "SMTP host" $cfg.email.smtp_host
    $cfg.email.smtp_port = [int](Read-Default "SMTP port" ([string]$cfg.email.smtp_port))
    $pwdInput = Read-SecretPlain "Auth code / app password (hidden, press Enter to keep current)"
    if ($pwdInput) { $cfg.email.password = $pwdInput }
}

# ------------------------------------------------------------------
# Stage 3: Feishu & Optional WeChat Bridge
# ------------------------------------------------------------------
Write-Stage "Stage 3/4: Feishu & Optional WeChat Read-Only Bridge"
$cfg.feishu.cli = Read-Default "Feishu CLI command" $cfg.feishu.cli
$larkCmd = Get-Command $cfg.feishu.cli -ErrorAction SilentlyContinue
if ($larkCmd) {
    Write-Host "Found Feishu CLI at: $($larkCmd.Source)" -ForegroundColor Green
    Write-Host "To authenticate or renew personal scopes without admin review, run:" -ForegroundColor Yellow
    Write-Host "  $($cfg.feishu.cli) auth login --domain im,calendar,docs,drive"
} else {
    Write-Host "Feishu CLI '$($cfg.feishu.cli)' not found in PATH (optional)." -ForegroundColor Yellow
}

$cfg.wechat.data_dir = Read-Default "Optional WeChat decrypted data_dir (Enter to skip)" $cfg.wechat.data_dir
$cfg.wechat.cli_entry = Read-Default "Optional WeChat CLI entry path (Enter to skip)" $cfg.wechat.cli_entry

# Save ~/.helm/config.json as UTF-8 without BOM
New-Item -ItemType Directory -Force -Path $ConfigDir | Out-Null
$jsonText = ($cfg | ConvertTo-Json -Depth 5) + "`n"
[System.IO.File]::WriteAllText($ConfigPath, $jsonText, [System.Text.UTF8Encoding]::new($false))
Write-Host ""
Write-Host "Saved configuration to $ConfigPath" -ForegroundColor Green

# ------------------------------------------------------------------
# Stage 4: Cross-Host MCP Snippets & Skills Installation
# ------------------------------------------------------------------
Write-Stage "Stage 4/4: Cross-Host MCP Config & Agent Skills"
$mcpScript = Join-Path $RepoRoot "helm\mcp_server.py"
$pythonExe = (Get-Command python -ErrorAction SilentlyContinue)?.Source
if (-not $pythonExe) { $pythonExe = "python" }

$mcpJson = @{
    mcpServers = @{
        helm = @{
            command = $pythonExe
            args    = @($mcpScript)
        }
    }
} | ConvertTo-Json -Depth 5

Write-Host "Antigravity (~/.gemini/config/mcp_config.json) / Cursor (.cursor/mcp.json):" -ForegroundColor Yellow
Write-Host $mcpJson
Write-Host ""
Write-Host "Claude Code:" -ForegroundColor Yellow
Write-Host "  claude mcp add helm -- `"$pythonExe`" `"$mcpScript`""
Write-Host ""

$installSkills = Read-Default "Install Helm skills into ~/.agents/skills? (y/N)" "N"
if ($installSkills -match "^[Yy]") {
    $targetSkillsRoot = Join-Path $HOME ".agents\skills"
    New-Item -ItemType Directory -Force -Path $targetSkillsRoot | Out-Null
    Get-ChildItem -Path (Join-Path $RepoRoot "skills") -Directory | ForEach-Object {
        $dest = Join-Path $targetSkillsRoot $_.Name
        Copy-Item -Path $_.FullName -Destination $dest -Recurse -Force
        Write-Host "  Installed skill: $($_.Name) -> $dest" -ForegroundColor Green
    }
}

Write-Host ""
Write-Host "Done! Run 'python -m helm.cli doctor' to verify your setup." -ForegroundColor Green

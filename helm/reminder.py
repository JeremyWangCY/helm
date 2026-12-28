"""Lightweight Windows desktop toast reminder for Helm (pure Python stdlib).

Uses PowerShell + WinRT Windows.UI.Notifications.ToastNotificationManager,
falling back gracefully to System.Windows.Forms.NotifyIcon balloon tips.
Deduplicates reminders via ~/.helm/reminded.json.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import locale
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Callable

from helm.schedule import upcoming_events

DEFAULT_TASK_NAME = "HelmMeetingReminder"
DEFAULT_AUMID = "Helm.WorkHub"
DEFAULT_APP_DISPLAY_NAME = "领航台 · Helm"


def get_reminded_path(explicit_path: str | Path | None = None) -> Path:
    if explicit_path:
        return Path(explicit_path).expanduser()
    env_path = os.environ.get("HELM_REMINDED", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".helm" / "reminded.json"


def _load_reminded(path: Path, now: dt.datetime) -> dict[str, str]:
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}

    cutoff = (now - dt.timedelta(days=7)).date().isoformat()
    cleaned: dict[str, str] = {}
    for key, stamp in data.items():
        if not isinstance(key, str) or not isinstance(stamp, str):
            continue
        date_part = key.split("|", 1)[0]
        if len(date_part) == 10 and date_part < cutoff:
            continue
        cleaned[key] = stamp
    return cleaned


def _save_reminded(path: Path, data: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
    temp = Path(stream.name)
    try:
        with stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _ps_escape(text: str) -> str:
    return text.replace("'", "''")


def _resolve_toast_logo(logo_path: str | Path | None = None) -> str:
    candidate = (
        Path(logo_path).expanduser().resolve()
        if logo_path
        else Path(__file__).resolve().parent.parent / "assets" / "helm-icon.png"
    )
    if candidate.is_file():
        return candidate.as_uri()
    return ""


def _resolve_toast_logo_path(logo_path: str | Path | None = None) -> Path | None:
    candidate = (
        Path(logo_path).expanduser().resolve()
        if logo_path
        else Path(__file__).resolve().parent.parent / "assets" / "helm-icon.png"
    )
    return candidate if candidate.is_file() else None


def ensure_windows_aumid(
    app_id: str = DEFAULT_AUMID,
    display_name: str = DEFAULT_APP_DISPLAY_NAME,
    logo_path: str | Path | None = None,
) -> dict[str, Any]:
    """Register HKCU AppUserModelId so Windows toasts display '领航台 · Helm' instead of PowerShell."""
    if sys.platform != "win32":
        return {"ok": False, "error": "Windows registry is only available on Windows."}
    try:
        import winreg

        reg_path = rf"Software\Classes\AppUserModelId\{app_id}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, reg_path) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, display_name)
            winreg.SetValueEx(key, "IconBackgroundColor", 0, winreg.REG_SZ, "0")
            logo_file = _resolve_toast_logo_path(logo_path)
            if logo_file:
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(logo_file))
        return {"ok": True, "app_id": app_id, "display_name": display_name, "reg_path": reg_path}
    except OSError as exc:
        return {"ok": False, "app_id": app_id, "error": str(exc)}


def _build_toast_script(
    title: str,
    message: str,
    app_id: str = DEFAULT_AUMID,
    logo_uri: str = "",
) -> str:
    t = _ps_escape(title)
    m = _ps_escape(message)
    aid = _ps_escape(app_id)
    logo = _ps_escape(logo_uri)
    return f"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$title = '{t}'
$msg = '{m}'
$appId = '{aid}'
$logoUri = '{logo}'
try {{
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
    $escapedTitle = [System.Security.SecurityElement]::Escape($title)
    $escapedMsg = [System.Security.SecurityElement]::Escape($msg)
    $logoXml = ''
    if ($logoUri) {{
        $escapedLogo = [System.Security.SecurityElement]::Escape($logoUri)
        $logoXml = "<image placement='appLogoOverride' hint-crop='none' src='$escapedLogo'/>"
    }}
    $xmlStr = "<toast><visual><binding template='ToastGeneric'>$logoXml<text>$escapedTitle</text><text>$escapedMsg</text></binding></visual></toast>"
    $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
    $xml.LoadXml($xmlStr)
    $toast = New-Object Windows.UI.Notifications.ToastNotification $xml
    [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)
    Write-Output 'METHOD:winrt'
}} catch {{
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    $icon = New-Object System.Windows.Forms.NotifyIcon
    $icon.Icon = [System.Drawing.SystemIcons]::Information
    $icon.BalloonTipIcon = [System.Windows.Forms.ToolTipIcon]::Info
    $icon.BalloonTipTitle = $title
    $icon.BalloonTipText = $msg
    $icon.Visible = $true
    $icon.ShowBalloonTip(6000)
    Start-Sleep -Milliseconds 6500
    $icon.Dispose()
    Write-Output 'METHOD:balloon'
}}
""".strip()


def send_windows_toast(
    title: str,
    message: str,
    app_id: str = DEFAULT_AUMID,
    logo_path: str | Path | None = None,
) -> dict[str, Any]:
    """Display a Windows toast notification via PowerShell WinRT with NotifyIcon fallback."""
    if sys.platform != "win32":
        return {"ok": False, "error": "Windows toast notifications are only supported on Windows."}

    ensure_windows_aumid(app_id=app_id, logo_path=logo_path)
    logo_uri = _resolve_toast_logo(logo_path)
    script = _build_toast_script(title, message, app_id=app_id, logo_uri=logo_uri)
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    shell = shutil.which("powershell.exe") or shutil.which("powershell") or "powershell.exe"
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [
                shell,
                "-NoProfile",
                "-NonInteractive",
                "-InputFormat",
                "None",
                "-EncodedCommand",
                encoded,
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding=locale.getpreferredencoding(False) or "utf-8",
            errors="replace",
            timeout=20,
            creationflags=creationflags,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "method": "timeout", "title": title, "message": message, "stderr": "PowerShell toast timed out"}
    method = "unknown"
    for line in proc.stdout.splitlines():
        if line.startswith("METHOD:"):
            method = line.split(":", 1)[1].strip()
    return {
        "ok": proc.returncode == 0,
        "method": method,
        "title": title,
        "message": message,
        "stderr": proc.stderr.strip(),
    }


def send_test_notification(
    notifier: Callable[[str, str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Send a test Windows desktop notification to verify permissions."""
    fn = notifier or send_windows_toast
    return fn("Helm 会议提醒 · 测试", "Windows 桌面通知已就绪，会前 15 分钟将自动弹窗提醒。")


def check_and_notify(
    lead_minutes: int = 15,
    *,
    now: dt.datetime | None = None,
    schedule_path: str | Path | None = None,
    reminded_path: str | Path | None = None,
    notifier: Callable[[str, str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Check upcoming meetings within lead_minutes and notify once per event."""
    current = now or dt.datetime.now()
    r_path = get_reminded_path(reminded_path)
    reminded = _load_reminded(r_path, current)
    upcoming = upcoming_events(lead_minutes=lead_minutes, now=current, schedule_path=schedule_path)
    fn = notifier or send_windows_toast

    notified: list[dict[str, Any]] = []
    skipped: list[str] = []
    errors: list[dict[str, Any]] = []
    dirty = False

    for ev in upcoming:
        key = ev["key"]
        if key in reminded:
            skipped.append(key)
            continue
        title = f"Helm 会议提醒 · {ev['time']}"
        mins = ev["minutes_until"]
        when_text = "即将开始" if mins <= 0 else f"还有 {mins} 分钟开始"
        topics = ev.get("agenda") or ev.get("expected_topics") or []
        topic_hint = f" · {topics[0]}" if topics else ""
        body = f"{ev['title']}（{when_text}）{topic_hint}"
        res = fn(title, body)
        if res.get("ok"):
            reminded[key] = current.isoformat(timespec="seconds")
            dirty = True
            notified.append({"key": key, "title": title, "message": body, "method": res.get("method", "")})
        else:
            errors.append({"key": key, "error": res.get("error") or res.get("stderr") or "Notification failed"})

    if dirty:
        _save_reminded(r_path, reminded)

    return {
        "ok": len(errors) == 0,
        "checked": len(upcoming),
        "notified": notified,
        "skipped_reminded": skipped,
        "errors": errors,
        "reminded_path": str(r_path),
    }


def _find_pythonw() -> str:
    exe = Path(sys.executable)
    candidate = exe.with_name("pythonw.exe")
    if candidate.is_file():
        return str(candidate)
    found = shutil.which("pythonw.exe") or shutil.which("pythonw")
    if found:
        return found
    return str(exe)


def install_windows_task(
    repo_root: str | Path | None = None,
    *,
    lead_minutes: int = 15,
    interval_minutes: int = 5,
    task_name: str = DEFAULT_TASK_NAME,
) -> dict[str, Any]:
    """Register a user-level Windows Scheduled Task running pythonw.exe silently."""
    if sys.platform != "win32":
        return {"ok": False, "error": "Windows Scheduled Task installation is only supported on Windows."}
    if interval_minutes < 1 or lead_minutes < 0:
        raise ValueError("interval_minutes must be >= 1 and lead_minutes must be >= 0")

    repo = Path(repo_root).expanduser().resolve() if repo_root else Path(__file__).resolve().parent.parent
    pythonw = _find_pythonw()
    snippet = (
        f"import sys; sys.path.insert(0, r'{repo}'); "
        f"from helm.reminder import check_and_notify; check_and_notify(lead_minutes={int(lead_minutes)})"
    )
    tr_cmd = f'"{pythonw}" -c "{snippet}"'
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        [
            "schtasks",
            "/Create",
            "/F",
            "/SC",
            "MINUTE",
            "/MO",
            str(int(interval_minutes)),
            "/TN",
            task_name,
            "/TR",
            tr_cmd,
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding=locale.getpreferredencoding(False) or "utf-8",
        errors="replace",
        timeout=15,
        creationflags=creationflags,
    )
    return {
        "ok": proc.returncode == 0,
        "task_name": task_name,
        "interval_minutes": int(interval_minutes),
        "lead_minutes": int(lead_minutes),
        "pythonw": pythonw,
        "command": tr_cmd,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }

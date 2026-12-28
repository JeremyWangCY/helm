"""IMAP/SMTP email connector using Python standard library only."""

from __future__ import annotations

import email
from email.header import decode_header
from email.message import EmailMessage
import imaplib
import smtplib
import ssl
from typing import Any


def _decode_header_value(raw: str | None) -> str:
    if not raw:
        return ""
    parts: list[str] = []
    for chunk, charset in decode_header(raw):
        if isinstance(chunk, bytes):
            enc = charset or "utf-8"
            try:
                parts.append(chunk.decode(enc, errors="replace"))
            except LookupError:
                parts.append(chunk.decode("utf-8", errors="replace"))
        else:
            parts.append(chunk)
    return "".join(parts).strip()


def _email_cfg(cfg: dict[str, Any]) -> dict[str, Any]:
    return cfg.get("email", {}) if isinstance(cfg, dict) else {}


def _missing_fields(ecfg: dict[str, Any], require_smtp: bool = False) -> list[str]:
    required = ["address", "password", "imap_host"]
    if require_smtp:
        required.append("smtp_host")
    return [k for k in required if not str(ecfg.get(k, "")).strip()]


def _open_imap(ecfg: dict[str, Any], timeout: int = 15) -> imaplib.IMAP4:
    host = str(ecfg["imap_host"]).strip()
    port = int(ecfg.get("imap_port", 993))
    use_ssl = bool(ecfg.get("use_ssl", True))
    client: imaplib.IMAP4
    if use_ssl:
        client = imaplib.IMAP4_SSL(host, port, timeout=timeout, ssl_context=ssl.create_default_context())
    else:
        client = imaplib.IMAP4(host, port, timeout=timeout)
        try:
            client.starttls(ssl_context=ssl.create_default_context())
        except Exception:
            client.shutdown()
            raise
    client.login(str(ecfg["address"]).strip(), str(ecfg["password"]))
    return client


def email_status(cfg: dict[str, Any], verify_login: bool = True) -> dict[str, Any]:
    """Check email configuration completeness and optional live IMAP login."""
    ecfg = _email_cfg(cfg)
    missing = _missing_fields(ecfg)
    result: dict[str, Any] = {
        "configured": len(missing) == 0,
        "missing_fields": missing,
        "address": str(ecfg.get("address", "")),
        "imap_host": str(ecfg.get("imap_host", "")),
        "imap_port": int(ecfg.get("imap_port", 993)),
        "smtp_host": str(ecfg.get("smtp_host", "")),
        "smtp_port": int(ecfg.get("smtp_port", 465)),
        "use_ssl": bool(ecfg.get("use_ssl", True)),
        "has_password": bool(ecfg.get("password")),
    }
    if missing or not verify_login:
        return result

    client = None
    try:
        client = _open_imap(ecfg)
        typ, data = client.select("INBOX", readonly=True)
        if typ != "OK":
            raise RuntimeError("Cannot open INBOX")
        total = int(data[0].decode("ascii", errors="ignore")) if typ == "OK" and data and data[0] else 0
        result["connected"] = True
        result["inbox_count"] = total
    except Exception as exc:
        result["connected"] = False
        result["error"] = str(exc)
    finally:
        if client is not None:
            try:
                client.logout()
            except Exception:
                pass
    return result


def email_list_inbox(
    cfg: dict[str, Any],
    limit: int = 10,
    keyword: str = "",
    unread_only: bool = False,
    folder: str = "INBOX",
) -> dict[str, Any]:
    """List recent email headers from IMAP inbox without marking messages read."""
    ecfg = _email_cfg(cfg)
    missing = _missing_fields(ecfg)
    if missing:
        return {
            "ok": False,
            "error": f"Email not configured; missing fields: {', '.join(missing)}",
            "messages": [],
        }

    limit = max(1, min(int(limit), 50))
    kw = keyword.strip().lower()
    client = None
    try:
        client = _open_imap(ecfg)
        typ, _ = client.select(folder, readonly=True)
        if typ != "OK":
            return {"ok": False, "error": f"Failed to select folder: {folder}", "messages": []}

        criteria = "UNSEEN" if unread_only else "ALL"
        typ, data = client.search(None, criteria)
        if typ != "OK":
            return {"ok": False, "error": "IMAP search failed", "messages": []}
        if not data or not data[0]:
            return {"ok": True, "folder": folder, "total_matched": 0, "messages": []}

        all_ids = data[0].split()
        # Scan from newest to oldest; scan a bounded window when keyword filtering.
        scan_window = max(limit * 5, 50) if kw else limit
        candidate_ids = list(reversed(all_ids[-scan_window:]))

        messages: list[dict[str, Any]] = []
        for msg_id in candidate_ids:
            typ, fetched = client.fetch(
                msg_id,
                "(FLAGS BODY.PEEK[HEADER.FIELDS (SUBJECT FROM DATE MESSAGE-ID)])",
            )
            if typ != "OK" or not fetched:
                continue

            raw_header = b""
            flags_bytes = b""
            for item in fetched:
                if isinstance(item, tuple):
                    flags_bytes += item[0] if isinstance(item[0], bytes) else b""
                    raw_header += item[1] if isinstance(item[1], bytes) else b""

            parsed = email.message_from_bytes(raw_header)
            subject = _decode_header_value(parsed.get("Subject"))
            sender = _decode_header_value(parsed.get("From"))
            date_str = _decode_header_value(parsed.get("Date"))
            message_id = _decode_header_value(parsed.get("Message-ID"))
            unread = b"\\Seen" not in flags_bytes

            if kw and kw not in subject.lower() and kw not in sender.lower():
                continue

            messages.append(
                {
                    "id": msg_id.decode("ascii", errors="ignore"),
                    "subject": subject,
                    "from": sender,
                    "date": date_str,
                    "message_id": message_id,
                    "unread": unread,
                }
            )
            if len(messages) >= limit:
                break

        return {
            "ok": True,
            "folder": folder,
            "returned": len(messages),
            "messages": messages,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "messages": []}
    finally:
        if client is not None:
            try:
                client.logout()
            except Exception:
                pass


def email_send(
    cfg: dict[str, Any],
    to: str | list[str],
    subject: str,
    body: str,
    cc: str | list[str] | None = None,
    confirm: bool = False,
) -> dict[str, Any]:
    """Send a plain-text email via SMTP. Requires confirm=True after human review."""
    ecfg = _email_cfg(cfg)
    missing = _missing_fields(ecfg, require_smtp=True)
    if missing:
        return {
            "ok": False,
            "sent": False,
            "error": f"Email SMTP not configured; missing fields: {', '.join(missing)}",
        }

    to_list = [to] if isinstance(to, str) else list(to)
    to_list = [addr.strip() for addr in to_list if addr and addr.strip()]
    cc_list = [cc] if isinstance(cc, str) else list(cc or [])
    cc_list = [addr.strip() for addr in cc_list if addr and addr.strip()]

    if not to_list:
        return {"ok": False, "sent": False, "error": "At least one recipient in 'to' is required."}

    if confirm is not True:
        return {
            "ok": True,
            "sent": False,
            "requires_confirmation": True,
            "message": "Dry-run preview only. Ask the user to confirm recipients, subject, and body, then call again with confirm=true.",
            "preview": {
                "from": str(ecfg["address"]).strip(),
                "to": to_list,
                "cc": cc_list,
                "subject": subject,
                "body": body,
            },
        }

    msg = EmailMessage()
    msg["From"] = str(ecfg["address"]).strip()
    msg["To"] = ", ".join(to_list)
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)
    msg["Subject"] = subject
    msg.set_content(body, subtype="plain", charset="utf-8")

    host = str(ecfg["smtp_host"]).strip()
    port = int(ecfg.get("smtp_port", 465))
    use_ssl = bool(ecfg.get("use_ssl", True))

    try:
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=15, context=ssl.create_default_context()) as server:
                server.login(str(ecfg["address"]).strip(), str(ecfg["password"]))
                refused = server.send_message(msg, to_addrs=to_list + cc_list)
        else:
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.starttls(context=ssl.create_default_context())
                server.login(str(ecfg["address"]).strip(), str(ecfg["password"]))
                refused = server.send_message(msg, to_addrs=to_list + cc_list)
        if refused:
            return {"ok": False, "sent": True, "partial": True, "refused": list(refused)}
        return {
            "ok": True,
            "sent": True,
            "to": to_list,
            "cc": cc_list,
            "subject": subject,
        }
    except Exception as exc:
        return {"ok": False, "sent": False, "error": str(exc)}

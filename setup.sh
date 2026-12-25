#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_DIR="${HOME}/.helm"
CONFIG_PATH="${CONFIG_DIR}/config.json"
PYTHON_BIN="$(command -v python3 || command -v python || true)"

if [ -z "${PYTHON_BIN}" ]; then
  echo "Error: Python >= 3.10 is required." >&2
  exit 1
fi

echo "=== Helm Setup Wizard ==="

echo ""
echo "[Stage 1/4] Workspace & Initial Project"
read -r -p "Workspace root directory [${HOME}/Work]: " WS_ROOT
WS_ROOT="${WS_ROOT:-${HOME}/Work}"
read -r -p "Initial project name (leave blank to skip folder init): " PROJECT_NAME
if [ -n "${PROJECT_NAME}" ]; then
  "${PYTHON_BIN}" "${REPO_ROOT}/helm/cli.py" init "${PROJECT_NAME}" --root "${WS_ROOT}"
fi

echo ""
echo "[Stage 2/4] Email Configuration (IMAP / SMTP)"
echo "  1. 网易灵犀 / 网易企业邮 (imaphz.qiye.163.com)"
echo "  2. 网易 163 邮箱 (imap.163.com)"
echo "  3. QQ 邮箱 (imap.qq.com)"
echo "  4. Gmail (imap.gmail.com)"
echo "  5. Outlook / Office 365 (outlook.office365.com)"
echo "  6. 飞书企业邮箱 (imap.feishu.cn)"
echo "  7. Custom IMAP / SMTP"
echo "  0. Skip / keep current"
read -r -p "Choose email provider [0]: " EMAIL_CHOICE
EMAIL_CHOICE="${EMAIL_CHOICE:-0}"

EMAIL_ADDR=""
EMAIL_PASS=""
IMAP_HOST=""
IMAP_PORT="993"
SMTP_HOST=""
SMTP_PORT="465"
USE_SSL="true"

case "${EMAIL_CHOICE}" in
  1) IMAP_HOST="imaphz.qiye.163.com"; SMTP_HOST="smtphz.qiye.163.com" ;;
  2) IMAP_HOST="imap.163.com"; SMTP_HOST="smtp.163.com" ;;
  3) IMAP_HOST="imap.qq.com"; SMTP_HOST="smtp.qq.com" ;;
  4) IMAP_HOST="imap.gmail.com"; SMTP_HOST="smtp.gmail.com" ;;
  5) IMAP_HOST="outlook.office365.com"; SMTP_HOST="smtp.office365.com"; SMTP_PORT="587"; USE_SSL="false" ;;
  6) IMAP_HOST="imap.feishu.cn"; SMTP_HOST="smtp.feishu.cn" ;;
  7)
    read -r -p "IMAP host: " IMAP_HOST
    read -r -p "IMAP port [993]: " IMAP_PORT
    IMAP_PORT="${IMAP_PORT:-993}"
    read -r -p "SMTP host: " SMTP_HOST
    read -r -p "SMTP port [465]: " SMTP_PORT
    SMTP_PORT="${SMTP_PORT:-465}"
    ;;
esac

if [ "${EMAIL_CHOICE}" != "0" ]; then
  read -r -p "Email address: " EMAIL_ADDR
  read -r -s -p "Auth code / app password (hidden): " EMAIL_PASS
  echo ""
fi

echo ""
echo "[Stage 3/4] Feishu & Optional WeChat Bridge"
read -r -p "Feishu CLI command [lark-cli]: " FEISHU_CLI
FEISHU_CLI="${FEISHU_CLI:-lark-cli}"
if command -v "${FEISHU_CLI}" >/dev/null 2>&1; then
  echo "Found ${FEISHU_CLI}. Authenticate or renew scopes with:"
  echo "  ${FEISHU_CLI} auth login --domain im,calendar,docs,drive"
else
  echo "${FEISHU_CLI} not found in PATH (optional)."
fi

read -r -p "Optional WeChat decrypted data_dir (Enter to skip): " WECHAT_DATA_DIR
read -r -p "Optional WeChat CLI entry path (Enter to skip): " WECHAT_CLI_ENTRY

mkdir -p "${CONFIG_DIR}"
HELM_SETUP_WS="${WS_ROOT}" \
HELM_SETUP_ADDR="${EMAIL_ADDR}" \
HELM_SETUP_PASS="${EMAIL_PASS}" \
HELM_SETUP_IMAP_H="${IMAP_HOST}" \
HELM_SETUP_IMAP_P="${IMAP_PORT}" \
HELM_SETUP_SMTP_H="${SMTP_HOST}" \
HELM_SETUP_SMTP_P="${SMTP_PORT}" \
HELM_SETUP_SSL="${USE_SSL}" \
HELM_SETUP_FEISHU="${FEISHU_CLI}" \
HELM_SETUP_WC_DIR="${WECHAT_DATA_DIR}" \
HELM_SETUP_WC_CLI="${WECHAT_CLI_ENTRY}" \
"${PYTHON_BIN}" - <<'PY'
import os
from helm.config import load_config, save_config

cfg = load_config()
if os.environ.get("HELM_SETUP_WS"):
    cfg["workspace"]["root"] = os.environ["HELM_SETUP_WS"]
if os.environ.get("HELM_SETUP_IMAP_H"):
    cfg["email"]["imap_host"] = os.environ["HELM_SETUP_IMAP_H"]
    cfg["email"]["imap_port"] = int(os.environ.get("HELM_SETUP_IMAP_P") or 993)
    cfg["email"]["smtp_host"] = os.environ["HELM_SETUP_SMTP_H"]
    cfg["email"]["smtp_port"] = int(os.environ.get("HELM_SETUP_SMTP_P") or 465)
    cfg["email"]["use_ssl"] = os.environ.get("HELM_SETUP_SSL", "true").lower() == "true"
if os.environ.get("HELM_SETUP_ADDR"):
    cfg["email"]["address"] = os.environ["HELM_SETUP_ADDR"]
if os.environ.get("HELM_SETUP_PASS"):
    cfg["email"]["password"] = os.environ["HELM_SETUP_PASS"]
if os.environ.get("HELM_SETUP_FEISHU"):
    cfg["feishu"]["cli"] = os.environ["HELM_SETUP_FEISHU"]
if os.environ.get("HELM_SETUP_WC_DIR"):
    cfg["wechat"]["data_dir"] = os.environ["HELM_SETUP_WC_DIR"]
if os.environ.get("HELM_SETUP_WC_CLI"):
    cfg["wechat"]["cli_entry"] = os.environ["HELM_SETUP_WC_CLI"]

path = save_config(cfg)
print(f"Saved config to {path}")
PY

echo ""
echo "[Stage 4/4] Cross-Host MCP Config & Agent Skills"
cat <<EOF
Add to Antigravity (~/.gemini/config/mcp_config.json) or Cursor (.cursor/mcp.json):
{
  "mcpServers": {
    "helm": {
      "command": "${PYTHON_BIN}",
      "args": ["${REPO_ROOT}/helm/mcp_server.py"]
    }
  }
}

Or Claude Code:
  claude mcp add helm -- "${PYTHON_BIN}" "${REPO_ROOT}/helm/mcp_server.py"
EOF

read -r -p "Install Helm skills into ~/.agents/skills? [y/N]: " INSTALL_SKILLS
if [[ "${INSTALL_SKILLS}" =~ ^[Yy]$ ]]; then
  mkdir -p "${HOME}/.agents/skills"
  cp -R "${REPO_ROOT}/skills/"* "${HOME}/.agents/skills/"
  echo "Installed skills into ${HOME}/.agents/skills"
fi

echo "Done! Run '${PYTHON_BIN} -m helm.cli doctor' to verify."

#!/usr/bin/env bash
set -eu
root="$(cd "$(dirname "$0")" && pwd)"
python_bin="${PYTHON_BIN:-python3}"
"$python_bin" -c 'import sys; sys.exit(sys.version_info < (3,10))' || { echo "Python 3.10+ required" >&2; exit 1; }
"$python_bin" "$root/helm/cli.py" setup
"$python_bin" "$root/helm/cli.py" skill install

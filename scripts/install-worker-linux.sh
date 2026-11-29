#!/usr/bin/env bash
# Install the INTEK-PI always-on background worker as a systemd user service (Linux).
# Note: Runs inside your user session so OS keyring (Secret Service) access works.
# To keep running even when you log out, enable linger:
#   loginctl enable-linger "$USER"
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="${1:-$HOME/.local/share/com.intek.intekpi}"
PYTHON_BIN="${REPO_ROOT}/backend/.venv/bin/python"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT_FILE="${UNIT_DIR}/intek-pi-worker.service"

mkdir -p "$UNIT_DIR" "$DATA_DIR"
cat > "$UNIT_FILE" <<EOF
[Unit]
Description=INTEK-PI Background Automation Worker
After=network-online.target

[Service]
Type=simple
WorkingDirectory=${REPO_ROOT}/backend
ExecStart=${PYTHON_BIN} -m app.scheduler.worker --data-dir "${DATA_DIR}"
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now intek-pi-worker.service
echo "Installed and started intek-pi-worker.service."
echo "Tip: run 'loginctl enable-linger $USER' so scheduled runs continue after logout."

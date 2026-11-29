#!/usr/bin/env bash
# Uninstall the INTEK-PI systemd user service (Linux).
set -euo pipefail

systemctl --user disable --now intek-pi-worker.service 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/intek-pi-worker.service"
systemctl --user daemon-reload || true
echo "Removed intek-pi-worker.service."

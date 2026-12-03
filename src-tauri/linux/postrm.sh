#!/bin/sh
# INTEK-PI Linux DEB post-remove hook (M9)
# Cleanly stops and removes the user-level systemd background worker service on uninstall.
set -e

if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
  if [ -n "${SUDO_USER:-}" ]; then
    USER_HOME=$(eval echo "~$SUDO_USER")
    UNIT="$USER_HOME/.config/systemd/user/intek-pi-worker.service"
    if [ -f "$UNIT" ]; then
      su - "$SUDO_USER" -c "systemctl --user disable --now intek-pi-worker.service 2>/dev/null || true"
      rm -f "$UNIT"
      su - "$SUDO_USER" -c "systemctl --user daemon-reload 2>/dev/null || true"
    fi
  fi
fi
exit 0

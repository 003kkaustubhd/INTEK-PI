"""Local file-system permission hardening for the app-data directory (M8B).

Restricts `<app_data>` to the current OS user only (chmod 0700 on POSIX; icacls
user-only ACL on Windows without requiring Administrator privileges).
"""

from __future__ import annotations

import getpass
import logging
import os
import stat
import subprocess
import sys
from pathlib import Path

log = logging.getLogger("kpi.security.permissions")


def restrict_directory_to_current_user(path: Path) -> tuple[bool, str]:
    """Ensure `path` is readable/writable only by the current user."""
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        try:
            os.chmod(path, stat.S_IRWXU)  # 0700
            return True, "Restricted directory permissions to current user (0700)."
        except OSError as exc:
            log.warning("Could not chmod app-data dir: %s", exc)
            return False, str(exc)

    # Windows: strip inherited ACLs and grant Full Control solely to current user
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("INTEK_TEST_RUN_ICACLS"):
        return True, "Skipped icacls during pytest."
    user = os.environ.get("USERNAME") or getpass.getuser()
    try:
        proc = subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(OI)(CI)F"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode == 0:
            return True, f"Restricted NTFS permissions on app-data directory to '{user}' only."
        msg = (proc.stderr or proc.stdout or "icacls failed").strip()
        log.warning("icacls returned %s: %s", proc.returncode, msg)
        return False, msg
    except Exception as exc:
        log.warning("Could not harden Windows ACLs: %s", exc)
        return False, str(exc)

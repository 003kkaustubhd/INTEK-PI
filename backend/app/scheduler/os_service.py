"""OS-level background worker registration (Windows Task Scheduler & Linux systemd user service).

Both run inside the user session so the OS credential manager (Windows Credential Manager /
Linux Secret Service) remains accessible without elevated administrator privileges.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

log = logging.getLogger("kpi.worker.service")

WINDOWS_TASK_NAME = "INTEK-PI Background Worker"
LINUX_UNIT_NAME = "intek-pi-worker.service"


def _worker_command(data_dir: Path) -> tuple[str, str]:
    python_exe = sys.executable
    args = f'-m app.scheduler.worker --data-dir "{data_dir}"'
    return python_exe, args


def is_os_service_installed() -> bool:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    if sys.platform == "win32":
        try:
            proc = subprocess.run(
                ["schtasks", "/Query", "/TN", WINDOWS_TASK_NAME],
                capture_output=True, text=True, timeout=10,
            )
            return proc.returncode == 0
        except Exception:
            return False
    unit = Path.home() / ".config" / "systemd" / "user" / LINUX_UNIT_NAME
    return unit.is_file()


def install_os_service(data_dir: Path) -> tuple[bool, str]:
    """Register the always-on background worker to start at user login."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return True, "Skipped OS service registration during pytest."

    python_exe, args = _worker_command(data_dir)
    if sys.platform == "win32":
        backend_dir = Path(__file__).resolve().parents[2]
        tr = f'cmd /c cd /d "{backend_dir}" && "{python_exe}" {args}'
        try:
            proc = subprocess.run(
                [
                    "schtasks", "/Create", "/F",
                    "/TN", WINDOWS_TASK_NAME,
                    "/SC", "ONLOGON",
                    "/TR", tr,
                ],
                capture_output=True, text=True, timeout=15,
            )
            if proc.returncode == 0:
                return True, f"Registered Windows Task Scheduler job '{WINDOWS_TASK_NAME}' (runs at logon)."
            return False, (proc.stderr or proc.stdout or "schtasks failed").strip()
        except Exception as exc:
            return False, str(exc)

    # Linux: systemd user service
    unit_dir = Path.home() / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    backend_dir = Path(__file__).resolve().parents[2]
    unit_path = unit_dir / LINUX_UNIT_NAME
    unit_path.write_text(
        f"""[Unit]
Description=INTEK-PI Background Automation Worker
After=network-online.target

[Service]
Type=simple
WorkingDirectory={backend_dir}
ExecStart={python_exe} {args}
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
""",
        encoding="utf-8",
    )
    if shutil.which("systemctl"):
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, timeout=10)
        subprocess.run(["systemctl", "--user", "enable", "--now", LINUX_UNIT_NAME], capture_output=True, timeout=10)
    return True, f"Installed systemd user unit at {unit_path}. Run 'loginctl enable-linger $USER' to keep running after logout."


def uninstall_os_service() -> tuple[bool, str]:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return True, "Skipped OS service removal during pytest."

    if sys.platform == "win32":
        try:
            proc = subprocess.run(
                ["schtasks", "/Delete", "/F", "/TN", WINDOWS_TASK_NAME],
                capture_output=True, text=True, timeout=15,
            )
            if proc.returncode == 0:
                return True, f"Removed Windows Task Scheduler job '{WINDOWS_TASK_NAME}'."
            return False, (proc.stderr or proc.stdout or "Task not found").strip()
        except Exception as exc:
            return False, str(exc)

    unit_path = Path.home() / ".config" / "systemd" / "user" / LINUX_UNIT_NAME
    if shutil.which("systemctl"):
        subprocess.run(["systemctl", "--user", "disable", "--now", LINUX_UNIT_NAME], capture_output=True, timeout=10)
    unit_path.unlink(missing_ok=True)
    return True, f"Removed systemd user unit {LINUX_UNIT_NAME}."

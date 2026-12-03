"""OS-level background worker registration (Windows user-level logon & Linux systemd user service).

Both run inside the user session without Administrator privileges so the OS credential manager
(Windows Credential Manager / Linux Secret Service) remains accessible.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

log = logging.getLogger("kpi.worker.service")

WINDOWS_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
WINDOWS_RUN_VALUE = "INTEK-PI-BackgroundWorker"
LINUX_UNIT_NAME = "intek-pi-worker.service"


def _worker_paths(data_dir: Path) -> tuple[Path, str, str, list[str]]:
    """Return `(cwd, executable, args_str, argv_list)` for either frozen sidecar or dev Python."""
    worker_bin = os.environ.get("INTEK_WORKER_BIN", "").strip()
    if worker_bin and Path(worker_bin).is_file():
        wp = Path(worker_bin)
        return wp.parent, str(wp), f'--data-dir "{data_dir}"', [str(wp), "--data-dir", str(data_dir)]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        ext = ".exe" if sys.platform == "win32" else ""
        candidate = exe_dir / f"intek-pi-worker{ext}"
        if candidate.is_file():
            return exe_dir, str(candidate), f'--data-dir "{data_dir}"', [str(candidate), "--data-dir", str(data_dir)]
    backend_dir = Path(__file__).resolve().parents[2]
    python_exe = sys.executable
    args = f'-m app.scheduler.worker --data-dir "{data_dir}"'
    return backend_dir, python_exe, args, [python_exe, "-m", "app.scheduler.worker", "--data-dir", str(data_dir)]


def _write_windows_vbs_launcher(data_dir: Path) -> Path:
    """Write a tiny VBScript wrapper so the worker launches silently at logon with no console flash."""
    cwd_path, exe_str, args, _ = _worker_paths(data_dir)
    # In dev mode prefer pythonw.exe next to python.exe; VBS window style 0 hides console either way.
    exe_path = Path(exe_str)
    if exe_path.name.lower() == "python.exe":
        pythonw = exe_path.with_name("pythonw.exe")
        if pythonw.is_file():
            exe_str = str(pythonw)
    cmd = f'"{exe_str}" {args}'.replace('"', '""')
    cwd = str(cwd_path).replace('"', '""')

    vbs_path = data_dir / "start-worker.vbs"
    data_dir.mkdir(parents=True, exist_ok=True)
    vbs_path.write_text(
        'Set sh = CreateObject("WScript.Shell")\r\n'
        f'sh.CurrentDirectory = "{cwd}"\r\n'
        f'sh.Run "{cmd}", 0, False\r\n',
        encoding="utf-8",
    )
    return vbs_path


def start_worker_detached(data_dir: Path) -> None:
    """Launch the standalone worker process detached from the backend (safe no-op if already locked)."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    cwd_path, _, _, cmd = _worker_paths(data_dir)
    try:
        if sys.platform == "win32":
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(
                cmd,
                cwd=str(cwd_path),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                creationflags=flags,
            )
        else:
            subprocess.Popen(
                cmd,
                cwd=str(cwd_path),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
    except Exception:
        log.exception("Failed to spawn detached worker process")


def is_os_service_installed() -> bool:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WINDOWS_RUN_KEY, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, WINDOWS_RUN_VALUE)
                return bool(val)
        except OSError:
            return False
    unit = Path.home() / ".config" / "systemd" / "user" / LINUX_UNIT_NAME
    return unit.is_file()


def install_os_service(data_dir: Path) -> tuple[bool, str]:
    """Register the always-on background worker to start at user login (no admin required)."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return True, "Skipped OS service registration during pytest."

    if sys.platform == "win32":
        try:
            import winreg

            vbs_path = _write_windows_vbs_launcher(data_dir)
            cmd = f'wscript.exe "{vbs_path}"'
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WINDOWS_RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, WINDOWS_RUN_VALUE, 0, winreg.REG_SZ, cmd)
            start_worker_detached(data_dir)
            return True, "Registered INTEK-PI Background Worker to start at Windows logon and started it now."
        except OSError as exc:
            return False, f"Could not register Windows logon entry: {exc}"

    # Linux: systemd user service
    backend_dir, python_exe, args, _ = _worker_paths(data_dir)
    unit_dir = Path.home() / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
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
    else:
        start_worker_detached(data_dir)
    return True, f"Installed systemd user unit at {unit_path}. Run 'loginctl enable-linger $USER' to keep running after logout."


def uninstall_os_service() -> tuple[bool, str]:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return True, "Skipped OS service removal during pytest."

    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WINDOWS_RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                try:
                    winreg.DeleteValue(key, WINDOWS_RUN_VALUE)
                except FileNotFoundError:
                    pass
            return True, "Removed INTEK-PI Background Worker from Windows logon startup."
        except OSError as exc:
            return False, f"Could not remove Windows logon entry: {exc}"

    unit_path = Path.home() / ".config" / "systemd" / "user"
    unit_file = unit_path / LINUX_UNIT_NAME
    if shutil.which("systemctl"):
        subprocess.run(["systemctl", "--user", "disable", "--now", LINUX_UNIT_NAME], capture_output=True, timeout=10)
    unit_file.unlink(missing_ok=True)
    return True, f"Removed systemd user unit {LINUX_UNIT_NAME}."

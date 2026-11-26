"""Process-level lifecycle test: the real `python -m app`, started the way the Tauri shell starts it."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

TOKEN = "k" * 64
BACKEND_DIR = Path(__file__).resolve().parents[1]


def _start(tmp_path: Path, token: str | None = TOKEN) -> subprocess.Popen[str]:
    env = {**os.environ, "KPI_DATA_DIR": str(tmp_path), "PYTHONUNBUFFERED": "1"}
    env.pop("KPI_API_TOKEN", None)
    if token is not None:
        env["KPI_API_TOKEN"] = token
    return subprocess.Popen(
        [sys.executable, "-m", "app"],
        cwd=BACKEND_DIR,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _read_ready(proc: subprocess.Popen[str], timeout: float = 30) -> int:
    lines: queue.Queue[str] = queue.Queue()
    threading.Thread(
        target=lambda: [lines.put(line) for line in proc.stdout], daemon=True  # type: ignore[union-attr]
    ).start()
    while True:
        line = lines.get(timeout=timeout)
        if line.startswith("KPI_BACKEND_READY"):
            return int(json.loads(line.split(" ", 1)[1])["port"])


def _get(port: int, path: str, token: str | None) -> int:
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def test_backend_binds_loopback_serves_with_token_and_exits_when_stdin_closes(tmp_path):
    proc = _start(tmp_path)
    try:
        port = _read_ready(proc)
        assert port > 0
        assert _get(port, "/api/v1/health", TOKEN) == 200
        assert _get(port, "/api/v1/health", None) == 401
        assert _get(port, "/api/v1/health", "z" * 64) == 401

        # This is what the shell does on exit (or when it crashes: the OS closes the pipe).
        proc.stdin.close()  # type: ignore[union-attr]
        assert proc.wait(timeout=15) == 0, "backend must exit cleanly, not be killed"
    finally:
        if proc.poll() is None:
            proc.kill()
    log = (tmp_path / "logs" / "backend.log").read_text(encoding="utf-8")
    assert "Parent closed stdin; shutting down" in log
    assert "Backend stopped" in log
    assert TOKEN not in log


def test_backend_refuses_to_start_without_a_token(tmp_path):
    proc = _start(tmp_path, token=None)
    try:
        assert proc.wait(timeout=20) == 2
    finally:
        if proc.poll() is None:
            proc.kill()
    assert "CONFIG ERROR" in proc.stderr.read()  # type: ignore[union-attr]


@pytest.mark.skipif(sys.platform != "win32", reason="uses taskkill semantics of the Windows launcher")
def test_nothing_in_the_data_dir_contains_the_token(tmp_path):
    proc = _start(tmp_path)
    try:
        port = _read_ready(proc)
        _get(port, "/api/v1/overview", TOKEN)
        proc.stdin.close()  # type: ignore[union-attr]
        proc.wait(timeout=15)
    finally:
        if proc.poll() is None:
            proc.kill()
    for f in tmp_path.rglob("*"):
        if f.is_file() and f.suffix in {".log", ".db", ".json", ".txt"}:
            assert TOKEN.encode() not in f.read_bytes(), f"token found in {f}"

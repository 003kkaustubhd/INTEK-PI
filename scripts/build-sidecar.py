"""Build PyInstaller sidecar binaries for Tauri externalBin bundling (M9).

Produces per-platform target-triple binaries in `src-tauri/binaries/`:
  - intek-pi-backend-<target_triple>[.exe]
  - intek-pi-worker-<target_triple>[.exe]

Usage (from repo root):
  cd backend && uv run python ../scripts/build-sidecar.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
BINARIES_DIR = REPO_ROOT / "src-tauri" / "binaries"
PLOTLY_BUNDLE = REPO_ROOT / "resources" / "templates" / "plotly-cartesian.min.js"
GOOGLE_OAUTH_BUNDLE = REPO_ROOT / "resources" / "config" / "google_oauth_client.json"


def detect_target_triple() -> str:
    env_triple = os.environ.get("TAURI_ENV_TARGET_TRIPLE") or os.environ.get("CARGO_BUILD_TARGET")
    if env_triple:
        return env_triple.strip()
    out = subprocess.check_output(["rustc", "-vV"], text=True)
    for line in out.splitlines():
        if line.startswith("host:"):
            return line.split(":", 1)[1].strip()
    raise RuntimeError("Could not determine Rust target triple from `rustc -vV`.")


def _build_one(name: str, entry: Path, target_triple: str, work_dir: Path, dist_dir: Path) -> Path:
    sep = ";" if sys.platform == "win32" else ":"
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onefile",
        "--noconfirm",
        "--clean",
        "--name",
        name,
        "--workpath",
        str(work_dir / name),
        "--distpath",
        str(dist_dir),
        "--specpath",
        str(work_dir),
        "--paths",
        str(BACKEND_DIR),
        # Hidden imports needed by uvicorn, SQLAlchemy, keyring, Google APIs, and APScheduler
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--hidden-import",
        "sqlalchemy.dialects.sqlite",
        "--hidden-import",
        "keyring.backends.Windows" if sys.platform == "win32" else "keyring.backends.SecretService",
        "--hidden-import",
        "apscheduler.triggers.cron",
        "--hidden-import",
        "apscheduler.triggers.interval",
        "--hidden-import",
        "apscheduler.triggers.date",
        "--hidden-import",
        "apscheduler.executors.pool",
        "--hidden-import",
        "apscheduler.jobstores.memory",
        "--collect-submodules",
        "app",
        "--collect-data",
        "googleapiclient",
    ]
    if PLOTLY_BUNDLE.is_file():
        cmd.extend(["--add-data", f"{PLOTLY_BUNDLE}{sep}resources/templates"])
    if GOOGLE_OAUTH_BUNDLE.is_file():
        cmd.extend(["--add-data", f"{GOOGLE_OAUTH_BUNDLE}{sep}resources/config"])

    cmd.append(str(entry))
    print(f"[build-sidecar] Building {name} for {target_triple}...")
    subprocess.run(cmd, cwd=str(BACKEND_DIR), check=True)

    ext = ".exe" if sys.platform == "win32" else ""
    built = dist_dir / f"{name}{ext}"
    if not built.is_file():
        raise FileNotFoundError(f"Expected PyInstaller output not found: {built}")

    BINARIES_DIR.mkdir(parents=True, exist_ok=True)
    dest = BINARIES_DIR / f"{name}-{target_triple}{ext}"
    shutil.copy2(built, dest)
    if sys.platform != "win32":
        dest.chmod(0o755)
    print(f"[build-sidecar] Wrote {dest} ({dest.stat().st_size / (1024 * 1024):.1f} MB)")
    return dest


def main() -> None:
    target_triple = detect_target_triple()
    if "--stub" in sys.argv:
        BINARIES_DIR.mkdir(parents=True, exist_ok=True)
        ext = ".exe" if sys.platform == "win32" else ""
        for name in ("intek-pi-backend", "intek-pi-worker"):
            dest = BINARIES_DIR / f"{name}-{target_triple}{ext}"
            if not dest.exists():
                dest.write_bytes(b"")
                if sys.platform != "win32":
                    dest.chmod(0o755)
                print(f"[build-sidecar] Created debug placeholder: {dest}")
        return

    build_root = BACKEND_DIR / ".pyinstaller_build"
    work_dir = build_root / "work"
    dist_dir = build_root / "dist"
    work_dir.mkdir(parents=True, exist_ok=True)
    dist_dir.mkdir(parents=True, exist_ok=True)

    _build_one("intek-pi-backend", BACKEND_DIR / "sidecar_backend.py", target_triple, work_dir, dist_dir)
    _build_one("intek-pi-worker", BACKEND_DIR / "sidecar_worker.py", target_triple, work_dir, dist_dir)
    print("[build-sidecar] Done.")


if __name__ == "__main__":
    main()

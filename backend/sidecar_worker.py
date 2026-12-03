"""PyInstaller entrypoint for the INTEK-PI always-on background worker sidecar (M9)."""

from __future__ import annotations

import multiprocessing

from app.scheduler.worker import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()

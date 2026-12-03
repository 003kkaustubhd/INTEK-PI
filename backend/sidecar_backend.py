"""PyInstaller entrypoint for the INTEK-PI FastAPI backend sidecar (M9)."""

from __future__ import annotations

import multiprocessing

from app.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()

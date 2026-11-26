"""Entry point: `python -m app`.

Started and supervised by the Tauri shell, which provides KPI_API_TOKEN and KPI_DATA_DIR
through the environment (never argv, which other local users can see).

Protocol with the shell:
  * binds 127.0.0.1 on an OS-chosen free port (no port race),
  * prints one line `KPI_BACKEND_READY {"port": N}` on stdout once serving,
  * exits when stdin reaches EOF (the shell closed it or died), so no orphan process.
"""

from __future__ import annotations

import json
import logging
import socket
import sys
import threading

import uvicorn

from app.core.config import ConfigError, Settings
from app.core.logging import configure_logging
from app.main import create_app

READY_PREFIX = "KPI_BACKEND_READY"


def _watch_parent(server: uvicorn.Server) -> None:
    try:
        while sys.stdin.buffer.read(1024):
            pass
    except Exception:  # noqa: BLE001
        pass
    logging.getLogger("kpi.main").info("Parent closed stdin; shutting down")
    server.should_exit = True


def main() -> int:
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"CONFIG ERROR: {exc}", file=sys.stderr, flush=True)
        return 2

    configure_logging(settings.log_dir, secrets=(settings.api_token,))
    app = create_app(settings)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))  # loopback only
    sock.listen(128)
    port = sock.getsockname()[1]

    config = uvicorn.Config(app, log_config=None, access_log=False)
    server = uvicorn.Server(config)

    original_startup = server.startup

    async def startup(sockets=None):  # noqa: ANN001, ANN202
        await original_startup(sockets=sockets)
        if not server.should_exit:
            print(f"{READY_PREFIX} {json.dumps({'port': port})}", flush=True)

    server.startup = startup  # type: ignore[method-assign]

    threading.Thread(target=_watch_parent, args=(server,), daemon=True).start()
    server.run(sockets=[sock])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

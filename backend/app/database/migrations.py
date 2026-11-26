"""Versioned schema migrations using SQLite's PRAGMA user_version.

Add a new function to MIGRATIONS to change the schema; never edit an applied one.
Safe if the backend and the worker start at the same time: the migration runs inside
BEGIN IMMEDIATE, so one process waits for the other (busy_timeout) and then sees the
new version and skips.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from sqlalchemy import Connection, Engine

log = logging.getLogger("kpi.db")


def _v1_initial(conn: Connection) -> None:
    conn.exec_driver_sql(
        "CREATE TABLE app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    conn.exec_driver_sql(
        "CREATE TABLE activity_log ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " ts TEXT NOT NULL,"
        " kind TEXT NOT NULL,"
        " message TEXT NOT NULL)"  # never put employee data or secrets here
    )


MIGRATIONS: list[Callable[[Connection], None]] = [_v1_initial]
LATEST_VERSION = len(MIGRATIONS)


def current_version(conn: Connection) -> int:
    return int(conn.exec_driver_sql("PRAGMA user_version").scalar_one())


def migrate(engine: Engine) -> int:
    """Apply pending migrations. Returns the resulting schema version."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            version = current_version(conn)
            for target, step in enumerate(MIGRATIONS, start=1):
                if target > version:
                    log.info("Applying migration %s", target)
                    step(conn)
                    conn.exec_driver_sql(f"PRAGMA user_version = {target}")
                    version = target
            conn.exec_driver_sql("COMMIT")
        except Exception:
            conn.exec_driver_sql("ROLLBACK")
            raise
    return version

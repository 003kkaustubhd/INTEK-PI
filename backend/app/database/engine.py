"""SQLite engine in WAL mode, safe for concurrent backend + worker access."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import Engine, create_engine, event, text

from app.database.migrations import LATEST_VERSION, current_version, migrate

BUSY_TIMEOUT_MS = 5000


def create_db_engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": BUSY_TIMEOUT_MS / 1000},
    )

    @event.listens_for(engine, "connect")
    def _set_pragmas(dbapi_connection, _record) -> None:  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")  # readers don't block the writer
        cursor.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")  # tolerate a second process
        cursor.execute("PRAGMA synchronous=NORMAL")  # safe with WAL
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def init_database(engine: Engine) -> int:
    """Run pending migrations (idempotent). Returns the schema version."""
    return migrate(engine)


def database_status(engine: Engine) -> dict[str, str | int | bool]:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
        journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar_one()
        version = current_version(conn)
    return {
        "ok": version == LATEST_VERSION,
        "journal_mode": str(journal_mode),
        "schema_version": version,
    }

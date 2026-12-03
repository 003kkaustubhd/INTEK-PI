"""Runtime settings, read from the environment set by the Tauri shell."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Origins the desktop webview can have. Nothing else may call the API from a browser.
DEFAULT_ALLOWED_ORIGINS = (
    "http://localhost:1420",  # Vite dev server
    "http://tauri.localhost",  # Tauri 2 on Windows (production)
    "https://tauri.localhost",
    "tauri://localhost",  # Tauri 2 on Linux/macOS (production)
)


class ConfigError(RuntimeError):
    """Raised when required configuration is missing."""


REPORTS_FOLDER_NAME = "INTEK-PI Reports"


def resolve_reports_dir(data_dir: Path, custom_dir: str | None = None) -> Path:
    """Return the active directory for generated reports.

    Priority:
    1. User-chosen `custom_dir` (from Settings → reports_output_dir).
    2. `INTEK_REPORTS_DIR` environment override.
    3. `<data_dir>/reports` during isolated pytest runs.
    4. `<Desktop>/INTEK-PI Reports` so users can find reports immediately.
    5. `<data_dir>/reports` fallback if no Desktop folder exists.
    """
    if custom_dir and custom_dir.strip():
        return Path(custom_dir.strip()).expanduser()
    override = os.environ.get("INTEK_REPORTS_DIR", "").strip()
    if override:
        return Path(override)
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return data_dir / "reports"
    home = Path.home()
    for candidate in (home / "Desktop", home / "OneDrive" / "Desktop"):
        if candidate.is_dir():
            return candidate / REPORTS_FOLDER_NAME
    return data_dir / "reports"


@dataclass(frozen=True)
class Settings:
    api_token: str = field(repr=False)
    data_dir: Path
    allowed_origins: tuple[str, ...] = DEFAULT_ALLOWED_ORIGINS

    @property
    def db_path(self) -> Path:
        return self.data_dir / "intek_pi.db"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def reports_dir(self) -> Path:
        return resolve_reports_dir(self.data_dir)

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.environ.get("KPI_API_TOKEN", "")
        if len(token) < 32:
            # Refuse to run an API without a strong per-launch token.
            raise ConfigError(
                "KPI_API_TOKEN is missing or too short (min 32 chars). "
                "The backend never runs unauthenticated."
            )
        data_dir = os.environ.get("KPI_DATA_DIR")
        if not data_dir:
            raise ConfigError("KPI_DATA_DIR is not set.")
        return cls(api_token=token, data_dir=Path(data_dir))

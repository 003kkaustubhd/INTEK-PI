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


@dataclass(frozen=True)
class Settings:
    api_token: str = field(repr=False)
    data_dir: Path
    allowed_origins: tuple[str, ...] = DEFAULT_ALLOWED_ORIGINS

    @property
    def db_path(self) -> Path:
        return self.data_dir / "kpi_intelligence.db"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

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

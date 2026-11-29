from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.integrations.gmail.credentials import KeyringCredentialStore
from app.integrations.gmail.service import GmailService
from app.main import create_app

TOKEN = "t" * 48
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class InMemorySecretBackend:
    """Hermetic secret store so tests never touch the developer's OS credential manager."""

    def __init__(self) -> None:
        self._data: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self._data.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self._data[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self._data.pop((service_name, username), None)


@pytest.fixture()
def settings(tmp_path):
    return Settings(api_token=TOKEN, data_dir=tmp_path)


@pytest.fixture()
def client(settings):
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        store = KeyringCredentialStore(backend=InMemorySecretBackend())
        c.app.state.gmail_store = store
        c.app.state.gmail_service = GmailService(store)
        yield c

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

TOKEN = "t" * 48
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture()
def settings(tmp_path):
    return Settings(api_token=TOKEN, data_dir=tmp_path)


@pytest.fixture()
def client(settings):
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as c:
        yield c

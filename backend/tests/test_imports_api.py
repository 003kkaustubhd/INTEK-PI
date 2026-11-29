from __future__ import annotations

import shutil
from pathlib import Path

from tests.conftest import AUTH

SAMPLES = Path(__file__).resolve().parents[2] / "resources" / "sample_data"


def _import(client, path: Path):
    return client.post("/api/v1/imports", json={"path": str(path)}, headers=AUTH)


def test_imports_require_token(client) -> None:
    assert client.post("/api/v1/imports", json={"path": "x"}).status_code == 401
    assert client.get("/api/v1/imports").status_code == 401


def test_import_list_preview_delete_and_dedupe(client, tmp_path) -> None:
    src = tmp_path / "kpi.csv"
    shutil.copy(SAMPLES / "kpi_q1_emp_id.csv", src)
    before = src.read_bytes()

    r = _import(client, src)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "imported" and body["kind"] == "csv" and not body["duplicate"]
    assert body["tables"][0]["rows"] == 13 and body["tables"][0]["columns"] == 7

    # Same content again (even under another name) is recognised, not imported twice.
    copy = tmp_path / "copy.csv"
    shutil.copy(src, copy)
    d = _import(client, copy).json()
    assert d["duplicate"] and d["id"] == body["id"]
    assert len(client.get("/api/v1/imports", headers=AUTH).json()) == 1

    p = client.get(f"/api/v1/imports/{body['id']}/preview?rows=3", headers=AUTH).json()
    assert len(p["tables"][0]["rows"]) == 3 and p["tables"][0]["truncated"]

    assert client.get("/api/v1/overview", headers=AUTH).json()["counters"]["files_imported"] == 1

    # Changed file: preview refuses rather than showing data that no longer matches.
    src.write_text("changed\n", encoding="utf-8")
    assert client.get(f"/api/v1/imports/{body['id']}/preview", headers=AUTH).status_code == 409

    assert client.delete(f"/api/v1/imports/{body['id']}", headers=AUTH).status_code == 204
    assert copy.exists() and src.exists()  # originals are never deleted
    assert before != src.read_bytes()  # (we changed it ourselves above; the app never writes)


def test_rejected_file_is_recorded_with_reason(client, tmp_path) -> None:
    bad = tmp_path / "x.csv"
    bad.write_bytes(b"MZ\x90\x00" + b"\x00" * 64)
    body = _import(client, bad).json()
    assert body["status"] == "rejected" and body["error_code"] == "unsupported_type"
    assert client.get(f"/api/v1/imports/{body['id']}/preview", headers=AUTH).status_code == 409


def test_path_validation(client, tmp_path) -> None:
    assert client.post("/api/v1/imports", json={"path": "relative.csv"}, headers=AUTH).status_code == 400
    assert _import(client, tmp_path / "missing.csv").status_code == 404
    assert _import(client, tmp_path).status_code == 400

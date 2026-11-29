"""M7 End-to-End Automation tests:
- Recipe versioning
- Stage idempotency & no duplicates on re-run
- Crash recovery / resume mid-run
- Bad-file isolation
- Unseen-layout quarantine -> automatic reprocessing after mapping approval
- Expired Gmail token -> pause + notify ONCE
- Offline-mode skip
- Dry run
- Worker schedule persistence across restart + single-instance lock
- Concurrent SQLite WAL access
- Guided Recipe Wizard discover + complete
"""

from __future__ import annotations

import base64
import json
import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path

from google.oauth2.credentials import Credentials

from app.database.models import AutomationException, AutomationRecipe, AutomationRun, MappingProfile
from app.integrations.gmail.credentials import GMAIL_SCOPES, GmailAuthError
from app.integrations.gmail.service import GmailService
from app.scheduler.notifications import check_staleness_alerts
from app.scheduler.orchestrator import resume_interrupted_runs, run_recipe
from app.scheduler.worker import AutomationWorker, SingleInstanceLock
from tests.conftest import AUTH
from tests.test_gmail import SAMPLE_CLIENT_CONFIG, _FakeGmailApi, _valid_creds

SAMPLES = Path(__file__).resolve().parents[2] / "resources" / "sample_data"


def _seed_watched_folder(client, folder_path: Path) -> int:
    client.app.state.watcher.stability.stability_seconds = 0.0
    res = client.post("/api/v1/watched-folders", json={"path": str(folder_path), "label": "AutoDrop"}, headers=AUTH)
    assert res.status_code == 200
    return res.json()["id"]


def test_recipe_versioning_idempotency_bad_file_isolation_and_dry_run(client, tmp_path: Path) -> None:
    # Auth required
    assert client.get("/api/v1/automation/recipes").status_code == 401
    assert client.get("/api/v1/automation/worker").status_code == 401

    drop = tmp_path / "drop"
    drop.mkdir()
    shutil.copyfile(SAMPLES / "kpi_q1_emp_id.csv", drop / "kpi_q1.csv")
    # Bad/corrupt file dropped alongside valid file: must be isolated and not block the run
    (drop / "corrupt.xlsx").write_bytes(b"PK\x03\x04corrupt-zip-payload")
    fid = _seed_watched_folder(client, drop)

    # Pre-approve the kpi_q1 layout so it runs end-to-end
    imp = client.post("/api/v1/imports", json={"path": str(drop / "kpi_q1.csv")}, headers=AUTH).json()
    client.post("/api/v1/processing/run", headers=AUTH)
    rev = client.get("/api/v1/processing/reviews", headers=AUTH).json()["reviews"][0]
    client.post(f"/api/v1/processing/reviews/{rev['id']}/approve", json={"mapping": rev["suggested_mapping"]}, headers=AUTH)

    # Create recipe v1
    r_create = client.post(
        "/api/v1/automation/recipes",
        json={
            "name": "Local KPI Pipeline",
            "sources": {"watched_folder_ids": [fid]},
            "outputs": {"formats": ["xlsx", "html"], "folder_pattern": "{date}"},
            "exports": {"profiles": [{"name": "Looker Studio", "kind": "cloud"}]},
        },
        headers=AUTH,
    )
    assert r_create.status_code == 200
    rid = r_create.json()["id"]
    assert r_create.json()["version"] == 1

    # Edit recipe -> bumps to v2 and preserves version history
    r_upd = client.patch(f"/api/v1/automation/recipes/{rid}", json={"name": "Local KPI Pipeline v2"}, headers=AUTH)
    assert r_upd.status_code == 200 and r_upd.json()["version"] == 2
    versions = client.get(f"/api/v1/automation/recipes/{rid}/versions", headers=AUTH).json()
    assert [v["version"] for v in versions] == [2, 1]

    # Run now: valid file succeeds & generates xlsx + html; corrupt.xlsx is isolated as failed
    run1 = client.post(f"/api/v1/automation/recipes/{rid}/run", json={"dry_run": False}, headers=AUTH)
    assert run1.status_code == 200
    b1 = run1.json()
    assert b1["recipe_version"] == 2
    assert b1["status"] == "completed_with_warnings"
    assert b1["files_processed"] >= 1
    assert b1["files_failed"] >= 1
    assert b1["records_computed"] > 0
    assert len(b1["outputs"]) == 2
    assert b1["export_results"][0]["status"] == "awaiting_approval"

    # Re-run immediately: idempotency skips already-processed valid file (no duplicate work)
    run2 = client.post(f"/api/v1/automation/recipes/{rid}/run", json={"dry_run": True}, headers=AUTH)
    assert run2.status_code == 200
    b2 = run2.json()
    assert b2["dry_run"] is True
    assert b2["files_processed"] == 0
    assert b2["export_results"][0]["status"] == "skipped_dry_run"


def test_quarantine_then_automatic_reprocessing_on_mapping_approval(client, tmp_path: Path) -> None:
    drop = tmp_path / "quarantine_drop"
    drop.mkdir()
    shutil.copyfile(SAMPLES / "kpi_q2_employee_code.csv", drop / "unseen_q2.csv")
    fid = _seed_watched_folder(client, drop)

    rid = client.post(
        "/api/v1/automation/recipes",
        json={"name": "Quarantine Test", "sources": {"watched_folder_ids": [fid]}, "outputs": {"formats": ["xlsx"]}},
        headers=AUTH,
    ).json()["id"]

    # First run quarantines the unseen layout without crashing
    run1 = client.post(f"/api/v1/automation/recipes/{rid}/run", json={"dry_run": False}, headers=AUTH).json()
    assert run1["files_quarantined"] == 1
    assert run1["status"] == "completed_with_warnings"

    excs = client.get("/api/v1/automation/exceptions?status=open", headers=AUTH).json()
    assert any(e["kind"] == "unseen_layout" and e["action_hint"] == "review_mapping" for e in excs)

    # Approve the mapping once -> exception auto-resolves & recipe auto-reprocesses!
    revs = client.get("/api/v1/processing/reviews", headers=AUTH).json()["reviews"]
    assert len(revs) == 1
    app_res = client.post(
        f"/api/v1/processing/reviews/{revs[0]['id']}/approve",
        json={"mapping": revs[0]["suggested_mapping"]},
        headers=AUTH,
    )
    assert app_res.status_code == 200

    # Open unseen_layout exception is now resolved and a 'reprocess' run completed with KPI records!
    open_excs = client.get("/api/v1/automation/exceptions?status=open", headers=AUTH).json()
    assert not any(e["kind"] == "unseen_layout" for e in open_excs)
    runs = client.get(f"/api/v1/automation/runs?recipe_id={rid}", headers=AUTH).json()
    reproc = [r for r in runs if r["trigger_type"] == "reprocess"]
    assert len(reproc) == 1
    assert reproc[0]["status"] == "completed"
    assert reproc[0]["records_computed"] > 0


def test_crash_mid_run_resumes_cleanly_without_duplicating_stages(client, tmp_path: Path) -> None:
    drop = tmp_path / "crash_drop"
    drop.mkdir()
    shutil.copyfile(SAMPLES / "kpi_q1_emp_id.csv", drop / "kpi.csv")
    fid = _seed_watched_folder(client, drop)

    # Approve layout
    client.post("/api/v1/imports", json={"path": str(drop / "kpi.csv")}, headers=AUTH)
    client.post("/api/v1/processing/run", headers=AUTH)
    rev = client.get("/api/v1/processing/reviews", headers=AUTH).json()["reviews"][0]
    client.post(f"/api/v1/processing/reviews/{rev['id']}/approve", json={"mapping": rev["suggested_mapping"]}, headers=AUTH)

    rid = client.post(
        "/api/v1/automation/recipes",
        json={"name": "Crash Recovery Test", "sources": {"watched_folder_ids": [fid]}, "outputs": {"formats": ["xlsx"]}},
        headers=AUTH,
    ).json()["id"]

    # Simulate abrupt kill right when entering 'report' stage (leaving status='running' in DB)
    def kill_at_report(stage: str) -> None:
        if stage == "report":
            raise KeyboardInterrupt("Simulated sudden process kill")

    try:
        run_recipe(client.app.state.session_factory, client.app.state.settings.data_dir, rid, stage_hook=kill_at_report)
    except KeyboardInterrupt:
        pass

    with client.app.state.session_factory() as s:
        stuck = s.query(AutomationRun).filter_by(recipe_id=rid).one()
        assert stuck.status == "running"
        assert stuck.current_stage == "report"
        stages = json.loads(stuck.stages_json)
        assert stages["fetch"]["status"] == "done"
        assert stages["compute"]["status"] == "done"
        assert stages["report"]["status"] != "done"

    # Crash recovery resumes from 'report' and completes cleanly!
    resumed_ids = resume_interrupted_runs(client.app.state.session_factory, client.app.state.settings.data_dir)
    assert len(resumed_ids) == 1
    run_after = client.get(f"/api/v1/automation/runs/{resumed_ids[0]}", headers=AUTH).json()
    assert run_after["status"] == "completed"
    assert len(run_after["outputs"]) == 1


def test_expired_gmail_notifies_once_offline_skips_and_wizard_end_to_end(client) -> None:
    csv_bytes = (SAMPLES / "kpi_q1_emp_id.csv").read_bytes()
    fake_api = _FakeGmailApi(
        pages={None: {"messages": [{"id": "m1"}], "resultSizeEstimate": 1}},
        messages={
            "m1": {
                "id": "m1",
                "threadId": "t1",
                "snippet": "KPI attached",
                "payload": {
                    "headers": [
                        {"name": "From", "value": "hr@example.com"},
                        {"name": "Subject", "value": "Monthly KPI"},
                        {"name": "Date", "value": "Mon, 02 Feb 2026 09:00:00 +0000"},
                    ],
                    "parts": [
                        {"filename": "kpi_q1.csv", "mimeType": "text/csv", "body": {"attachmentId": "a1", "size": len(csv_bytes)}}
                    ],
                },
            }
        },
        attachments={("m1", "a1"): csv_bytes},
    )
    client.app.state.gmail_service = GmailService(client.app.state.gmail_store, api_builder=lambda _c: fake_api, sleep_fn=lambda _: None)
    client.app.state.gmail_oauth_runner = lambda _cfg, offline_mode=False: _valid_creds()
    client.post("/api/v1/gmail/client-config", json={"client_config_json": json.dumps(SAMPLE_CLIENT_CONFIG)}, headers=AUTH)
    client.post("/api/v1/gmail/connect", headers=AUTH)

    # 1. Guided Recipe Wizard: discover sample from Gmail -> preview KPIs -> complete!
    disc = client.post(
        "/api/v1/automation/wizard/discover",
        json={"senders": ["hr@example.com"], "attachment_types": ["csv"]},
        headers=AUTH,
    )
    assert disc.status_code == 200
    samples = disc.json()["samples"]
    assert len(samples) == 1
    assert len(samples[0]["kpi_preview"]) > 0

    comp = client.post(
        "/api/v1/automation/wizard/complete",
        json={
            "senders": ["hr@example.com"],
            "attachment_types": ["csv"],
            "timezone": "UTC",
            "approved_mappings": [
                {
                    "layout_key": samples[0]["layout_key"],
                    "header_row": samples[0]["header_row"],
                    "headers": samples[0]["headers"],
                    "mapping": samples[0]["suggested_mapping"],
                    "confidences": samples[0]["confidences"],
                }
            ],
            "register_worker": True,
        },
        headers=AUTH,
    )
    assert comp.status_code == 200
    rid = comp.json()["recipe"]["id"]

    # 2. Offline mode marks Gmail-only run as skipped_offline
    client.put("/api/v1/settings", json={"offline_mode": True}, headers=AUTH)
    r_off = client.post(f"/api/v1/automation/recipes/{rid}/run", json={"dry_run": False}, headers=AUTH).json()
    assert r_off["status"] == "skipped_offline"
    client.put("/api/v1/settings", json={"offline_mode": False}, headers=AUTH)

    # 3. Expired Gmail token pauses recipe and creates ONLY ONE open notification/exception even if triggered twice
    client.app.state.gmail_store.mark_needs_reauth("Refresh token expired (7-day testing limit)")
    r_auth1 = client.post(f"/api/v1/automation/recipes/{rid}/run", json={"dry_run": False}, headers=AUTH).json()
    r_auth2 = client.post(f"/api/v1/automation/recipes/{rid}/run", json={"dry_run": False}, headers=AUTH).json()
    assert r_auth1["status"] == "paused_auth" and r_auth2["status"] == "paused_auth"

    auth_excs = [e for e in client.get("/api/v1/automation/exceptions?status=open", headers=AUTH).json() if e["kind"] == "gmail_auth_expired"]
    assert len(auth_excs) == 1  # notified ONCE!
    rec = client.get("/api/v1/automation/recipes", headers=AUTH).json()[0]
    assert rec["paused_reason"] == "gmail_needs_reauth"

    # Reconnecting Gmail automatically unpauses recipe and resolves auth exception!
    client.post("/api/v1/gmail/connect", headers=AUTH)
    rec_after = client.get("/api/v1/automation/recipes", headers=AUTH).json()[0]
    assert rec_after["paused_reason"] is None


def test_worker_schedule_persistence_single_instance_lock_and_wal_concurrency(client, tmp_path: Path) -> None:
    # Single-instance lock blocks duplicate worker and releases cleanly
    lock1 = SingleInstanceLock(tmp_path / "worker.lock")
    lock2 = SingleInstanceLock(tmp_path / "worker.lock")
    assert lock1.acquire() is True
    assert lock2.acquire() is False
    lock1.release()
    assert lock2.acquire() is True
    lock2.release()

    # Create enabled recipe -> worker schedules it -> restart worker -> schedule persists!
    r = client.post(
        "/api/v1/automation/recipes",
        json={
            "name": "Daily Scheduled Job",
            "sources": {"watched_folder_ids": []},
            "triggers": {"schedule_kind": "daily", "time_hhmm": "08:30", "timezone": "UTC", "poll_email_minutes": 0},
        },
        headers=AUTH,
    ).json()
    assert client.get("/api/v1/overview", headers=AUTH).json()["counters"]["scheduled_jobs"] == 1

    sf = client.app.state.session_factory
    data_dir = client.app.state.settings.data_dir

    w1 = AutomationWorker(sf, data_dir, gmail_service=client.app.state.gmail_service)
    w1.start(recover_crashed=False)
    jobs1 = w1.scheduled_jobs_summary()
    assert any(j["job_id"] == f"recipe:{r['id']}:schedule" for j in jobs1)
    w1.stop()

    # Simulate reboot / restart: new worker restores schedule from SQLite
    w2 = AutomationWorker(sf, data_dir, gmail_service=client.app.state.gmail_service)
    w2.start(recover_crashed=False)
    jobs2 = w2.scheduled_jobs_summary()
    assert any(j["job_id"] == f"recipe:{r['id']}:schedule" for j in jobs2)

    # Concurrent WAL reads + writes between backend and worker
    errors: list[Exception] = []

    def reader():
        try:
            for _ in range(15):
                with sf() as s:
                    s.query(AutomationRecipe).all()
        except Exception as e:
            errors.append(e)

    def writer():
        try:
            for _ in range(10):
                w2.write_heartbeat("running")
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=reader), threading.Thread(target=writer), threading.Thread(target=reader)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    w2.stop()
    assert errors == []

    # Staleness watchdog alert when no successful run happened within expected interval
    with sf.begin() as s:
        created = check_staleness_alerts(s, now=datetime.now().astimezone() + timedelta(hours=72))
    assert created == 1

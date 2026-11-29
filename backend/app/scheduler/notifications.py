"""In-app notification center, optional OS notifications, staleness alerts, and history retention (M7)."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.app_settings import now_iso
from app.database.models import AutomationRecipe, AutomationRun, NotificationRow

log = logging.getLogger("kpi.notifications")


def send_os_notification(title: str, message: str) -> None:
    """Best-effort OS desktop notification (disabled during pytest)."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    safe_title = title.replace("'", "").replace('"', "")[:80]
    safe_msg = message.replace("'", "").replace('"', "")[:200]
    try:
        if sys.platform == "win32":
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$n = New-Object System.Windows.Forms.NotifyIcon; "
                "$n.Icon = [System.Drawing.SystemIcons]::Information; "
                "$n.Visible = $true; "
                f"$n.ShowBalloonTip(4000, '{safe_title}', '{safe_msg}', [System.Windows.Forms.ToolTipIcon]::Info); "
                "Start-Sleep -Milliseconds 300; $n.Dispose()"
            )
            subprocess.Popen(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        elif shutil.which("notify-send"):
            subprocess.Popen(
                ["notify-send", safe_title, safe_msg],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    except Exception:
        log.debug("OS notification skipped")


def push_notification(
    session: Session,
    *,
    kind: str,
    severity: str,
    title: str,
    message: str,
    action_route: str | None = None,
    recipe_id: int | None = None,
    run_id: int | None = None,
    os_notify: bool = False,
) -> NotificationRow:
    row = NotificationRow(
        kind=kind,
        severity=severity,
        title=title,
        message=message,
        action_route=action_route,
        recipe_id=recipe_id,
        run_id=run_id,
        read=0,
        created_at=now_iso(),
    )
    session.add(row)
    session.flush()
    if os_notify:
        send_os_notification(title, message)
    return row


def check_staleness_alerts(session: Session, *, now: datetime | None = None) -> int:
    """Emit a staleness alert if an enabled recipe hasn't succeeded within its expected interval."""
    ref_now = now or datetime.now(UTC)
    created = 0
    recipes = session.scalars(select(AutomationRecipe).where(AutomationRecipe.enabled == 1)).all()
    for recipe in recipes:
        if recipe.paused_reason:
            continue
        notif_cfg = json.loads(recipe.notifications_json)
        hours = int(notif_cfg.get("staleness_hours") or 0)
        if hours <= 0:
            continue
        anchor_str = recipe.last_success_at or recipe.created_at
        try:
            anchor = datetime.fromisoformat(anchor_str)
            if anchor.tzinfo is None:
                anchor = anchor.replace(tzinfo=UTC)
        except ValueError:
            continue
        if (ref_now - anchor) < timedelta(hours=hours):
            continue
        # Deduplicate: don't spam if an unread staleness alert already exists for this recipe
        existing = session.scalar(
            select(NotificationRow).where(
                NotificationRow.kind == "staleness",
                NotificationRow.recipe_id == recipe.id,
                NotificationRow.read == 0,
            )
        )
        if existing is not None:
            continue
        push_notification(
            session,
            kind="staleness",
            severity="warning",
            title=f"Stale automation: {recipe.name}",
            message=f"No successful run in the last {hours} hour(s). Check Automation history or worker health.",
            action_route="/automation",
            recipe_id=recipe.id,
            os_notify=bool(notif_cfg.get("os_notify", True)),
        )
        created += 1
    return created


def prune_old_runs(session: Session, *, retention_days: int = 90) -> int:
    """Delete run history rows older than retention_days."""
    if retention_days <= 0:
        return 0
    cutoff = (datetime.now(UTC) - timedelta(days=retention_days)).isoformat()
    res = session.execute(delete(AutomationRun).where(AutomationRun.started_at < cutoff))
    return int(res.rowcount or 0)

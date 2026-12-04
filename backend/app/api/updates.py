"""In-app release checker & SHA-256-verified installer downloader (owner-approved exception).

Strictly blocked whenever Offline mode is ON. Never redirects to an external website;
never auto-installs without the user explicitly clicking Download & Install.
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import requests
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app import __version__
from app.core.app_settings import load_settings, log_activity
from app.core.network import EgressBlocked, check_egress

router = APIRouter()

GITHUB_REPO = "003kkaustubhd/INTEK-PI"
LATEST_RELEASE_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
MAX_INSTALLER_BYTES = 500 * 1024 * 1024  # 500 MB hard safety cap


def parse_semver(tag: str) -> tuple[int, int, int]:
    """Parse 'v1.2.3' or '1.2.3' into a comparable (major, minor, patch) tuple."""
    clean = tag.strip().lstrip("vV")
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", clean)
    if not m:
        return (0, 0, 0)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _select_platform_assets(assets: list[dict[str, Any]], platform_name: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Pick the matching OS installer asset and SHA256SUMS file from a GitHub Release."""
    installer: dict[str, Any] | None = None
    checksums: dict[str, Any] | None = None

    if platform_name == "win32":
        for a in assets:
            name = str(a.get("name") or "")
            low = name.lower()
            if low.endswith("-setup.exe"):
                installer = a
            elif low.endswith(".msi") and installer is None:
                installer = a
            elif low == "sha256sums-windows.txt":
                checksums = a
    else:
        for a in assets:
            name = str(a.get("name") or "")
            low = name.lower()
            if low.endswith(".appimage"):
                installer = a
            elif low.endswith(".deb") and installer is None:
                installer = a
            elif low == "sha256sums-linux.txt":
                checksums = a

    return installer, checksums


def _parse_expected_sha256(checksums_text: str, asset_name: str) -> str | None:
    """Extract the expected lowercase hex SHA-256 digest for `asset_name` from a SHA256SUMS file."""
    target = asset_name.strip().lower()
    for line in checksums_text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2:
            digest = parts[0].strip().lower()
            fname = parts[-1].strip().lstrip("*").lower()
            if fname == target and re.fullmatch(r"[0-9a-f]{64}", digest):
                return digest
    return None


def _checked_get(
    url: str,
    *,
    offline_mode: bool,
    http_get: Callable[..., Any],
    stream: bool = False,
    timeout: int = 20,
) -> Any:
    """Perform a GET request enforcing `check_egress` on both the initial URL and any redirect host."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise EgressBlocked("Only HTTPS update URLs are permitted.")
    check_egress(parsed.hostname, offline_mode=offline_mode)
    resp = http_get(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"INTEK-PI/{__version__}"},
        stream=stream,
        timeout=timeout,
        allow_redirects=False,
    )
    hops = 0
    while resp.status_code in (301, 302, 303, 307, 308) and hops < 5:
        loc = resp.headers.get("Location") or ""
        rp = urlparse(loc)
        if rp.scheme != "https" or not rp.hostname:
            raise EgressBlocked("Unsafe redirect URL blocked.")
        check_egress(rp.hostname, offline_mode=offline_mode)
        resp = http_get(
            loc,
            headers={"User-Agent": f"INTEK-PI/{__version__}"},
            stream=stream,
            timeout=timeout,
            allow_redirects=False,
        )
        hops += 1
    return resp


class UpdateDownloadRequest(BaseModel):
    asset_name: str
    asset_url: str
    checksums_url: str
    version: str


@router.get("/updates/check")
def check_for_updates(request: Request) -> dict[str, Any]:
    with request.app.state.session_factory() as s:
        offline = load_settings(s).offline_mode
    try:
        check_egress("api.github.com", offline_mode=offline)
    except EgressBlocked as exc:
        raise HTTPException(403, str(exc)) from exc

    http_get = getattr(request.app.state, "updates_http_get", requests.get)
    try:
        resp = _checked_get(LATEST_RELEASE_URL, offline_mode=offline, http_get=http_get, timeout=15)
    except EgressBlocked as exc:
        raise HTTPException(403, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"Could not reach release server: {exc}") from exc

    if resp.status_code != 200:
        raise HTTPException(502, f"Release check failed (HTTP {resp.status_code}).")

    data = resp.json()
    latest_tag = str(data.get("tag_name") or "").strip()
    latest_ver = latest_tag.lstrip("vV") or __version__
    update_available = parse_semver(latest_ver) > parse_semver(__version__)
    installer, checksums = _select_platform_assets(data.get("assets") or [], sys.platform)

    return {
        "current_version": __version__,
        "latest_version": latest_ver,
        "tag_name": latest_tag,
        "update_available": update_available,
        "release_notes": str(data.get("body") or "").strip(),
        "published_at": data.get("published_at"),
        "asset_name": (installer or {}).get("name"),
        "asset_size_bytes": int((installer or {}).get("size") or 0),
        "asset_url": (installer or {}).get("browser_download_url"),
        "checksums_url": (checksums or {}).get("browser_download_url"),
    }


@router.post("/updates/download")
def download_verified_update(body: UpdateDownloadRequest, request: Request) -> dict[str, Any]:
    with request.app.state.session_factory() as s:
        offline = load_settings(s).offline_mode

    safe_name = re.sub(r"[^A-Za-z0-9._\-]+", "_", Path(body.asset_name).name).strip("._")
    if not safe_name or not safe_name.lower().endswith((".exe", ".msi", ".deb", ".appimage")):
        raise HTTPException(400, "Unsupported installer file type.")

    http_get = getattr(request.app.state, "updates_http_get", requests.get)
    try:
        # 1. Fetch SHA256SUMS first
        cs_resp = _checked_get(body.checksums_url, offline_mode=offline, http_get=http_get, timeout=20)
        if cs_resp.status_code != 200:
            raise HTTPException(502, f"Could not download checksums file (HTTP {cs_resp.status_code}).")
        expected_sha = _parse_expected_sha256(cs_resp.text, body.asset_name)
        if not expected_sha:
            raise HTTPException(400, f"No SHA-256 checksum found for '{body.asset_name}' in release checksums.")

        # 2. Stream installer download into <app_data>/updates/ while hashing
        updates_dir = request.app.state.settings.data_dir / "updates"
        updates_dir.mkdir(parents=True, exist_ok=True)
        dest = updates_dir / safe_name

        dl_resp = _checked_get(body.asset_url, offline_mode=offline, http_get=http_get, stream=True, timeout=60)
        if dl_resp.status_code != 200:
            raise HTTPException(502, f"Could not download installer (HTTP {dl_resp.status_code}).")

        hasher = hashlib.sha256()
        total = 0
        with dest.open("wb") as fh:
            for chunk in dl_resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_INSTALLER_BYTES:
                    fh.close()
                    dest.unlink(missing_ok=True)
                    raise HTTPException(413, "Installer exceeds maximum allowed size.")
                hasher.update(chunk)
                fh.write(chunk)
    except EgressBlocked as exc:
        raise HTTPException(403, str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"Update download failed: {exc}") from exc

    actual_sha = hasher.hexdigest().lower()
    if actual_sha != expected_sha:
        dest.unlink(missing_ok=True)
        raise HTTPException(
            400,
            "SHA-256 integrity check failed! The downloaded file was deleted and will not be installed.",
        )

    with request.app.state.session_factory.begin() as s:
        log_activity(s, "system", f"Downloaded and SHA-256 verified update v{body.version}")

    return {
        "installer_path": str(dest),
        "asset_name": safe_name,
        "size_bytes": total,
        "sha256": actual_sha,
        "verified": True,
        "version": body.version,
    }

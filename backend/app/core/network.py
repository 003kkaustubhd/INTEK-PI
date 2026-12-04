"""Egress guard. The ONLY place that may decide whether the backend can reach the internet.

M1 ships the policy and its tests; later milestones (Gmail M6B, exports M8A) must call
`check_egress` before every outbound request, and M8B proves it with traffic captures.
"""

from __future__ import annotations

# Hosts the product is ever allowed to contact. Anything else is refused.
ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "accounts.google.com",  # OAuth consent
        "oauth2.googleapis.com",  # token exchange / refresh
        "gmail.googleapis.com",  # Gmail import (M6B)
        "sheets.googleapis.com",  # Looker Studio via Sheets (M8A)
        "www.googleapis.com",  # Drive per-file scope used with Sheets (M8A)
        "bigquery.googleapis.com",  # BigQuery export (M8A)
        "login.microsoftonline.com",  # Microsoft 365 OAuth PKCE (v1.1)
        "graph.microsoft.com",  # Microsoft Graph Mail.Read (v1.1)
        "api.github.com",  # In-app release check (owner-approved exception)
        "github.com",  # SHA-256-verified release installer download
        "objects.githubusercontent.com",  # GitHub release asset CDN redirect
        "release-assets.githubusercontent.com",  # GitHub release asset CDN redirect
    }
)


class EgressBlocked(Exception):
    """Raised when an outbound connection is not allowed."""


def check_egress(host: str, *, offline_mode: bool) -> None:
    if offline_mode:
        raise EgressBlocked("Offline mode is on: all internet traffic is blocked.")
    if host.lower().rstrip(".") not in ALLOWED_HOSTS:
        raise EgressBlocked(f"Host not on the allow-list: {host}")


def check_imap_egress(host: str, *, offline_mode: bool, configured_host: str | None) -> None:
    """Allow outbound TLS IMAP only to the exact user-configured mail server when Offline mode is OFF."""
    if offline_mode:
        raise EgressBlocked("Offline mode is on: all internet traffic is blocked.")
    clean = host.strip().lower().rstrip(".")
    expected = (configured_host or "").strip().lower().rstrip(".")
    if not clean or clean != expected:
        raise EgressBlocked(f"IMAP host is not configured or does not match allow-list: {host}")

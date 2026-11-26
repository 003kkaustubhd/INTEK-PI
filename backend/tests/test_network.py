from __future__ import annotations

import pytest

from app.core.network import ALLOWED_HOSTS, EgressBlocked, check_egress


def test_offline_mode_blocks_everything_even_allowed_hosts():
    for host in ALLOWED_HOSTS:
        with pytest.raises(EgressBlocked):
            check_egress(host, offline_mode=True)


def test_allowed_google_hosts_pass_when_online():
    check_egress("gmail.googleapis.com", offline_mode=False)
    check_egress("Gmail.GoogleAPIs.com.", offline_mode=False)  # case and trailing dot


def test_unknown_hosts_blocked_even_when_online():
    for host in ("example.com", "evil.gmail.googleapis.com.attacker.net", "googleapis.com", "127.0.0.1"):
        with pytest.raises(EgressBlocked):
            check_egress(host, offline_mode=False)

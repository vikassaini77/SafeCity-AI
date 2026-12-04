"""Network egress allowlist and destination enforcement for outbound AI and webhook requests."""

from __future__ import annotations

import ipaddress
import os
from typing import Set
from urllib.parse import urlparse

DEFAULT_ALLOWED_EGRESS_HOSTS: Set[str] = {
    "integrate.api.nvidia.com",
    "api.openai.com",
    "generativelanguage.googleapis.com",
    "hooks.slack.com",
    "api.twilio.com",
    "api.telegram.org",
    "graph.facebook.com",
}


class EgressBlockedError(PermissionError):
    """Raised when an outbound connection targets an unapproved destination."""


def get_allowed_egress_hosts(extra_base_url: str | None = None) -> Set[str]:
    hosts = set(DEFAULT_ALLOWED_EGRESS_HOSTS)
    env_raw = os.getenv("EGRESS_ALLOWED_DOMAINS", "")
    for item in env_raw.split(","):
        cleaned = item.strip().lower()
        if cleaned:
            hosts.add(cleaned)
    if extra_base_url:
        parsed = urlparse(extra_base_url)
        if parsed.hostname:
            hosts.add(parsed.hostname.lower())
    return hosts


def _log_egress_block(organization_id: str, destination: str, reason: str) -> None:
    try:
        from app.utils.database import record_security_event_db

        record_security_event_db(
            organization_id=organization_id or "org-default",
            event_type="egress_blocked",
            severity="high",
            destination=destination[:160],
            resource="network_egress",
            blocked=True,
            details={"reason": reason},
        )
    except Exception:
        pass


def validate_outbound_url(
    url: str,
    *,
    organization_id: str = "org-default",
    extra_base_url: str | None = None,
    allow_http_localhost: bool = False,
) -> str:
    """Validate an outbound URL against scheme, IP metadata, and domain allowlists."""
    raw = (url or "").strip()
    if not raw:
        raise EgressBlockedError("Empty outbound destination URL blocked.")
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()

    if scheme != "https" and not (allow_http_localhost and scheme == "http" and host in {"127.0.0.1", "localhost"}):
        _log_egress_block(organization_id, raw, f"disallowed_scheme:{scheme}")
        raise EgressBlockedError(f"Outbound scheme '{scheme}' is blocked; HTTPS required.")

    if not host:
        _log_egress_block(organization_id, raw, "missing_host")
        raise EgressBlockedError("Outbound URL must contain a valid hostname.")

    # Always block link-local cloud metadata IPs
    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified:
            _log_egress_block(organization_id, host, "blocked_special_ip")
            raise EgressBlockedError(f"Outbound IP '{host}' is blocked by network policy.")
        if ip_obj.is_loopback and not allow_http_localhost:
            _log_egress_block(organization_id, host, "blocked_loopback")
            raise EgressBlockedError("Outbound loopback address is blocked.")
    except ValueError:
        pass

    allowed = get_allowed_egress_hosts(extra_base_url=extra_base_url)
    if host in allowed or any(host.endswith("." + d) for d in allowed):
        return raw

    _log_egress_block(organization_id, host, "domain_not_allowlisted")
    raise EgressBlockedError(f"Outbound destination '{host}' is not on the approved egress allowlist.")

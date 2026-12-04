"""Centralized Data Loss Prevention (DLP) engine with structured field scrubbing and fail-closed guards."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

SENSITIVE_FIELD_NAMES = {
    "password",
    "hashed_password",
    "api_key",
    "nvidia_api_key",
    "openai_api_key",
    "gemini_api_key",
    "groq_api_key",
    "secret",
    "jwt_secret",
    "camera_encryption_key",
    "private_key",
    "refresh_token",
    "access_token",
    "token",
    "stream_credentials",
    "credentials_encrypted",
    "card_number",
    "cvv",
    "ssn",
}

SECRET_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("nvidia_api_key", re.compile(r"nvapi-[A-Za-z0-9_-]{16,}")),
    ("openai_api_key", re.compile(r"sk-(?:proj-)?[A-Za-z0-9_-]{16,}")),
    ("gemini_api_key", re.compile(r"AIza[0-9A-Za-z_-]{24,}")),
    ("groq_api_key", re.compile(r"gsk_[A-Za-z0-9]{16,}")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("jwt_token", re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("rtsp_credentials", re.compile(r"rtsp://[^/\s:@]+:[^/\s@]+@")),
    ("db_credentials", re.compile(r"postgres(?:ql)?://[^/\s:@]+:[^/\s@]+@")),
)

PII_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("email_address", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("phone_number", re.compile(r"(?<!\d)(?:\+\d{1,3}[\s-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}(?!\d)")),
    ("payment_card", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
)


class DLPViolationError(PermissionError):
    """Raised when restricted credentials or sensitive data are detected in fail-closed channels."""


@dataclass
class DLPInspectionResult:
    sanitized_text: str
    blocked: bool
    findings: List[str] = field(default_factory=list)


def _record_dlp_event(organization_id: str, channel: str, findings: List[str], blocked: bool) -> None:
    try:
        from app.utils.database import record_security_event_db

        record_security_event_db(
            organization_id=organization_id or "org-default",
            event_type="dlp_blocked" if blocked else "dlp_redacted",
            severity="high" if blocked else "medium",
            destination=channel,
            resource="dlp_gateway",
            blocked=blocked,
            details={"categories": sorted(set(findings))},
        )
    except Exception:
        pass


def inspect_text(
    text: str,
    *,
    channel: str = "ai_outbound",
    organization_id: str = "org-default",
    fail_on_secrets: bool = True,
    redact_pii: bool = True,
) -> DLPInspectionResult:
    """Scan outgoing text for secrets/credentials (fail-closed) and PII (redacted)."""
    raw = text or ""
    secret_hits: List[str] = []
    pii_hits: List[str] = []

    for label, rx in SECRET_PATTERNS:
        if rx.search(raw):
            secret_hits.append(label)

    if secret_hits and fail_on_secrets:
        _record_dlp_event(organization_id, channel, secret_hits, blocked=True)
        raise DLPViolationError(
            f"DLP blocked {channel} transmission containing restricted credential pattern(s): {', '.join(sorted(set(secret_hits)))}"
        )

    cleaned = raw
    for label, rx in SECRET_PATTERNS:
        if rx.search(cleaned):
            cleaned = rx.sub(f"[REDACTED:{label.upper()}]", cleaned)

    if redact_pii:
        for label, rx in PII_PATTERNS:
            if rx.search(cleaned):
                pii_hits.append(label)
                cleaned = rx.sub(f"[REDACTED:{label.upper()}]", cleaned)

    all_hits = secret_hits + pii_hits
    if all_hits:
        _record_dlp_event(organization_id, channel, all_hits, blocked=False)

    return DLPInspectionResult(sanitized_text=cleaned, blocked=False, findings=all_hits)


def sanitize_structured_payload(
    payload: Any,
    *,
    channel: str = "outbound_webhook",
    organization_id: str = "org-default",
    fail_on_secrets: bool = True,
) -> Any:
    """Recursively scrub denied field keys and scan string leaves in structured payloads."""
    if isinstance(payload, dict):
        sanitized: Dict[str, Any] = {}
        found_denied: List[str] = []
        for k, v in payload.items():
            key_lower = str(k).strip().lower()
            if key_lower in SENSITIVE_FIELD_NAMES and v not in (None, "", []):
                found_denied.append(f"field:{key_lower}")
                if fail_on_secrets:
                    _record_dlp_event(organization_id, channel, found_denied, blocked=True)
                    raise DLPViolationError(
                        f"DLP blocked {channel} containing restricted field '{k}'."
                    )
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = sanitize_structured_payload(
                    v,
                    channel=channel,
                    organization_id=organization_id,
                    fail_on_secrets=fail_on_secrets,
                )
        return sanitized
    if isinstance(payload, list):
        return [
            sanitize_structured_payload(
                item,
                channel=channel,
                organization_id=organization_id,
                fail_on_secrets=fail_on_secrets,
            )
            for item in payload
        ]
    if isinstance(payload, str):
        return inspect_text(
            payload,
            channel=channel,
            organization_id=organization_id,
            fail_on_secrets=fail_on_secrets,
            redact_pii=True,
        ).sanitized_text
    return payload

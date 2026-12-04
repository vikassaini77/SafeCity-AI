"""Multi-channel notification dispatcher with routing, dedup, quiet hours, retries, and mock mode."""

from __future__ import annotations

import datetime
import os
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.services.dlp import DLPViolationError, sanitize_structured_payload
from app.services.egress import EgressBlockedError, validate_outbound_url
from app.utils.database import (
    acknowledge_notification_db,
    create_notification_log_db,
    list_notification_logs_db,
)


class NotificationPolicy(BaseModel):
    """Configurable severity routing, quiet hours, and deduplication policy."""

    routes_by_severity: Dict[str, List[str]] = Field(
        default_factory=lambda: {
            "critical": ["webhook", "slack", "email", "sms"],
            "high": ["slack", "email"],
            "medium": ["email"],
            "low": [],
        }
    )
    dedup_window_seconds: float = 60.0
    quiet_hours_start: Optional[int] = None  # e.g., 22
    quiet_hours_end: Optional[int] = None    # e.g., 6
    bypass_quiet_for_critical: bool = True
    max_retries: int = 2


class NotificationDispatcher:
    """
    Dispatches severity-routed notifications across Email, Slack, Teams, Telegram,
    Webhooks, WhatsApp, and SMS. Never executes live external HTTP/SMTP/SMS calls
    unless NOTIFICATIONS_LIVE_SEND=true.
    """

    SUPPORTED_CHANNELS = {"email", "slack", "teams", "telegram", "webhook", "whatsapp", "sms"}

    def __init__(self, policy: Optional[NotificationPolicy] = None) -> None:
        self.policy = policy or NotificationPolicy()
        self._dedup_cache: Dict[Tuple[str, str, str], float] = {}
        self._adapters: Dict[str, Callable[[str, str, Dict[str, Any]], Tuple[bool, str]]] = {}

    def register_adapter(
        self,
        channel: str,
        fn: Callable[[str, str, Dict[str, Any]], Tuple[bool, str]],
    ) -> None:
        self._adapters[channel.lower()] = fn

    def _in_quiet_hours(self, severity: str, now_dt: Optional[datetime.datetime] = None) -> bool:
        if self.policy.quiet_hours_start is None or self.policy.quiet_hours_end is None:
            return False
        if severity.lower() == "critical" and self.policy.bypass_quiet_for_critical:
            return False
        hour = (now_dt or datetime.datetime.now()).hour
        s, e = self.policy.quiet_hours_start, self.policy.quiet_hours_end
        if s <= e:
            return s <= hour < e
        return hour >= s or hour < e

    def _is_dedup(self, channel: str, recipient: str, dedup_key: str) -> bool:
        now = time.monotonic()
        key = (channel, recipient, dedup_key)
        last = self._dedup_cache.get(key)
        if last is not None and (now - last) < self.policy.dedup_window_seconds:
            return True
        self._dedup_cache[key] = now
        return False

    def _deliver(self, channel: str, recipient: str, payload: Dict[str, Any]) -> Tuple[str, int, Optional[str]]:
        live_enabled = os.getenv("NOTIFICATIONS_LIVE_SEND", "false").lower() in {"1", "true", "yes"}
        adapter = self._adapters.get(channel)

        if adapter is None and not live_enabled:
            return "mocked", 1, None

        if adapter is not None:
            last_err: Optional[str] = None
            for attempt in range(1, self.policy.max_retries + 2):
                try:
                    ok, msg = adapter(recipient, payload.get("message", ""), payload)
                    if ok:
                        return "sent", attempt, None
                    last_err = msg
                except Exception as exc:
                    last_err = str(exc)
            return "failed", self.policy.max_retries + 1, last_err

        # Default safe fallback if NOTIFICATIONS_LIVE_SEND=true without configured credentials
        return "mocked", 1, None

    def dispatch(
        self,
        *,
        event_id: Optional[int],
        event_type: str,
        severity: str,
        organization_id: str = "org-default",
        recipients_by_channel: Optional[Dict[str, List[str]]] = None,
        channels: Optional[List[str]] = None,
        message: Optional[str] = None,
        now_dt: Optional[datetime.datetime] = None,
    ) -> List[Dict[str, Any]]:
        sev = severity.lower()
        target_channels = channels if channels is not None else self.policy.routes_by_severity.get(sev, [])
        logs: List[Dict[str, Any]] = []

        msg_body = message or f"[SafeCity AI] {sev.upper()} alert: {event_type} (Incident #{event_id})"
        dedup_token = f"{organization_id}:{event_type}:{sev}:{event_id or 'global'}"

        for ch in target_channels:
            ch_l = ch.lower()
            if ch_l not in self.SUPPORTED_CHANNELS:
                continue

            recipients = (recipients_by_channel or {}).get(ch_l) or [f"default-{ch_l}-oncall"]
            for rec in recipients:
                if self._in_quiet_hours(sev, now_dt=now_dt):
                    logs.append(
                        create_notification_log_db(
                            organization_id=organization_id,
                            event_id=event_id,
                            channel=ch_l,
                            recipient=rec,
                            severity=sev,
                            status="suppressed_quiet_hours",
                        )
                    )
                    continue

                if self._is_dedup(ch_l, rec, dedup_token):
                    logs.append(
                        create_notification_log_db(
                            organization_id=organization_id,
                            event_id=event_id,
                            channel=ch_l,
                            recipient=rec,
                            severity=sev,
                            status="deduplicated",
                        )
                    )
                    continue

                try:
                    safe_payload = sanitize_structured_payload(
                        {"event_id": event_id, "event_type": event_type, "severity": sev, "message": msg_body},
                        channel=f"notification:{ch_l}",
                        organization_id=organization_id,
                        fail_on_secrets=True,
                    )
                    if ch_l == "webhook" and rec.startswith(("http://", "https://")):
                        validate_outbound_url(rec, organization_id=organization_id)
                    status, attempts, err = self._deliver(
                        ch_l,
                        rec,
                        safe_payload,
                    )
                except (DLPViolationError, EgressBlockedError) as exc:
                    status, attempts, err = "blocked_security_policy", 1, str(exc)
                logs.append(
                    create_notification_log_db(
                        organization_id=organization_id,
                        event_id=event_id,
                        channel=ch_l,
                        recipient=rec,
                        severity=sev,
                        status=status,
                        attempts=attempts,
                        error_message=err,
                    )
                )

        return logs

    def acknowledge(self, notif_id: int, organization_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        return acknowledge_notification_db(notif_id, organization_id=organization_id)

    def logs(self, limit: int = 100, organization_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return list_notification_logs_db(limit=limit, organization_id=organization_id)


notification_dispatcher = NotificationDispatcher()

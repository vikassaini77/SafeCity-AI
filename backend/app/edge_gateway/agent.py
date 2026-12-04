"""Edge Gateway Agent: local privacy redaction, hardware telemetry, offline buffering, and idempotent sync."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np

from app.config.settings import Settings, get_settings
from app.edge_gateway.hardware import detect_hardware_profile
from app.edge_gateway.spool import EdgeOfflineSpool
from app.services.privacy_service import PrivacyRedactor


class EdgeGatewayAgent:
    """Encapsulates edge execution lifecycle: redact locally -> spool offline -> idempotent cloud sync."""

    VERSION = "1.0.0-edge"

    def __init__(
        self,
        *,
        gateway_id: str,
        name: str = "Edge AI Node",
        site_name: str = "Main Facility",
        spool_db_path: str | Path = "edge_spool.db",
        settings: Optional[Settings] = None,
    ) -> None:
        self.gateway_id = gateway_id
        self.name = name
        self.site_name = site_name
        self.settings = settings or get_settings()
        self.spool = EdgeOfflineSpool(db_path=spool_db_path)
        self.redactor = PrivacyRedactor(self.settings)
        self.hardware = detect_hardware_profile()

    def build_heartbeat_payload(self, *, cameras_count: int = 0) -> Dict[str, Any]:
        stats = self.spool.stats()
        return {
            "gateway_id": self.gateway_id,
            "name": self.name,
            "site_name": self.site_name,
            "gateway_version": self.VERSION,
            "runtime_backend": self.hardware["recommended_runtime"],
            "hardware": self.hardware,
            "queue_depth": stats["pending"],
            "cameras_count": cameras_count,
            "cpu_pct": self.hardware.get("cpu_pct", 0.0),
            "ram_pct": self.hardware.get("ram_pct", 0.0),
            "gpu_name": self.hardware.get("gpu_name"),
        }

    def record_local_incident(
        self,
        *,
        camera_id: str,
        event_type: str,
        frame: Optional[np.ndarray] = None,
        person_bboxes: Optional[Sequence[Sequence[float]]] = None,
        severity: str = "high",
        track_ids: Optional[List[Any]] = None,
        model_version: str = "edge-yolo-1.0",
        idempotency_key: Optional[str] = None,
    ) -> str:
        """Apply face/head privacy redaction BEFORE writing to the offline SQLite spool."""
        redacted_b64: Optional[str] = None
        redaction_applied = False
        if frame is not None:
            res = self.redactor.redact_frame(frame, person_bboxes=person_bboxes)
            redacted_b64 = base64.b64encode(res.jpeg_bytes).decode("ascii")
            redaction_applied = res.redaction_applied

        return self.spool.enqueue(
            camera_id=camera_id,
            site_name=self.site_name,
            event_type=event_type,
            severity=severity,
            track_ids=track_ids or [],
            model_version=model_version,
            redacted_jpeg_b64=redacted_b64,
            redaction_applied=redaction_applied,
            idempotency_key=idempotency_key,
        )

    def sync_to_cloud(
        self,
        sync_fn: Callable[[List[Dict[str, Any]]], Dict[str, Any]],
        *,
        batch_size: int = 20,
    ) -> Dict[str, Any]:
        """
        Idempotently flush pending edge events using a caller-supplied transport (HTTP client or test double).
        Only marks events synced after explicit cloud acknowledgment of their idempotency_key.
        """
        pending = self.spool.pending_items(limit=batch_size)
        if not pending:
            return {"sent": 0, "acked": 0, "remaining": self.spool.stats()["pending"]}

        response = sync_fn(pending)
        acked_keys = list(response.get("acked_keys") or [])
        if acked_keys:
            self.spool.mark_synced(acked_keys)
        return {
            "sent": len(pending),
            "acked": len(acked_keys),
            "duplicates": int(response.get("duplicates", 0)),
            "remaining": self.spool.stats()["pending"],
        }

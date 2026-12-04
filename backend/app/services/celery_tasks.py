"""Optional Celery + Redis task adapter when CELERY_BROKER_URL is configured."""

from __future__ import annotations

import asyncio
from typing import Any, List, Optional

import cv2

from app.config.settings import get_settings
from app.services.incident_analyzer import analyze_candidate_incident
from app.utils.clip_saver import resolve_event_snapshot

_settings = get_settings()

try:
    from celery import Celery  # type: ignore

    celery_app = (
        Celery(
            "safecity_ai",
            broker=_settings.celery_broker_url,
            backend=_settings.celery_result_backend or _settings.celery_broker_url,
        )
        if _settings.celery_enabled
        else None
    )
except ImportError:
    Celery = None
    celery_app = None


if celery_app is not None:

    @celery_app.task(name="safecity.analyze_incident", bind=True, max_retries=2)
    def analyze_incident_task(
        self,
        intel_id: int,
        event_type: str,
        camera_id: str,
        raw_snapshot_path: Optional[str],
        track_ids: List[Any],
    ) -> dict:
        frames = []
        if raw_snapshot_path:
            path = resolve_event_snapshot(raw_snapshot_path, events_dir=_settings.events_dir)
            if path.is_file():
                img = cv2.imread(str(path))
                if img is not None:
                    frames.append(img)
        return asyncio.run(
            analyze_candidate_incident(
                intel_id=intel_id,
                event_type=event_type,
                camera_id=camera_id,
                frames=frames,
                track_ids=track_ids,
                raw_snapshot_path=raw_snapshot_path,
                broadcast=False,
            )
        )


def dispatch_incident_to_celery(
    *,
    intel_id: int,
    event_type: str,
    camera_id: str,
    raw_snapshot_path: Optional[str],
    track_ids: List[Any],
) -> bool:
    """Dispatch incident analysis to Celery when enabled & installed; return True if dispatched."""
    if celery_app is None:
        return False
    analyze_incident_task.delay(intel_id, event_type, camera_id, raw_snapshot_path, track_ids)
    return True

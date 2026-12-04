"""API routes for AI Incident Intelligence, human review workflow, provider status, and privacy purge."""

from __future__ import annotations

from typing import Optional

import cv2
from fastapi import APIRouter, Depends, HTTPException, Query

from app.config.settings import get_settings
from app.models.intelligence import HumanReviewRequest
from app.services.incident_analyzer import analyze_candidate_incident
from app.services.incident_queue import incident_queue
from app.services.privacy_service import purge_expired_artifacts
from app.services.providers.router import get_provider_router
from app.utils.auth import AuthContext, get_auth_context, require_roles
from app.utils.clip_saver import resolve_event_snapshot
from app.utils.database import (
    create_intelligence_record,
    get_ai_usage_summary_db,
    get_event_by_id,
    get_intelligence_by_id,
    get_intelligence_records,
    purge_expired_intelligence_records,
    update_intelligence_review,
)
from app.utils.socket_manager import manager

router = APIRouter(prefix="/intelligence", tags=["intelligence"])


@router.get("/list")
def list_intelligence(
    limit: int = Query(default=50, ge=1, le=200),
    ctx: AuthContext = Depends(get_auth_context),
):
    """Return latest multimodal incident intelligence records along with provider/queue status."""
    settings = get_settings()
    records = get_intelligence_records(limit=limit, organization_id=ctx.organization_id)
    return {
        "records": records,
        "queue": incident_queue.stats(),
        "providers": settings.masked_provider_summary(),
    }


@router.get("/providers")
def get_provider_status(ctx: AuthContext = Depends(get_auth_context)):
    """Return non-secret AI provider configuration, circuit breaker state, and queue health."""
    settings = get_settings()
    return {
        **settings.masked_provider_summary(),
        "circuits": get_provider_router().circuit_status(),
        "queue": incident_queue.stats(),
    }


@router.get("/usage")
def get_ai_usage(
    days: int = Query(default=30, ge=1, le=365),
    ctx: AuthContext = Depends(get_auth_context),
):
    """Return per-tenant token consumption, cache hit rate, and estimated USD cost."""
    return {
        **get_ai_usage_summary_db(organization_id=ctx.organization_id, days=days),
        "circuits": get_provider_router().circuit_status(),
    }


@router.get("/{intel_id}")
def get_intelligence_detail(intel_id: int, ctx: AuthContext = Depends(get_auth_context)):
    record = get_intelligence_by_id(intel_id, organization_id=ctx.organization_id)
    if not record:
        raise HTTPException(status_code=404, detail="Incident intelligence record not found.")
    return record


@router.post("/{intel_id}/review")
async def review_intelligence(
    intel_id: int,
    payload: HumanReviewRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator", "analyst")),
):
    """Record operator human-in-the-loop verification (confirm / escalate / false_positive)."""
    updated = update_intelligence_review(
        intel_id=intel_id,
        review_status=payload.review_status,
        reviewer=payload.reviewer or ctx.email,
        notes=payload.notes,
        organization_id=ctx.organization_id,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Incident intelligence record not found.")

    await manager.broadcast(
        {"type": "INCIDENT_INTELLIGENCE", "intelligence": updated},
        organization_id=ctx.organization_id,
    )
    return updated


@router.post("/events/{event_id}/analyze")
async def analyze_event_async(
    event_id: int,
    preferred_provider: Optional[str] = None,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator", "analyst")),
):
    """Trigger privacy-redacted multimodal analysis on a stored event snapshot."""
    event = get_event_by_id(event_id, organization_id=ctx.organization_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")

    settings = get_settings()
    try:
        snapshot_file = resolve_event_snapshot(event["path"], events_dir=settings.events_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid event snapshot path.") from exc

    if not snapshot_file.is_file():
        raise HTTPException(status_code=404, detail="Event snapshot file not found.")

    frame = cv2.imread(str(snapshot_file))
    if frame is None:
        raise HTTPException(status_code=422, detail="Unable to decode event snapshot image.")

    record = create_intelligence_record(
        event_type=event["type"],
        camera_id=event.get("camera_id", "cam-main"),
        event_id=event["id"],
        raw_snapshot_path=event["path"],
        status="queued",
        retention_days=settings.incident_retention_days,
        organization_id=ctx.organization_id,
    )

    from app.services.providers.router import ProviderRouter

    router_override = None
    if preferred_provider:
        overridden = settings.model_copy(update={"ai_primary_provider": preferred_provider.lower()})
        router_override = ProviderRouter(overridden)

    result = await analyze_candidate_incident(
        intel_id=record["id"],
        event_type=event["type"],
        camera_id=event.get("camera_id", "cam-main"),
        frames=[frame],
        track_ids=event.get("tracks", []),
        raw_snapshot_path=event["path"],
        settings=settings,
        router=router_override,
        organization_id=ctx.organization_id,
    )
    return result


@router.post("/privacy/purge")
def trigger_privacy_purge(ctx: AuthContext = Depends(require_roles("org_owner", "org_admin"))):
    """Purge expired raw media, redacted snapshots, and expired intelligence records."""
    settings = get_settings()
    media_stats = purge_expired_artifacts(
        events_dir=settings.events_dir,
        raw_retention_hours=settings.raw_retention_hours,
        incident_retention_days=settings.incident_retention_days,
    )
    db_deleted = purge_expired_intelligence_records()
    return {
        **media_stats,
        "intelligence_records_deleted": db_deleted,
    }

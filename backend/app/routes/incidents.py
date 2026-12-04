"""API routes for incident lifecycle, comments, PDF/CSV exports, feedback dataset, and notifications."""

from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.services.notifications import notification_dispatcher
from app.utils.auth import AuthContext, get_auth_context, require_roles
from app.utils.database import (
    add_incident_comment_db,
    export_verified_feedback_dataset_db,
    get_analytics_summary_db,
    get_incident_detail_db,
    list_incidents_db,
    transition_incident_db,
)
from app.utils.exporters import build_incident_pdf_bytes, export_incidents_csv
from app.utils.socket_manager import manager

router = APIRouter(tags=["incidents"])


class LifecycleUpdateRequest(BaseModel):
    lifecycle_status: str
    actor: str = Field(default="operator", min_length=1, max_length=120)
    assigned_to: Optional[str] = Field(default=None, max_length=120)
    resolution_notes: Optional[str] = Field(default=None, max_length=2000)
    comment: Optional[str] = Field(default=None, max_length=1000)


class CommentCreateRequest(BaseModel):
    actor: str = Field(default="operator", min_length=1, max_length=120)
    comment: str = Field(..., min_length=1, max_length=1000)


class DispatchNotificationRequest(BaseModel):
    event_id: Optional[int] = None
    event_type: str = "INCIDENT_ALERT"
    severity: str = "high"
    channels: Optional[List[str]] = None
    recipients_by_channel: Optional[Dict[str, List[str]]] = None
    message: Optional[str] = None


@router.get("/analytics/summary")
def get_analytics_summary(
    days: int = Query(default=7, ge=1, le=365),
    ctx: AuthContext = Depends(get_auth_context),
):
    """Return real SQL-backed incident analytics and cross-facility comparisons."""
    return get_analytics_summary_db(organization_id=ctx.organization_id, days=days)


@router.get("/incidents")
def list_incidents(
    lifecycle_status: Optional[str] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    camera_id: Optional[str] = Query(default=None),
    site_name: Optional[str] = Query(default=None),
    event_type: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    ctx: AuthContext = Depends(get_auth_context),
):
    items = list_incidents_db(
        lifecycle_status=lifecycle_status,
        severity=severity,
        camera_id=camera_id,
        site_name=site_name,
        event_type=event_type,
        search=search,
        limit=limit,
        organization_id=ctx.organization_id,
    )
    return {"incidents": items, "total": len(items)}


@router.get("/incidents/export/csv")
def export_incidents_as_csv(
    lifecycle_status: Optional[str] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    camera_id: Optional[str] = Query(default=None),
    ctx: AuthContext = Depends(get_auth_context),
):
    items = list_incidents_db(
        lifecycle_status=lifecycle_status,
        severity=severity,
        camera_id=camera_id,
        limit=500,
        organization_id=ctx.organization_id,
    )
    csv_text = export_incidents_csv(items)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=safecity_incidents.csv"},
    )


@router.get("/incidents/export/feedback-dataset")
def export_feedback_dataset(
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "analyst")),
):
    """Export strictly human-verified incidents for offline evaluation/retraining."""
    records = export_verified_feedback_dataset_db(organization_id=ctx.organization_id)
    return {
        "count": len(records),
        "auto_retrain_enabled": False,
        "records": records,
    }


@router.get("/incidents/{event_id}")
def get_incident(event_id: int, ctx: AuthContext = Depends(get_auth_context)):
    detail = get_incident_detail_db(event_id, organization_id=ctx.organization_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Incident not found.")
    return {"incident": detail}


@router.patch("/incidents/{event_id}/lifecycle")
async def update_incident_lifecycle(
    event_id: int,
    payload: LifecycleUpdateRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator")),
):
    try:
        updated = transition_incident_db(
            event_id,
            lifecycle_status=payload.lifecycle_status,
            actor=payload.actor or ctx.email,
            assigned_to=payload.assigned_to,
            resolution_notes=payload.resolution_notes,
            comment=payload.comment,
            organization_id=ctx.organization_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not updated:
        raise HTTPException(status_code=404, detail="Incident not found.")

    await manager.broadcast(
        {"type": "INCIDENT_UPDATED", "incident": updated},
        organization_id=ctx.organization_id,
    )
    return {"incident": updated}


@router.post("/incidents/{event_id}/comments", status_code=201)
def post_incident_comment(
    event_id: int,
    payload: CommentCreateRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator", "analyst")),
):
    created = add_incident_comment_db(
        event_id,
        actor=payload.actor or ctx.email,
        comment=payload.comment,
        organization_id=ctx.organization_id,
    )
    if not created:
        raise HTTPException(status_code=404, detail="Incident not found.")
    return {"comment": created}


@router.get("/incidents/{event_id}/report.pdf")
def export_incident_pdf(event_id: int, ctx: AuthContext = Depends(get_auth_context)):
    detail = get_incident_detail_db(event_id, organization_id=ctx.organization_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Incident not found.")
    pdf_bytes = build_incident_pdf_bytes(detail)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=incident_{event_id}_report.pdf"},
    )


@router.get("/notifications/logs")
def get_notification_logs(
    limit: int = Query(default=100, ge=1, le=500),
    ctx: AuthContext = Depends(get_auth_context),
):
    return {"logs": notification_dispatcher.logs(limit=limit, organization_id=ctx.organization_id)}


@router.post("/notifications/dispatch")
def dispatch_notifications(
    payload: DispatchNotificationRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator")),
):
    logs = notification_dispatcher.dispatch(
        event_id=payload.event_id,
        event_type=payload.event_type,
        severity=payload.severity,
        channels=payload.channels,
        recipients_by_channel=payload.recipients_by_channel,
        message=payload.message,
        organization_id=ctx.organization_id,
    )
    return {"dispatched": logs}


@router.post("/notifications/{notif_id}/acknowledge")
def ack_notification(
    notif_id: int,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator")),
):
    updated = notification_dispatcher.acknowledge(notif_id, organization_id=ctx.organization_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Notification log not found.")
    return {"notification": updated}

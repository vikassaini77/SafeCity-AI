"""Admin-only Security Operations telemetry, DLP/egress audit feed, RBAC matrix, and AI kill-switch API."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.config.settings import get_settings
from app.services.egress import get_allowed_egress_hosts
from app.utils.auth import AuthContext, require_roles
from app.utils.database import (
    get_org_ai_policy_db,
    get_security_ops_summary_db,
    list_security_events_db,
    record_security_event_db,
    set_org_ai_policy_db,
)
from app.utils.permissions import export_permission_matrix

router = APIRouter(prefix="/security", tags=["security-ops"])

AIMode = Literal["local_only", "privacy_redacted_cloud", "enterprise_private_inference"]


class OrgAIPolicyPatch(BaseModel):
    ai_mode: Optional[AIMode] = None
    ai_kill_switch: Optional[bool] = None


@router.get("/overview")
def security_ops_overview(
    ctx: AuthContext = Depends(require_roles("platform_super_admin", "org_owner", "org_admin")),
):
    """Return real SQL-backed security telemetry scoped to tenant (or platform-wide for super admin)."""
    settings = get_settings()
    scope_org = None if ctx.is_platform_admin else ctx.organization_id
    summary = get_security_ops_summary_db(organization_id=scope_org)
    org_policy = get_org_ai_policy_db(ctx.organization_id) if ctx.organization_id else {
        "ai_mode": settings.ai_processing_mode,
        "ai_kill_switch": bool(settings.ai_external_kill_switch),
    }

    return {
        "scope": "platform" if ctx.is_platform_admin else "tenant",
        "organization_id": ctx.organization_id,
        "telemetry": summary,
        "ai_policy": {
            "effective_mode": org_policy["ai_mode"],
            "org_kill_switch": org_policy["ai_kill_switch"],
            "global_kill_switch": bool(settings.ai_external_kill_switch),
            "external_vlm_authorized": bool(settings.external_vlm_authorized),
            "privacy_redaction_enabled": bool(settings.privacy_redaction_enabled),
        },
        "egress_allowlist": sorted(get_allowed_egress_hosts(settings.enterprise_inference_base_url)),
    }


@router.get("/events")
def security_ops_events(
    limit: int = Query(default=50, ge=1, le=200),
    ctx: AuthContext = Depends(require_roles("platform_super_admin", "org_owner", "org_admin")),
):
    scope_org = None if ctx.is_platform_admin else ctx.organization_id
    return {"events": list_security_events_db(organization_id=scope_org, limit=limit)}


@router.post("/ai-policy")
def update_org_ai_policy(
    payload: OrgAIPolicyPatch,
    ctx: AuthContext = Depends(require_roles("platform_super_admin", "org_owner", "org_admin")),
):
    """Update tenant AI processing mode or toggle emergency external AI kill switch."""
    updated = set_org_ai_policy_db(
        ctx.organization_id,
        ai_mode=payload.ai_mode,
        ai_kill_switch=payload.ai_kill_switch,
        actor_user_id=ctx.user_id,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Organization not found.")
    record_security_event_db(
        organization_id=ctx.organization_id,
        event_type="ai_policy_changed",
        severity="high" if payload.ai_kill_switch else "medium",
        actor_email=ctx.email,
        resource="security.ai_policy",
        blocked=False,
        details=updated,
    )
    return {"ai_policy": updated}


@router.get("/permissions")
def get_rbac_matrix(
    ctx: AuthContext = Depends(require_roles("platform_super_admin", "org_owner", "org_admin")),
):
    """Return the authoritative server-side RBAC permission matrix."""
    return {"roles": export_permission_matrix()}

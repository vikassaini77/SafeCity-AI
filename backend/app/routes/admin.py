"""Platform Super Admin API routes for multi-tenant SaaS operations, billing control, models, and gateways."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.config.settings import get_settings
from app.edge_gateway.hardware import detect_hardware_profile
from app.inference.plugins import detection_registry
from app.routes.billing import PLAN_CATALOG
from app.services.incident_queue import incident_queue
from app.services.providers.router import get_provider_router
from app.utils.auth import AuthContext, require_roles
from app.utils.database import (
    get_platform_overview_db,
    list_all_gateways_admin_db,
    list_all_organizations_admin_db,
    update_organization_subscription_admin_db,
)

router = APIRouter(prefix="/admin", tags=["platform-admin"])

PlanTier = Literal["starter", "growth", "enterprise"]
OrgStatus = Literal["active", "suspended", "trial"]


class AdminSubscriptionPatch(BaseModel):
    plan_tier: PlanTier
    status: OrgStatus = "active"
    camera_quota: Optional[int] = Field(default=None, ge=1, le=5000)
    retention_days: Optional[int] = Field(default=None, ge=1, le=3650)


@router.get("/overview")
def admin_overview(
    ctx: AuthContext = Depends(require_roles("platform_super_admin")),
):
    """Cross-tenant platform metrics restricted strictly to platform_super_admin."""
    return {
        "overview": get_platform_overview_db(),
        "queue": incident_queue.stats(),
        "ai_circuits": get_provider_router().circuit_status(),
    }


@router.get("/organizations")
def admin_list_organizations(
    ctx: AuthContext = Depends(require_roles("platform_super_admin")),
):
    """List all customer organizations with usage and subscription telemetry."""
    items = list_all_organizations_admin_db()
    return {"organizations": items, "total": len(items)}


@router.patch("/organizations/{org_id}/subscription")
def admin_update_org_subscription(
    org_id: str,
    payload: AdminSubscriptionPatch,
    ctx: AuthContext = Depends(require_roles("platform_super_admin")),
):
    """Update a customer organization's subscription tier, quotas, or activation state."""
    plan = PLAN_CATALOG[payload.plan_tier]
    quota = payload.camera_quota or int(plan["camera_quota"])
    retention = payload.retention_days or int(plan["retention_days"])
    updated = update_organization_subscription_admin_db(
        organization_id=org_id,
        plan_tier=payload.plan_tier,
        camera_quota=quota,
        retention_days=retention,
        status=payload.status,
        actor_user_id=ctx.user_id,
    )
    if not updated:
        raise HTTPException(status_code=404, detail=f"Organization '{org_id}' not found.")
    return {"organization": updated}


@router.get("/gateways")
def admin_list_gateways(
    ctx: AuthContext = Depends(require_roles("platform_super_admin")),
):
    """Monitor Edge AI Gateways across all customer sites."""
    items = list_all_gateways_admin_db()
    return {"gateways": items, "total": len(items)}


@router.get("/models")
def admin_model_health(
    ctx: AuthContext = Depends(require_roles("platform_super_admin")),
):
    """Report CV plugin availability, detector runtime config, and AI provider circuit state."""
    settings = get_settings()
    plugins = detection_registry.catalog()
    counts = {"active": 0, "experimental": 0, "unavailable": 0}
    for p in plugins:
        avail = str(p.get("availability", "experimental"))
        counts[avail] = counts.get(avail, 0) + 1

    return {
        "hardware": detect_hardware_profile(),
        "plugins_total": len(plugins),
        "plugin_availability": counts,
        "plugins": plugins,
        "providers": settings.masked_provider_summary(),
        "ai_circuits": get_provider_router().circuit_status(),
    }

"""Subscription plans, metered quota usage, sandbox checkout, and HMAC-signed webhook billing."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import uuid
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from app.utils import database
from app.utils.auth import AuthContext, get_auth_context, require_roles
from app.utils.database import (
    OrganizationDB,
    apply_billing_event_idempotent_db,
    get_ai_usage_summary_db,
    list_billing_events_db,
    list_cameras_db,
)

router = APIRouter(tags=["billing"])

PlanTier = Literal["starter", "growth", "enterprise"]

PLAN_CATALOG: Dict[str, Dict[str, Any]] = {
    "starter": {
        "tier": "starter",
        "name": "Starter Pilot",
        "price_monthly_usd": 0,
        "camera_quota": 4,
        "retention_days": 7,
        "features": [
            "Up to 4 active camera streams",
            "24 modular CV detection plugins",
            "7-day encrypted evidence retention",
            "Slack / Webhook / Email alert routing",
        ],
    },
    "growth": {
        "tier": "growth",
        "name": "Industrial Growth",
        "price_monthly_usd": 299,
        "camera_quota": 24,
        "retention_days": 30,
        "features": [
            "Up to 24 active camera streams",
            "30-day evidence retention & PDF dossiers",
            "Multi-site analytics & Endee hybrid search",
            "NVIDIA Nemotron VLM multimodal incident triage",
        ],
    },
    "enterprise": {
        "tier": "enterprise",
        "name": "Enterprise Safety Platform",
        "price_monthly_usd": 999,
        "camera_quota": 250,
        "retention_days": 365,
        "features": [
            "Up to 250 active camera streams",
            "365-day retention & full tenant audit trail",
            "Edge AI Gateway offline spool & idempotent sync",
            "7-role RBAC + scoped API keys & priority SLA",
        ],
    },
}


def get_billing_webhook_secret() -> str:
    secret = os.getenv("BILLING_WEBHOOK_SECRET", "").strip()
    if secret:
        return secret
    if os.getenv("APP_ENV", "development").lower() == "production":
        raise RuntimeError("BILLING_WEBHOOK_SECRET must be set in production.")
    return "safecity-sandbox-webhook-secret"


def compute_webhook_signature(raw_body: bytes, secret: Optional[str] = None) -> str:
    digest = hmac.new((secret or get_billing_webhook_secret()).encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class SandboxCheckoutRequest(BaseModel):
    plan_tier: PlanTier
    provider: Literal["stripe_sandbox", "razorpay_sandbox"] = "stripe_sandbox"


class BillingWebhookPayload(BaseModel):
    event_id: str = Field(..., min_length=4, max_length=128)
    provider: Literal["stripe_sandbox", "razorpay_sandbox", "stripe", "razorpay"] = "stripe_sandbox"
    event_type: str = Field(default="checkout.session.completed")
    organization_id: str = Field(..., min_length=3, max_length=120)
    plan_tier: PlanTier
    amount_usd: Optional[float] = None


@router.get("/billing/plans")
def get_billing_plans(ctx: AuthContext = Depends(get_auth_context)):
    db = database.SessionLocal()
    try:
        org = db.query(OrganizationDB).filter(OrganizationDB.id == ctx.organization_id).first()
    finally:
        db.close()

    cameras = list_cameras_db(organization_id=ctx.organization_id)
    ai_usage = get_ai_usage_summary_db(organization_id=ctx.organization_id, days=30)

    current_tier = org.plan_tier if org else "starter"
    camera_quota = org.camera_quota if org else 4
    retention_days = org.retention_days if org else 7

    return {
        "sandbox_mode": True,
        "organization_id": ctx.organization_id,
        "current_plan": current_tier,
        "entitlements": {
            "camera_quota": camera_quota,
            "cameras_used": len(cameras),
            "retention_days": retention_days,
        },
        "ai_usage_30d": ai_usage,
        "plans": list(PLAN_CATALOG.values()),
    }


@router.get("/billing/history")
def get_billing_history(ctx: AuthContext = Depends(get_auth_context)):
    return {"events": list_billing_events_db(organization_id=ctx.organization_id)}


@router.post("/billing/sandbox-checkout")
def sandbox_checkout(
    payload: SandboxCheckoutRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin")),
):
    plan = PLAN_CATALOG[payload.plan_tier]
    event_id = f"sbx_{uuid.uuid4().hex[:14]}"
    result = apply_billing_event_idempotent_db(
        webhook_event_id=event_id,
        organization_id=ctx.organization_id,
        provider=payload.provider,
        event_type="checkout.session.completed",
        plan_tier=plan["tier"],
        camera_quota=plan["camera_quota"],
        retention_days=plan["retention_days"],
        amount_usd=float(plan["price_monthly_usd"]),
        payload={"sandbox_mode": True, "session_id": event_id},
        actor_user_id=ctx.user_id,
    )
    return {
        "sandbox_mode": True,
        "checkout_session_id": event_id,
        "note": "Sandbox transaction only — no real payment card was charged.",
        **result,
    }


@router.post("/billing/webhook")
async def billing_webhook(
    request: Request,
    x_safecity_signature: Optional[str] = Header(default=None, alias="X-SafeCity-Signature"),
):
    raw_body = await request.body()
    expected = compute_webhook_signature(raw_body)
    if not x_safecity_signature or not hmac.compare_digest(x_safecity_signature.strip(), expected):
        raise HTTPException(status_code=401, detail="Invalid billing webhook HMAC signature.")

    try:
        parsed = BillingWebhookPayload.model_validate(json.loads(raw_body.decode("utf-8")))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid webhook payload: {exc}") from exc

    plan = PLAN_CATALOG[parsed.plan_tier]
    try:
        res = apply_billing_event_idempotent_db(
            webhook_event_id=parsed.event_id,
            organization_id=parsed.organization_id,
            provider=parsed.provider,
            event_type=parsed.event_type,
            plan_tier=plan["tier"],
            camera_quota=plan["camera_quota"],
            retention_days=plan["retention_days"],
            amount_usd=float(parsed.amount_usd if parsed.amount_usd is not None else plan["price_monthly_usd"]),
            payload=parsed.model_dump(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return {"received": True, **res}

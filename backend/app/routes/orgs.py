"""Multi-tenant organization, site, team invitation, API key, and audit log endpoints."""

from __future__ import annotations

import json
import os
import re
import secrets
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.utils.auth import (
    ALL_ROLES,
    AuthContext,
    generate_api_key,
    get_auth_context,
    normalize_role,
    require_roles,
)
from app.utils.database import (
    ApiKeyDB,
    AuditLogDB,
    OrganizationDB,
    OrgMembershipDB,
    SiteDB,
    UserDB,
    _utcnow_iso,
    get_db,
)

router = APIRouter(tags=["organizations"])


class OrgCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=150)
    industry: str = Field(default="manufacturing", max_length=80)


class OrgUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    industry: Optional[str] = None
    retention_days: Optional[int] = Field(default=None, ge=1, le=3650)


class SiteCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    address: str = Field(default="", max_length=250)
    timezone: str = Field(default="UTC", max_length=64)


class InviteMemberRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    role: str = Field(default="security_operator")
    site_ids: List[str] = Field(default_factory=list)


class AcceptInviteRequest(BaseModel):
    token: str


class ApiKeyCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    scopes: List[str] = Field(default_factory=lambda: ["cameras:read", "incidents:write"])


def _log_audit(db: Session, org_id: str, actor_id: int, action: str, res_type: str, res_id: str, meta: dict = None):
    db.add(
        AuditLogDB(
            organization_id=org_id,
            actor_user_id=actor_id,
            action=action,
            resource_type=res_type,
            resource_id=res_id,
            metadata_json=json.dumps(meta or {}),
            created_at=_utcnow_iso(),
        )
    )


@router.get("/orgs")
def list_user_organizations(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    memberships = (
        db.query(OrgMembershipDB)
        .filter(OrgMembershipDB.user_id == ctx.user_id, OrgMembershipDB.status == "active")
        .order_by(OrgMembershipDB.id.asc())
        .all()
    )
    orgs = []
    for m in memberships:
        org = db.query(OrganizationDB).filter(OrganizationDB.id == m.organization_id).first()
        if org:
            orgs.append(
                {
                    "id": org.id,
                    "name": org.name,
                    "slug": org.slug,
                    "industry": org.industry,
                    "plan_tier": org.plan_tier,
                    "camera_quota": org.camera_quota,
                    "retention_days": org.retention_days,
                    "role": m.role,
                }
            )
    return {"organizations": orgs, "active_organization_id": ctx.organization_id}


@router.post("/orgs", status_code=201)
def create_organization(
    payload: OrgCreateRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    org_id = f"org-{uuid.uuid4().hex[:10]}"
    slug_base = re.sub(r"[^a-z0-9]+", "-", payload.name.lower()).strip("-") or "org"
    org = OrganizationDB(
        id=org_id,
        name=payload.name.strip(),
        slug=f"{slug_base[:32]}-{secrets.token_hex(3)}",
        industry=payload.industry,
        plan_tier="starter",
        camera_quota=4,
        retention_days=7,
        status="active",
        created_at=_utcnow_iso(),
    )
    site = SiteDB(
        id=f"site-{uuid.uuid4().hex[:8]}",
        organization_id=org_id,
        name="Primary Facility",
        address="",
        timezone="UTC",
        shift_config_json="{}",
        created_at=_utcnow_iso(),
    )
    membership = OrgMembershipDB(
        organization_id=org_id,
        user_id=ctx.user_id,
        role="org_owner",
        site_scope_json="[]",
        status="active",
        created_at=_utcnow_iso(),
    )
    db.add_all([org, site, membership])
    _log_audit(db, org_id, ctx.user_id, "org.created", "organization", org_id, {"name": org.name})
    db.commit()
    return {
        "organization": {
            "id": org.id,
            "name": org.name,
            "slug": org.slug,
            "industry": org.industry,
            "plan_tier": org.plan_tier,
            "camera_quota": org.camera_quota,
            "retention_days": org.retention_days,
        },
        "default_site_id": site.id,
    }


@router.get("/orgs/current")
def get_current_org(ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    org = db.query(OrganizationDB).filter(OrganizationDB.id == ctx.organization_id).first()
    if not org:
        return {
            "organization": {
                "id": ctx.organization_id,
                "name": "Default Organization",
                "plan_tier": "starter",
                "camera_quota": 4,
                "retention_days": 7,
            },
            "role": ctx.role,
        }
    return {
        "organization": {
            "id": org.id,
            "name": org.name,
            "slug": org.slug,
            "industry": org.industry,
            "plan_tier": org.plan_tier,
            "camera_quota": org.camera_quota,
            "retention_days": org.retention_days,
            "status": org.status,
        },
        "role": ctx.role,
    }


@router.patch("/orgs/current")
def update_current_org(
    payload: OrgUpdateRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin")),
    db: Session = Depends(get_db),
):
    org = db.query(OrganizationDB).filter(OrganizationDB.id == ctx.organization_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found.")
    for k, v in payload.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(org, k, v)
    _log_audit(db, ctx.organization_id, ctx.user_id, "org.updated", "organization", org.id)
    db.commit()
    return {"organization": {"id": org.id, "name": org.name, "industry": org.industry, "retention_days": org.retention_days}}


@router.get("/sites")
def list_sites(ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    rows = db.query(SiteDB).filter(SiteDB.organization_id == ctx.organization_id).all()
    return {
        "sites": [
            {
                "id": r.id,
                "organization_id": r.organization_id,
                "name": r.name,
                "address": r.address,
                "timezone": r.timezone,
                "created_at": r.created_at,
            }
            for r in rows
        ]
    }


@router.post("/sites", status_code=201)
def create_site(
    payload: SiteCreateRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager")),
    db: Session = Depends(get_db),
):
    site = SiteDB(
        id=f"site-{uuid.uuid4().hex[:8]}",
        organization_id=ctx.organization_id,
        name=payload.name.strip(),
        address=payload.address.strip(),
        timezone=payload.timezone,
        shift_config_json="{}",
        created_at=_utcnow_iso(),
    )
    db.add(site)
    _log_audit(db, ctx.organization_id, ctx.user_id, "site.created", "site", site.id, {"name": site.name})
    db.commit()
    return {
        "site": {
            "id": site.id,
            "organization_id": site.organization_id,
            "name": site.name,
            "address": site.address,
            "timezone": site.timezone,
        }
    }


@router.get("/orgs/members")
def list_members(ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    rows = db.query(OrgMembershipDB).filter(OrgMembershipDB.organization_id == ctx.organization_id).all()
    members = []
    for m in rows:
        u = db.query(UserDB).filter(UserDB.id == m.user_id).first()
        members.append(
            {
                "membership_id": m.id,
                "user_id": m.user_id,
                "email": u.email if u else "",
                "name": u.name if u else "",
                "role": m.role,
                "status": m.status,
                "created_at": m.created_at,
            }
        )
    return {"members": members}


@router.post("/orgs/invitations", status_code=201)
def invite_member(
    payload: InviteMemberRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin")),
    db: Session = Depends(get_db),
):
    role_norm = normalize_role(payload.role)
    if role_norm == "platform_super_admin" or role_norm not in ALL_ROLES:
        raise HTTPException(status_code=400, detail="Invalid organization role.")

    target_user = db.query(UserDB).filter(UserDB.email == payload.email.strip().lower()).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="Invited user email must register an account first.")

    existing = (
        db.query(OrgMembershipDB)
        .filter(OrgMembershipDB.organization_id == ctx.organization_id, OrgMembershipDB.user_id == target_user.id)
        .first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="User already belongs to or is invited to this organization.")

    inv_token = secrets.token_urlsafe(24)
    membership = OrgMembershipDB(
        organization_id=ctx.organization_id,
        user_id=target_user.id,
        role=role_norm,
        site_scope_json=json.dumps(payload.site_ids),
        invited_by=ctx.user_id,
        status="invited",
        invitation_token=inv_token,
        created_at=_utcnow_iso(),
    )
    db.add(membership)
    _log_audit(db, ctx.organization_id, ctx.user_id, "member.invited", "membership", target_user.email, {"role": role_norm})
    db.commit()
    return {
        "invitation": {
            "email": target_user.email,
            "role": role_norm,
            "status": "invited",
            "dev_invitation_token": inv_token if os.getenv("APP_ENV", "development") != "production" else None,
        }
    }


@router.post("/orgs/invitations/accept")
def accept_invitation(
    payload: AcceptInviteRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    membership = (
        db.query(OrgMembershipDB)
        .filter(
            OrgMembershipDB.invitation_token == payload.token,
            OrgMembershipDB.user_id == ctx.user_id,
        )
        .first()
    )
    if not membership:
        raise HTTPException(status_code=404, detail="Invitation token not found for your account.")
    membership.status = "active"
    membership.invitation_token = None
    _log_audit(db, membership.organization_id, ctx.user_id, "member.accepted", "membership", str(membership.id))
    db.commit()
    return {"accepted": True, "organization_id": membership.organization_id, "role": membership.role}


@router.get("/orgs/api-keys")
def list_api_keys(
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin")),
    db: Session = Depends(get_db),
):
    rows = db.query(ApiKeyDB).filter(ApiKeyDB.organization_id == ctx.organization_id).all()
    return {
        "api_keys": [
            {
                "id": r.id,
                "name": r.name,
                "key_prefix": r.key_prefix,
                "scopes": json.loads(r.scopes_json or "[]"),
                "last_used_at": r.last_used_at,
                "revoked_at": r.revoked_at,
                "created_at": r.created_at,
            }
            for r in rows
        ]
    }


@router.post("/orgs/api-keys", status_code=201)
def create_api_key(
    payload: ApiKeyCreateRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin")),
    db: Session = Depends(get_db),
):
    raw_key, prefix, key_hash = generate_api_key()
    rec = ApiKeyDB(
        id=f"key-{uuid.uuid4().hex[:10]}",
        organization_id=ctx.organization_id,
        name=payload.name.strip(),
        key_prefix=prefix,
        key_hash=key_hash,
        scopes_json=json.dumps(payload.scopes),
        created_by=ctx.user_id,
        created_at=_utcnow_iso(),
    )
    db.add(rec)
    _log_audit(db, ctx.organization_id, ctx.user_id, "apikey.created", "api_key", rec.id)
    db.commit()
    return {"id": rec.id, "name": rec.name, "key_prefix": prefix, "raw_key": raw_key}


@router.delete("/orgs/api-keys/{key_id}")
def revoke_api_key(
    key_id: str,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin")),
    db: Session = Depends(get_db),
):
    rec = (
        db.query(ApiKeyDB)
        .filter(ApiKeyDB.id == key_id, ApiKeyDB.organization_id == ctx.organization_id)
        .first()
    )
    if not rec:
        raise HTTPException(status_code=404, detail="API key not found.")
    rec.revoked_at = _utcnow_iso()
    _log_audit(db, ctx.organization_id, ctx.user_id, "apikey.revoked", "api_key", key_id)
    db.commit()
    return {"revoked": True, "id": key_id}


@router.get("/orgs/audit-logs")
def get_audit_logs(
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager")),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(AuditLogDB)
        .filter(AuditLogDB.organization_id == ctx.organization_id)
        .order_by(AuditLogDB.id.desc())
        .limit(100)
        .all()
    )
    return {
        "audit_logs": [
            {
                "id": r.id,
                "actor_user_id": r.actor_user_id,
                "action": r.action,
                "resource_type": r.resource_type,
                "resource_id": r.resource_id,
                "metadata": json.loads(r.metadata_json or "{}"),
                "ip_address": r.ip_address,
                "created_at": r.created_at,
            }
            for r in rows
        ]
    }

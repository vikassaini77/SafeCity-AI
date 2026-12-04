"""Authenticated and HMAC-signed tenant-isolated media access (replaces public /events mount)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import FileResponse

from app.utils import database
from app.utils.auth import get_auth_context
from app.utils.database import EventDB, IncidentIntelligenceDB
from app.utils.security import sign_media_path, verify_media_signature

router = APIRouter(tags=["media"])

EVENTS_ROOT = Path("events").resolve()


def _resolve_media_path(rel_path: str) -> Path:
    clean = rel_path.lstrip("/\\")
    if clean.startswith("events/"):
        clean = clean[len("events/"):]
    candidate = (EVENTS_ROOT / clean).resolve()
    try:
        candidate.relative_to(EVENTS_ROOT)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid media path.") from exc
    return candidate


def _verify_org_owns_media(organization_id: str, rel_path: str) -> bool:
    """Confirm media file belongs to organization_id via prefix or DB ownership."""
    clean = rel_path.lstrip("/\\")
    if clean.startswith("events/"):
        clean = clean[len("events/"):]
    web_path = f"/events/{clean}"

    # Tenant-partitioned path prefix check
    if clean.startswith(f"{organization_id}/") or clean.startswith(f"redacted/{organization_id}/"):
        return True

    db = database.SessionLocal()
    try:
        ev = (
            db.query(EventDB)
            .filter(
                EventDB.organization_id == organization_id,
                (EventDB.path == web_path) | (EventDB.video_clip_path == web_path),
            )
            .first()
        )
        if ev:
            return True

        intel = (
            db.query(IncidentIntelligenceDB)
            .filter(
                IncidentIntelligenceDB.organization_id == organization_id,
                (IncidentIntelligenceDB.redacted_snapshot_path == web_path)
                | (IncidentIntelligenceDB.raw_snapshot_path == web_path),
            )
            .first()
        )
        return intel is not None
    finally:
        db.close()


@router.get("/media/sign")
def get_signed_media_url(
    path: str = Query(...),
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    x_org_id: Optional[str] = Header(default=None, alias="X-Organization-Id"),
):
    token = authorization.replace("Bearer ", "", 1) if authorization and authorization.startswith("Bearer ") else None
    ctx = get_auth_context(token=token, x_api_key=x_api_key, x_org_id=x_org_id)
    if not _verify_org_owns_media(ctx.organization_id, path):
        raise HTTPException(status_code=403, detail="Access denied to media resource.")
    return {"signed_url": sign_media_path(path, ctx.organization_id)}


@router.get("/media/{file_path:path}")
def serve_protected_media(
    file_path: str,
    org: Optional[str] = Query(default=None),
    exp: Optional[int] = Query(default=None),
    sig: Optional[str] = Query(default=None),
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    x_org_id: Optional[str] = Header(default=None, alias="X-Organization-Id"),
):
    """Serve event snapshots/clips only to authenticated org members or valid signed URLs."""
    resolved_org: Optional[str] = None
    if sig is not None and exp is not None and org is not None:
        if not verify_media_signature(file_path, org, exp, sig):
            raise HTTPException(status_code=403, detail="Invalid or expired media signature.")
        resolved_org = org
    else:
        token = authorization.replace("Bearer ", "", 1) if authorization and authorization.startswith("Bearer ") else None
        ctx = get_auth_context(token=token, x_api_key=x_api_key, x_org_id=x_org_id)
        resolved_org = ctx.organization_id

    if not _verify_org_owns_media(resolved_org, file_path):
        raise HTTPException(status_code=403, detail="Cross-tenant media access denied.")

    candidate = _resolve_media_path(file_path)
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="Media file not found.")
    return FileResponse(str(candidate))

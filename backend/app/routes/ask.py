# backend/app/routes/ask.py

from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from app.models.schema import QueryRequest, SnapshotAnalysisRequest
from app.routes.media import _verify_org_owns_media
from app.services.llm_service import (
    async_analyze_image_bytes,
    async_analyze_image_path,
    async_analyze_image_url,
)
from app.services.rag_pipeline import generate_rag_response
from app.utils.auth import AuthContext, get_auth_context, require_roles
from app.utils.clip_saver import resolve_event_snapshot

router = APIRouter()


def _get_validated_snapshot(snapshot_path: str, organization_id: str):
    """Resolve a snapshot path safely, verify org ownership, and verify the file exists."""
    if not _verify_org_owns_media(organization_id, snapshot_path):
        raise HTTPException(status_code=403, detail="Cross-tenant snapshot access denied.")
    try:
        candidate = resolve_event_snapshot(snapshot_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid snapshot path.") from exc
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="Snapshot file not found.")
    return candidate


@router.post("/ask")
async def ask(
    data: QueryRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Hardened tenant-isolated RAG endpoint preserving Endee retrieval with incident citations."""
    try:
        payload = await generate_rag_response(
            query=data.query,
            image_url=data.image_url,
            enable_thinking=data.enable_thinking,
            organization_id=ctx.organization_id,
            camera_id=data.camera_id,
            site_name=data.site_name,
            event_type=data.event_type,
            severity=data.severity,
            start_time=data.start_time,
            end_time=data.end_time,
        )
        return payload.model_dump()
    except Exception as e:
        print("❌ ERROR IN /ask:", e)
        raise HTTPException(status_code=500, detail=f"RAG inference error: {e}") from e


@router.post("/ask/vision")
async def ask_vision(
    prompt: str = Form(
        "Analyze this security camera image for potential safety incidents, hazards, or suspicious activity."
    ),
    image_url: Optional[str] = Form(None),
    enable_thinking: bool = Form(False),
    file: Optional[UploadFile] = File(None),
    ctx: AuthContext = Depends(
        require_roles("org_owner", "org_admin", "safety_manager", "security_operator", "analyst")
    ),
):
    """Analyze an uploaded (privacy-redacted) image or authorized URL using NVIDIA Nemotron VLM."""
    if not file and not image_url:
        raise HTTPException(
            status_code=400,
            detail="Provide either an uploaded image file or an image_url.",
        )

    try:
        if file is not None:
            image_bytes = await file.read()
            if not image_bytes:
                raise HTTPException(status_code=400, detail="Uploaded image file is empty.")
            mime_type = file.content_type or "image/jpeg"
            return await async_analyze_image_bytes(
                image_bytes=image_bytes,
                prompt=prompt,
                mime_type=mime_type,
                enable_thinking=enable_thinking,
                organization_id=ctx.organization_id,
            )

        return await async_analyze_image_url(
            image_url=image_url,
            prompt=prompt,
            enable_thinking=enable_thinking,
            organization_id=ctx.organization_id,
        )
    except HTTPException:
        raise
    except Exception as e:
        print("❌ ERROR IN /ask/vision:", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/ask/snapshot")
async def ask_snapshot(
    data: SnapshotAnalysisRequest,
    ctx: AuthContext = Depends(
        require_roles("org_owner", "org_admin", "safety_manager", "security_operator", "analyst")
    ),
):
    """Analyze a tenant-owned saved event snapshot inside the events directory using NVIDIA Nemotron VLM."""
    snapshot_file = _get_validated_snapshot(data.snapshot_path, ctx.organization_id)
    try:
        return await async_analyze_image_path(
            image_path=str(snapshot_file),
            prompt=data.prompt,
            enable_thinking=data.enable_thinking,
            organization_id=ctx.organization_id,
        )
    except Exception as e:
        print("❌ ERROR IN /ask/snapshot:", e)
        raise HTTPException(status_code=500, detail=str(e))

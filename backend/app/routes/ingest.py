# backend/app/routes/ingest.py

from fastapi import APIRouter, Depends
from app.models.schema import IncidentRequest
from app.services.embedding_service import embedding_service
from app.services.endee_client import endee_client
from app.services.incident_builder import build_incident_text, build_metadata
from app.utils.auth import AuthContext, require_roles

router = APIRouter()


@router.post("/ingest")
def ingest_incident(
    data: IncidentRequest,
    ctx: AuthContext = Depends(
        require_roles("org_owner", "org_admin", "safety_manager", "security_operator")
    ),
):
    text = build_incident_text(
        data.audio_score,
        data.posture,
        data.emotion,
        data.location,
    )

    metadata = build_metadata(
        data.audio_score,
        data.posture,
        data.emotion,
        data.location,
    )
    metadata["organization_id"] = ctx.organization_id

    vector = embedding_service.embed_text(text)

    record_id = endee_client.insert(
        vector=vector,
        metadata=metadata,
        text=text,
        organization_id=ctx.organization_id,
    )

    return {
        "message": "Incident stored successfully",
        "id": record_id,
        "organization_id": ctx.organization_id,
    }

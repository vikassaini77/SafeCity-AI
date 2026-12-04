# backend/app/routes/search.py

from fastapi import APIRouter, Depends
from app.models.intelligence import HybridSearchRequest
from app.models.schema import QueryRequest
from app.services.rag_pipeline import run_hybrid_video_search
from app.services.retriever import retrieve_similar_incidents
from app.utils.auth import AuthContext, get_auth_context

router = APIRouter()


@router.post("/search")
def search(data: QueryRequest, ctx: AuthContext = Depends(get_auth_context)):
    results = retrieve_similar_incidents(
        data.query,
        organization_id=ctx.organization_id,
        camera_id=data.camera_id,
        site_name=data.site_name,
        event_type=data.event_type,
        severity=data.severity,
        start_time=data.start_time,
        end_time=data.end_time,
    )

    return {
        "results": results,
        "organization_id": ctx.organization_id,
    }


@router.post("/search/hybrid")
async def hybrid_search(data: HybridSearchRequest, ctx: AuthContext = Depends(get_auth_context)):
    payload = await run_hybrid_video_search(
        query=data.query,
        organization_id=ctx.organization_id,
        camera_id=data.camera_id,
        site_name=data.site_name,
        event_type=data.event_type,
        severity=data.severity,
        start_time=data.start_time,
        end_time=data.end_time,
        top_k=data.top_k,
        include_ai_summary=data.include_ai_summary,
    )
    return payload.model_dump()

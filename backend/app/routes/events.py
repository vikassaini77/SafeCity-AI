from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.utils.auth import AuthContext, get_auth_context, require_roles
from app.utils.clip_saver import resolve_event_snapshot
from app.utils.database import get_all_events, get_event_by_id

router = APIRouter()


class EventAnalyzeRequest(BaseModel):
    prompt: str = (
        "Analyze this detected security event snapshot: describe the scene, "
        "assess the risk level (Low/Medium/High), and recommend next actions."
    )
    enable_thinking: bool = False


@router.get("/list")
def get_events(ctx: AuthContext = Depends(get_auth_context)):
    # Fetch tenant-scoped events from database
    events = get_all_events(organization_id=ctx.organization_id)
    return {"events": events}


@router.post("/events/{event_id}/analyze")
async def analyze_event(
    event_id: int,
    data: EventAnalyzeRequest = EventAnalyzeRequest(),
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator", "analyst")),
):
    """Analyze a recorded event's privacy-redacted snapshot using NVIDIA Nemotron VLM."""
    event = get_event_by_id(event_id, organization_id=ctx.organization_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")

    try:
        snapshot_file = resolve_event_snapshot(event["path"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid event snapshot path.") from exc

    if not snapshot_file.is_file():
        raise HTTPException(status_code=404, detail="Event snapshot file not found.")

    try:
        from app.services.llm_service import async_analyze_image_path

        analysis = await async_analyze_image_path(
            image_path=str(snapshot_file),
            prompt=f"Event type: {event['type']} (recorded at {event['timestamp']}). {data.prompt}",
            enable_thinking=data.enable_thinking,
            organization_id=ctx.organization_id,
        )
        return {"event": event, **analysis}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
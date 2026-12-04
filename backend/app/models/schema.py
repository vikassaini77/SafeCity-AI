# backend/app/models/schema.py

from typing import Optional
from pydantic import BaseModel


class IncidentRequest(BaseModel):
    audio_score: float
    posture: str
    emotion: str
    location: str


class QueryRequest(BaseModel):
    query: str
    image_url: Optional[str] = None
    enable_thinking: bool = False
    camera_id: Optional[str] = None
    site_name: Optional[str] = None
    event_type: Optional[str] = None
    severity: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None


class SnapshotAnalysisRequest(BaseModel):
    snapshot_path: str
    prompt: str = (
        "Analyze this security snapshot for potential safety incidents, "
        "weapons, violence, or distress."
    )
    enable_thinking: bool = False
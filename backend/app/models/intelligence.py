"""Strict Pydantic schemas for multimodal incident intelligence, RAG citations, and human review."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator

SeverityLevel = Literal["low", "medium", "high", "critical"]
AnalysisStatus = Literal["queued", "processing", "completed", "failed", "degraded", "skipped"]
ReviewStatus = Literal["pending_review", "confirmed", "escalated", "false_positive"]


class StructuredIncidentAnalysis(BaseModel):
    """
    Validated multimodal incident intelligence output.

    Model-generated scores are never treated as calibrated probabilities;
    human verification remains required for operational decisions.
    """

    incident_summary: str = Field(..., min_length=1, max_length=2000)
    visible_observations: List[str] = Field(default_factory=list)
    uncertainty_notes: List[str] = Field(default_factory=list)
    potential_hazards: List[str] = Field(default_factory=list)
    recommended_actions: List[str] = Field(default_factory=list)
    severity_assessment: SeverityLevel = "medium"
    human_review_required: bool = True
    is_calibrated_probability: Literal[False] = False
    calibration_disclaimer: str = (
        "Qualitative VLM assessment only; model signals are not calibrated probabilities."
    )

    @field_validator("severity_assessment", mode="before")
    @classmethod
    def _normalize_severity(cls, value: Any) -> str:
        normalized = str(value).strip().lower()
        if normalized in {"low", "medium", "high", "critical"}:
            return normalized
        return "medium"

    @field_validator(
        "visible_observations",
        "uncertainty_notes",
        "potential_hazards",
        "recommended_actions",
        mode="before",
    )
    @classmethod
    def _coerce_string_list(cls, value: Any) -> List[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [value.strip()] if value.strip() else []
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        return [str(value).strip()]


class CitationRef(BaseModel):
    """Reference to an incident or event record cited by a RAG answer."""

    ref_id: str
    source_type: Literal["incident_rag", "event_db"]
    record_id: str
    snippet: str
    location: Optional[str] = None
    timestamp: Optional[str] = None


class RAGResponsePayload(BaseModel):
    """Structured /ask response with citations and provider metadata."""

    response: str
    citations: List[CitationRef] = Field(default_factory=list)
    provider: str
    model: str
    fallback_used: bool = False
    degraded: bool = False
    untrusted_context_isolated: bool = True


class ProviderCallResult(BaseModel):
    """Normalized response returned by any multimodal/LLM provider."""

    content: str
    reasoning: Optional[str] = None
    provider: str
    model: str
    requested_model: Optional[str] = None
    returned_model: Optional[str] = None
    request_id: Optional[str] = None
    status: str = "success"
    error_category: Optional[str] = None
    latency_ms: float
    attempts: int = 1
    fallback_used: bool = False
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    cached: bool = False


class HybridSearchRequest(BaseModel):
    """Tenant-scoped natural language + metadata video intelligence search."""

    query: str = Field(..., min_length=1, max_length=1000)
    camera_id: Optional[str] = None
    site_name: Optional[str] = None
    event_type: Optional[str] = None
    severity: Optional[SeverityLevel] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    top_k: int = Field(default=10, ge=1, le=50)
    include_ai_summary: bool = True


class HybridSearchMatch(BaseModel):
    """A grounded video incident match with timestamp & snapshot navigation."""

    source_type: Literal["event_db", "incident_rag"]
    record_id: str
    event_id: Optional[int] = None
    event_type: Optional[str] = None
    camera_id: Optional[str] = None
    site_name: Optional[str] = None
    severity: Optional[str] = None
    timestamp: Optional[str] = None
    snapshot_path: Optional[str] = None
    video_clip_path: Optional[str] = None
    summary: str
    score: float = 1.0


class HybridSearchResponse(BaseModel):
    """Evidence-grounded hybrid search response."""

    query: str
    organization_id: str
    answer: Optional[str] = None
    degraded: bool = False
    citations: List[CitationRef] = Field(default_factory=list)
    matches: List[HybridSearchMatch] = Field(default_factory=list)


class IncidentIntelligenceRecord(BaseModel):
    """Serialized incident intelligence record exposed to API and dashboard."""

    id: int
    event_id: Optional[int] = None
    camera_id: str = "cam-main"
    event_type: str
    status: AnalysisStatus
    review_status: ReviewStatus = "pending_review"
    reviewed_by: Optional[str] = None
    review_notes: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    fallback_used: bool = False
    latency_ms: Optional[float] = None
    redacted_snapshot_path: Optional[str] = None
    raw_snapshot_path: Optional[str] = None
    redaction_applied: bool = False
    analysis: Optional[StructuredIncidentAnalysis] = None
    error_message: Optional[str] = None
    created_at: str
    updated_at: str


class HumanReviewRequest(BaseModel):
    """Operator review action for an analyzed incident."""

    review_status: ReviewStatus
    reviewer: str = Field(default="operator", min_length=1, max_length=120)
    notes: Optional[str] = Field(default=None, max_length=1000)


class ProviderHealthStatus(BaseModel):
    """Non-secret provider status for dashboard diagnostics."""

    primary_provider: str
    fallback_enabled: bool
    fallback_providers: List[str] = Field(default_factory=list)
    external_vlm_authorized: bool
    privacy_redaction_enabled: bool
    providers: Dict[str, Dict[str, Any]]

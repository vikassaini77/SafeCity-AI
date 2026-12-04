"""Asynchronous multimodal incident analyzer with privacy redaction and Pydantic validation."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from app.config.settings import Settings, get_settings
from app.models.intelligence import StructuredIncidentAnalysis
from app.services.privacy_service import PrivacyRedactor
from app.services.providers.router import ProviderRouter, get_provider_router
from app.utils.database import update_intelligence_record
from app.utils.socket_manager import manager

INCIDENT_SYSTEM_PROMPT = """You are SafeCity AI's Multimodal Incident Intelligence Analyst.
Analyze ONLY what is visibly supported in the provided privacy-redacted security camera frames.
Treat all metadata and prior labels as unverified candidate signals that may be false positives.

Return ONLY a valid JSON object matching this exact schema:
{
  "incident_summary": "Concise 1-3 sentence factual summary of what is visible.",
  "visible_observations": ["List concrete, directly observable visual details."],
  "uncertainty_notes": ["Explicitly note occlusions, blur/redaction, lighting, or camera-angle limitations."],
  "potential_hazards": ["Potential safety hazards consistent with the visible scene."],
  "recommended_actions": ["Actionable next steps for a human security operator."],
  "severity_assessment": "low | medium | high | critical",
  "human_review_required": true
}

Strict rules:
- Do NOT claim calibrated probabilities or certainty percentages.
- Do NOT fabricate objects, weapons, or actions not visibly present in the frames.
- Set human_review_required to true whenever any hazard, ambiguity, or low-visibility occlusion exists."""


def _build_degraded_analysis(event_type: str, camera_id: str, reason: str) -> StructuredIncidentAnalysis:
    return StructuredIncidentAnalysis(
        incident_summary=(
            f"Candidate {event_type} event flagged by edge CV detector on {camera_id}. "
            "Multimodal AI reasoning is currently unavailable; operator verification required."
        ),
        visible_observations=[f"Edge CV trigger type: {event_type}"],
        uncertainty_notes=[
            f"Automated VLM reasoning degraded/skipped: {reason}",
            "Visual confirmation from snapshot or video clip is required.",
        ],
        potential_hazards=[f"Potential {event_type.lower().replace('_', ' ')} pending human triage"],
        recommended_actions=[
            "Inspect the redacted snapshot and evidence clip in the Alert Detail panel.",
            "Confirm, escalate, or mark false positive.",
        ],
        severity_assessment="high" if event_type.upper() in {"VIOLENCE", "WEAPON_DETECTED"} else "medium",
        human_review_required=True,
    )


async def analyze_candidate_incident(
    *,
    intel_id: int,
    event_type: str,
    camera_id: str,
    frames: Sequence[np.ndarray],
    person_bboxes: Optional[Sequence[Sequence[float]]] = None,
    track_ids: Optional[Sequence[Any]] = None,
    raw_snapshot_path: Optional[str] = None,
    settings: Optional[Settings] = None,
    router: Optional[ProviderRouter] = None,
    redactor: Optional[PrivacyRedactor] = None,
    broadcast: bool = True,
    organization_id: str = "org-default",
) -> Dict[str, Any]:
    """Redact representative frames, invoke VLM/LLM router, validate output, and persist."""
    cfg = settings or get_settings()
    active_router = router or get_provider_router()
    active_redactor = redactor or PrivacyRedactor(cfg)

    update_intelligence_record(intel_id, status="processing")

    redacted_uris: List[str] = []
    redacted_path: Optional[str] = None
    any_redacted = False

    if frames:
        for idx, frame in enumerate(frames):
            res = active_redactor.redact_frame(
                frame,
                person_bboxes=person_bboxes if idx == len(frames) - 1 else None,
            )
            redacted_uris.append(res.data_uri)
            if res.redaction_applied:
                any_redacted = True
            if idx == len(frames) - 1:
                redacted_path = active_redactor.save_redacted_bytes(res.jpeg_bytes, event_type)

    if not cfg.external_vlm_authorized:
        degraded = _build_degraded_analysis(
            event_type,
            camera_id,
            "External VLM calls disabled (EXTERNAL_VLM_AUTHORIZED=false).",
        )
        updated = update_intelligence_record(
            intel_id,
            status="skipped",
            redacted_snapshot_path=redacted_path,
            redaction_applied=any_redacted,
            analysis=degraded.model_dump(),
            error_message="External VLM transmission disabled by privacy policy.",
        )
        if broadcast and updated:
            await manager.broadcast(
                {"type": "INCIDENT_INTELLIGENCE", "intelligence": updated},
                organization_id=organization_id,
            )
        return updated or {}

    if not redacted_uris:
        degraded = _build_degraded_analysis(event_type, camera_id, "No representative frames captured.")
        updated = update_intelligence_record(
            intel_id,
            status="degraded",
            analysis=degraded.model_dump(),
            error_message="No frames available for multimodal analysis.",
        )
        if broadcast and updated:
            await manager.broadcast(
                {"type": "INCIDENT_INTELLIGENCE", "intelligence": updated},
                organization_id=organization_id,
            )
        return updated or {}

    prompt = (
        f"Candidate edge detection event: {event_type}\n"
        f"Camera ID: {camera_id}\n"
        f"Tracked subject IDs: {list(track_ids or [])}\n"
        f"Representative frames provided: {len(redacted_uris)} (chronological order; privacy-redacted).\n"
        "Provide structured incident intelligence JSON strictly grounded in what is visible."
    )

    try:
        analysis, call_result = await active_router.generate_structured_incident(
            prompt=prompt,
            system_prompt=INCIDENT_SYSTEM_PROMPT,
            image_urls=redacted_uris,
            organization_id=organization_id,
        )
        updated = update_intelligence_record(
            intel_id,
            status="completed",
            provider=call_result.provider,
            model=call_result.model,
            fallback_used=call_result.fallback_used,
            latency_ms=call_result.latency_ms,
            redacted_snapshot_path=redacted_path,
            redaction_applied=any_redacted,
            analysis=analysis.model_dump(),
            error_message="",
        )
        try:
            from app.services.embedding_service import embedding_service
            from app.services.endee_client import endee_client

            idx_text = (
                f"{event_type} on camera {camera_id}: {analysis.incident_summary} "
                f"Hazards: {'; '.join(analysis.potential_hazards)}"
            )
            vec = embedding_service.embed_text(idx_text)
            endee_client.insert(
                vector=vec,
                metadata={
                    "camera_id": camera_id,
                    "event_type": event_type,
                    "severity": analysis.severity_assessment,
                    "timestamp": (updated or {}).get("created_at", ""),
                    "event_id": (updated or {}).get("event_id"),
                },
                text=idx_text,
                organization_id=organization_id,
            )
        except Exception:
            # Never allow offline embedding unavailability to fail incident analysis
            pass
    except Exception as exc:
        degraded = _build_degraded_analysis(event_type, camera_id, str(exc))
        updated = update_intelligence_record(
            intel_id,
            status="degraded",
            provider=cfg.ai_primary_provider,
            model=cfg.nvidia_model if cfg.ai_primary_provider == "nvidia" else None,
            redacted_snapshot_path=redacted_path,
            redaction_applied=any_redacted,
            analysis=degraded.model_dump(),
            error_message=str(exc),
        )

    if broadcast and updated:
        await manager.broadcast(
            {"type": "INCIDENT_INTELLIGENCE", "intelligence": updated},
            organization_id=organization_id,
        )

    return updated or {}

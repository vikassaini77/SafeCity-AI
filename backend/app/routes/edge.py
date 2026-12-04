"""API routes for Edge AI Gateway heartbeats, idempotent event sync, and real system health telemetry."""

from __future__ import annotations

import base64
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.config.settings import get_settings
from app.edge_gateway.hardware import detect_hardware_profile
from app.services.incident_queue import incident_queue
from app.services.providers.router import get_provider_router
from app.utils.auth import AuthContext, get_auth_context, require_roles
from app.utils.database import (
    get_system_ai_status_db,
    ingest_edge_event_idempotent_db,
    list_cameras_db,
    list_edge_gateways_db,
    upsert_edge_gateway_db,
)
from app.utils.socket_manager import manager

router = APIRouter(tags=["edge"])


class EdgeHeartbeatRequest(BaseModel):
    gateway_id: str = Field(..., min_length=2, max_length=120)
    name: str = Field(default="Edge AI Node", max_length=120)
    site_name: str = Field(default="Main Facility", max_length=120)
    gateway_version: str = Field(default="1.0.0-edge", max_length=64)
    runtime_backend: str = Field(default="pytorch_cpu", max_length=64)
    hardware: Dict[str, Any] = Field(default_factory=dict)
    queue_depth: int = Field(default=0, ge=0)
    cameras_count: int = Field(default=0, ge=0)
    cpu_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    ram_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    gpu_name: Optional[str] = None


class EdgeSyncEventItem(BaseModel):
    idempotency_key: str = Field(..., min_length=4, max_length=128)
    camera_id: str = Field(default="cam-edge", max_length=120)
    site_name: str = Field(default="Main Facility", max_length=120)
    event_type: str = Field(..., min_length=1, max_length=80)
    severity: str = Field(default="high")
    timestamp: Optional[str] = None
    track_ids: List[Any] = Field(default_factory=list)
    model_version: str = Field(default="edge-yolo-1.0", max_length=80)
    redacted_jpeg_b64: Optional[str] = None
    redaction_applied: bool = True


class EdgeSyncBatchRequest(BaseModel):
    gateway_id: str = Field(..., min_length=2, max_length=120)
    events: List[EdgeSyncEventItem] = Field(default_factory=list)


def _save_redacted_edge_snapshot(organization_id: str, event_type: str, b64_data: Optional[str]) -> str:
    safe_type = re.sub(r"[^A-Za-z0-9_-]", "_", event_type) or "EDGE_EVENT"
    safe_org = re.sub(r"[^A-Za-z0-9_-]", "_", organization_id) or "org_default"
    if not b64_data:
        return f"/events/{safe_org}/{safe_type}/metadata_only.jpg"
    try:
        raw = base64.b64decode(b64_data, validate=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid redacted_jpeg_b64 payload.") from exc
    out_dir = (Path("events") / safe_org / safe_type).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = f"edge_{uuid.uuid4().hex[:12]}.jpg"
    (out_dir / fname).write_bytes(raw)
    return f"/events/{safe_org}/{safe_type}/{fname}"


@router.post("/edge/heartbeat")
async def edge_heartbeat(
    payload: EdgeHeartbeatRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator")),
):
    gw = upsert_edge_gateway_db(
        gateway_id=payload.gateway_id,
        organization_id=ctx.organization_id,
        name=payload.name,
        site_name=payload.site_name,
        gateway_version=payload.gateway_version,
        runtime_backend=payload.runtime_backend,
        hardware=payload.hardware,
        queue_depth=payload.queue_depth,
        cameras_count=payload.cameras_count,
        cpu_pct=payload.cpu_pct,
        ram_pct=payload.ram_pct,
        gpu_name=payload.gpu_name,
    )
    await manager.broadcast(
        {"type": "EDGE_HEARTBEAT", "organization_id": ctx.organization_id, "gateway": gw},
        organization_id=ctx.organization_id,
    )
    return {"gateway": gw}


@router.post("/edge/sync")
async def edge_sync(
    payload: EdgeSyncBatchRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator")),
):
    acked_keys: List[str] = []
    event_ids: List[int] = []
    ingested = 0
    duplicates = 0

    for item in payload.events:
        snap_path = _save_redacted_edge_snapshot(
            ctx.organization_id, item.event_type, item.redacted_jpeg_b64
        )
        res = ingest_edge_event_idempotent_db(
            organization_id=ctx.organization_id,
            idempotency_key=item.idempotency_key,
            event_type=item.event_type,
            path=snap_path,
            track_ids=item.track_ids,
            camera_id=item.camera_id,
            site_name=item.site_name,
            severity=item.severity,
            model_version=item.model_version,
            timestamp=item.timestamp,
        )
        acked_keys.append(item.idempotency_key)
        event_ids.append(res["event_id"])
        if res["duplicate"]:
            duplicates += 1
        else:
            ingested += 1
            await manager.broadcast(
                {
                    "type": "NEW_ALERT",
                    "organization_id": ctx.organization_id,
                    "event_id": res["event_id"],
                    "camera_id": item.camera_id,
                    "event_type": item.event_type,
                    "severity": item.severity,
                    "path": snap_path,
                },
                organization_id=ctx.organization_id,
            )

    return {
        "gateway_id": payload.gateway_id,
        "acked_keys": acked_keys,
        "event_ids": event_ids,
        "ingested": ingested,
        "duplicates": duplicates,
    }


@router.get("/edge/gateways")
def list_gateways(ctx: AuthContext = Depends(get_auth_context)):
    return {"gateways": list_edge_gateways_db(organization_id=ctx.organization_id)}


@router.get("/system/health")
def get_system_health(ctx: AuthContext = Depends(get_auth_context)):
    hardware = detect_hardware_profile()
    cameras = list_cameras_db(organization_id=ctx.organization_id)
    gateways = list_edge_gateways_db(organization_id=ctx.organization_id)
    org_ws_count = sum(1 for _, org in manager.active_connections.items() if org == ctx.organization_id)
    return {
        "organization_id": ctx.organization_id,
        "hardware": hardware,
        "active_cameras": sum(1 for c in cameras if c.get("status") == "online"),
        "total_cameras": len(cameras),
        "websocket_connections": org_ws_count,
        "incident_queue": incident_queue.stats(),
        "edge_gateways": gateways,
    }


@router.get("/system/ai-status")
def get_system_ai_status(
    ctx: AuthContext = Depends(require_roles("platform_super_admin", "org_owner", "org_admin")),
):
    """Administrator-only live AI provider runtime status and structured observability summary."""
    settings = get_settings()
    summary = settings.masked_provider_summary()
    router_obj = get_provider_router()
    circuits = router_obj.circuit_status()

    scope_org = None if ctx.is_platform_admin else ctx.organization_id
    telemetry = get_system_ai_status_db(organization_id=scope_org)

    active_provider = summary["primary_provider"]
    active_cfg = summary["providers"].get(active_provider, {})
    active_configured = bool(active_cfg.get("configured"))
    active_circuit = circuits.get(active_provider, {}).get("state", "closed")

    if not active_configured:
        connectivity = "unconfigured"
    elif active_circuit == "open":
        connectivity = "degraded"
    elif telemetry["total_successful_requests"] > 0:
        connectivity = "operational"
    elif telemetry["total_failed_requests"] > 0:
        connectivity = "degraded"
    else:
        connectivity = "configured_unverified"

    nvidia_configured = bool(summary["providers"].get("nvidia", {}).get("configured"))
    nvidia_circuit = circuits.get("nvidia", {}).get("state", "closed")
    nvidia_operational = (
        active_provider == "nvidia"
        and nvidia_configured
        and nvidia_circuit != "open"
        and connectivity in {"operational", "configured_unverified"}
    )

    return {
        "organization_id": ctx.organization_id,
        "scope": "platform" if ctx.is_platform_admin else "tenant",
        "active_provider": active_provider,
        "active_model": active_cfg.get("model") or settings.nvidia_model,
        "base_url": active_cfg.get("base_url") if active_provider == "nvidia" else None,
        "nvidia_configured": nvidia_configured,
        "nvidia_operational": nvidia_operational,
        "connectivity_status": connectivity,
        "last_successful_inference_at": telemetry["last_successful_inference_at"],
        "last_successful_provider": telemetry["last_successful_provider"],
        "last_successful_model": telemetry["last_successful_model"],
        "total_requests": telemetry["total_requests"],
        "total_successful_requests": telemetry["total_successful_requests"],
        "total_failed_requests": telemetry["total_failed_requests"],
        "success_rate_pct": telemetry["success_rate_pct"],
        "avg_latency_ms": telemetry["avg_latency_ms"],
        "last_error_category": telemetry["last_error_category"],
        "fallback_enabled": summary["fallback_enabled"],
        "fallback_authorized": bool(settings.fallback_authorized),
        "fallback_providers": summary["fallback_providers"],
        "text_supported": active_configured,
        "multimodal_supported": bool(active_configured and settings.external_vlm_authorized),
        "external_vlm_authorized": bool(settings.external_vlm_authorized),
        "privacy_redaction_enabled": bool(settings.privacy_redaction_enabled),
        "providers_configured": {
            name: bool(info.get("configured")) for name, info in summary["providers"].items()
        },
        "circuits": circuits,
        "recent_inference_events": telemetry["recent_inference_events"],
    }

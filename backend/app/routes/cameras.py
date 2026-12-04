"""API routes for multi-camera management, connection testing, health monitoring, and plugin catalog."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.inference.plugins import detection_registry
from app.services.camera_manager import camera_manager
from app.utils.auth import AuthContext, get_auth_context, require_roles
from app.utils.database import (
    create_camera_db,
    create_rule_db,
    delete_camera_db,
    get_camera_db,
    list_cameras_db,
    list_rules_db,
    update_camera_db,
)
from app.utils.security import validate_camera_source

router = APIRouter(tags=["cameras"])

SourceType = Literal["rtsp", "onvif", "ip_camera", "nvr", "usb", "upload", "demo"]


class CameraCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    source_type: SourceType = "rtsp"
    stream_url: str = Field(..., min_length=1, max_length=1000)
    site_name: str = Field(default="Main Facility", max_length=120)
    camera_group: str = Field(default="General", max_length=120)
    zone: str = Field(default="General", max_length=120)
    location: str = Field(default="", max_length=250)
    credentials: Optional[Dict[str, str]] = None
    resolution: str = Field(default="1280x720", max_length=24)
    target_fps: float = Field(default=10.0, ge=1.0, le=30.0)
    inference_config: Dict[str, Any] = Field(default_factory=dict)
    calibration: Dict[str, Any] = Field(default_factory=dict)
    maintenance_mode: bool = False


class CameraUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    source_type: Optional[SourceType] = None
    stream_url: Optional[str] = Field(default=None, min_length=1, max_length=1000)
    site_name: Optional[str] = None
    camera_group: Optional[str] = None
    zone: Optional[str] = None
    location: Optional[str] = None
    credentials: Optional[Dict[str, str]] = None
    resolution: Optional[str] = None
    target_fps: Optional[float] = Field(default=None, ge=1.0, le=30.0)
    inference_config: Optional[Dict[str, Any]] = None
    calibration: Optional[Dict[str, Any]] = None
    maintenance_mode: Optional[bool] = None


class ConnectionTestRequest(BaseModel):
    source_type: SourceType
    stream_url: str = Field(..., min_length=1, max_length=1000)


class PilotDemoBootstrapRequest(BaseModel):
    site_name: str = Field(default="Warehouse Alpha (Pilot)", max_length=120)
    auto_start: bool = False


@router.get("/cameras")
def list_cameras(ctx: AuthContext = Depends(get_auth_context)):
    return {"cameras": camera_manager.get_health_summary(organization_id=ctx.organization_id)}


@router.post("/cameras", status_code=201)
def register_camera(
    payload: CameraCreateRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager")),
):
    try:
        validated_url = validate_camera_source(payload.source_type, payload.stream_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        created = create_camera_db(
            name=payload.name,
            source_type=payload.source_type,
            stream_url=validated_url,
            site_name=payload.site_name,
            camera_group=payload.camera_group,
            zone=payload.zone,
            location=payload.location,
            credentials=payload.credentials,
            resolution=payload.resolution,
            target_fps=payload.target_fps,
            inference_config=payload.inference_config,
            calibration=payload.calibration,
            maintenance_mode=payload.maintenance_mode,
            organization_id=ctx.organization_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"camera": created}


@router.post("/cameras/test-connection")
def test_camera_connection(
    payload: ConnectionTestRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator")),
):
    try:
        return camera_manager.test_connection(payload.source_type, payload.stream_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/cameras/pilot-demo")
def bootstrap_four_camera_pilot(
    payload: PilotDemoBootstrapRequest = PilotDemoBootstrapRequest(),
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager")),
):
    """Idempotently provision a 4-camera authorized synthetic industrial safety pilot."""
    pilot_specs = [
        {
            "name": "Pilot Cam 1 - Forklift Bay",
            "stream_url": "demo://forklift-bay-1",
            "zone": "Forklift Bay 1",
            "rule_name": "Forklift Pedestrian Boundary",
            "rule_type": "forklift_proximity",
            "plugin_id": "forklift_proximity",
            "geometry": {"max_distance_meters": 2.5},
            "severity": "critical",
        },
        {
            "name": "Pilot Cam 2 - Loading Dock",
            "stream_url": "demo://loading-dock-2",
            "zone": "Loading Dock 2",
            "rule_name": "Restricted Marshaling Zone",
            "rule_type": "restricted_zone",
            "plugin_id": "restricted_zone",
            "geometry": {"points": [[0.1, 0.25], [0.55, 0.25], [0.55, 0.9], [0.1, 0.9]]},
            "severity": "high",
        },
        {
            "name": "Pilot Cam 3 - Emergency Exit A",
            "stream_url": "demo://emergency-exit-a",
            "zone": "Emergency Exit A",
            "rule_name": "Emergency Exit Obstruction",
            "rule_type": "blocked_exit",
            "plugin_id": "blocked_exit",
            "geometry": {"points": [[0.2, 0.2], [0.7, 0.2], [0.7, 0.85], [0.2, 0.85]]},
            "severity": "critical",
        },
        {
            "name": "Pilot Cam 4 - Perimeter Gate",
            "stream_url": "demo://perimeter-gate-4",
            "zone": "Perimeter Gate",
            "rule_name": "Perimeter Line Crossing",
            "rule_type": "line_crossing",
            "plugin_id": "line_crossing",
            "geometry": {"line": [[0.1, 0.5], [0.9, 0.5]]},
            "severity": "high",
        },
    ]

    existing_cams = {c["name"]: c for c in list_cameras_db(organization_id=ctx.organization_id)}
    existing_rules = {(r["camera_id"], r["name"]): r for r in list_rules_db(organization_id=ctx.organization_id)}

    cameras_out = []
    rules_created = 0
    for spec in pilot_specs:
        cam = existing_cams.get(spec["name"])
        if not cam:
            try:
                cam = create_camera_db(
                    name=spec["name"],
                    source_type="demo",
                    stream_url=spec["stream_url"],
                    site_name=payload.site_name,
                    camera_group="Industrial Pilot",
                    zone=spec["zone"],
                    location=payload.site_name,
                    resolution="640x480",
                    target_fps=10.0,
                    inference_config={"enabled_plugins": ["restricted_zone", "blocked_exit", "line_crossing", "forklift_proximity", "violence_detection", "vehicle_counting"]},
                    organization_id=ctx.organization_id,
                )
            except ValueError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        cameras_out.append(cam)

        if (cam["id"], spec["rule_name"]) not in existing_rules:
            create_rule_db(
                camera_id=cam["id"],
                site_name=payload.site_name,
                name=spec["rule_name"],
                description="Starter industrial safety pilot rule",
                rule_type=spec["rule_type"],
                plugin_id=spec["plugin_id"],
                geometry=spec["geometry"],
                classes=["person", "car", "truck"] if spec["rule_type"] == "forklift_proximity" else ["person"],
                severity=spec["severity"],
                organization_id=ctx.organization_id,
            )
            rules_created += 1

        if payload.auto_start:
            camera_manager.start_camera(cam["id"], organization_id=ctx.organization_id)

    return {
        "pilot_ready": True,
        "demo_mode": True,
        "site_name": payload.site_name,
        "cameras": cameras_out,
        "rules_created": rules_created,
    }


@router.get("/cameras/{camera_id}")
def get_camera(camera_id: str, ctx: AuthContext = Depends(get_auth_context)):
    cam = get_camera_db(camera_id, organization_id=ctx.organization_id)
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found.")
    worker = camera_manager.get_worker(camera_id, organization_id=ctx.organization_id)
    if worker:
        cam = {**cam, **worker.health_snapshot()}
    return {"camera": cam}


@router.patch("/cameras/{camera_id}")
def update_camera(
    camera_id: str,
    payload: CameraUpdateRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager")),
):
    existing = get_camera_db(camera_id, organization_id=ctx.organization_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Camera not found.")

    update_fields = payload.model_dump(exclude_unset=True)
    if "stream_url" in update_fields:
        src_type = update_fields.get("source_type") or existing["source_type"]
        try:
            update_fields["stream_url"] = validate_camera_source(src_type, update_fields["stream_url"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if update_fields.get("maintenance_mode") is True:
        camera_manager.stop_camera(camera_id, organization_id=ctx.organization_id)

    updated = update_camera_db(camera_id, organization_id=ctx.organization_id, **update_fields)
    return {"camera": updated}


@router.delete("/cameras/{camera_id}")
def delete_camera(
    camera_id: str,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager")),
):
    existing = get_camera_db(camera_id, organization_id=ctx.organization_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Camera not found.")
    camera_manager.stop_camera(camera_id, organization_id=ctx.organization_id)
    if not delete_camera_db(camera_id, organization_id=ctx.organization_id):
        raise HTTPException(status_code=404, detail="Camera not found.")
    return {"deleted": True, "camera_id": camera_id}


@router.post("/cameras/{camera_id}/start")
def start_camera(
    camera_id: str,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator")),
):
    try:
        health = camera_manager.start_camera(camera_id, organization_id=ctx.organization_id)
        return {"status": "started", "health": health}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/cameras/{camera_id}/stop")
def stop_camera(
    camera_id: str,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator")),
):
    if not get_camera_db(camera_id, organization_id=ctx.organization_id):
        raise HTTPException(status_code=404, detail="Camera not found.")
    health = camera_manager.stop_camera(camera_id, organization_id=ctx.organization_id)
    return {"status": "stopped", "health": health}


@router.get("/cameras/{camera_id}/health")
def get_camera_health(camera_id: str, ctx: AuthContext = Depends(get_auth_context)):
    cam = get_camera_db(camera_id, organization_id=ctx.organization_id)
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found.")
    worker = camera_manager.get_worker(camera_id, organization_id=ctx.organization_id)
    return worker.health_snapshot() if worker else cam


@router.get("/cameras/{camera_id}/snapshot")
def get_camera_snapshot(camera_id: str, ctx: AuthContext = Depends(get_auth_context)):
    if not get_camera_db(camera_id, organization_id=ctx.organization_id):
        raise HTTPException(status_code=404, detail="Camera not found.")
    worker = camera_manager.get_worker(camera_id, organization_id=ctx.organization_id)
    if not worker:
        raise HTTPException(status_code=404, detail="Camera stream is not running.")
    jpg = worker.get_latest_jpeg()
    if not jpg:
        raise HTTPException(status_code=404, detail="No frame decoded yet.")
    return Response(content=jpg, media_type="image/jpeg")


@router.get("/cameras/{camera_id}/feed")
async def get_camera_mjpeg_feed(camera_id: str, ctx: AuthContext = Depends(get_auth_context)):
    if not get_camera_db(camera_id, organization_id=ctx.organization_id):
        raise HTTPException(status_code=404, detail="Camera not found.")

    async def _stream():
        while True:
            worker = camera_manager.get_worker(camera_id, organization_id=ctx.organization_id)
            if not worker:
                break
            jpg = worker.get_latest_jpeg()
            if jpg:
                yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n")
            await asyncio.sleep(0.05)

    return StreamingResponse(_stream(), media_type="multipart/x-mixed-replace; boundary=frame")


@router.get("/detection/plugins")
def list_detection_plugins(ctx: AuthContext = Depends(get_auth_context)):
    """Return all registered detection plugins with availability, capabilities, and telemetry."""
    return {"plugins": detection_registry.catalog()}

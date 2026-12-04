"""API routes for the no-code safety rule builder, versioning, audit history, and rule testing."""

from __future__ import annotations

import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from app.inference.plugins import DetectionObject
from app.services.rule_engine import RULE_TYPE_TO_PLUGIN, rule_evaluator
from app.utils.auth import AuthContext, get_auth_context, require_roles
from app.utils.database import (
    create_rule_db,
    delete_rule_db,
    get_camera_db,
    get_rule_db,
    get_rule_history_db,
    list_rules_db,
    update_rule_db,
)

router = APIRouter(tags=["rules"])

Severity = Literal["low", "medium", "high", "critical"]


class RuleCreateRequest(BaseModel):
    camera_id: str = Field(..., min_length=1, max_length=120)
    site_name: str = Field(default="Main Facility", max_length=120)
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    rule_type: str = Field(..., min_length=1, max_length=64)
    plugin_id: Optional[str] = None
    geometry: Dict[str, Any] = Field(default_factory=dict)
    classes: List[str] = Field(default_factory=lambda: ["person"])
    min_duration_seconds: float = Field(default=1.0, ge=0.0, le=300.0)
    confidence_threshold: float = Field(default=0.45, ge=0.05, le=0.99)
    cooldown_seconds: float = Field(default=10.0, ge=0.0, le=600.0)
    schedule: Dict[str, Any] = Field(default_factory=lambda: {"mode": "always"})
    severity: Severity = "high"
    recipients: List[str] = Field(default_factory=list)
    escalation_policy: Dict[str, Any] = Field(default_factory=dict)
    calibration: Optional[Dict[str, Any]] = None
    enabled: bool = True

    @model_validator(mode="after")
    def _validate_geometry(self) -> "RuleCreateRequest":
        zone_types = {"restricted_zone", "unauthorized_zone", "blocked_exit"}
        if self.rule_type in zone_types:
            pts = self.geometry.get("points") or self.geometry.get("polygon") or []
            if len(pts) < 3:
                raise ValueError(f"{self.rule_type} requires geometry.points with at least 3 vertices.")
        if self.rule_type == "line_crossing":
            line = self.geometry.get("line") or []
            if len(line) < 2:
                raise ValueError("line_crossing requires geometry.line with 2 endpoints.")
        return self


class RuleUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = None
    geometry: Optional[Dict[str, Any]] = None
    classes: Optional[List[str]] = None
    min_duration_seconds: Optional[float] = Field(default=None, ge=0.0, le=300.0)
    confidence_threshold: Optional[float] = Field(default=None, ge=0.05, le=0.99)
    cooldown_seconds: Optional[float] = Field(default=None, ge=0.0, le=600.0)
    schedule: Optional[Dict[str, Any]] = None
    severity: Optional[Severity] = None
    recipients: Optional[List[str]] = None
    escalation_policy: Optional[Dict[str, Any]] = None
    calibration: Optional[Dict[str, Any]] = None
    enabled: Optional[bool] = None


class RuleTestRequest(BaseModel):
    detections: List[DetectionObject] = Field(default_factory=list)
    frame_width: int = Field(default=640, ge=64, le=3840)
    frame_height: int = Field(default=480, ge=64, le=2160)
    simulated_duration_seconds: float = Field(default=0.0, ge=0.0, le=300.0)
    simulated_iso_time: Optional[str] = None


@router.get("/rules")
def list_rules(
    camera_id: Optional[str] = Query(default=None),
    ctx: AuthContext = Depends(get_auth_context),
):
    return {"rules": list_rules_db(camera_id=camera_id, organization_id=ctx.organization_id)}


@router.post("/rules", status_code=201)
def create_rule(
    payload: RuleCreateRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager")),
):
    plugin_id = payload.plugin_id or RULE_TYPE_TO_PLUGIN.get(payload.rule_type)
    if not plugin_id:
        raise HTTPException(status_code=400, detail=f"Unsupported rule_type '{payload.rule_type}'.")

    # Prevent cross-tenant camera binding while preserving synthetic camera_id support in tests
    if get_camera_db(payload.camera_id) and not get_camera_db(payload.camera_id, organization_id=ctx.organization_id):
        raise HTTPException(status_code=404, detail="Camera not found.")

    rule = create_rule_db(
        camera_id=payload.camera_id,
        site_name=payload.site_name,
        name=payload.name,
        description=payload.description,
        rule_type=payload.rule_type,
        plugin_id=plugin_id,
        geometry=payload.geometry,
        classes=payload.classes,
        min_duration_seconds=payload.min_duration_seconds,
        confidence_threshold=payload.confidence_threshold,
        cooldown_seconds=payload.cooldown_seconds,
        schedule=payload.schedule,
        severity=payload.severity,
        recipients=payload.recipients,
        escalation_policy=payload.escalation_policy,
        calibration=payload.calibration,
        enabled=payload.enabled,
        actor=ctx.email,
        organization_id=ctx.organization_id,
    )
    return {"rule": rule}


@router.get("/rules/{rule_id}")
def get_rule(rule_id: str, ctx: AuthContext = Depends(get_auth_context)):
    rule = get_rule_db(rule_id, organization_id=ctx.organization_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found.")
    return {"rule": rule}


@router.patch("/rules/{rule_id}")
def update_rule(
    rule_id: str,
    payload: RuleUpdateRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager")),
):
    fields = payload.model_dump(exclude_unset=True)
    updated = update_rule_db(
        rule_id,
        actor=ctx.email,
        action="updated",
        organization_id=ctx.organization_id,
        **fields,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Rule not found.")
    return {"rule": updated}


@router.post("/rules/{rule_id}/toggle")
def toggle_rule(
    rule_id: str,
    enabled: bool,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator")),
):
    updated = update_rule_db(
        rule_id,
        actor=ctx.email,
        action="toggled",
        organization_id=ctx.organization_id,
        enabled=enabled,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Rule not found.")
    return {"rule": updated}


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: str,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager")),
):
    if not delete_rule_db(rule_id, actor=ctx.email, organization_id=ctx.organization_id):
        raise HTTPException(status_code=404, detail="Rule not found.")
    return {"deleted": True, "rule_id": rule_id}


@router.get("/rules/{rule_id}/history")
def get_rule_history(rule_id: str, ctx: AuthContext = Depends(get_auth_context)):
    if not get_rule_db(rule_id, organization_id=ctx.organization_id):
        raise HTTPException(status_code=404, detail="Rule not found.")
    return {"rule_id": rule_id, "history": get_rule_history_db(rule_id, organization_id=ctx.organization_id)}


@router.post("/rules/{rule_id}/test")
def test_rule(
    rule_id: str,
    payload: RuleTestRequest,
    ctx: AuthContext = Depends(require_roles("org_owner", "org_admin", "safety_manager", "security_operator", "analyst")),
):
    rule = get_rule_db(rule_id, organization_id=ctx.organization_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found.")
    sim_dt = None
    if payload.simulated_iso_time:
        try:
            sim_dt = datetime.datetime.fromisoformat(payload.simulated_iso_time)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid simulated_iso_time format.") from exc
    return rule_evaluator.test_rule(
        rule,
        payload.detections,
        frame_width=payload.frame_width,
        frame_height=payload.frame_height,
        simulated_duration_seconds=payload.simulated_duration_seconds,
        simulated_dt=sim_dt,
    )

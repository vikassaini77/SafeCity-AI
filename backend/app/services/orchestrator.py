"""Deterministic agent services, tenant-scoped controlled tool calling, and workflow orchestration."""

from __future__ import annotations

import datetime
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Set, Type

from pydantic import BaseModel, Field

from app.config.settings import get_settings
from app.inference.plugins import detection_registry
from app.services.camera_manager import camera_manager
from app.services.incident_queue import incident_queue
from app.services.notifications import notification_dispatcher
from app.services.providers.router import get_provider_router
from app.services.retriever import retrieve_similar_incidents
from app.utils.auth import AuthContext
from app.utils.database import (
    create_notification_log_db,
    export_verified_feedback_dataset_db,
    get_ai_usage_summary_db,
    get_analytics_summary_db,
    get_incident_detail_db,
    list_cameras_db,
    list_edge_gateways_db,
    list_incidents_db,
    list_notification_logs_db,
    list_rules_db,
)

FORBIDDEN_EMERGENCY_TARGETS = (
    "911",
    "112",
    "999",
    "100",
    "101",
    "102",
    "police",
    "fire_department",
    "ambulance",
    "ems",
    "dispatch_emergency",
    "emergency_services",
)


class ToolPermissionError(PermissionError):
    """Raised when a role lacks permission or attempts a forbidden autonomous action."""


class VisionCatalogInput(BaseModel):
    camera_id: Optional[str] = Field(default=None, description="Optional camera ID filter")


class IncidentInvestigateInput(BaseModel):
    incident_id: int = Field(..., ge=1, description="Incident ID within caller tenant")
    related_query: Optional[str] = Field(
        default=None,
        max_length=300,
        description="Optional natural-language query for related historical context",
    )
    top_k: int = Field(default=5, ge=1, le=20)


class SafetyPolicyEvalInput(BaseModel):
    site_name: Optional[str] = Field(default=None, description="Optional facility/site filter")
    camera_id: Optional[str] = Field(default=None, description="Optional camera filter")


class ReportingSummaryInput(BaseModel):
    days: int = Field(default=7, ge=1, le=365)


class NotificationCheckInput(BaseModel):
    action: str = Field(default="inspect", pattern="^(inspect|dispatch_test)$")
    channel: Optional[str] = Field(default=None, max_length=64)
    recipient: Optional[str] = Field(default=None, max_length=200)
    message: Optional[str] = Field(default=None, max_length=500)
    human_authorized: bool = Field(
        default=False,
        description="Must be explicitly true before dispatching any outbound alert",
    )


class CameraHealthInput(BaseModel):
    site_name: Optional[str] = Field(default=None, description="Optional site filter")


class OperationalAnalyticsInput(BaseModel):
    days: int = Field(default=30, ge=1, le=365)


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    service_domain: str
    description: str
    input_model: Type[BaseModel]
    allowed_roles: Set[str]
    deterministic: bool
    reversible: bool
    handler: Callable[[BaseModel, AuthContext], Dict[str, Any]]


def _contains_forbidden_emergency_target(*values: Optional[str]) -> Optional[str]:
    joined = " ".join(v.lower() for v in values if v)
    for token in FORBIDDEN_EMERGENCY_TARGETS:
        if token in joined:
            return token
    return None


def _handle_vision_intelligence(args: VisionCatalogInput, ctx: AuthContext) -> Dict[str, Any]:
    plugins = detection_registry.catalog()
    cameras = list_cameras_db(organization_id=ctx.organization_id)
    if args.camera_id:
        cameras = [c for c in cameras if c.get("id") == args.camera_id]
    by_availability: Dict[str, int] = {}
    for p in plugins:
        status = str(p.get("availability", "unknown"))
        by_availability[status] = by_availability.get(status, 0) + 1
    return {
        "organization_id": ctx.organization_id,
        "plugin_count": len(plugins),
        "availability_breakdown": by_availability,
        "cameras_matched": len(cameras),
        "camera_inference_configs": [
            {
                "camera_id": c["id"],
                "name": c.get("name"),
                "site_name": c.get("site_name"),
                "inference_config": c.get("inference_config", {}),
            }
            for c in cameras
        ],
    }


def _handle_incident_investigation(args: IncidentInvestigateInput, ctx: AuthContext) -> Dict[str, Any]:
    detail = get_incident_detail_db(args.incident_id, organization_id=ctx.organization_id)
    if not detail:
        raise ValueError(f"Incident {args.incident_id} not found for organization {ctx.organization_id}.")
    query_text = args.related_query or f"{detail.get('type', '')} {detail.get('site_name', '')}".strip()
    similar = retrieve_similar_incidents(
        query=query_text,
        top_k=args.top_k,
        organization_id=ctx.organization_id,
        site_name=detail.get("site_name"),
    )
    return {
        "organization_id": ctx.organization_id,
        "incident": detail,
        "related_evidence": similar,
        "related_count": len(similar),
        "ai_provider_status": get_provider_router().circuit_status(),
    }


def _handle_safety_policy_eval(args: SafetyPolicyEvalInput, ctx: AuthContext) -> Dict[str, Any]:
    cameras = list_cameras_db(organization_id=ctx.organization_id)
    if args.site_name:
        cameras = [c for c in cameras if c.get("site_name") == args.site_name]
    if args.camera_id:
        cameras = [c for c in cameras if c.get("id") == args.camera_id]

    rules = list_rules_db(camera_id=args.camera_id, organization_id=ctx.organization_id)
    if args.site_name:
        rules = [r for r in rules if r.get("site_name") == args.site_name]

    enabled_rules = [r for r in rules if r.get("enabled")]
    covered_cameras = {r.get("camera_id") for r in enabled_rules}
    uncovered = [c["id"] for c in cameras if c["id"] not in covered_cameras]
    rule_types = sorted({str(r.get("rule_type")) for r in enabled_rules if r.get("rule_type")})

    return {
        "organization_id": ctx.organization_id,
        "cameras_evaluated": len(cameras),
        "total_rules": len(rules),
        "enabled_rules": len(enabled_rules),
        "active_rule_types": rule_types,
        "cameras_without_active_rules": uncovered,
        "compliance_score_pct": round((len(covered_cameras) / len(cameras) * 100.0), 1) if cameras else 100.0,
    }


def _handle_reporting(args: ReportingSummaryInput, ctx: AuthContext) -> Dict[str, Any]:
    summary = get_analytics_summary_db(organization_id=ctx.organization_id, days=args.days)
    feedback = export_verified_feedback_dataset_db(organization_id=ctx.organization_id, limit=500)
    return {
        "organization_id": ctx.organization_id,
        "window_days": args.days,
        "analytics": summary,
        "verified_feedback_records": len(feedback),
        "export_endpoints": {
            "csv": "/api/incidents/export/csv",
            "pdf_per_incident": "/api/incidents/{incident_id}/export/pdf",
        },
    }


def _handle_notifications(args: NotificationCheckInput, ctx: AuthContext) -> Dict[str, Any]:
    blocked = _contains_forbidden_emergency_target(args.channel, args.recipient, args.message)
    if blocked:
        raise ToolPermissionError(
            f"Safety guardrail blocked autonomous emergency or restricted target '{blocked}'."
        )

    logs = list_notification_logs_db(limit=25, organization_id=ctx.organization_id)
    if args.action == "inspect":
        return {
            "organization_id": ctx.organization_id,
            "recent_notifications": len(logs),
            "supported_channels": sorted(notification_dispatcher.SUPPORTED_CHANNELS),
            "severity_routes": notification_dispatcher.policy.routes_by_severity,
            "items": logs[:10],
        }

    if not args.human_authorized:
        raise ToolPermissionError(
            "Outbound notification dispatch requires explicit human_authorized=true."
        )

    channel = (args.channel or "webhook").strip()
    recipient = (args.recipient or "safety-team@safecity.local").strip()
    message = (args.message or "Operator-authorized SafeCity AI notification check.").strip()
    create_notification_log_db(
        event_id=None,
        channel=channel,
        recipient=recipient,
        severity="medium",
        status="queued_by_human_operator",
        organization_id=ctx.organization_id,
    )
    return {
        "organization_id": ctx.organization_id,
        "dispatched": True,
        "channel": channel,
        "recipient": recipient,
        "human_authorized_by": ctx.email,
    }


def _handle_camera_health(args: CameraHealthInput, ctx: AuthContext) -> Dict[str, Any]:
    cameras = list_cameras_db(organization_id=ctx.organization_id)
    if args.site_name:
        cameras = [c for c in cameras if c.get("site_name") == args.site_name]
    live_map = {
        item["camera_id"]: item
        for item in camera_manager.get_health_summary(organization_id=ctx.organization_id)
    }
    gateways = list_edge_gateways_db(organization_id=ctx.organization_id)

    unhealthy: List[Dict[str, Any]] = []
    online = 0
    maintenance = 0
    for cam in cameras:
        runtime = live_map.get(cam["id"], {})
        status = runtime.get("status") or cam.get("status", "registered")
        if cam.get("maintenance_mode"):
            maintenance += 1
        if status == "online":
            online += 1
        elif not cam.get("maintenance_mode"):
            unhealthy.append(
                {
                    "camera_id": cam["id"],
                    "name": cam.get("name"),
                    "site_name": cam.get("site_name"),
                    "status": status,
                    "last_error": cam.get("last_error"),
                }
            )

    return {
        "organization_id": ctx.organization_id,
        "total_cameras": len(cameras),
        "online_cameras": online,
        "maintenance_cameras": maintenance,
        "attention_needed": unhealthy,
        "edge_gateways_registered": len(gateways),
    }


def _handle_operational_analytics(args: OperationalAnalyticsInput, ctx: AuthContext) -> Dict[str, Any]:
    summary = get_analytics_summary_db(organization_id=ctx.organization_id, days=args.days)
    ai_usage = get_ai_usage_summary_db(organization_id=ctx.organization_id, days=args.days)
    recent_incidents = list_incidents_db(limit=20, organization_id=ctx.organization_id)
    return {
        "organization_id": ctx.organization_id,
        "window_days": args.days,
        "safety_kpis": summary,
        "ai_inference_usage": ai_usage,
        "recent_incidents_sampled": len(recent_incidents),
    }


class WorkflowOrchestrator:
    """Controlled deterministic tool router and multi-step triage orchestrator."""

    def __init__(self) -> None:
        operator_plus = {"org_owner", "org_admin", "safety_manager", "security_operator"}
        analyst_plus = operator_plus | {"analyst"}
        all_readers = analyst_plus | {"viewer"}

        tools = [
            ToolDefinition(
                name="vision_intelligence.catalog",
                service_domain="vision_intelligence",
                description="Inspect modular CV detection plugin availability and per-camera configs.",
                input_model=VisionCatalogInput,
                allowed_roles=all_readers,
                deterministic=True,
                reversible=True,
                handler=_handle_vision_intelligence,
            ),
            ToolDefinition(
                name="incident_investigation.inspect",
                service_domain="incident_investigation",
                description="Retrieve tenant-scoped incident record and hybrid historical evidence.",
                input_model=IncidentInvestigateInput,
                allowed_roles=analyst_plus,
                deterministic=True,
                reversible=True,
                handler=_handle_incident_investigation,
            ),
            ToolDefinition(
                name="safety_policy.evaluate",
                service_domain="safety_policy_evaluation",
                description="Audit safety rule coverage across facility cameras and sites.",
                input_model=SafetyPolicyEvalInput,
                allowed_roles=analyst_plus,
                deterministic=True,
                reversible=True,
                handler=_handle_safety_policy_eval,
            ),
            ToolDefinition(
                name="reporting.summary",
                service_domain="reporting",
                description="Compile operational KPIs, verified feedback counts, and export paths.",
                input_model=ReportingSummaryInput,
                allowed_roles=all_readers,
                deterministic=True,
                reversible=True,
                handler=_handle_reporting,
            ),
            ToolDefinition(
                name="notifications.manage",
                service_domain="notifications",
                description="Inspect alert logs or log a human-authorized test notification (never autonomous EMS).",
                input_model=NotificationCheckInput,
                allowed_roles=operator_plus,
                deterministic=True,
                reversible=False,
                handler=_handle_notifications,
            ),
            ToolDefinition(
                name="camera_health.diagnostics",
                service_domain="camera_health",
                description="Check multi-camera FPS/uptime status, offline alerts, and edge gateways.",
                input_model=CameraHealthInput,
                allowed_roles=all_readers,
                deterministic=True,
                reversible=True,
                handler=_handle_camera_health,
            ),
            ToolDefinition(
                name="operational_analytics.kpis",
                service_domain="operational_analytics",
                description="Compute multi-site safety metrics and AI token/cost telemetry.",
                input_model=OperationalAnalyticsInput,
                allowed_roles=analyst_plus,
                deterministic=True,
                reversible=True,
                handler=_handle_operational_analytics,
            ),
        ]
        self._tools: Dict[str, ToolDefinition] = {t.name: t for t in tools}

    def list_tools(self, ctx: AuthContext) -> List[Dict[str, Any]]:
        visible: List[Dict[str, Any]] = []
        for tool in self._tools.values():
            permitted = ctx.is_platform_admin or ctx.role in tool.allowed_roles
            visible.append(
                {
                    "name": tool.name,
                    "service_domain": tool.service_domain,
                    "description": tool.description,
                    "deterministic": tool.deterministic,
                    "reversible": tool.reversible,
                    "permitted": permitted,
                    "allowed_roles": sorted(tool.allowed_roles),
                    "input_schema": tool.input_model.model_json_schema(),
                }
            )
        return visible

    def execute_tool(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        ctx: AuthContext,
    ) -> Dict[str, Any]:
        tool = self._tools.get(tool_name)
        if not tool:
            raise KeyError(f"Unknown orchestrator tool '{tool_name}'.")

        if not ctx.is_platform_admin and ctx.role not in tool.allowed_roles:
            raise ToolPermissionError(
                f"Role '{ctx.role}' is not authorized to invoke '{tool_name}'."
            )

        validated = tool.input_model.model_validate(arguments or {})
        started = time.perf_counter()
        result = tool.handler(validated, ctx)
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return {
            "trace_id": f"tr_{uuid.uuid4().hex[:12]}",
            "tool": tool.name,
            "service_domain": tool.service_domain,
            "organization_id": ctx.organization_id,
            "actor": ctx.email,
            "deterministic": tool.deterministic,
            "reversible": tool.reversible,
            "duration_ms": duration_ms,
            "executed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "output": result,
        }

    def run_triage_workflow(
        self,
        incident_id: int,
        ctx: AuthContext,
        related_query: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Run a deterministic 4-stage incident triage workflow without blocking CV streams."""
        workflow_id = f"wf_{uuid.uuid4().hex[:12]}"
        steps: List[Dict[str, Any]] = []

        inv = self.execute_tool(
            "incident_investigation.inspect",
            {"incident_id": incident_id, "related_query": related_query, "top_k": 5},
            ctx,
        )
        steps.append({"stage": "1_incident_investigation", **inv})

        incident = inv["output"]["incident"]
        cam_id = incident.get("camera_id")
        site_name = incident.get("site_name")

        cam_health = self.execute_tool(
            "camera_health.diagnostics",
            {"site_name": site_name},
            ctx,
        )
        steps.append({"stage": "2_camera_health", **cam_health})

        policy = self.execute_tool(
            "safety_policy.evaluate",
            {"camera_id": cam_id, "site_name": site_name},
            ctx,
        )
        steps.append({"stage": "3_safety_policy_evaluation", **policy})

        notif = self.execute_tool(
            "notifications.manage",
            {"action": "inspect"},
            ctx,
        )
        steps.append({"stage": "4_notification_readiness", **notif})

        settings = get_settings()
        return {
            "workflow_id": workflow_id,
            "workflow_type": "deterministic_incident_triage",
            "organization_id": ctx.organization_id,
            "incident_id": incident_id,
            "human_review_required": True,
            "autonomous_emergency_dispatch": False,
            "queue_stats": incident_queue.stats(),
            "ai_provider_configured": bool(settings.nvidia_api_key),
            "steps": steps,
        }


workflow_orchestrator = WorkflowOrchestrator()

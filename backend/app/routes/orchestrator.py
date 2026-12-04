"""API routes for controlled tool calling and deterministic safety workflow orchestration."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError

from app.services.orchestrator import ToolPermissionError, workflow_orchestrator
from app.utils.auth import AuthContext, get_auth_context, require_roles

router = APIRouter(prefix="/orchestrator", tags=["orchestrator"])


class ToolExecuteRequest(BaseModel):
    tool_name: str = Field(..., min_length=2, max_length=120)
    arguments: Dict[str, Any] = Field(default_factory=dict)


class TriageWorkflowRequest(BaseModel):
    incident_id: int = Field(..., ge=1)
    related_query: Optional[str] = Field(default=None, max_length=300)


@router.get("/tools")
def list_orchestrator_tools(ctx: AuthContext = Depends(get_auth_context)):
    """Return tool schemas and caller RBAC visibility scoped to active tenant."""
    return {
        "organization_id": ctx.organization_id,
        "role": ctx.role,
        "tools": workflow_orchestrator.list_tools(ctx),
    }


@router.post("/execute")
def execute_orchestrator_tool(
    payload: ToolExecuteRequest,
    ctx: AuthContext = Depends(get_auth_context),
):
    """Execute a validated deterministic or AI-assisted tool within the caller's tenant boundary."""
    try:
        return workflow_orchestrator.execute_tool(payload.tool_name, payload.arguments, ctx)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ToolPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/workflows/triage")
def run_incident_triage_workflow(
    payload: TriageWorkflowRequest,
    ctx: AuthContext = Depends(
        require_roles("org_owner", "org_admin", "safety_manager", "security_operator", "analyst")
    ),
):
    """Run deterministic multi-stage safety incident triage workflow."""
    try:
        return workflow_orchestrator.run_triage_workflow(
            incident_id=payload.incident_id,
            ctx=ctx,
            related_query=payload.related_query,
        )
    except ToolPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

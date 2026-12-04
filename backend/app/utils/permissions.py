"""Centralized zero-trust Role-Based Access Control (RBAC) permission matrix."""

from __future__ import annotations

from typing import Dict, Set

from fastapi import Depends, HTTPException, status

from app.utils.auth import AuthContext, get_auth_context, normalize_role

RESOURCE_DOMAINS = (
    "cameras",
    "incidents",
    "video_playback",
    "evidence_downloads",
    "ai_conversations",
    "reports",
    "billing",
    "team_management",
    "edge_gateways",
    "system_settings",
    "api_keys",
    "audit_logs",
    "admin_endpoints",
)

# Role -> {resource: allowed_actions}
# Special action "*" means full read+write+admin within scope.
PERMISSION_MATRIX: Dict[str, Dict[str, Set[str]]] = {
    "platform_super_admin": {domain: {"read", "write", "admin"} for domain in RESOURCE_DOMAINS},
    "org_owner": {
        "cameras": {"read", "write", "admin"},
        "incidents": {"read", "write", "admin"},
        "video_playback": {"read"},
        "evidence_downloads": {"read"},
        "ai_conversations": {"read", "write"},
        "reports": {"read", "write"},
        "billing": {"read", "write", "admin"},
        "team_management": {"read", "write", "admin"},
        "edge_gateways": {"read", "write", "admin"},
        "system_settings": {"read", "write", "admin"},
        "api_keys": {"read", "write", "admin"},
        "audit_logs": {"read"},
        "admin_endpoints": set(),
    },
    "org_admin": {
        "cameras": {"read", "write", "admin"},
        "incidents": {"read", "write", "admin"},
        "video_playback": {"read"},
        "evidence_downloads": {"read"},
        "ai_conversations": {"read", "write"},
        "reports": {"read", "write"},
        "billing": {"read", "write"},
        "team_management": {"read", "write"},
        "edge_gateways": {"read", "write"},
        "system_settings": {"read", "write"},
        "api_keys": {"read", "write"},
        "audit_logs": {"read"},
        "admin_endpoints": set(),
    },
    "safety_manager": {
        "cameras": {"read", "write"},
        "incidents": {"read", "write"},
        "video_playback": {"read"},
        "evidence_downloads": {"read"},
        "ai_conversations": {"read", "write"},
        "reports": {"read", "write"},
        "billing": set(),
        "team_management": {"read"},
        "edge_gateways": {"read"},
        "system_settings": {"read"},
        "api_keys": set(),
        "audit_logs": {"read"},
        "admin_endpoints": set(),
    },
    "security_operator": {
        "cameras": {"read"},
        "incidents": {"read", "write"},
        "video_playback": {"read"},
        "evidence_downloads": {"read"},
        "ai_conversations": {"read", "write"},
        "reports": {"read"},
        "billing": set(),
        "team_management": set(),
        "edge_gateways": {"read"},
        "system_settings": set(),
        "api_keys": set(),
        "audit_logs": set(),
        "admin_endpoints": set(),
    },
    "analyst": {
        "cameras": {"read"},
        "incidents": {"read"},
        "video_playback": {"read"},
        "evidence_downloads": {"read"},
        "ai_conversations": {"read", "write"},
        "reports": {"read"},
        "billing": set(),
        "team_management": set(),
        "edge_gateways": {"read"},
        "system_settings": set(),
        "api_keys": set(),
        "audit_logs": {"read"},
        "admin_endpoints": set(),
    },
    "viewer": {
        "cameras": {"read"},
        "incidents": {"read"},
        "video_playback": {"read"},
        "evidence_downloads": set(),
        "ai_conversations": {"read"},
        "reports": {"read"},
        "billing": set(),
        "team_management": set(),
        "edge_gateways": set(),
        "system_settings": set(),
        "api_keys": set(),
        "audit_logs": set(),
        "admin_endpoints": set(),
    },
}


def has_permission(role: str, resource: str, action: str = "read", is_platform_admin: bool = False) -> bool:
    if is_platform_admin:
        return True
    norm = normalize_role(role)
    role_perms = PERMISSION_MATRIX.get(norm, {})
    return action in role_perms.get(resource, set())


def require_permission(resource: str, action: str = "read"):
    """FastAPI dependency enforcing centralized RBAC permission checks."""

    def _checker(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
        if has_permission(ctx.role, resource, action=action, is_platform_admin=ctx.is_platform_admin):
            return ctx
        try:
            from app.utils.database import record_security_event_db

            record_security_event_db(
                organization_id=ctx.organization_id or "org-none",
                event_type="rbac_denied",
                severity="medium",
                actor_email=ctx.email,
                resource=f"{resource}:{action}",
                blocked=True,
                details={"role": ctx.role},
            )
        except Exception:
            pass
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{ctx.role}' is not permitted to perform '{action}' on '{resource}'.",
        )

    return _checker


def export_permission_matrix() -> Dict[str, Dict[str, list]]:
    """Return JSON-serializable permission matrix for audits and admin dashboards."""
    return {
        role: {res: sorted(actions) for res, actions in perms.items()}
        for role, perms in PERMISSION_MATRIX.items()
    }

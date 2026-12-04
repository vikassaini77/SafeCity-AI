"""Phase 7 tests: deterministic workflow orchestrator, Platform Super Admin API, and Alembic migrations."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from app import main as app_main
from app.routes.admin import router as admin_router
from app.routes.auth import router as auth_router
from app.routes.orchestrator import router as orchestrator_router
from app.utils import database


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(auth_router, prefix="/api/auth")
    app.include_router(orchestrator_router, prefix="/api")
    app.include_router(admin_router, prefix="/api")
    return TestClient(app)


def test_main_app_mounts_orchestrator_and_admin_routes():
    paths = {route.path for route in app_main.app.routes}
    assert "/api/orchestrator/tools" in paths
    assert "/api/orchestrator/execute" in paths
    assert "/api/orchestrator/workflows/triage" in paths
    assert "/api/admin/overview" in paths
    assert "/api/admin/organizations" in paths
    assert "/api/admin/gateways" in paths
    assert "/api/admin/models" in paths


def _register_and_login(client, email: str, org_name: str):
    res = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "name": "Test Owner",
            "password": "StrongPassword123!",
            "organization_name": org_name,
        },
    )
    assert res.status_code == 200, res.text
    reg_body = res.json()
    ver = client.post("/api/auth/verify-email", json={"token": reg_body["dev_verification_token"]})
    assert ver.status_code == 200, ver.text

    login = client.post("/api/auth/login", json={"email": email, "password": "StrongPassword123!"})
    assert login.status_code == 200, login.text
    body = login.json()
    return body["access_token"], reg_body["organization_id"], body["user"]["id"]


def test_orchestrator_tools_guardrails_and_triage(client):
    token_a, org_a, _ = _register_and_login(client, "orch-a@example.com", "Orch Plant A")
    token_b, _org_b, _ = _register_and_login(client, "orch-b@example.com", "Orch Plant B")

    headers_a = {"Authorization": f"Bearer {token_a}", "X-Organization-Id": org_a}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # 1. Catalog lists all 7 domain services with JSON schemas
    tools_res = client.get("/api/orchestrator/tools", headers=headers_a)
    assert tools_res.status_code == 200
    tools = {t["name"]: t for t in tools_res.json()["tools"]}
    assert {
        "vision_intelligence.catalog",
        "incident_investigation.inspect",
        "safety_policy.evaluate",
        "reporting.summary",
        "notifications.manage",
        "camera_health.diagnostics",
        "operational_analytics.kpis",
    }.issubset(tools.keys())
    assert "input_schema" in tools["notifications.manage"]

    # 2. Emergency services target blocked deterministically
    ems_res = client.post(
        "/api/orchestrator/execute",
        headers=headers_a,
        json={
            "tool_name": "notifications.manage",
            "arguments": {
                "action": "dispatch_test",
                "channel": "sms",
                "recipient": "911",
                "human_authorized": True,
            },
        },
    )
    assert ems_res.status_code == 403

    # 3. Irreversible notification dispatch requires human_authorized=True
    unauth_res = client.post(
        "/api/orchestrator/execute",
        headers=headers_a,
        json={
            "tool_name": "notifications.manage",
            "arguments": {
                "action": "dispatch_test",
                "channel": "slack",
                "recipient": "#safety-ops",
                "human_authorized": False,
            },
        },
    )
    assert unauth_res.status_code == 403

    ok_notif = client.post(
        "/api/orchestrator/execute",
        headers=headers_a,
        json={
            "tool_name": "notifications.manage",
            "arguments": {
                "action": "dispatch_test",
                "channel": "slack",
                "recipient": "#safety-ops",
                "message": "Shift lead alert verified",
                "human_authorized": True,
            },
        },
    )
    assert ok_notif.status_code == 200
    assert ok_notif.json()["output"]["dispatched"] is True

    # 4. Create incident in Org A and run triage workflow (and deny Org B cross-tenant access)
    inc_id = database.add_event_to_db(
        event_type="NO_HELMET",
        path="/events/org-a/helmet.jpg",
        track_ids=[11],
        camera_id="cam-a1",
        site_name="Dock A",
        severity="high",
        organization_id=org_a,
    )
    triage_a = client.post(
        "/api/orchestrator/workflows/triage",
        headers=headers_a,
        json={"incident_id": inc_id},
    )
    assert triage_a.status_code == 200, triage_a.text
    triage_body = triage_a.json()
    assert triage_body["human_review_required"] is True
    assert triage_body["autonomous_emergency_dispatch"] is False
    assert len(triage_body["steps"]) == 4

    triage_b = client.post(
        "/api/orchestrator/workflows/triage",
        headers=headers_b,
        json={"incident_id": inc_id},
    )
    assert triage_b.status_code == 404


def test_platform_super_admin_rbac_and_org_management(client):
    token_owner, org_a, owner_id = _register_and_login(client, "nonadmin@example.com", "Customer One")
    headers_owner = {"Authorization": f"Bearer {token_owner}"}

    # Regular org_owner is strictly blocked (403)
    assert client.get("/api/admin/overview", headers=headers_owner).status_code == 403
    assert client.get("/api/admin/organizations", headers=headers_owner).status_code == 403

    # Promote user to platform_super_admin in DB and verify access
    db = database.SessionLocal()
    try:
        user = db.query(database.UserDB).filter(database.UserDB.id == owner_id).first()
        user.is_platform_admin = True
        db.commit()
    finally:
        db.close()

    ov = client.get("/api/admin/overview", headers=headers_owner)
    assert ov.status_code == 200, ov.text
    assert ov.json()["overview"]["organizations_total"] >= 1

    orgs_res = client.get("/api/admin/organizations", headers=headers_owner)
    assert orgs_res.status_code == 200
    assert any(o["id"] == org_a for o in orgs_res.json()["organizations"])

    patch_res = client.patch(
        f"/api/admin/organizations/{org_a}/subscription",
        headers=headers_owner,
        json={"plan_tier": "enterprise", "status": "active"},
    )
    assert patch_res.status_code == 200, patch_res.text
    assert patch_res.json()["organization"]["plan_tier"] == "enterprise"
    assert patch_res.json()["organization"]["camera_quota"] == 250

    gw_res = client.get("/api/admin/gateways", headers=headers_owner)
    assert gw_res.status_code == 200

    mod_res = client.get("/api/admin/models", headers=headers_owner)
    assert mod_res.status_code == 200
    assert mod_res.json()["plugins_total"] >= 24


def test_alembic_baseline_migration_upgrade(tmp_path: Path):
    db_file = tmp_path / "alembic_smoke.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    backend_root = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "head")

    engine = create_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()

    expected_tables = {
        "alembic_version",
        "organizations",
        "sites",
        "users",
        "org_memberships",
        "cameras",
        "safety_rules",
        "events",
        "incident_intelligence",
        "edge_gateways",
        "billing_events",
        "endee_vectors",
        "ai_usage_logs",
    }
    assert expected_tables.issubset(tables)

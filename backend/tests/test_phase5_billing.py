"""Phase 5 tests: Commercialization, subscription quotas, sandbox checkout RBAC, HMAC webhooks, and idempotency."""

from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes.billing import compute_webhook_signature, router as billing_router
from app.routes.cameras import router as cameras_router
from app.utils import database
from app.utils.auth import AuthContext, get_auth_context


def _build_billing_app(role_ref: dict, org_ref: dict) -> FastAPI:
    app = FastAPI()
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        user_id=1,
        email="owner@plant.io",
        name="Owner",
        organization_id=org_ref["id"],
        role=role_ref["role"],
    )
    app.include_router(billing_router, prefix="/api")
    app.include_router(cameras_router, prefix="/api")
    return app


def test_sandbox_checkout_rbac_webhook_signature_idempotency_and_quota_upgrade(monkeypatch):
    monkeypatch.setenv("BILLING_WEBHOOK_SECRET", "test-wh-secret-123")
    db = database.SessionLocal()
    try:
        db.add(
            database.OrganizationDB(
                id="org-default",
                name="Default Plant",
                slug="default-plant",
                industry="manufacturing",
                plan_tier="starter",
                camera_quota=4,
                retention_days=7,
                status="active",
                created_at="2026-12-04T00:00:00Z",
            )
        )
        db.commit()
    finally:
        db.close()

    role_ref = {"role": "viewer"}
    org_ref = {"id": "org-default"}
    client = TestClient(_build_billing_app(role_ref, org_ref))

    # 1. Viewer can inspect plans, but is blocked (403) from sandbox checkout
    plans = client.get("/api/billing/plans")
    assert plans.status_code == 200
    assert plans.json()["sandbox_mode"] is True
    assert plans.json()["entitlements"]["camera_quota"] == 4

    denied = client.post("/api/billing/sandbox-checkout", json={"plan_tier": "growth"})
    assert denied.status_code == 403

    # 2. Invalid or missing webhook HMAC signature is rejected (401)
    bad_wh = client.post(
        "/api/billing/webhook",
        content=b'{"event_id":"evt_1","organization_id":"org-default","plan_tier":"growth"}',
        headers={"X-SafeCity-Signature": "sha256=invalid"},
    )
    assert bad_wh.status_code == 401

    # 3. Signed webhook upgrades quota from 4 -> 24 and replays idempotently
    payload_bytes = json.dumps(
        {
            "event_id": "evt_stripe_sandbox_001",
            "provider": "stripe_sandbox",
            "event_type": "checkout.session.completed",
            "organization_id": "org-default",
            "plan_tier": "growth",
        }
    ).encode("utf-8")
    sig = compute_webhook_signature(payload_bytes, secret="test-wh-secret-123")

    first = client.post(
        "/api/billing/webhook",
        content=payload_bytes,
        headers={"X-SafeCity-Signature": sig, "Content-Type": "application/json"},
    )
    assert first.status_code == 200
    assert first.json()["duplicate"] is False
    assert first.json()["organization"]["camera_quota"] == 24

    # Replay same event_id -> duplicate=True, no extra billing record created
    replay = client.post(
        "/api/billing/webhook",
        content=payload_bytes,
        headers={"X-SafeCity-Signature": sig, "Content-Type": "application/json"},
    )
    assert replay.status_code == 200
    assert replay.json()["duplicate"] is True
    assert len(client.get("/api/billing/history").json()["events"]) == 1

    # 4. Org Owner can trigger sandbox upgrade to Enterprise -> 5th+ camera allowed
    role_ref["role"] = "org_owner"
    chk = client.post(
        "/api/billing/sandbox-checkout",
        json={"plan_tier": "enterprise", "provider": "razorpay_sandbox"},
    )
    assert chk.status_code == 200
    assert chk.json()["organization"]["camera_quota"] == 250

    for idx in range(5):
        cam = client.post(
            "/api/cameras",
            json={
                "name": f"Line Cam {idx}",
                "source_type": "demo",
                "stream_url": "/safecity_demo.html",
            },
        )
        assert cam.status_code == 201

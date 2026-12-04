"""Phase 2 Increment 2.1 tests: Auth hardening, refresh rotation, brute-force protection, RBAC, orgs, and API keys."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes.auth import router as auth_router
from app.routes.orgs import router as orgs_router
from app.utils.auth import get_jwt_secret, login_rate_limiter


def _build_auth_app() -> FastAPI:
    app = FastAPI()
    app.include_router(auth_router, prefix="/api/auth")
    app.include_router(orgs_router, prefix="/api")
    return app


@pytest.fixture(autouse=True)
def _clear_rate_limiter():
    login_rate_limiter._failures.clear()
    yield
    login_rate_limiter._failures.clear()


def test_registration_email_verification_refresh_rotation_and_logout():
    client = TestClient(_build_auth_app())

    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Alice Plant Owner",
            "email": "alice@acme.io",
            "password": "StrongPassword123!",
            "organization_name": "Acme Manufacturing",
            "industry": "manufacturing",
        },
    )
    assert reg.status_code == 200
    body = reg.json()
    assert body["organization_id"].startswith("org-")
    assert body["dev_verification_token"]

    # Verify email
    v = client.post("/api/auth/verify-email", json={"token": body["dev_verification_token"]})
    assert v.status_code == 200
    assert v.json()["verified"] is True

    # Login
    login_resp = client.post(
        "/api/auth/login",
        json={"email": "alice@acme.io", "password": "StrongPassword123!"},
    )
    assert login_resp.status_code == 200
    tokens1 = login_resp.json()
    assert tokens1["user"]["role"] == "org_owner"

    # Refresh token rotation
    ref1 = client.post("/api/auth/refresh", json={"refresh_token": tokens1["refresh_token"]})
    assert ref1.status_code == 200
    tokens2 = ref1.json()
    assert tokens2["refresh_token"] != tokens1["refresh_token"]

    # Reusing already-rotated refresh token triggers replay defense (401 + session wipe)
    reuse = client.post("/api/auth/refresh", json={"refresh_token": tokens1["refresh_token"]})
    assert reuse.status_code == 401

    # Subsequent refresh with tokens2 must also fail because all sessions were terminated on reuse
    after_wipe = client.post("/api/auth/refresh", json={"refresh_token": tokens2["refresh_token"]})
    assert after_wipe.status_code == 401


def test_login_bruteforce_lockout_and_production_jwt_guard(monkeypatch):
    client = TestClient(_build_auth_app())
    client.post(
        "/api/auth/register",
        json={"name": "Bob", "email": "bob@acme.io", "password": "StrongPassword123!"},
    )

    for _ in range(5):
        r = client.post("/api/auth/login", json={"email": "bob@acme.io", "password": "WrongPassword"})
        assert r.status_code == 400

    blocked = client.post("/api/auth/login", json={"email": "bob@acme.io", "password": "StrongPassword123!"})
    assert blocked.status_code == 429

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET", "super-secret-safecity-key")
    with pytest.raises(RuntimeError):
        get_jwt_secret()


def test_rbac_invitations_sites_api_keys_and_avatar_upload_validation():
    client = TestClient(_build_auth_app())

    # Owner registers org
    client.post(
        "/api/auth/register",
        json={
            "name": "Owner",
            "email": "owner@plant.io",
            "password": "StrongPassword123!",
            "organization_name": "Plant Corp",
        },
    )
    owner_login = client.post(
        "/api/auth/login",
        json={"email": "owner@plant.io", "password": "StrongPassword123!"},
    ).json()
    owner_headers = {"Authorization": f"Bearer {owner_login['access_token']}"}

    # Viewer registers separately
    client.post(
        "/api/auth/register",
        json={"name": "Viewer User", "email": "viewer@plant.io", "password": "StrongPassword123!"},
    )
    viewer_login = client.post(
        "/api/auth/login",
        json={"email": "viewer@plant.io", "password": "StrongPassword123!"},
    ).json()
    viewer_headers = {"Authorization": f"Bearer {viewer_login['access_token']}"}

    # Owner invites viewer as read-only viewer
    inv = client.post(
        "/api/orgs/invitations",
        headers=owner_headers,
        json={"email": "viewer@plant.io", "role": "viewer"},
    )
    assert inv.status_code == 201
    inv_token = inv.json()["invitation"]["dev_invitation_token"]

    acc = client.post(
        "/api/orgs/invitations/accept",
        headers=viewer_headers,
        json={"token": inv_token},
    )
    assert acc.status_code == 200
    org_id = acc.json()["organization_id"]

    # Viewer is blocked by backend RBAC from creating sites or API keys (403)
    viewer_org_headers = {**viewer_headers, "X-Organization-Id": org_id}
    assert client.post("/api/sites", headers=viewer_org_headers, json={"name": "Unauthorized Site"}).status_code == 403
    assert client.post("/api/orgs/api-keys", headers=viewer_org_headers, json={"name": "Bad Key"}).status_code == 403

    # Owner can list organizations, create site and API key
    orgs_resp = client.get("/api/orgs", headers=owner_headers)
    assert orgs_resp.status_code == 200
    assert any(o["id"] == org_id for o in orgs_resp.json()["organizations"])

    site_resp = client.post("/api/sites", headers=owner_headers, json={"name": "Warehouse East"})
    assert site_resp.status_code == 201

    key_resp = client.post("/api/orgs/api-keys", headers=owner_headers, json={"name": "Edge Gateway Key"})
    assert key_resp.status_code == 201
    raw_key = key_resp.json()["raw_key"]
    key_id = key_resp.json()["id"]

    # API Key works on /api/sites
    assert client.get("/api/sites", headers={"X-API-Key": raw_key}).status_code == 200

    # Revoke API Key -> immediately rejected
    assert client.delete(f"/api/orgs/api-keys/{key_id}", headers=owner_headers).status_code == 200
    assert client.get("/api/sites", headers={"X-API-Key": raw_key}).status_code == 401

    # Avatar upload rejects malicious SVG/EXE extensions
    bad_upload = client.post(
        "/api/auth/profile/picture",
        headers=owner_headers,
        files={"file": ("xss.svg", b"<svg onload=alert(1)>", "image/svg+xml")},
    )
    assert bad_upload.status_code == 400

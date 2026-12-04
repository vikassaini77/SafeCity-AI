"""Phase 2 Increment 2.2 tests: Strict multi-tenant isolation across APIs, DB, Endee RAG, media, WebSockets, and quotas."""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Ensure offline deterministic tests without loading HuggingFace SentenceTransformer
if "app.services.embedding_service" not in sys.modules:
    _stub_emb = types.ModuleType("app.services.embedding_service")
    _stub_emb.embedding_service = types.SimpleNamespace(embed_text=lambda text: [0.25] * 8)
    sys.modules["app.services.embedding_service"] = _stub_emb

from app.main import app  # noqa: E402
from app.services.endee_client import endee_client  # noqa: E402
from app.utils import database  # noqa: E402
from app.utils.socket_manager import manager  # noqa: E402


def _register_tenant(client: TestClient, *, name: str, email: str, org_name: str):
    reg = client.post(
        "/api/auth/register",
        json={
            "name": name,
            "email": email,
            "password": "StrongPassword!123",
            "organization_name": org_name,
        },
    )
    assert reg.status_code == 200
    reg_data = reg.json()
    if reg_data.get("dev_verification_token"):
        client.post("/api/auth/verify-email", json={"token": reg_data["dev_verification_token"]})

    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword!123"},
    )
    assert login.status_code == 200
    tokens = login.json()
    return {
        "token": tokens["access_token"],
        "headers": {"Authorization": f"Bearer {tokens['access_token']}"},
        "org_id": reg_data["organization_id"],
    }


def test_unauthenticated_requests_rejected_and_public_events_removed():
    client = TestClient(app)

    for method, url, kwargs in [
        ("GET", "/api/cameras", {}),
        ("GET", "/api/rules", {}),
        ("GET", "/api/incidents", {}),
        ("GET", "/api/list", {}),
        ("GET", "/api/intelligence/list", {}),
        ("POST", "/ask", {"json": {"query": "test"}}),
        ("POST", "/search", {"json": {"query": "test"}}),
        ("GET", "/api/media/sign?path=/events/VIOLENCE/a.jpg", {}),
        ("GET", "/api/media/VIOLENCE/a.jpg", {}),
        ("GET", "/api/trtc/usersig?userId=u1", {}),
    ]:
        r = client.request(method, url, **kwargs)
        assert r.status_code == 401, f"Expected 401 for unauthenticated {method} {url}, got {r.status_code}"

    # Public static /events mount must be gone
    pub_resp = client.get("/events/VIOLENCE/nonexistent.jpg")
    assert pub_resp.status_code == 404


def test_cross_tenant_crud_rag_media_quota_and_ws_isolation(tmp_path, monkeypatch):
    endee_client.storage.clear()
    client = TestClient(app)

    tenant_a = _register_tenant(
        client,
        name="Alice",
        email="alice@plant-a.example",
        org_name="Plant A Logistics",
    )
    tenant_b = _register_tenant(
        client,
        name="Bob",
        email="bob@plant-b.example",
        org_name="Plant B Manufacturing",
    )
    assert tenant_a["org_id"] != tenant_b["org_id"]

    # 1. Quota check on Org A: limit camera_quota to 1, register 1 (201), second fails (403)
    db = database.SessionLocal()
    try:
        org_row = db.query(database.OrganizationDB).filter(database.OrganizationDB.id == tenant_a["org_id"]).first()
        org_row.camera_quota = 1
        db.commit()
    finally:
        db.close()

    cam_a_resp = client.post(
        "/api/cameras",
        headers=tenant_a["headers"],
        json={
            "name": "Org A Dock Cam",
            "source_type": "demo",
            "stream_url": "/safecity_demo.html",
            "site_name": "Facility A",
        },
    )
    assert cam_a_resp.status_code == 201
    cam_a_id = cam_a_resp.json()["camera"]["id"]

    cam_a_quota = client.post(
        "/api/cameras",
        headers=tenant_a["headers"],
        json={
            "name": "Org A Second Cam",
            "source_type": "demo",
            "stream_url": "/safecity_demo.html",
        },
    )
    assert cam_a_quota.status_code == 403

    # 2. Rule & Incident & Intelligence & Notification in Org A
    rule_a_resp = client.post(
        "/api/rules",
        headers=tenant_a["headers"],
        json={
            "camera_id": cam_a_id,
            "name": "Org A Restricted Bay",
            "rule_type": "restricted_zone",
            "geometry": {"points": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]},
        },
    )
    assert rule_a_resp.status_code == 201
    rule_a_id = rule_a_resp.json()["rule"]["id"]

    # Create sample JPEG under events/FORKLIFT_PROXIMITY/tenant_a_test.jpg for protected media test
    snap_dir = Path("events") / "FORKLIFT_PROXIMITY"
    snap_dir.mkdir(parents=True, exist_ok=True)
    snap_file = snap_dir / "tenant_a_test.jpg"
    snap_file.write_bytes(b"\xff\xd8\xff\xe0MOCKJPEG_ORG_A\xff\xd9")

    try:
        ev_a_id = database.add_event_to_db(
            "FORKLIFT_PROXIMITY",
            "/events/FORKLIFT_PROXIMITY/tenant_a_test.jpg",
            [11],
            camera_id=cam_a_id,
            site_name="Facility A",
            severity="critical",
            organization_id=tenant_a["org_id"],
        )
        intel_a = database.create_intelligence_record(
            event_type="FORKLIFT_PROXIMITY",
            camera_id=cam_a_id,
            event_id=ev_a_id,
            raw_snapshot_path="/events/FORKLIFT_PROXIMITY/tenant_a_test.jpg",
            status="completed",
            organization_id=tenant_a["org_id"],
        )
        notif_a = database.create_notification_log_db(
            event_id=ev_a_id,
            channel="slack",
            recipient="#org-a-ops",
            severity="critical",
            status="sent",
            organization_id=tenant_a["org_id"],
        )

        # 3. Endee vector records for Org A vs Org B
        ingest_a = client.post(
            "/ingest",
            headers=tenant_a["headers"],
            json={"audio_score": 0.9, "posture": "fall", "emotion": "distress", "location": "Secret Aisle A1"},
        )
        assert ingest_a.status_code == 200
        ingest_b = client.post(
            "/ingest",
            headers=tenant_b["headers"],
            json={"audio_score": 0.2, "posture": "normal", "emotion": "calm", "location": "Bay B9"},
        )
        assert ingest_b.status_code == 200

        # Org B list endpoints MUST NOT see Org A records
        assert client.get("/api/cameras", headers=tenant_b["headers"]).json()["cameras"] == []
        assert client.get("/api/rules", headers=tenant_b["headers"]).json()["rules"] == []
        assert client.get("/api/incidents", headers=tenant_b["headers"]).json()["incidents"] == []
        assert client.get("/api/list", headers=tenant_b["headers"]).json()["events"] == []
        assert client.get("/api/intelligence/list", headers=tenant_b["headers"]).json()["records"] == []
        assert client.get("/api/notifications/logs", headers=tenant_b["headers"]).json()["logs"] == []

        # Direct ID access by Org B to Org A resources must 404
        assert client.get(f"/api/cameras/{cam_a_id}", headers=tenant_b["headers"]).status_code == 404
        assert client.patch(f"/api/cameras/{cam_a_id}", headers=tenant_b["headers"], json={"name": "Hijack"}).status_code == 404
        assert client.delete(f"/api/cameras/{cam_a_id}", headers=tenant_b["headers"]).status_code == 404

        assert client.get(f"/api/rules/{rule_a_id}", headers=tenant_b["headers"]).status_code == 404
        assert client.patch(f"/api/rules/{rule_a_id}", headers=tenant_b["headers"], json={"name": "Hijack"}).status_code == 404
        assert client.post(f"/api/rules/{rule_a_id}/toggle?enabled=false", headers=tenant_b["headers"]).status_code == 404
        assert client.delete(f"/api/rules/{rule_a_id}", headers=tenant_b["headers"]).status_code == 404

        assert client.get(f"/api/incidents/{ev_a_id}", headers=tenant_b["headers"]).status_code == 404
        assert client.get(f"/api/incidents/{ev_a_id}/report.pdf", headers=tenant_b["headers"]).status_code == 404
        assert client.patch(
            f"/api/incidents/{ev_a_id}/lifecycle",
            headers=tenant_b["headers"],
            json={"lifecycle_status": "confirmed"},
        ).status_code == 404
        assert client.post(
            f"/api/incidents/{ev_a_id}/comments",
            headers=tenant_b["headers"],
            json={"comment": "cross tenant"},
        ).status_code == 404

        assert client.get(f"/api/intelligence/{intel_a['id']}", headers=tenant_b["headers"]).status_code == 404
        assert client.post(
            f"/api/intelligence/{intel_a['id']}/review",
            headers=tenant_b["headers"],
            json={"review_status": "confirmed"},
        ).status_code == 404
        assert client.post(f"/api/notifications/{notif_a['id']}/acknowledge", headers=tenant_b["headers"]).status_code == 404

        # Cross-tenant rule creation bound to Org A camera rejected
        cross_rule = client.post(
            "/api/rules",
            headers=tenant_b["headers"],
            json={
                "camera_id": cam_a_id,
                "name": "Cross Tenant Rule",
                "rule_type": "restricted_zone",
                "geometry": {"points": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]]},
            },
        )
        assert cross_rule.status_code == 404

        # 4. Endee /search and /ask isolation
        search_b = client.post("/search", headers=tenant_b["headers"], json={"query": "aisle fall"})
        assert search_b.status_code == 200
        b_texts = " ".join(r["text"] for r in search_b.json()["results"])
        assert "Secret Aisle A1" not in b_texts
        assert "Bay B9" in b_texts

        ask_b = client.post("/ask", headers=tenant_b["headers"], json={"query": "Summarize recent incidents"})
        assert ask_b.status_code == 200
        ask_b_data = ask_b.json()
        assert "Secret Aisle A1" not in str(ask_b_data)
        assert "FORKLIFT_PROXIMITY" not in str(ask_b_data.get("citations", []))

        # 5. Authenticated & Signed Media Isolation
        media_a = client.get("/api/media/FORKLIFT_PROXIMITY/tenant_a_test.jpg", headers=tenant_a["headers"])
        assert media_a.status_code == 200
        assert media_a.content.startswith(b"\xff\xd8\xff\xe0MOCKJPEG_ORG_A")

        media_b = client.get("/api/media/FORKLIFT_PROXIMITY/tenant_a_test.jpg", headers=tenant_b["headers"])
        assert media_b.status_code == 403

        sign_b = client.get(
            "/api/media/sign?path=/events/FORKLIFT_PROXIMITY/tenant_a_test.jpg",
            headers=tenant_b["headers"],
        )
        assert sign_b.status_code == 403

        sign_a = client.get(
            "/api/media/sign?path=/events/FORKLIFT_PROXIMITY/tenant_a_test.jpg",
            headers=tenant_a["headers"],
        )
        assert sign_a.status_code == 200
        signed_url = sign_a.json()["signed_url"]

        # Valid signed URL works without Bearer header; tampered signature/org fails
        signed_fetch = client.get(signed_url)
        assert signed_fetch.status_code == 200
        tampered = signed_url + "x"
        assert client.get(tampered).status_code == 403
        assert client.get(f"/api/media/FORKLIFT_PROXIMITY/tenant_a_test.jpg?org={tenant_b['org_id']}&exp=9999999999&sig=bad").status_code == 403

        # 6. WebSocket tenant room isolation
        with pytest.raises(Exception):
            with client.websocket_connect("/ws?token=invalid"):
                pass

        with (
            client.websocket_connect(f"/ws?token={tenant_a['token']}") as ws_a,
            client.websocket_connect(f"/ws?token={tenant_b['token']}") as ws_b,
        ):
            # Broadcast alert to Org A only, then one to Org B
            async def _push():
                await manager.broadcast(
                    {"type": "NEW_ALERT", "organization_id": tenant_a["org_id"], "secret": "org-a-only"},
                    organization_id=tenant_a["org_id"],
                )
                await manager.broadcast(
                    {"type": "NEW_ALERT", "organization_id": tenant_b["org_id"], "secret": "org-b-only"},
                    organization_id=tenant_b["org_id"],
                )

            ws_a.portal.call(_push)
            msg_a = ws_a.receive_json()
            msg_b = ws_b.receive_json()
            assert msg_a["secret"] == "org-a-only"
            assert msg_b["secret"] == "org-b-only"
    finally:
        if snap_file.exists():
            snap_file.unlink()

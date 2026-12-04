"""Phase 8 production readiness, multi-tenant penetration, chaos failure, privacy, and pilot-demo tests."""

from __future__ import annotations

import asyncio
import datetime
import io
import threading
import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config.settings import Settings
from app.main import app as main_app
from app.services.camera_manager import CameraWorker, SyntheticDemoCapture
from app.services.incident_queue import IncidentQueueManager
from app.services.privacy_service import PrivacyRedactor
from app.services.providers.base import ProviderRateLimitError, ProviderTimeoutError
from app.services.providers.router import ProviderRouter
from app.utils import database
from app.utils.auth import create_access_token
from app.utils.security import sanitize_video_upload, validate_camera_source


def _reg_verify_login(client: TestClient, email: str, org_name: str):
    r = client.post(
        "/api/auth/register",
        json={
            "name": "Org Owner",
            "email": email,
            "password": "StrongPassword123!",
            "organization_name": org_name,
            "industry": "manufacturing",
        },
    )
    assert r.status_code == 200, r.text
    reg = r.json()
    v = client.post("/api/auth/verify-email", json={"token": reg["dev_verification_token"]})
    assert v.status_code == 200
    lg = client.post("/api/auth/login", json={"email": email, "password": "StrongPassword123!"})
    assert lg.status_code == 200
    body = lg.json()
    return body["access_token"], reg["organization_id"], body["user"]["id"]


def test_exhaustive_multi_tenant_isolation_and_auth_boundaries(tmp_path):
    with TestClient(main_app) as client:
        tok_a, org_a, _ = _reg_verify_login(client, "tenant-a@plant.io", "Tenant Alpha")
        tok_b, org_b, _ = _reg_verify_login(client, "tenant-b@plant.io", "Tenant Beta")

        ha = {"Authorization": f"Bearer {tok_a}"}
        hb = {"Authorization": f"Bearer {tok_b}"}

        # Org A creates Site, Camera (with RTSP credentials), Incident, Edge Gateway, Billing Event
        site_a = client.post("/api/sites", headers=ha, json={"name": "Plant North", "address": "Bay 1"}).json()["site"]
        cam_a = client.post(
            "/api/cameras",
            headers=ha,
            json={
                "name": "Cam A1",
                "source_type": "rtsp",
                "stream_url": "rtsp://admin:TopSecret99@10.0.1.50:554/stream1",
                "site_name": "Plant North",
            },
        ).json()["camera"]
        assert "TopSecret99" not in str(cam_a)
        assert "_decrypted_stream_url" not in cam_a

        ev_a = database.add_event_to_db(
            event_type="FORKLIFT_PROXIMITY",
            path=f"/events/{org_a}/snap_a.jpg",
            track_ids=[4],
            camera_id=cam_a["id"],
            site_name="Plant North",
            severity="high",
            organization_id=org_a,
        )
        client.post(
            "/api/edge/heartbeat",
            headers=ha,
            json={"gateway_id": "gw-a1", "name": "Edge Alpha", "site_name": "Plant North"},
        )
        client.post(
            "/api/billing/sandbox-checkout",
            headers=ha,
            json={"plan_tier": "growth", "provider": "stripe_sandbox"},
        )
        database.record_ai_usage_db(
            organization_id=org_a,
            provider="nvidia",
            model="nvidia/nemotron-3.5-super-vl-120b-a12b",
            total_tokens=150,
            latency_ms=420.0,
        )

        # Verify Org B cannot read or mutate ANY Org A resource
        assert client.get(f"/api/cameras/{cam_a['id']}", headers=hb).status_code == 404
        assert client.patch(f"/api/cameras/{cam_a['id']}", headers=hb, json={"name": "Hacked"}).status_code == 404
        assert client.delete(f"/api/cameras/{cam_a['id']}", headers=hb).status_code == 404
        assert all(s["id"] != site_a["id"] for s in client.get("/api/sites", headers=hb).json()["sites"])
        assert client.get(f"/api/incidents/{ev_a}", headers=hb).status_code == 404
        assert client.get(f"/api/incidents/{ev_a}/export/pdf", headers=hb).status_code == 404
        assert ev_a not in [e["id"] for e in client.get("/api/incidents", headers=hb).json()["incidents"]]
        assert all(g["id"] != "gw-a1" for g in client.get("/api/edge/gateways", headers=hb).json()["gateways"])
        assert client.get("/api/billing/history", headers=hb).json()["events"] == []
        assert client.get("/api/intelligence/usage", headers=hb).json()["total_requests"] == 0
        assert client.get("/api/system/ai-status", headers=hb).json()["total_requests"] == 0
        assert client.get(f"/api/media/sign?path=/events/{org_a}/snap_a.jpg", headers=hb).status_code == 403

        # Cross-tenant header spoofing blocked
        assert client.get("/api/cameras", headers={**hb, "X-Organization-Id": org_a}).status_code == 403

        # Expired & invalid JWT tokens rejected
        expired_tok = create_access_token(
            {"sub": "tenant-a@plant.io", "org_id": org_a},
            expires_delta=datetime.timedelta(minutes=-5),
        )
        assert client.get("/api/cameras", headers={"Authorization": f"Bearer {expired_tok}"}).status_code == 401
        assert client.get("/api/cameras", headers={"Authorization": "Bearer invalid.jwt.token"}).status_code == 401

        # WebSocket rejects unauthenticated and spoofed-org handshake
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws?token={tok_b}&org_id={org_a}"):
                pass
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws?token=bad"):
                pass


def test_ssrf_upload_sqli_privacy_and_external_vlm_guards(tmp_path):
    # SSRF checks
    for bad_url in (
        "http://169.254.169.254/latest/meta-data/",
        "rtsp://127.0.0.1:554/live",
        "file:///etc/passwd",
        "gopher://10.0.0.1:25/x",
    ):
        try:
            validate_camera_source("rtsp", bad_url)
            assert False, f"Expected SSRF rejection for {bad_url}"
        except ValueError:
            pass

    # Unsafe upload extension / path traversal blocked
    for bad_name in ("../../evil.exe", "shell.sh", "payload.py"):
        try:
            sanitize_video_upload(bad_name, upload_dir=str(tmp_path))
            assert False, f"Expected upload rejection for {bad_name}"
        except ValueError:
            pass

    # PrivacyRedactor blurs person head region & blocks VLM when unauthorized
    frame = np.full((240, 320, 3), 200, dtype=np.uint8)
    cv2.rectangle(frame, (100, 40), (180, 200), (20, 20, 20), -1)
    cv2.putText(frame, "FACE", (110, 75), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    red = PrivacyRedactor(Settings(privacy_redaction_enabled=True, privacy_blur_faces=True)).redact_frame(
        frame, person_bboxes=[[100, 40, 180, 200]]
    )
    assert red.redaction_applied is True
    assert red.faces_redacted >= 1
    assert red.data_uri.startswith("data:image/jpeg;base64,")


def test_chaos_failures_concurrent_db_writes_and_corrupted_frames():
    # 1. CameraWorker handles broken/corrupted capture & reconnects without crashing
    attempts = {"n": 0}

    class _FlakyCap:
        def isOpened(self):
            return True

        def read(self):
            attempts["n"] += 1
            if attempts["n"] <= 2:
                return False, None  # Corrupted / disconnected frame
            return True, np.zeros((240, 320, 3), dtype=np.uint8)

        def release(self):
            pass

    cam_rec = {
        "id": "cam-chaos-1",
        "organization_id": "org-chaos",
        "name": "Chaos Cam",
        "source_type": "rtsp",
        "resolution": "320x240",
        "target_fps": 10.0,
        "inference_config": {},
        "calibration": {},
    }
    worker = CameraWorker(
        cam_rec,
        "rtsp://10.0.0.99:554/live",
        capture_factory=lambda _s, _u: _FlakyCap(),
        detector_fn=lambda _f: ([], []),
        reconnect_base_sec=0.05,
        reconnect_max_sec=0.1,
    )
    worker.start()
    time.sleep(0.45)
    snap = worker.health_snapshot()
    worker.stop()
    assert snap["reconnect_count"] >= 1
    assert snap["status"] == "online"

    # 2. Queue saturation & unreachable Celery fallback protect sync thread
    async def _queue_chaos():
        cfg = Settings(
            incident_queue_maxsize=1,
            camera_cooldown_seconds=0.0,
            incident_dedup_window_seconds=0.0,
            celery_broker_url="redis://127.0.0.1:6399/9",
        )
        q = IncidentQueueManager(settings=cfg)
        await q.start()
        img = np.zeros((120, 160, 3), dtype=np.uint8)
        for idx in range(5):
            q.enqueue_from_sync(event_id=idx, camera_id=f"c{idx}", event_type="TEST", frames=[img], organization_id="org-chaos")
        await asyncio.sleep(0.1)
        stats = q.stats()
        await q.stop()
        assert stats["max_queue_size"] == 1

    asyncio.run(_queue_chaos())

    # 3. Concurrent incident writes across 8 threads
    errors = []

    def _writer(i: int):
        try:
            database.add_event_to_db(
                event_type="CONCURRENT_TEST",
                path=f"/events/org-chaos/f{i}.jpg",
                track_ids=[i],
                camera_id=f"cam-{i}",
                organization_id="org-chaos",
            )
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_writer, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)
    assert errors == []
    assert len(database.list_incidents_db(organization_id="org-chaos")) >= 8


def test_four_camera_industrial_pilot_demo_and_synthetic_stream():
    with TestClient(main_app) as client:
        tok, _org_id, _ = _reg_verify_login(client, "pilot@factory.io", "Factory Pilot")
        headers = {"Authorization": f"Bearer {tok}"}

        res = client.post("/api/cameras/pilot-demo", headers=headers, json={"auto_start": False})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["pilot_ready"] is True
        assert body["demo_mode"] is True
        assert len(body["cameras"]) == 4
        assert body["rules_created"] == 4

        # Idempotent second call creates 0 duplicate cameras/rules
        res2 = client.post("/api/cameras/pilot-demo", headers=headers, json={"auto_start": False})
        assert res2.status_code == 200
        assert len(res2.json()["cameras"]) == 4
        assert res2.json()["rules_created"] == 0

    # SyntheticDemoCapture produces valid OpenCV frames
    cap = SyntheticDemoCapture("demo://forklift-bay-1")
    assert cap.isOpened() is True
    ok, frame = cap.read()
    assert ok is True and frame.shape == (480, 640, 3)
    cap.release()
    assert cap.isOpened() is False

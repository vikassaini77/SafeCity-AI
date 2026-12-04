"""Phase 1 Increment 1.2 tests: Multi-camera manager, isolation, auto-reconnect, SSRF, and credential encryption."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes.cameras import router as cameras_router
from app.services.camera_manager import CameraManager, CameraWorker
from app.utils import database
from app.utils.auth import AuthContext, get_auth_context
from app.utils.security import (
    decrypt_secret,
    encrypt_secret,
    mask_stream_url,
    sanitize_video_upload,
    validate_camera_source,
    validate_safe_media_path,
)


def test_credential_encryption_masking_and_ssrf_guards():
    raw = "rtsp://admin:supersecret@192.168.10.55:554/h264"
    enc = encrypt_secret(raw)
    assert enc and raw not in enc
    assert decrypt_secret(enc) == raw
    assert "supersecret" not in mask_stream_url(raw)
    assert mask_stream_url(raw) == "rtsp://***:***@192.168.10.55:554/h264"

    # SSRF rejections
    for bad_src, bad_url in [
        ("rtsp", "file:///etc/passwd"),
        ("ip_camera", "http://169.254.169.254/latest/meta-data"),
        ("rtsp", "rtsp://127.0.0.1:554/live"),
        ("rtsp", "rtsp://localhost:554/live"),
        ("usb", "99"),
        ("demo", "https://evil.example.com/payload.mp4"),
    ]:
        with pytest.raises(ValueError):
            validate_camera_source(bad_src, bad_url, allow_localhost=False)

    # Valid sources
    assert validate_camera_source("rtsp", raw) == raw
    assert validate_camera_source("usb", "0") == "0"
    assert validate_camera_source("demo", "/safecity_demo.html") == "/safecity_demo.html"

    # Upload & local path traversal protection
    with pytest.raises(ValueError):
        validate_safe_media_path("../../Windows/System32/calc.exe")
    with pytest.raises(ValueError):
        sanitize_video_upload("malware.exe")
    safe_up = sanitize_video_upload("../../../evil.mp4", upload_dir="uploads")
    assert safe_up.parent.name == "uploads"
    assert safe_up.suffix == ".mp4"
    assert "evil" not in safe_up.name


def test_camera_crud_endpoints_mask_credentials_and_enforce_maintenance():
    app = FastAPI()
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        user_id=1, email="ops@test.local", name="Ops", organization_id="org-default", role="org_owner"
    )
    app.include_router(cameras_router, prefix="/api")
    client = TestClient(app)

    create_resp = client.post(
        "/api/cameras",
        json={
            "name": "Warehouse Dock 1",
            "source_type": "rtsp",
            "stream_url": "rtsp://camuser:CamPass99@10.20.30.40:554/stream1",
            "site_name": "Plant Alpha",
            "camera_group": "Loading Docks",
            "zone": "Dock-1",
            "credentials": {"username": "camuser", "password": "CamPass99"},
            "target_fps": 8.0,
        },
    )
    assert create_resp.status_code == 201
    cam = create_resp.json()["camera"]
    cam_id = cam["id"]
    assert "CamPass99" not in create_resp.text
    assert cam["masked_stream_url"] == "rtsp://***:***@10.20.30.40:554/stream1"
    assert cam["has_credentials"] is True

    # SSRF attempt via API returns 400
    bad_resp = client.post(
        "/api/cameras",
        json={"name": "Bad", "source_type": "ip_camera", "stream_url": "http://169.254.169.254/meta"},
    )
    assert bad_resp.status_code == 400

    # Connection test on demo stream
    test_resp = client.post(
        "/api/cameras/test-connection",
        json={"source_type": "demo", "stream_url": "/safecity_demo.html"},
    )
    assert test_resp.status_code == 200
    assert test_resp.json()["reachable"] is True

    # Maintenance mode blocks start_camera
    patch_resp = client.patch(f"/api/cameras/{cam_id}", json={"maintenance_mode": True})
    assert patch_resp.status_code == 200
    assert patch_resp.json()["camera"]["status"] == "maintenance"

    start_resp = client.post(f"/api/cameras/{cam_id}/start")
    assert start_resp.status_code == 400

    # Plugin catalog endpoint
    plug_resp = client.get("/api/detection/plugins")
    assert plug_resp.status_code == 200
    assert len(plug_resp.json()["plugins"]) >= 24

    del_resp = client.delete(f"/api/cameras/{cam_id}")
    assert del_resp.status_code == 200


def test_isolated_camera_workers_and_auto_reconnect():
    cam_a = database.create_camera_db(
        name="Flaky Cam",
        source_type="demo",
        stream_url="/safecity_demo.html",
        target_fps=10.0,
    )
    cam_b = database.create_camera_db(
        name="Healthy Cam",
        source_type="demo",
        stream_url="/safecity_demo_cam2.html",
        target_fps=10.0,
    )

    attempts = {"a": 0}
    frame_img = np.zeros((240, 320, 3), dtype=np.uint8)

    class _FlakyCapture:
        def __init__(self):
            attempts["a"] += 1
            self._open = attempts["a"] >= 2  # Fail first open, recover on reconnect!

        def isOpened(self):
            return self._open

        def read(self):
            if not self._open:
                return False, None
            time.sleep(0.02)
            return True, frame_img.copy()

        def release(self):
            self._open = False

    class _HealthyCapture:
        def __init__(self):
            self._open = True

        def isOpened(self):
            return self._open

        def read(self):
            time.sleep(0.02)
            return True, frame_img.copy()

        def release(self):
            self._open = False

    def factory(src_type, url):
        return _FlakyCapture() if url == "/safecity_demo.html" else _HealthyCapture()

    worker_a = CameraWorker(
        database.get_camera_db(cam_a["id"], include_decrypted_url=True),
        "/safecity_demo.html",
        capture_factory=factory,
        detector_fn=lambda f: ([], []),
        reconnect_base_sec=0.05,
        reconnect_max_sec=0.1,
    )
    worker_b = CameraWorker(
        database.get_camera_db(cam_b["id"], include_decrypted_url=True),
        "/safecity_demo_cam2.html",
        capture_factory=factory,
        detector_fn=lambda f: ([], []),
        reconnect_base_sec=0.05,
        reconnect_max_sec=0.1,
    )

    worker_a.start()
    worker_b.start()
    try:
        # Wait briefly for worker_a to fail once and auto-reconnect, and worker_b to produce frames
        deadline = time.time() + 4.0
        while time.time() < deadline:
            if (
                worker_a.status == "online"
                and worker_a.get_latest_jpeg() is not None
                and worker_b.get_latest_jpeg() is not None
            ):
                break
            time.sleep(0.05)

        assert worker_b.status == "online"
        assert worker_b.reconnect_count == 0
        assert worker_b.get_latest_jpeg() is not None

        assert worker_a.reconnect_count >= 1
        assert worker_a.status == "online"
        assert worker_a.get_latest_jpeg() is not None
    finally:
        worker_a.stop()
        worker_b.stop()

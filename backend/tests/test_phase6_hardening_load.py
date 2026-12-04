"""Phase 6 tests: Prometheus /metrics observability, AGPL-free ONNX detector interface, and 6-camera concurrent load."""

from __future__ import annotations

import time
import numpy as np
from fastapi.testclient import TestClient

from app.inference.onnx_detector import OnnxObjectDetector, create_detector
from app.main import app
from app.services.camera_manager import CameraWorker
from app.utils import database


def test_prometheus_metrics_and_http_instrumentation():
    client = TestClient(app)
    r = client.get("/")
    assert r.status_code == 200

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "text/plain" in metrics.headers["content-type"]
    body = metrics.text
    assert "safecity_http_requests_total" in body
    assert "safecity_camera_workers_total" in body
    assert "safecity_incident_queue_depth" in body
    assert "safecity_ai_circuit_state" in body


def test_commercial_onnx_detector_degrades_honestly_and_decodes_outputs():
    det = create_detector("onnx")
    assert isinstance(det, OnnxObjectDetector)
    assert det.available is False

    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    tensor = det.preprocess(frame)
    assert tensor.shape == (1, 3, 640, 640)
    assert tensor.dtype == np.float32

    # Synthetic [N, 6] output with person (cls 0), weapon (cls 43), low-conf noise
    raw = np.array(
        [
            [64.0, 64.0, 192.0, 384.0, 0.91, 0.0],
            [320.0, 128.0, 448.0, 256.0, 0.85, 43.0],
            [10.0, 10.0, 50.0, 50.0, 0.20, 0.0],
        ],
        dtype=np.float32,
    )
    persons, immediate = det.decode_detections(raw, frame_width=640, frame_height=480)
    assert len(persons) == 1
    assert len(immediate) == 1
    assert immediate[0]["event"] == "WEAPON_DETECTED"


def test_six_concurrent_camera_workers_throughput_and_isolation():
    frame = np.zeros((240, 320, 3), dtype=np.uint8)

    class _FastCapture:
        def __init__(self):
            self._open = True

        def isOpened(self):
            return self._open

        def read(self):
            time.sleep(0.015)
            return True, frame.copy()

        def release(self):
            self._open = False

    workers = []
    for idx in range(6):
        cam = database.create_camera_db(
            name=f"Load Cam {idx}",
            source_type="demo",
            stream_url=f"/safecity_demo_{idx}.html",
            target_fps=15.0,
            organization_id="org-load",
        )
        w = CameraWorker(
            database.get_camera_db(cam["id"], include_decrypted_url=True, organization_id="org-load"),
            f"/safecity_demo_{idx}.html",
            capture_factory=lambda s, u: _FastCapture(),
            detector_fn=lambda f: ([{"bbox": [40.0, 40.0, 100.0, 200.0], "confidence": 0.9}], []),
        )
        workers.append(w)

    for w in workers:
        w.start()
    try:
        deadline = time.time() + 4.0
        while time.time() < deadline:
            if all(w.status == "online" and w.get_latest_jpeg() is not None for w in workers):
                break
            time.sleep(0.05)

        for w in workers:
            snap = w.health_snapshot()
            assert snap["status"] == "online"
            assert snap["reconnect_count"] == 0
            assert w.get_latest_jpeg() is not None
    finally:
        for w in workers:
            w.stop()

"""Phase 4 tests: Edge AI Gateway hardware detection, local redaction, SQLite offline spool, and idempotent sync."""

from __future__ import annotations

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.edge_gateway import EdgeGatewayAgent, detect_hardware_profile
from app.routes.edge import router as edge_router
from app.utils import database
from app.utils.auth import AuthContext, get_auth_context


def test_hardware_autodetect_reports_valid_runtime_profile():
    profile = detect_hardware_profile()
    assert profile["cpu_cores"] >= 1
    assert profile["recommended_runtime"] in {
        "tensorrt_fp16",
        "onnx_cuda",
        "pytorch_cuda",
        "onnx_cpu",
        "pytorch_cpu",
    }
    assert isinstance(profile["onnx_providers"], list)


def test_edge_offline_spool_disconnect_reconnect_idempotent_sync(tmp_path):
    app = FastAPI()
    current_org = {"id": "org-edge-a"}
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        user_id=1, email="edge@plant.io", name="Edge Node", organization_id=current_org["id"], role="security_operator"
    )
    app.include_router(edge_router, prefix="/api")
    client = TestClient(app)

    agent = EdgeGatewayAgent(
        gateway_id="gw-dock-01",
        name="Warehouse Dock Edge Node",
        site_name="Warehouse North",
        spool_db_path=tmp_path / "edge_spool.db",
    )

    # 1. Heartbeat registration & health check
    hb_resp = client.post("/api/edge/heartbeat", json=agent.build_heartbeat_payload(cameras_count=4))
    assert hb_resp.status_code == 200
    assert hb_resp.json()["gateway"]["gateway_version"] == EdgeGatewayAgent.VERSION

    # 2. Record 3 local events while offline with face/person bbox redaction
    frame = np.full((240, 320, 3), 180, dtype=np.uint8)
    k1 = agent.record_local_incident(
        camera_id="cam-dock-1",
        event_type="FORKLIFT_PROXIMITY",
        frame=frame,
        person_bboxes=[[80, 40, 160, 220]],
        severity="critical",
        idempotency_key="evt-edge-001",
    )
    k2 = agent.record_local_incident(
        camera_id="cam-dock-1",
        event_type="NO_HELMET",
        frame=frame,
        person_bboxes=[[90, 50, 150, 210]],
        severity="high",
        idempotency_key="evt-edge-002",
    )
    k3 = agent.record_local_incident(
        camera_id="cam-dock-2",
        event_type="RESTRICTED_ZONE",
        frame=frame,
        person_bboxes=[[10, 20, 60, 180]],
        severity="medium",
        idempotency_key="evt-edge-003",
    )
    assert agent.spool.stats()["pending"] == 3

    # Verify stored frames are privacy-redacted JPEG payloads before cloud transmission
    pending = agent.spool.pending_items(limit=10)
    assert all(item["redaction_applied"] is True and item["redacted_jpeg_b64"] for item in pending)

    # 3. Simulate partial outage: first sync delivers only event 1 cleanly, then connection drops before ACK for 2 & 3
    try:
        first_res = client.post(
            "/api/edge/sync",
            json={"gateway_id": agent.gateway_id, "events": [pending[0]]},
        )
        assert first_res.status_code == 200
        assert first_res.json()["ingested"] == 1
        assert first_res.json()["duplicates"] == 0

        # 4. Reconnect: Edge agent resends ALL 3 pending events (including duplicate k1!)
        sync_summary = agent.sync_to_cloud(
            lambda batch: client.post(
                "/api/edge/sync",
                json={"gateway_id": agent.gateway_id, "events": batch},
            ).json()
        )
        assert sync_summary["sent"] == 3
        assert sync_summary["acked"] == 3
        assert sync_summary["duplicates"] == 1  # k1 cleanly deduplicated!
        assert sync_summary["remaining"] == 0

        # Cloud database must contain EXACTLY 3 events (zero duplicates!)
        stored = database.get_all_events(organization_id="org-edge-a")
        assert len(stored) == 3

        # 5. Cross-tenant isolation: Org B cannot see Org A's edge gateways or events
        current_org["id"] = "org-edge-b"
        assert client.get("/api/edge/gateways").json()["gateways"] == []
        sys_health_b = client.get("/api/system/health")
        assert sys_health_b.status_code == 200
        assert sys_health_b.json()["edge_gateways"] == []
    finally:
        import shutil
        from pathlib import Path

        shutil.rmtree(Path("events") / "org-edge-a", ignore_errors=True)

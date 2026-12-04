"""Phase 1 Increment 1.3 tests: Safety rule CRUD, geometry validation, schedules, versioning, audit logs, and testing."""

from __future__ import annotations

import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.inference.plugins import DetectionObject, FrameContext
from app.routes.rules import router as rules_router
from app.services.rule_engine import RuleEvaluator, is_schedule_active
from app.utils.auth import AuthContext, get_auth_context


def test_rule_schedule_modes_including_overnight():
    # Wednesday 14:00
    wed_day = datetime.datetime(2026, 12, 2, 14, 0)
    # Wednesday 22:30
    wed_night = datetime.datetime(2026, 12, 2, 22, 30)
    # Sunday 14:00
    sun_day = datetime.datetime(2026, 12, 6, 14, 0)

    assert is_schedule_active({"mode": "always"}, wed_day) is True
    assert is_schedule_active({"mode": "working_hours"}, wed_day) is True
    assert is_schedule_active({"mode": "working_hours"}, wed_night) is False
    assert is_schedule_active({"mode": "working_hours"}, sun_day) is False

    assert is_schedule_active({"mode": "after_hours"}, wed_day) is False
    assert is_schedule_active({"mode": "after_hours"}, wed_night) is True
    assert is_schedule_active({"mode": "after_hours"}, sun_day) is True

    # Custom overnight shift 22:00 -> 06:00
    night_shift = {"mode": "custom", "start_hour": 22, "end_hour": 6, "days": [0, 1, 2, 3, 4, 5, 6]}
    assert is_schedule_active(night_shift, datetime.datetime(2026, 12, 2, 23, 0)) is True
    assert is_schedule_active(night_shift, datetime.datetime(2026, 12, 3, 4, 30)) is True
    assert is_schedule_active(night_shift, datetime.datetime(2026, 12, 3, 12, 0)) is False


def test_rule_builder_crud_versioning_audit_and_dry_run():
    app = FastAPI()
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        user_id=1, email="ops@test.local", name="Ops", organization_id="org-default", role="org_owner"
    )
    app.include_router(rules_router, prefix="/api")
    client = TestClient(app)

    # Invalid zone polygon (< 3 points) rejected
    bad_zone = client.post(
        "/api/rules",
        json={
            "camera_id": "cam-wh-2",
            "name": "Bad Zone",
            "rule_type": "restricted_zone",
            "geometry": {"points": [[0.1, 0.1], [0.5, 0.5]]},
        },
    )
    assert bad_zone.status_code == 422

    # Create valid after-hours restricted zone rule
    create_resp = client.post(
        "/api/rules",
        json={
            "camera_id": "cam-wh-2",
            "site_name": "Warehouse B",
            "name": "Forklift Bay After-Hours",
            "rule_type": "restricted_zone",
            "geometry": {"points": [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]},
            "classes": ["person"],
            "min_duration_seconds": 2.0,
            "confidence_threshold": 0.5,
            "schedule": {"mode": "after_hours"},
            "severity": "critical",
            "recipients": ["safety@plant.example"],
            "escalation_policy": {"escalate_after_minutes": 5},
        },
    )
    assert create_resp.status_code == 201
    rule = create_resp.json()["rule"]
    rule_id = rule["id"]
    assert rule["version"] == 1

    # Test during working hours -> inactive schedule
    day_test = client.post(
        f"/api/rules/{rule_id}/test",
        json={
            "detections": [{"label": "person", "confidence": 0.9, "bbox": [300, 150, 340, 300], "track_id": 1}],
            "simulated_duration_seconds": 3.0,
            "simulated_iso_time": "2026-12-02T14:00:00",
        },
    )
    assert day_test.status_code == 200
    assert day_test.json()["schedule_active"] is False
    assert day_test.json()["triggered"] is False

    # Test after hours with sufficient duration -> triggers!
    night_test = client.post(
        f"/api/rules/{rule_id}/test",
        json={
            "detections": [{"label": "person", "confidence": 0.9, "bbox": [300, 150, 340, 300], "track_id": 1}],
            "simulated_duration_seconds": 3.0,
            "simulated_iso_time": "2026-12-02T22:30:00",
        },
    )
    assert night_test.status_code == 200
    assert night_test.json()["schedule_active"] is True
    assert night_test.json()["triggered"] is True
    assert night_test.json()["events"][0]["event_type"] == "RESTRICTED_ZONE_INTRUSION"

    # Update & toggle increment version and append audit log
    upd = client.patch(f"/api/rules/{rule_id}", json={"severity": "high"})
    assert upd.status_code == 200
    assert upd.json()["rule"]["version"] == 2

    tog = client.post(f"/api/rules/{rule_id}/toggle?enabled=false")
    assert tog.status_code == 200
    assert tog.json()["rule"]["version"] == 3
    assert tog.json()["rule"]["enabled"] is False

    hist = client.get(f"/api/rules/{rule_id}/history").json()["history"]
    assert [h["action"] for h in hist] == ["toggled", "updated", "created"]
    assert [h["version"] for h in hist] == [3, 2, 1]


def test_rule_evaluator_runs_multiple_independent_zone_rules():
    from app.utils.database import create_rule_db

    r1 = create_rule_db(
        camera_id="cam-multi",
        name="Left Zone",
        rule_type="restricted_zone",
        plugin_id="restricted_zone",
        geometry={"points": [[0.0, 0.0], [0.4, 0.0], [0.4, 1.0], [0.0, 1.0]]},
        classes=["person"],
        min_duration_seconds=0.0,
        severity="high",
    )
    r2 = create_rule_db(
        camera_id="cam-multi",
        name="Right Exit",
        rule_type="blocked_exit",
        plugin_id="blocked_exit",
        geometry={"points": [[0.6, 0.0], [1.0, 0.0], [1.0, 1.0], [0.6, 1.0]]},
        classes=["backpack"],
        min_duration_seconds=0.0,
        severity="critical",
    )

    evaluator = RuleEvaluator()
    ctx = FrameContext(
        camera_id="cam-multi",
        timestamp_sec=100.0,
        frame_width=640,
        frame_height=480,
        detections=[
            DetectionObject(label="person", confidence=0.9, bbox=[80, 100, 120, 260], track_id=1),
            DetectionObject(label="backpack", confidence=0.85, bbox=[480, 200, 540, 280]),
        ],
    )
    events = evaluator.evaluate_camera_rules("cam-multi", ctx)
    rule_ids = {e.metadata["rule_id"] for e in events}
    assert rule_ids == {r1["id"], r2["id"]}

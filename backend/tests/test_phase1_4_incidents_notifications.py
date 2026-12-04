"""Phase 1 Increment 1.4 tests: Incident lifecycle, comments, PDF/CSV exports, feedback dataset, and notifications."""

from __future__ import annotations

import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes.incidents import router as incidents_router
from app.services.notifications import NotificationDispatcher, NotificationPolicy
from app.utils import database
from app.utils.auth import AuthContext, get_auth_context


def test_incident_lifecycle_comments_exports_and_feedback_dataset():
    app = FastAPI()
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        user_id=1, email="ops@test.local", name="Ops", organization_id="org-default", role="org_owner"
    )
    app.include_router(incidents_router, prefix="/api")
    client = TestClient(app)

    ev_confirmed = database.add_event_to_db(
        "FORKLIFT_PROXIMITY",
        "/events/FORKLIFT_PROXIMITY/f1.jpg",
        [1, 2],
        camera_id="cam-dock-1",
        site_name="Warehouse A",
        severity="critical",
        model_version="forklift-calibrated-0.1",
    )
    ev_fp = database.add_event_to_db(
        "VIOLENCE",
        "/events/VIOLENCE/f2.jpg",
        [3, 4],
        camera_id="cam-gate-2",
        site_name="Plant North",
        severity="high",
    )
    ev_unverified = database.add_event_to_db(
        "SUSPICIOUS_OBJECT",
        "/events/SUSPICIOUS_OBJECT/f3.jpg",
        [5],
        camera_id="cam-gate-2",
        site_name="Plant North",
        severity="medium",
        lifecycle_status="pending_review",
    )

    # Lifecycle transitions: pending_review -> confirmed -> assigned -> in_progress -> resolved -> archived
    for status_step, extra in [
        ("confirmed", {"comment": "Confirmed forklift near-miss"}),
        ("assigned", {"assigned_to": "safety.lead@plant.example"}),
        ("in_progress", {"comment": "Investigating aisle markings"}),
        ("resolved", {"resolution_notes": "Added convex mirror & speed sign"}),
        ("archived", {}),
    ]:
        resp = client.patch(
            f"/api/incidents/{ev_confirmed}/lifecycle",
            json={"lifecycle_status": status_step, "actor": "ops-manager", **extra},
        )
        assert resp.status_code == 200
        assert resp.json()["incident"]["lifecycle_status"] == status_step

    # Invalid status rejected
    bad_resp = client.patch(
        f"/api/incidents/{ev_confirmed}/lifecycle",
        json={"lifecycle_status": "invalid_state"},
    )
    assert bad_resp.status_code == 400

    # Dismiss second event as false positive
    fp_resp = client.patch(
        f"/api/incidents/{ev_fp}/lifecycle",
        json={"lifecycle_status": "false_positive", "actor": "ops-1", "comment": "Friendly handshake"},
    )
    assert fp_resp.status_code == 200

    # Add operator comment
    c_resp = client.post(
        f"/api/incidents/{ev_confirmed}/comments",
        json={"actor": "plant-director", "comment": "Approved safety retrofit"},
    )
    assert c_resp.status_code == 201

    detail = client.get(f"/api/incidents/{ev_confirmed}").json()["incident"]
    assert detail["assigned_to"] == "safety.lead@plant.example"
    assert detail["resolved_at"] is not None
    assert len(detail["timeline"]) == 6  # 5 transitions + 1 comment

    # Filtering & search
    filtered = client.get("/api/incidents?site_name=Warehouse+A&severity=critical").json()["incidents"]
    assert len(filtered) == 1
    assert filtered[0]["id"] == ev_confirmed

    # CSV & PDF exports
    csv_resp = client.get("/api/incidents/export/csv")
    assert csv_resp.status_code == 200
    assert "FORKLIFT_PROXIMITY" in csv_resp.text

    pdf_resp = client.get(f"/api/incidents/{ev_confirmed}/report.pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF-1.4")

    # Verified feedback dataset MUST include confirmed + false_positive and EXCLUDE unverified pending_review
    ds_resp = client.get("/api/incidents/export/feedback-dataset").json()
    assert ds_resp["auto_retrain_enabled"] is False
    exported_ids = {r["event_id"] for r in ds_resp["records"]}
    assert exported_ids == {ev_confirmed, ev_fp}
    assert ev_unverified not in exported_ids


def test_notification_dispatcher_routing_quiet_hours_dedup_retries_and_ack():
    policy = NotificationPolicy(
        routes_by_severity={
            "critical": ["slack", "email"],
            "high": ["slack"],
            "low": [],
        },
        dedup_window_seconds=60.0,
        quiet_hours_start=22,
        quiet_hours_end=6,
        bypass_quiet_for_critical=True,
        max_retries=2,
    )
    dispatcher = NotificationDispatcher(policy)

    # Register flaky Slack adapter that succeeds on attempt 2
    slack_attempts = {"n": 0}

    def fake_slack(recipient: str, msg: str, payload: dict):
        slack_attempts["n"] += 1
        if slack_attempts["n"] == 1:
            return False, "temporary 503"
        return True, "ok"

    dispatcher.register_adapter("slack", fake_slack)

    # Quiet hours at 23:30 -> high is suppressed, critical bypasses quiet hours
    night = datetime.datetime(2026, 12, 3, 23, 30)
    suppressed = dispatcher.dispatch(event_id=10, event_type="VIOLENCE", severity="high", now_dt=night)
    assert suppressed[0]["status"] == "suppressed_quiet_hours"

    crit_logs = dispatcher.dispatch(
        event_id=11,
        event_type="WORKER_FALL",
        severity="critical",
        recipients_by_channel={"slack": ["#safety-ops"], "email": ["lead@plant.example"]},
        now_dt=night,
    )
    by_channel = {log["channel"]: log for log in crit_logs}
    assert by_channel["slack"]["status"] == "sent"
    assert by_channel["slack"]["attempts"] == 2
    assert by_channel["email"]["status"] == "mocked"

    # Immediate duplicate dispatch -> deduplicated
    dup_logs = dispatcher.dispatch(
        event_id=11,
        event_type="WORKER_FALL",
        severity="critical",
        recipients_by_channel={"slack": ["#safety-ops"], "email": ["lead@plant.example"]},
        now_dt=night,
    )
    assert all(log["status"] == "deduplicated" for log in dup_logs)

    # Acknowledgment via API
    app = FastAPI()
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        user_id=1, email="ops@test.local", name="Ops", organization_id="org-default", role="org_owner"
    )
    app.include_router(incidents_router, prefix="/api")
    client = TestClient(app)
    ack_resp = client.post(f"/api/notifications/{by_channel['slack']['id']}/acknowledge")
    assert ack_resp.status_code == 200
    assert ack_resp.json()["notification"]["acknowledged"] is True

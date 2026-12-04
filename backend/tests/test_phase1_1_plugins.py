"""Phase 1 Increment 1.1 tests: Modular CV detection plugins, geometry, calibration, and telemetry."""

from __future__ import annotations

from types import SimpleNamespace

from app.inference.plugins import (
    CameraCalibration,
    DetectionObject,
    DetectionPluginRegistry,
    FrameContext,
    PluginConfig,
)


def test_registry_catalog_and_honest_availability_labels():
    reg = DetectionPluginRegistry()
    catalog = {item["plugin_id"]: item for item in reg.catalog()}

    assert len(catalog) >= 24
    # Unconfigured specialized weights must be marked unavailable (never faked)
    for pid in ("ppe_helmet", "ppe_vest", "ppe_compliance", "smoke_fire"):
        assert catalog[pid]["availability"] == "unavailable"

    # Heuristic modules must be clearly marked experimental
    for pid in ("worker_fall", "forklift_proximity", "unsafe_vehicle", "accident_detection"):
        assert catalog[pid]["availability"] == "experimental"

    # Active geometry/COCO/operational modules
    for pid in ("restricted_zone", "line_crossing", "blocked_exit", "violence_detection", "people_counting"):
        assert catalog[pid]["availability"] == "active"


def test_perspective_homography_and_forklift_proximity():
    reg = DetectionPluginRegistry()
    # Map trapezoidal image view -> 10m x 10m ground plane
    cal = CameraCalibration(
        image_points=[(100, 400), (500, 400), (420, 150), (180, 150)],
        world_points_meters=[(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)],
    )
    reg.configure_camera(
        "cam-wh-1",
        "forklift_proximity",
        PluginConfig(
            enabled=True,
            confidence_threshold=0.4,
            min_duration_seconds=0.0,
            cooldown_seconds=10.0,
            severity="critical",
            params={"safety_distance_meters": 2.5},
        ),
    )

    # Forklift at (200, 400) -> ~(2.5m, 0m); worker at (250, 400) -> ~(3.75m, 0m) => 1.25m <= 2.5m
    ctx_close = FrameContext(
        camera_id="cam-wh-1",
        timestamp_sec=100.0,
        frame_width=640,
        frame_height=480,
        calibration=cal,
        detections=[
            DetectionObject(label="forklift", confidence=0.9, bbox=[170, 320, 230, 400], track_id=1),
            DetectionObject(label="person", confidence=0.9, bbox=[235, 310, 265, 400], track_id=2),
        ],
    )
    out = reg.evaluate_frame(ctx_close, plugin_ids=["forklift_proximity"])
    assert len(out["events"]) == 1
    assert out["events"][0].event_type == "FORKLIFT_PROXIMITY"
    assert out["events"][0].metadata["distance_meters"] < 2.5

    # Worker far away at (480, 400) -> ~9.5m away => no alert
    ctx_far = FrameContext(
        camera_id="cam-wh-1",
        timestamp_sec=120.0,
        frame_width=640,
        frame_height=480,
        calibration=cal,
        detections=[
            DetectionObject(label="forklift", confidence=0.9, bbox=[170, 320, 230, 400], track_id=1),
            DetectionObject(label="person", confidence=0.9, bbox=[465, 310, 495, 400], track_id=3),
        ],
    )
    out_far = reg.evaluate_frame(ctx_far, plugin_ids=["forklift_proximity"])
    assert out_far["events"] == []


def test_restricted_zone_temporal_verification_and_per_camera_isolation():
    reg = DetectionPluginRegistry()
    zone_cfg = PluginConfig(
        enabled=True,
        confidence_threshold=0.45,
        min_duration_seconds=2.0,
        cooldown_seconds=10.0,
        dedup_window_seconds=10.0,
        severity="high",
        params={"polygon": [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]], "zone_name": "Press Line"},
    )
    reg.configure_camera("cam-a", "restricted_zone", zone_cfg)
    reg.configure_camera(
        "cam-b",
        "restricted_zone",
        zone_cfg.model_copy(update={"enabled": False}),
    )

    person = DetectionObject(label="person", confidence=0.88, bbox=[300, 150, 340, 300], track_id=11)

    # t=10.0s & t=11.0s -> below min_duration_seconds (2.0s)
    r1 = reg.evaluate_frame(
        FrameContext(camera_id="cam-a", timestamp_sec=10.0, frame_width=640, frame_height=480, detections=[person]),
        plugin_ids=["restricted_zone"],
    )
    assert r1["events"] == []
    assert reg.evaluate_frame(
        FrameContext(camera_id="cam-a", timestamp_sec=11.0, frame_width=640, frame_height=480, detections=[person]),
        plugin_ids=["restricted_zone"],
    )["events"] == []

    # t=12.2s -> exceeds 2.0s -> triggers
    r2 = reg.evaluate_frame(
        FrameContext(camera_id="cam-a", timestamp_sec=12.2, frame_width=640, frame_height=480, detections=[person]),
        plugin_ids=["restricted_zone"],
    )
    assert len(r2["events"]) == 1
    assert r2["events"][0].event_type == "RESTRICTED_ZONE_INTRUSION"

    # t=3.0s -> suppressed by dedup/cooldown
    r3 = reg.evaluate_frame(
        FrameContext(camera_id="cam-a", timestamp_sec=13.0, frame_width=640, frame_height=480, detections=[person]),
        plugin_ids=["restricted_zone"],
    )
    assert r3["events"] == []

    # Disabled on cam-b -> never fires
    rb = reg.evaluate_frame(
        FrameContext(camera_id="cam-b", timestamp_sec=15.0, frame_width=640, frame_height=480, detections=[person]),
        plugin_ids=["restricted_zone"],
    )
    assert rb["events"] == []


def test_line_crossing_and_unattended_object():
    reg = DetectionPluginRegistry()
    reg.configure_camera(
        "cam-gate",
        "line_crossing",
        PluginConfig(
            enabled=True,
            min_duration_seconds=0.0,
            cooldown_seconds=0.0,
            dedup_window_seconds=0.0,
            params={"line": [[0.5, 0.0], [0.5, 1.0]], "direction": "any", "target_labels": ["person"]},
        ),
    )

    # Frame 1: left of x=320 (bottom center at 280, 300)
    reg.evaluate_frame(
        FrameContext(
            camera_id="cam-gate",
            timestamp_sec=1.0,
            frame_width=640,
            frame_height=480,
            detections=[DetectionObject(label="person", confidence=0.9, bbox=[260, 200, 300, 300], track_id=5)],
        ),
        plugin_ids=["line_crossing"],
    )
    # Frame 2: crossed to right of x=320 (bottom center at 360, 300)
    crossed = reg.evaluate_frame(
        FrameContext(
            camera_id="cam-gate",
            timestamp_sec=1.5,
            frame_width=640,
            frame_height=480,
            detections=[DetectionObject(label="person", confidence=0.9, bbox=[340, 200, 380, 300], track_id=5)],
        ),
        plugin_ids=["line_crossing"],
    )
    assert len(crossed["events"]) == 1
    assert crossed["events"][0].event_type == "LINE_CROSSING"

    # Unattended backpack: attended at t=0, unattended from t=5 to t=11
    reg.configure_camera(
        "cam-gate",
        "unattended_object",
        PluginConfig(enabled=True, min_duration_seconds=4.0, params={"owner_radius_meters": 2.0}),
    )
    bag = DetectionObject(label="backpack", confidence=0.85, bbox=[100, 200, 140, 240])
    owner = DetectionObject(label="person", confidence=0.9, bbox=[110, 150, 150, 250])

    assert reg.evaluate_frame(
        FrameContext(camera_id="cam-gate", timestamp_sec=1.0, detections=[bag, owner]),
        plugin_ids=["unattended_object"],
    )["events"] == []

    assert reg.evaluate_frame(
        FrameContext(camera_id="cam-gate", timestamp_sec=5.0, detections=[bag]),
        plugin_ids=["unattended_object"],
    )["events"] == []

    assert reg.evaluate_frame(
        FrameContext(camera_id="cam-gate", timestamp_sec=7.2, detections=[bag]),
        plugin_ids=["unattended_object"],
    )["events"] == []

    unattended = reg.evaluate_frame(
        FrameContext(camera_id="cam-gate", timestamp_sec=9.5, detections=[bag]),
        plugin_ids=["unattended_object"],
    )["events"]
    assert len(unattended) == 1
    assert unattended[0].event_type == "UNATTENDED_OBJECT"


def test_operational_counters_and_violence_plugin():
    reg = DetectionPluginRegistry()
    ctx = FrameContext(
        camera_id="cam-ops",
        timestamp_sec=1.0,
        detections=[
            DetectionObject(label="person", confidence=0.9, bbox=[10, 10, 40, 90]),
            DetectionObject(label="person", confidence=0.85, bbox=[60, 10, 90, 90]),
            DetectionObject(label="car", confidence=0.8, bbox=[200, 200, 300, 280]),
        ],
    )
    out = reg.evaluate_frame(ctx, plugin_ids=["people_counting", "vehicle_counting"])
    assert out["events"] == []
    metrics = {m.event_type: m.metadata for m in out["operational_metrics"]}
    assert metrics["METRIC_PEOPLE_COUNT"]["people_count"] == 2
    assert metrics["METRIC_PEOPLE_COUNT"]["biometric_free"] is True
    assert metrics["METRIC_VEHICLE_COUNT"]["vehicle_count"] == 1

    # ViolencePlugin wraps EventEngine cleanly
    def mk_track(tid, x):
        return SimpleNamespace(track_id=tid, is_confirmed=lambda: True, to_ltrb=lambda: [x - 20, 60, x + 20, 140])

    triggered = []
    for step in range(7):
        x = 100 + step * 15
        res = reg.evaluate_frame(
            FrameContext(camera_id="cam-ops", timestamp_sec=10.0 + step * 0.1, tracks=[mk_track(1, x), mk_track(2, x + 40)]),
            plugin_ids=["violence_detection"],
        )
        triggered.extend(res["events"])
    assert any(ev.event_type == "VIOLENCE" for ev in triggered)

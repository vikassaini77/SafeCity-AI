"""Phase 2 tests: Privacy redaction, retention, bounded queue, dedup/cooldown, analyzer, and CV regression."""

from __future__ import annotations

import asyncio
import os
import time
from types import SimpleNamespace

import numpy as np
import pytest

from app.config.settings import Settings
from app.inference.event_engine import EventEngine
from app.models.intelligence import ProviderCallResult
from app.services.incident_analyzer import analyze_candidate_incident
from app.services.incident_queue import IncidentQueueManager
from app.services.privacy_service import PrivacyRedactor, purge_expired_artifacts
from app.services.providers.base import ProviderUnavailableError
from app.services.providers.router import ProviderRouter
from app.utils import database


def _synthetic_frame(height: int = 240, width: int = 320) -> np.ndarray:
    rng = np.random.default_rng(42)
    frame = rng.integers(30, 220, size=(height, width, 3), dtype=np.uint8)
    return frame


def test_privacy_redactor_blurs_person_head_and_strips_metadata(tmp_path):
    settings = Settings(events_dir=str(tmp_path), privacy_redaction_enabled=True, privacy_blur_faces=True)
    redactor = PrivacyRedactor(settings)
    frame = _synthetic_frame()

    # Person bbox at [40, 20, 140, 200] -> head region [40, 20, 140, 70]
    res = redactor.redact_frame(frame, person_bboxes=[[40, 20, 140, 200]])
    assert res.redaction_applied is True
    assert res.faces_redacted >= 1
    assert res.data_uri.startswith("data:image/jpeg;base64,")

    # Blurred head region should have significantly lower pixel std-dev than original noise
    orig_head_std = float(np.std(frame[22:65, 42:138]))
    redacted_head_std = float(np.std(res.redacted_frame[22:65, 42:138]))
    assert redacted_head_std < orig_head_std * 0.5

    saved_web = redactor.save_redacted_bytes(res.jpeg_bytes, "VIOLENCE", events_dir=str(tmp_path))
    assert saved_web.startswith("/events/redacted/VIOLENCE/")


def test_retention_purge_deletes_only_expired_files(tmp_path):
    raw_dir = tmp_path / "VIOLENCE"
    red_dir = tmp_path / "redacted" / "VIOLENCE"
    raw_dir.mkdir(parents=True)
    red_dir.mkdir(parents=True)

    old_raw = raw_dir / "old.jpg"
    new_raw = raw_dir / "new.jpg"
    old_red = red_dir / "old_red.jpg"
    old_raw.write_bytes(b"1")
    new_raw.write_bytes(b"2")
    old_red.write_bytes(b"3")

    old_time = time.time() - (200 * 3600)
    os.utime(old_raw, (old_time, old_time))
    very_old_time = time.time() - (100 * 86400)
    os.utime(old_red, (very_old_time, very_old_time))

    summary = purge_expired_artifacts(
        events_dir=str(tmp_path),
        raw_retention_hours=168,
        incident_retention_days=90,
    )
    assert summary["raw_deleted"] == 1
    assert summary["redacted_deleted"] == 1
    assert not old_raw.exists()
    assert new_raw.exists()
    assert not old_red.exists()


@pytest.mark.asyncio
async def test_incident_queue_dedup_cooldown_and_backpressure(tmp_path, monkeypatch):
    database.init_db()
    monkeypatch.setenv("EVENTS_DIR", str(tmp_path))
    settings = Settings(
        events_dir=str(tmp_path),
        incident_queue_maxsize=2,
        incident_dedup_window_seconds=60.0,
        camera_cooldown_seconds=5.0,
        ai_max_concurrency=1,
    )
    q = IncidentQueueManager(settings)
    # Create queue manually without starting background workers so queue fills deterministically
    q._queue = asyncio.Queue(maxsize=2)
    q._running = True

    frame = _synthetic_frame()

    r1 = await q.enqueue(event_id=1, camera_id="cam-1", event_type="VIOLENCE", frames=[frame], track_ids=[1, 2])
    assert r1["queued"] is True

    # Same camera within cooldown -> skipped
    r2 = await q.enqueue(event_id=2, camera_id="cam-1", event_type="VIOLENCE", frames=[frame], track_ids=[1, 2])
    assert r2["queued"] is False
    assert r2["reason"] == "cooldown"

    # Different camera fills slot 2
    r3 = await q.enqueue(event_id=3, camera_id="cam-2", event_type="WEAPON_DETECTED", frames=[frame], track_ids=[3])
    assert r3["queued"] is True

    # Third camera overflows bounded queue -> dropped cleanly without blocking
    r4 = await q.enqueue(event_id=4, camera_id="cam-3", event_type="VIOLENCE", frames=[frame], track_ids=[4, 5])
    assert r4["queued"] is False
    assert r4["reason"] == "queue_full"
    assert q.stats()["dropped_full"] == 1

    # Verify deduplication directly when cooldown is 0
    settings_dedup = Settings(
        events_dir=str(tmp_path),
        incident_queue_maxsize=5,
        incident_dedup_window_seconds=60.0,
        camera_cooldown_seconds=0.0,
    )
    q2 = IncidentQueueManager(settings_dedup)
    q2._queue = asyncio.Queue(maxsize=5)
    q2._running = True
    d1 = await q2.enqueue(event_id=10, camera_id="cam-9", event_type="VIOLENCE", frames=[frame], track_ids=[2, 1])
    d2 = await q2.enqueue(event_id=11, camera_id="cam-9", event_type="VIOLENCE", frames=[frame], track_ids=[1, 2])
    assert d1["queued"] is True
    assert d2["queued"] is False
    assert d2["reason"] == "deduplicated"


@pytest.mark.asyncio
async def test_incident_analyzer_completed_degraded_and_unauthorized(tmp_path):
    database.init_db()
    frame = _synthetic_frame()

    class _SuccessProvider:
        name = "nvidia"
        def is_configured(self):
            return True
        async def generate(self, **kwargs):
            return ProviderCallResult(
                content='{"incident_summary": "Redacted altercation near entrance", "visible_observations": ["Two subjects in close contact"], "uncertainty_notes": ["Faces blurred for privacy"], "potential_hazards": ["Physical injury"], "recommended_actions": ["Dispatch guard"], "severity_assessment": "high", "human_review_required": true}',
                provider="nvidia",
                model="nvidia/nemotron-3.5-super-vl-120b-a12b",
                latency_ms=42.0,
            )

    settings = Settings(events_dir=str(tmp_path), nvidia_api_key="nvapi-mock")
    rec1 = database.create_intelligence_record("VIOLENCE", camera_id="cam-1", event_id=101)
    out1 = await analyze_candidate_incident(
        intel_id=rec1["id"],
        event_type="VIOLENCE",
        camera_id="cam-1",
        frames=[frame],
        person_bboxes=[[20, 20, 120, 200]],
        settings=settings,
        router=ProviderRouter(settings, providers={"nvidia": _SuccessProvider()}),
        broadcast=False,
    )
    assert out1["status"] == "completed"
    assert out1["provider"] == "nvidia"
    assert out1["redaction_applied"] is True
    assert out1["analysis"]["human_review_required"] is True
    assert out1["analysis"]["is_calibrated_probability"] is False

    # Degraded mode when NVIDIA API is unavailable
    class _DownProvider:
        name = "nvidia"
        def is_configured(self):
            return True
        async def generate(self, **kwargs):
            raise ProviderUnavailableError("NVIDIA API unreachable")

    rec2 = database.create_intelligence_record("WEAPON_DETECTED", camera_id="cam-2", event_id=102)
    out2 = await analyze_candidate_incident(
        intel_id=rec2["id"],
        event_type="WEAPON_DETECTED",
        camera_id="cam-2",
        frames=[frame],
        settings=settings,
        router=ProviderRouter(settings, providers={"nvidia": _DownProvider()}),
        broadcast=False,
    )
    assert out2["status"] == "degraded"
    assert out2["analysis"]["human_review_required"] is True
    assert "unreachable" in out2["error_message"].lower()

    # Unauthorized external VLM transmission
    settings_unauth = Settings(events_dir=str(tmp_path), external_vlm_authorized=False)
    rec3 = database.create_intelligence_record("VIOLENCE", camera_id="cam-3", event_id=103)
    out3 = await analyze_candidate_incident(
        intel_id=rec3["id"],
        event_type="VIOLENCE",
        camera_id="cam-3",
        frames=[frame],
        settings=settings_unauth,
        broadcast=False,
    )
    assert out3["status"] == "skipped"


def test_nonblocking_sync_enqueue_does_not_stall_cv_loop(tmp_path):
    database.init_db()
    loop = asyncio.new_event_loop()
    settings = Settings(events_dir=str(tmp_path), camera_cooldown_seconds=0.0, incident_dedup_window_seconds=0.0)
    q = IncidentQueueManager(settings)
    q._loop = loop
    q._queue = asyncio.Queue(maxsize=8)
    q._running = True

    frame = _synthetic_frame()
    t0 = time.perf_counter()
    res = q.enqueue_from_sync(event_id=200, camera_id="cam-rt", event_type="VIOLENCE", frames=[frame])
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    loop.close()

    assert res["queued"] is True
    assert elapsed_ms < 25.0


def test_event_engine_detection_regression():
    """Verify existing EventEngine violence detection behavior remains unchanged."""
    engine = EventEngine()

    def make_track(tid, cx, cy):
        return SimpleNamespace(
            track_id=tid,
            is_confirmed=lambda: True,
            to_ltrb=lambda: [cx - 20, cy - 40, cx + 20, cy + 40],
        )

    # Stationary close tracks should NOT trigger VIOLENCE
    for _ in range(8):
        events = engine.detect([make_track(1, 100, 100), make_track(2, 130, 100)])
        assert events == []

    # Fast close interaction for >= 5 frames MUST trigger VIOLENCE
    triggered = []
    for step in range(7):
        x = 100 + step * 15
        events = engine.detect([make_track(1, x, 100), make_track(2, x + 40, 100)])
        triggered.extend(events)

    assert any(ev["event"] == "VIOLENCE" and set(ev["tracks"]) == {1, 2} for ev in triggered)

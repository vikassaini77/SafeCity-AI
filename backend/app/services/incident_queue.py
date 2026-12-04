"""Bounded async event queue with deduplication, per-camera cooldowns, and optional Celery offload."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from app.config.settings import Settings, get_settings
from app.services.incident_analyzer import analyze_candidate_incident
from app.utils.database import create_intelligence_record, update_intelligence_record


@dataclass
class QueuedIncidentJob:
    """Payload queued from real-time CV or uploaded video pipelines."""

    intel_id: int
    event_id: Optional[int]
    camera_id: str
    event_type: str
    frames: List[np.ndarray]
    person_bboxes: List[List[float]] = field(default_factory=list)
    track_ids: List[Any] = field(default_factory=list)
    raw_snapshot_path: Optional[str] = None
    organization_id: str = "org-default"


class IncidentQueueManager:
    """
    Non-blocking bounded queue for asynchronous multimodal incident analysis.

    Protects the real-time CV loop via:
    - Bounded asyncio.Queue (never blocks CV thread; drops/skips when saturated)
    - Event deduplication window (camera_id + event_type + sorted track_ids)
    - Per-camera cooldowns
    - Worker concurrency bound (or optional Celery/Redis dispatch when configured)
    """

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._queue: Optional[asyncio.Queue[QueuedIncidentJob]] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._workers: List[asyncio.Task] = []
        self._running = False

        self._camera_last_enqueued: Dict[str, float] = {}
        self._dedup_last_seen: Dict[Tuple[str, str, Tuple[str, ...]], float] = {}

        self._metrics = {
            "enqueued": 0,
            "processed": 0,
            "deduplicated": 0,
            "cooldown_skipped": 0,
            "dropped_full": 0,
            "celery_dispatched": 0,
        }

    async def start(self) -> None:
        if self._running:
            return
        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue(maxsize=self.settings.incident_queue_maxsize)
        self._running = True
        worker_count = max(1, self.settings.ai_max_concurrency)
        self._workers = [
            asyncio.create_task(self._worker_loop(idx), name=f"incident-vlm-worker-{idx}")
            for idx in range(worker_count)
        ]

    async def stop(self) -> None:
        self._running = False
        for task in self._workers:
            task.cancel()
        if self._workers:
            await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()

    def _should_skip(
        self,
        camera_id: str,
        event_type: str,
        track_ids: Sequence[Any],
        organization_id: str = "org-default",
    ) -> Optional[str]:
        now = time.monotonic()
        scoped_cam = f"{organization_id}:{camera_id}"

        last_cam = self._camera_last_enqueued.get(scoped_cam)
        if last_cam is not None and (now - last_cam) < self.settings.camera_cooldown_seconds:
            self._metrics["cooldown_skipped"] += 1
            return "cooldown"

        track_sig = tuple(sorted(str(t) for t in track_ids))
        dedup_key = (scoped_cam, event_type, track_sig)
        last_dedup = self._dedup_last_seen.get(dedup_key)
        if last_dedup is not None and (now - last_dedup) < self.settings.incident_dedup_window_seconds:
            self._metrics["deduplicated"] += 1
            return "deduplicated"

        # Prune stale dedup entries opportunistically
        if len(self._dedup_last_seen) > 512:
            cutoff = now - self.settings.incident_dedup_window_seconds
            self._dedup_last_seen = {k: v for k, v in self._dedup_last_seen.items() if v >= cutoff}

        self._camera_last_enqueued[scoped_cam] = now
        self._dedup_last_seen[dedup_key] = now
        return None

    async def enqueue(
        self,
        *,
        event_id: Optional[int],
        camera_id: str,
        event_type: str,
        frames: Sequence[np.ndarray],
        person_bboxes: Optional[Sequence[Sequence[float]]] = None,
        track_ids: Optional[Sequence[Any]] = None,
        raw_snapshot_path: Optional[str] = None,
        organization_id: str = "org-default",
    ) -> Dict[str, Any]:
        """Attempt non-blocking enqueue of a candidate incident."""
        t_ids = list(track_ids or [])
        skip_reason = self._should_skip(camera_id, event_type, t_ids, organization_id=organization_id)
        if skip_reason is not None:
            return {"queued": False, "reason": skip_reason}

        # Optional Celery + Redis path if configured and available
        if self.settings.celery_enabled:
            try:
                from app.services.celery_tasks import dispatch_incident_to_celery

                record = create_intelligence_record(
                    event_type=event_type,
                    camera_id=camera_id,
                    event_id=event_id,
                    raw_snapshot_path=raw_snapshot_path,
                    status="queued",
                    retention_days=self.settings.incident_retention_days,
                    organization_id=organization_id,
                )
                dispatched = dispatch_incident_to_celery(
                    intel_id=record["id"],
                    event_type=event_type,
                    camera_id=camera_id,
                    raw_snapshot_path=raw_snapshot_path,
                    track_ids=t_ids,
                )
                if dispatched:
                    self._metrics["celery_dispatched"] += 1
                    self._metrics["enqueued"] += 1
                    return {"queued": True, "intel_id": record["id"], "backend": "celery"}
            except Exception:
                # Fall through cleanly to local async queue
                pass

        if self._queue is None:
            await self.start()

        record = create_intelligence_record(
            event_type=event_type,
            camera_id=camera_id,
            event_id=event_id,
            raw_snapshot_path=raw_snapshot_path,
            status="queued",
            retention_days=self.settings.incident_retention_days,
            organization_id=organization_id,
        )

        job = QueuedIncidentJob(
            intel_id=record["id"],
            event_id=event_id,
            camera_id=camera_id,
            event_type=event_type,
            frames=[f.copy() for f in frames[: self.settings.representative_frames_count]],
            person_bboxes=[list(map(float, b[:4])) for b in (person_bboxes or []) if len(b) >= 4],
            track_ids=t_ids,
            raw_snapshot_path=raw_snapshot_path,
            organization_id=organization_id,
        )

        assert self._queue is not None
        try:
            self._queue.put_nowait(job)
            self._metrics["enqueued"] += 1
            return {"queued": True, "intel_id": record["id"], "backend": "asyncio"}
        except asyncio.QueueFull:
            self._metrics["dropped_full"] += 1
            update_intelligence_record(
                record["id"],
                status="skipped",
                error_message="Incident analysis queue saturated; skipped to protect real-time FPS.",
            )
            return {"queued": False, "reason": "queue_full", "intel_id": record["id"]}

    def enqueue_from_sync(
        self,
        *,
        event_id: Optional[int],
        camera_id: str,
        event_type: str,
        frames: Sequence[np.ndarray],
        person_bboxes: Optional[Sequence[Sequence[float]]] = None,
        track_ids: Optional[Sequence[Any]] = None,
        raw_snapshot_path: Optional[str] = None,
        organization_id: str = "org-default",
    ) -> Dict[str, Any]:
        """
        Thread-safe non-blocking enqueue for background OpenCV threads (run_live_stream).
        Returns immediately without waiting on VLM inference.
        """
        if self._loop is None or not self._running:
            return {"queued": False, "reason": "queue_not_started"}

        t_ids = list(track_ids or [])
        skip_reason = self._should_skip(camera_id, event_type, t_ids, organization_id=organization_id)
        if skip_reason is not None:
            return {"queued": False, "reason": skip_reason}

        copied_frames = [f.copy() for f in frames[: self.settings.representative_frames_count]]
        copied_bboxes = [list(map(float, b[:4])) for b in (person_bboxes or []) if len(b) >= 4]

        def _put_on_loop() -> None:
            if self._queue is None:
                return
            record = create_intelligence_record(
                event_type=event_type,
                camera_id=camera_id,
                event_id=event_id,
                raw_snapshot_path=raw_snapshot_path,
                status="queued",
                retention_days=self.settings.incident_retention_days,
                organization_id=organization_id,
            )
            job = QueuedIncidentJob(
                intel_id=record["id"],
                event_id=event_id,
                camera_id=camera_id,
                event_type=event_type,
                frames=copied_frames,
                person_bboxes=copied_bboxes,
                track_ids=t_ids,
                raw_snapshot_path=raw_snapshot_path,
                organization_id=organization_id,
            )
            try:
                self._queue.put_nowait(job)
                self._metrics["enqueued"] += 1
            except asyncio.QueueFull:
                self._metrics["dropped_full"] += 1
                update_intelligence_record(
                    record["id"],
                    status="skipped",
                    error_message="Incident analysis queue saturated; skipped to protect real-time FPS.",
                )

        try:
            self._loop.call_soon_threadsafe(_put_on_loop)
            return {"queued": True, "backend": "asyncio_threadsafe"}
        except RuntimeError:
            return {"queued": False, "reason": "event_loop_closed"}

    async def _worker_loop(self, worker_idx: int) -> None:
        assert self._queue is not None
        while self._running:
            try:
                job = await self._queue.get()
            except asyncio.CancelledError:
                break

            try:
                await analyze_candidate_incident(
                    intel_id=job.intel_id,
                    event_type=job.event_type,
                    camera_id=job.camera_id,
                    frames=job.frames,
                    person_bboxes=job.person_bboxes,
                    track_ids=job.track_ids,
                    raw_snapshot_path=job.raw_snapshot_path,
                    settings=self.settings,
                    organization_id=job.organization_id,
                )
                self._metrics["processed"] += 1
            except Exception as exc:
                update_intelligence_record(
                    job.intel_id,
                    status="failed",
                    error_message=f"Worker {worker_idx} error: {exc}",
                )
            finally:
                self._queue.task_done()

    def stats(self) -> Dict[str, Any]:
        return {
            **self._metrics,
            "running": self._running,
            "queue_depth": self._queue.qsize() if self._queue is not None else 0,
            "max_queue_size": self.settings.incident_queue_maxsize,
            "active_workers": len(self._workers),
            "celery_enabled": self.settings.celery_enabled,
        }


incident_queue = IncidentQueueManager()

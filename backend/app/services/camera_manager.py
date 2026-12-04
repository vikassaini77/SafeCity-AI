"""Multi-camera isolated stream manager with bounded buffers, auto-reconnect, and health telemetry."""

from __future__ import annotations

import asyncio
import collections
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from app.inference.event_engine import EventEngine
from app.inference.plugins import (
    CameraCalibration,
    DetectionObject,
    FrameContext,
    detection_registry,
)
from app.inference.tracker import Tracker
from app.services.incident_queue import incident_queue
from app.services.rule_engine import rule_evaluator
from app.utils.clip_saver import save_frame
from app.utils.database import (
    add_event_to_db,
    get_camera_db,
    list_cameras_db,
    update_camera_health_db,
)
from app.utils.security import mask_stream_url, validate_camera_source
from app.utils.sms import send_sms_alert
from app.utils.socket_manager import manager


class SyntheticDemoCapture:
    """Authorized OpenCV-compatible synthetic stream for pilot demonstrations without CCTV footage."""

    def __init__(self, stream_url: str, width: int = 640, height: int = 480) -> None:
        self.stream_url = stream_url
        self.width = width
        self.height = height
        self._opened = True
        self._frame_idx = 0

    def isOpened(self) -> bool:
        return self._opened

    def get(self, prop_id: int) -> float:
        if prop_id == cv2.CAP_PROP_FRAME_WIDTH:
            return float(self.width)
        if prop_id == cv2.CAP_PROP_FRAME_HEIGHT:
            return float(self.height)
        if prop_id == cv2.CAP_PROP_FPS:
            return 10.0
        return 0.0

    def read(self) -> Tuple[bool, np.ndarray]:
        if not self._opened:
            return False, np.zeros((self.height, self.width, 3), dtype=np.uint8)
        frame = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        frame[:] = (22, 28, 42)
        # Restricted zone overlay + simulated target boxes
        cv2.rectangle(frame, (40, 120), (310, 430), (0, 80, 180), 2)
        cv2.putText(frame, "RESTRICTED ZONE", (48, 112), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 180, 255), 1)
        shift = (self._frame_idx * 12) % 360
        cv2.rectangle(frame, (80 + shift, 210), (140 + shift, 340), (0, 210, 120), -1)
        cv2.putText(
            frame,
            f"AUTHORIZED DEMO: {self.stream_url} #{self._frame_idx}",
            (20, 36),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (255, 255, 255),
            2,
        )
        self._frame_idx += 1
        time.sleep(0.08)
        return True, frame

    def release(self) -> None:
        self._opened = False


def _open_capture(source_type: str, stream_url: str) -> Any:
    if source_type == "demo":
        return SyntheticDemoCapture(stream_url)
    if source_type == "usb":
        return cv2.VideoCapture(int(stream_url))
    return cv2.VideoCapture(stream_url)


def _parse_resolution(resolution: str) -> Optional[Tuple[int, int]]:
    try:
        w_str, h_str = resolution.lower().split("x", 1)
        w, h = int(w_str.strip()), int(h_str.strip())
        if 64 <= w <= 3840 and 64 <= h <= 2160:
            return w, h
    except Exception:
        pass
    return None


class CameraWorker:
    """Isolated per-camera stream reader + inference worker with bounded buffer & auto-reconnect."""

    def __init__(
        self,
        camera_record: Dict[str, Any],
        stream_url: str,
        *,
        capture_factory: Callable[[str, str], Any] = _open_capture,
        detector_fn: Optional[Callable[[np.ndarray], Tuple[List[dict], List[dict]]]] = None,
        loop: Optional[asyncio.AbstractEventLoop] = None,
        reconnect_base_sec: float = 1.0,
        reconnect_max_sec: float = 30.0,
    ) -> None:
        self.camera_id: str = camera_record["id"]
        self.organization_id: str = camera_record.get("organization_id") or "org-default"
        self.camera_name: str = camera_record["name"]
        self.source_type: str = camera_record["source_type"]
        self.stream_url: str = stream_url
        self.resolution: str = camera_record.get("resolution", "1280x720")
        self.target_fps: float = max(1.0, float(camera_record.get("target_fps", 10.0)))
        self.calibration = CameraCalibration(**(camera_record.get("calibration") or {}))
        self.inference_config: Dict[str, Any] = camera_record.get("inference_config") or {}

        self._capture_factory = capture_factory
        self._detector_fn = detector_fn
        self._loop = loop
        self._reconnect_base = reconnect_base_sec
        self._reconnect_max = reconnect_max_sec

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._frame_buffer: collections.deque = collections.deque(maxlen=4)
        self._latest_jpeg: Optional[bytes] = None
        self._jpeg_lock = threading.Lock()

        self.tracker = Tracker()
        self.event_engine = EventEngine()

        self.status: str = "offline"
        self.fps: float = 0.0
        self.latency_ms: float = 0.0
        self.uptime_pct: float = 100.0
        self.reconnect_count: int = 0
        self.last_error: Optional[str] = None
        self._total_cycles: int = 0
        self._online_cycles: int = 0
        self._last_alert_times: Dict[str, float] = {}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name=f"cam-worker-{self.camera_id}",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self.status = "offline"
        self._persist_health()

    def get_latest_jpeg(self) -> Optional[bytes]:
        with self._jpeg_lock:
            return self._latest_jpeg

    def health_snapshot(self) -> Dict[str, Any]:
        return {
            "camera_id": self.camera_id,
            "name": self.camera_name,
            "status": self.status,
            "fps": round(self.fps, 2),
            "latency_ms": round(self.latency_ms, 2),
            "uptime_pct": round(self.uptime_pct, 2),
            "reconnect_count": self.reconnect_count,
            "last_error": self.last_error,
            "buffer_depth": len(self._frame_buffer),
        }

    def _emit_ws(self, payload: Dict[str, Any]) -> None:
        if self._loop is None or self._loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(
                manager.broadcast(payload, organization_id=self.organization_id),
                self._loop,
            )
        except Exception:
            pass

    def _persist_health(self) -> None:
        try:
            update_camera_health_db(
                self.camera_id,
                status=self.status,
                fps=self.fps,
                latency_ms=self.latency_ms,
                uptime_pct=self.uptime_pct,
                reconnect_count=self.reconnect_count,
                last_error=self.last_error,
            )
        except Exception:
            pass

    def _set_status(self, new_status: str, error: Optional[str] = None) -> None:
        prev = self.status
        self.status = new_status
        self.last_error = error
        self._persist_health()
        if prev != new_status and new_status in {"offline", "online", "degraded"}:
            self._emit_ws(
                {
                    "type": "CAMERA_STATUS",
                    "camera_id": self.camera_id,
                    "camera_name": self.camera_name,
                    "status": new_status,
                    "error": error,
                }
            )

    def _run_loop(self) -> None:
        backoff = self._reconnect_base
        min_interval = 1.0 / self.target_fps
        last_processed_at = 0.0
        frame_idx = 0

        while not self._stop_event.is_set():
            cap = None
            try:
                cap = self._capture_factory(self.source_type, self.stream_url)
                if cap is None or not cap.isOpened():
                    raise RuntimeError("Failed to open video stream")

                backoff = self._reconnect_base
                self._set_status("online", error=None)

                while not self._stop_event.is_set():
                    self._total_cycles += 1
                    ret, frame = cap.read()
                    if not ret or frame is None:
                        raise RuntimeError("Frame read failed / stream dropped")

                    self._online_cycles += 1
                    self.uptime_pct = (self._online_cycles / max(1, self._total_cycles)) * 100.0

                    now = time.monotonic()
                    if (now - last_processed_at) < min_interval:
                        # Bounded buffer holds latest frame without blocking capture
                        self._frame_buffer.append(frame)
                        time.sleep(0.005)
                        continue

                    t0 = time.perf_counter()
                    target_wh = _parse_resolution(self.resolution)
                    if target_wh and (frame.shape[1], frame.shape[0]) != target_wh:
                        frame = cv2.resize(frame, target_wh)

                    self._frame_buffer.append(frame)
                    self._process_frame(frame, frame_idx=frame_idx, timestamp_sec=now)
                    frame_idx += 1

                    proc_ms = (time.perf_counter() - t0) * 1000.0
                    dt = max(1e-3, now - last_processed_at) if last_processed_at else min_interval
                    self.fps = 1.0 / dt
                    self.latency_ms = proc_ms
                    last_processed_at = now

                    if frame_idx % 10 == 0:
                        self._persist_health()

            except Exception as exc:
                self._total_cycles += 1
                self.uptime_pct = (self._online_cycles / max(1, self._total_cycles)) * 100.0
                self.reconnect_count += 1
                self._set_status("offline", error=str(exc))
                if self._stop_event.wait(backoff):
                    break
                backoff = min(self._reconnect_max, backoff * 2.0)
            finally:
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass

    def _process_frame(self, frame: np.ndarray, *, frame_idx: int, timestamp_sec: float) -> None:
        person_detections: List[dict] = []
        immediate_events: List[dict] = []
        extra_detections: List[dict] = []

        if self._detector_fn is not None:
            raw_out = self._detector_fn(frame)
            if isinstance(raw_out, tuple) and len(raw_out) == 3:
                person_detections, immediate_events, extra_detections = raw_out
            else:
                person_detections, immediate_events = raw_out

        tracks = self.tracker.update(person_detections, frame)
        kinematic_events = self.event_engine.detect(tracks)

        det_objs: List[DetectionObject] = []
        for p in person_detections:
            det_objs.append(
                DetectionObject(
                    label="person",
                    class_id=0,
                    confidence=float(p.get("confidence", 0.9)),
                    bbox=[float(v) for v in p["bbox"][:4]],
                )
            )
        for ext in extra_detections:
            det_objs.append(
                DetectionObject(
                    label=str(ext.get("label", "vehicle")),
                    class_id=ext.get("class_id"),
                    confidence=float(ext.get("confidence", 0.7)),
                    bbox=[float(v) for v in ext["bbox"][:4]],
                )
            )
        for ev in immediate_events:
            lbl = "knife" if ev.get("event") == "WEAPON_DETECTED" else "backpack"
            det_objs.append(
                DetectionObject(
                    label=lbl,
                    confidence=float(ev.get("confidence", 0.7)),
                    bbox=[float(v) for v in ev["bbox"][:4]],
                )
            )

        ctx = FrameContext(
            camera_id=self.camera_id,
            frame_index=frame_idx,
            timestamp_sec=timestamp_sec,
            frame_width=frame.shape[1],
            frame_height=frame.shape[0],
            detections=det_objs,
            tracks=tracks,
            calibration=self.calibration,
        )
        enabled_plugins = self.inference_config.get("enabled_plugins")
        plugin_out = detection_registry.evaluate_frame(ctx, plugin_ids=enabled_plugins)
        rule_events = rule_evaluator.evaluate_camera_rules(
            self.camera_id,
            ctx,
            organization_id=self.organization_id,
        )

        candidate_events: List[Dict[str, Any]] = []
        for ev in kinematic_events + immediate_events:
            candidate_events.append(
                {
                    "event": ev["event"],
                    "tracks": ev.get("tracks", []),
                    "bbox": ev.get("bbox"),
                }
            )
        for pev in list(plugin_out["events"]) + rule_events:
            if pev.event_type not in {c["event"] for c in candidate_events}:
                candidate_events.append(
                    {
                        "event": pev.event_type,
                        "tracks": pev.track_ids,
                        "bbox": pev.bbox,
                    }
                )

        # Draw detections on preview frame
        annotated = frame.copy()
        for trk in tracks:
            if not trk.is_confirmed():
                continue
            x1, y1, x2, y2 = map(int, trk.to_ltrb())
            cv2.rectangle(annotated, (x1, y1), (x2, y2), (255, 255, 0), 2)
            cv2.putText(
                annotated,
                f"ID:{trk.track_id}",
                (x1, max(12, y1 - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (255, 255, 0),
                2,
            )

        ok, jpg = cv2.imencode(".jpg", annotated)
        if ok:
            with self._jpeg_lock:
                self._latest_jpeg = jpg.tobytes()

        # Emit candidate events non-blockingly
        now_wall = time.time()
        cooldown = float(self.inference_config.get("cooldown_seconds", 5.0))
        person_bboxes = [d["bbox"] for d in person_detections]
        for ev in candidate_events:
            e_type = ev["event"]
            if (now_wall - self._last_alert_times.get(e_type, 0.0)) < cooldown:
                continue
            self._last_alert_times[e_type] = now_wall

            snap = save_frame(annotated, e_type)
            web_snap = f"/events/{e_type}/{snap}" if snap else ""
            track_ids = ev.get("tracks", [])
            event_id = add_event_to_db(
                e_type,
                web_snap,
                track_ids,
                camera_id=self.camera_id,
                organization_id=self.organization_id,
            )

            rep_frames = list(self._frame_buffer)[-3:] or [annotated]
            incident_queue.enqueue_from_sync(
                event_id=event_id,
                camera_id=self.camera_id,
                event_type=e_type,
                frames=rep_frames,
                person_bboxes=person_bboxes,
                track_ids=track_ids,
                raw_snapshot_path=web_snap,
                organization_id=self.organization_id,
            )
            self._emit_ws(
                {
                    "type": "NEW_ALERT",
                    "organization_id": self.organization_id,
                    "event_id": event_id,
                    "camera_id": self.camera_id,
                    "camera_name": self.camera_name,
                    "event_type": e_type,
                    "path": web_snap,
                }
            )
            if e_type.upper() in {"VIOLENCE", "WEAPON_DETECTED", "WORKER_FALL", "FORKLIFT_PROXIMITY"}:
                send_sms_alert(e_type, camera_id=self.camera_id)


class CameraManager:
    """Supervises isolated CameraWorker instances across all registered cameras."""

    def __init__(self) -> None:
        self._workers: Dict[str, CameraWorker] = {}
        self._lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._detector_lock = threading.Lock()
        self._shared_detector = None

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def _get_detector_fn(self) -> Callable[[np.ndarray], Any]:
        def _infer(frame: np.ndarray) -> Any:
            with self._detector_lock:
                if self._shared_detector is None:
                    from app.inference.onnx_detector import create_detector

                    self._shared_detector = create_detector()
                if hasattr(self._shared_detector, "infer_full"):
                    return self._shared_detector.infer_full(frame)
                return self._shared_detector.infer(frame)

        return _infer

    def start_camera(
        self,
        camera_id: str,
        *,
        organization_id: Optional[str] = None,
        capture_factory: Callable[[str, str], Any] = _open_capture,
        detector_fn: Optional[Callable[[np.ndarray], Tuple[List[dict], List[dict]]]] = None,
    ) -> Dict[str, Any]:
        record = get_camera_db(
            camera_id,
            include_decrypted_url=True,
            organization_id=organization_id,
        )
        if not record:
            raise KeyError(f"Camera not found: {camera_id}")
        if record.get("maintenance_mode"):
            raise ValueError("Camera is in maintenance mode.")

        with self._lock:
            existing = self._workers.get(camera_id)
            if existing and existing._thread and existing._thread.is_alive():
                return existing.health_snapshot()

            worker = CameraWorker(
                record,
                record["_decrypted_stream_url"],
                capture_factory=capture_factory,
                detector_fn=detector_fn or self._get_detector_fn(),
                loop=self._loop,
            )
            self._workers[camera_id] = worker
            worker.start()
            return worker.health_snapshot()

    def stop_camera(self, camera_id: str, *, organization_id: Optional[str] = None) -> Dict[str, Any]:
        if organization_id is not None:
            record = get_camera_db(camera_id, organization_id=organization_id)
            if not record:
                raise KeyError(f"Camera not found: {camera_id}")
        with self._lock:
            worker = self._workers.pop(camera_id, None)
        if worker:
            worker.stop()
            return worker.health_snapshot()
        return {"camera_id": camera_id, "status": "offline"}

    def stop_all(self) -> None:
        with self._lock:
            workers = list(self._workers.values())
            self._workers.clear()
        for w in workers:
            w.stop()

    def get_worker(self, camera_id: str, organization_id: Optional[str] = None) -> Optional[CameraWorker]:
        with self._lock:
            worker = self._workers.get(camera_id)
            if worker and organization_id is not None and worker.organization_id != organization_id:
                return None
            return worker

    def get_health_summary(self, organization_id: Optional[str] = None) -> List[Dict[str, Any]]:
        cameras = list_cameras_db(organization_id=organization_id)
        out: List[Dict[str, Any]] = []
        for cam in cameras:
            worker = self.get_worker(cam["id"])
            if worker:
                out.append({**cam, **worker.health_snapshot()})
            else:
                out.append(cam)
        return out

    def test_connection(
        self,
        source_type: str,
        stream_url: str,
        *,
        capture_factory: Callable[[str, str], Any] = _open_capture,
    ) -> Dict[str, Any]:
        validated = validate_camera_source(source_type, stream_url)
        if source_type == "demo":
            return {
                "reachable": True,
                "source_type": source_type,
                "masked_url": mask_stream_url(validated),
                "width": 1280,
                "height": 720,
                "fps": 30.0,
                "latency_ms": 1.0,
            }

        t0 = time.perf_counter()
        cap = None
        try:
            cap = capture_factory(source_type, validated)
            if cap is None or not cap.isOpened():
                return {
                    "reachable": False,
                    "source_type": source_type,
                    "masked_url": mask_stream_url(validated),
                    "error": "Unable to open stream.",
                }
            ret, frame = cap.read()
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if not ret or frame is None:
                return {
                    "reachable": False,
                    "source_type": source_type,
                    "masked_url": mask_stream_url(validated),
                    "latency_ms": latency_ms,
                    "error": "Connected, but failed to decode an initial frame.",
                }
            return {
                "reachable": True,
                "source_type": source_type,
                "masked_url": mask_stream_url(validated),
                "width": int(frame.shape[1]),
                "height": int(frame.shape[0]),
                "fps": round(float(cap.get(cv2.CAP_PROP_FPS) or 0.0), 2),
                "latency_ms": latency_ms,
            }
        except Exception as exc:
            return {
                "reachable": False,
                "source_type": source_type,
                "masked_url": mask_stream_url(validated),
                "error": str(exc),
            }
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass


camera_manager = CameraManager()

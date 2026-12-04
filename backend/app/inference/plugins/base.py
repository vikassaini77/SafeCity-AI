"""Base abstractions, temporal verification, cooldowns, deduplication, and telemetry for CV plugins."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from app.inference.plugins.geometry import CameraCalibration

PluginStatus = Literal["active", "experimental", "unavailable"]
PluginCategory = Literal["industrial_safety", "security", "operational"]
SeverityLevel = Literal["low", "medium", "high", "critical"]


class PluginConfig(BaseModel):
    """Per-plugin and per-camera tunable configuration."""

    enabled: bool = True
    confidence_threshold: float = Field(default=0.45, ge=0.05, le=0.99)
    min_duration_seconds: float = Field(default=0.0, ge=0.0, le=300.0)
    max_gap_seconds: float = Field(default=3.0, ge=0.2, le=60.0)
    cooldown_seconds: float = Field(default=10.0, ge=0.0, le=600.0)
    dedup_window_seconds: float = Field(default=10.0, ge=0.0, le=600.0)
    severity: SeverityLevel = "medium"
    model_version: str = "yolov8n-coco-1.0"
    params: Dict[str, Any] = Field(default_factory=dict)


class DetectionObject(BaseModel):
    """Normalized detection passed into detection plugins."""

    label: str
    class_id: Optional[int] = None
    confidence: float
    bbox: List[float]
    track_id: Optional[Any] = None
    keypoints: Optional[List[List[float]]] = None


class FrameContext(BaseModel):
    """Immutable per-frame snapshot supplied to every enabled detection plugin."""

    camera_id: str = "cam-main"
    frame_index: int = 0
    timestamp_sec: float = Field(default_factory=time.monotonic)
    frame_width: int = 640
    frame_height: int = 480
    detections: List[DetectionObject] = Field(default_factory=list)
    tracks: List[Any] = Field(default_factory=list)
    calibration: CameraCalibration = Field(default_factory=CameraCalibration)

    model_config = {"arbitrary_types_allowed": True}


class CandidateSignal(BaseModel):
    """Raw plugin detection before temporal verification, cooldowns, and deduplication."""

    event_type: str
    subject_key: str
    confidence: float = 0.0
    track_ids: List[Any] = Field(default_factory=list)
    bbox: Optional[List[float]] = None
    severity_override: Optional[SeverityLevel] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    is_operational_metric: bool = False


class PluginEvent(BaseModel):
    """Verified event or operational metric emitted by a plugin."""

    plugin_id: str
    event_type: str
    category: PluginCategory
    severity: SeverityLevel
    confidence: float
    camera_id: str
    track_ids: List[Any] = Field(default_factory=list)
    bbox: Optional[List[float]] = None
    model_version: str
    availability: PluginStatus
    requires_human_review: bool = True
    is_operational_metric: bool = False
    metadata: Dict[str, Any] = Field(default_factory=dict)


@dataclass
class PluginTelemetry:
    invocations: int = 0
    events_emitted: int = 0
    cooldown_suppressed: int = 0
    dedup_suppressed: int = 0
    total_latency_ms: float = 0.0
    last_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        avg_ms = (self.total_latency_ms / self.invocations) if self.invocations else 0.0
        return {
            "invocations": self.invocations,
            "events_emitted": self.events_emitted,
            "cooldown_suppressed": self.cooldown_suppressed,
            "dedup_suppressed": self.dedup_suppressed,
            "avg_latency_ms": round(avg_ms, 3),
            "last_error": self.last_error,
        }


class BaseDetectionPlugin(ABC):
    """
    Base class for all SafeCity AI detection plugins.

    Provides uniform:
    - Enable/disable & per-camera configuration
    - Temporal persistence verification (min_duration_seconds)
    - Cooldown & deduplication tracking
    - Performance latency telemetry
    """

    plugin_id: str
    display_name: str
    category: PluginCategory
    availability: PluginStatus = "active"
    availability_note: str = ""
    default_config: PluginConfig = PluginConfig()

    def __init__(self, config: Optional[PluginConfig] = None) -> None:
        self.base_config = config or self.default_config.model_copy(deep=True)
        self.camera_configs: Dict[str, PluginConfig] = {}
        self.telemetry = PluginTelemetry()

        # State keyed by (camera_id, subject_key)
        self._first_seen: Dict[Tuple[str, str], float] = {}
        self._last_seen: Dict[Tuple[str, str], float] = {}
        self._last_emitted_cam: Dict[str, float] = {}
        self._last_dedup: Dict[Tuple[str, str], float] = {}

    def get_config(self, camera_id: str) -> PluginConfig:
        return self.camera_configs.get(camera_id, self.base_config)

    def set_camera_config(self, camera_id: str, config: PluginConfig) -> None:
        self.camera_configs[camera_id] = config

    def info(self) -> Dict[str, Any]:
        return {
            "plugin_id": self.plugin_id,
            "display_name": self.display_name,
            "category": self.category,
            "availability": self.availability,
            "availability_note": self.availability_note,
            "default_config": self.base_config.model_dump(),
            "telemetry": self.telemetry.to_dict(),
        }

    @abstractmethod
    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        """Return candidate signals for the current frame."""

    def process(self, ctx: FrameContext) -> List[PluginEvent]:
        cfg = self.get_config(ctx.camera_id)
        if not cfg.enabled:
            return []
        if self.availability == "unavailable":
            return []

        t0 = time.perf_counter()
        self.telemetry.invocations += 1
        emitted: List[PluginEvent] = []

        try:
            signals = self._evaluate(ctx, cfg)
            now = ctx.timestamp_sec
            active_keys = set()

            for sig in signals:
                state_key = (ctx.camera_id, sig.subject_key)
                active_keys.add(state_key)

                # Reset duration if subject disappeared for > max_gap_seconds
                prev_seen = self._last_seen.get(state_key)
                if prev_seen is None or (now - prev_seen) > cfg.max_gap_seconds:
                    self._first_seen[state_key] = now
                self._last_seen[state_key] = now

                if sig.is_operational_metric:
                    emitted.append(
                        PluginEvent(
                            plugin_id=self.plugin_id,
                            event_type=sig.event_type,
                            category=self.category,
                            severity=sig.severity_override or cfg.severity,
                            confidence=sig.confidence,
                            camera_id=ctx.camera_id,
                            track_ids=sig.track_ids,
                            bbox=sig.bbox,
                            model_version=cfg.model_version,
                            availability=self.availability,
                            requires_human_review=False,
                            is_operational_metric=True,
                            metadata=sig.metadata,
                        )
                    )
                    self.telemetry.events_emitted += 1
                    continue

                elapsed = now - self._first_seen[state_key]
                if elapsed < cfg.min_duration_seconds:
                    continue

                last_dedup = self._last_dedup.get(state_key)
                if last_dedup is not None and (now - last_dedup) < cfg.dedup_window_seconds:
                    self.telemetry.dedup_suppressed += 1
                    continue

                last_cam = self._last_emitted_cam.get(ctx.camera_id)
                if last_cam is not None and (now - last_cam) < cfg.cooldown_seconds:
                    self.telemetry.cooldown_suppressed += 1
                    continue

                self._last_dedup[state_key] = now
                self._last_emitted_cam[ctx.camera_id] = now

                emitted.append(
                    PluginEvent(
                        plugin_id=self.plugin_id,
                        event_type=sig.event_type,
                        category=self.category,
                        severity=sig.severity_override or cfg.severity,
                        confidence=sig.confidence,
                        camera_id=ctx.camera_id,
                        track_ids=sig.track_ids,
                        bbox=sig.bbox,
                        model_version=cfg.model_version,
                        availability=self.availability,
                        requires_human_review=True,
                        is_operational_metric=False,
                        metadata={**sig.metadata, "observed_duration_sec": round(elapsed, 2)},
                    )
                )
                self.telemetry.events_emitted += 1

            # Clean stale duration entries not active in this frame
            stale = [
                k for k, ts in self._last_seen.items()
                if k[0] == ctx.camera_id and k not in active_keys and (now - ts) > 2.0
            ]
            for k in stale:
                self._first_seen.pop(k, None)
                self._last_seen.pop(k, None)

        except Exception as exc:
            self.telemetry.last_error = str(exc)
        finally:
            self.telemetry.total_latency_ms += (time.perf_counter() - t0) * 1000.0

        return emitted

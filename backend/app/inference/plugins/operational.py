"""Non-biometric operational intelligence plugins (counts, queues, bays, parking, traffic flow)."""

from __future__ import annotations

from typing import Dict, List, Tuple

from app.inference.plugins.base import (
    BaseDetectionPlugin,
    CandidateSignal,
    FrameContext,
    PluginConfig,
)
from app.inference.plugins.geometry import bbox_center, detections_in_polygon


class VehicleCountingPlugin(BaseDetectionPlugin):
    plugin_id = "vehicle_counting"
    display_name = "Vehicle Counting"
    category = "operational"
    availability = "active"
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.4,
        severity="low",
        model_version="yolov8n-coco-1.0",
        params={"vehicle_labels": ["car", "truck", "bus", "motorcycle", "forklift"]},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        labels = {lbl.lower() for lbl in cfg.params.get("vehicle_labels", ["car", "truck", "bus", "motorcycle", "forklift"])}
        count = sum(1 for d in ctx.detections if d.confidence >= cfg.confidence_threshold and d.label.lower() in labels)
        return [
            CandidateSignal(
                event_type="METRIC_VEHICLE_COUNT",
                subject_key="metric:vehicles",
                confidence=1.0,
                is_operational_metric=True,
                metadata={"vehicle_count": count},
            )
        ]


class PeopleCountingPlugin(BaseDetectionPlugin):
    plugin_id = "people_counting"
    display_name = "Aggregate People Counting (Non-Biometric)"
    category = "operational"
    availability = "active"
    availability_note = "Privacy-preserving aggregate count only; no biometric features or identity profiling."
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.4,
        severity="low",
        model_version="yolov8n-coco-1.0",
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        count = sum(1 for d in ctx.detections if d.confidence >= cfg.confidence_threshold and d.label.lower() == "person")
        return [
            CandidateSignal(
                event_type="METRIC_PEOPLE_COUNT",
                subject_key="metric:people",
                confidence=1.0,
                is_operational_metric=True,
                metadata={"people_count": count, "biometric_free": True},
            )
        ]


class QueueLengthPlugin(BaseDetectionPlugin):
    plugin_id = "queue_length"
    display_name = "Queue Length Estimation"
    category = "operational"
    availability = "active"
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.4,
        severity="low",
        model_version="yolov8n-zone-1.0",
        params={"polygon": []},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        polygon = cfg.params.get("polygon") or []
        if polygon:
            hits = detections_in_polygon(
                [d.model_dump() for d in ctx.detections],
                polygon,
                ctx.frame_width,
                ctx.frame_height,
                cfg.confidence_threshold,
                target_labels=["person"],
            )
            length = len(hits)
        else:
            length = sum(1 for d in ctx.detections if d.label.lower() == "person" and d.confidence >= cfg.confidence_threshold)

        return [
            CandidateSignal(
                event_type="METRIC_QUEUE_LENGTH",
                subject_key="metric:queue",
                confidence=1.0,
                is_operational_metric=True,
                metadata={"queue_length": length},
            )
        ]


class ParkingOccupancyPlugin(BaseDetectionPlugin):
    plugin_id = "parking_occupancy"
    display_name = "Parking Occupancy"
    category = "operational"
    availability = "active"
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.4,
        severity="low",
        model_version="yolov8n-zone-1.0",
        params={"total_slots": 20, "vehicle_labels": ["car", "truck", "motorcycle"]},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        total = max(1, int(cfg.params.get("total_slots", 20)))
        labels = {lbl.lower() for lbl in cfg.params.get("vehicle_labels", ["car", "truck", "motorcycle"])}
        occupied = sum(1 for d in ctx.detections if d.confidence >= cfg.confidence_threshold and d.label.lower() in labels)
        return [
            CandidateSignal(
                event_type="METRIC_PARKING_OCCUPANCY",
                subject_key="metric:parking",
                confidence=1.0,
                is_operational_metric=True,
                metadata={
                    "occupied_slots": occupied,
                    "total_slots": total,
                    "occupancy_pct": round(min(100.0, (occupied / total) * 100.0), 1),
                },
            )
        ]


class LoadingBayActivityPlugin(BaseDetectionPlugin):
    plugin_id = "loading_bay_activity"
    display_name = "Loading Bay Activity"
    category = "operational"
    availability = "active"
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.4,
        severity="low",
        model_version="yolov8n-zone-1.0",
        params={"polygon": []},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        polygon = cfg.params.get("polygon") or []
        labels = ["person", "truck", "forklift", "car"]
        if polygon:
            hits = detections_in_polygon(
                [d.model_dump() for d in ctx.detections],
                polygon,
                ctx.frame_width,
                ctx.frame_height,
                cfg.confidence_threshold,
                target_labels=labels,
            )
        else:
            hits = [d.model_dump() for d in ctx.detections if d.confidence >= cfg.confidence_threshold and d.label.lower() in labels]

        return [
            CandidateSignal(
                event_type="METRIC_LOADING_BAY_ACTIVITY",
                subject_key="metric:loading_bay",
                confidence=1.0,
                is_operational_metric=True,
                metadata={"active_entities": len(hits)},
            )
        ]


class ZoneUtilizationPlugin(BaseDetectionPlugin):
    plugin_id = "zone_utilization"
    display_name = "Zone Utilization"
    category = "operational"
    availability = "active"
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.4,
        severity="low",
        model_version="yolov8n-zone-1.0",
        params={"polygon": [], "capacity": 10},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        polygon = cfg.params.get("polygon") or []
        capacity = max(1, int(cfg.params.get("capacity", 10)))
        hits = detections_in_polygon(
            [d.model_dump() for d in ctx.detections],
            polygon,
            ctx.frame_width,
            ctx.frame_height,
            cfg.confidence_threshold,
        ) if polygon else [d.model_dump() for d in ctx.detections if d.confidence >= cfg.confidence_threshold]

        return [
            CandidateSignal(
                event_type="METRIC_ZONE_UTILIZATION",
                subject_key="metric:zone_util",
                confidence=1.0,
                is_operational_metric=True,
                metadata={
                    "active_count": len(hits),
                    "utilization_pct": round(min(100.0, (len(hits) / capacity) * 100.0), 1),
                },
            )
        ]


class TrafficFlowPlugin(BaseDetectionPlugin):
    plugin_id = "traffic_flow"
    display_name = "Traffic Flow Analysis"
    category = "operational"
    availability = "active"
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.4,
        severity="low",
        model_version="deepsort-flow-1.0",
    )

    def __init__(self, config=None) -> None:
        super().__init__(config)
        self._prev: Dict[Tuple[str, str], Tuple[float, float]] = {}

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        dx_sum = 0.0
        dy_sum = 0.0
        moved = 0
        for det in ctx.detections:
            if det.track_id is None or det.confidence < cfg.confidence_threshold:
                continue
            key = (ctx.camera_id, str(det.track_id))
            curr = bbox_center(det.bbox)
            prev = self._prev.get(key)
            self._prev[key] = curr
            if prev is not None:
                dx_sum += curr[0] - prev[0]
                dy_sum += curr[1] - prev[1]
                moved += 1
        return [
            CandidateSignal(
                event_type="METRIC_TRAFFIC_FLOW",
                subject_key="metric:flow",
                confidence=1.0,
                is_operational_metric=True,
                metadata={
                    "tracked_moving_objects": moved,
                    "avg_dx_px": round(dx_sum / moved, 2) if moved else 0.0,
                    "avg_dy_px": round(dy_sum / moved, 2) if moved else 0.0,
                },
            )
        ]

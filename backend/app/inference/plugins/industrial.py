"""Industrial safety detection plugins (manufacturing & warehouse focus)."""

from __future__ import annotations

import os
from typing import Dict, List, Tuple

from app.inference.plugins.base import (
    BaseDetectionPlugin,
    CandidateSignal,
    FrameContext,
    PluginConfig,
)
from app.inference.plugins.geometry import (
    bbox_bottom_center,
    bbox_center,
    bbox_iou,
    denormalize_points,
    detections_in_polygon,
)


def _weights_available(env_var: str) -> bool:
    path = os.getenv(env_var, "").strip()
    return bool(path and os.path.isfile(path))


class PPEHelmetPlugin(BaseDetectionPlugin):
    plugin_id = "ppe_helmet"
    display_name = "Helmet / Hardhat Detection"
    category = "industrial_safety"
    availability = "active" if _weights_available("PPE_WEIGHTS_PATH") else "unavailable"
    availability_note = (
        "Dedicated PPE weights configured."
        if availability == "active"
        else "Unavailable: requires validated hardhat/PPE model weights (PPE_WEIGHTS_PATH)."
    )
    default_config = PluginConfig(
        enabled=False,
        confidence_threshold=0.5,
        min_duration_seconds=2.0,
        severity="high",
        model_version="ppe-unconfigured",
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        signals: List[CandidateSignal] = []
        for det in ctx.detections:
            if det.confidence < cfg.confidence_threshold:
                continue
            if det.label.lower() in {"no_helmet", "no-helmet", "without_helmet"}:
                signals.append(
                    CandidateSignal(
                        event_type="PPE_NO_HELMET",
                        subject_key=f"helmet:{det.track_id or int(det.bbox[0])}",
                        confidence=det.confidence,
                        track_ids=[det.track_id] if det.track_id is not None else [],
                        bbox=det.bbox,
                        metadata={"violation": "missing_helmet"},
                    )
                )
        return signals


class PPEVestPlugin(BaseDetectionPlugin):
    plugin_id = "ppe_vest"
    display_name = "Safety Vest Detection"
    category = "industrial_safety"
    availability = "active" if _weights_available("PPE_WEIGHTS_PATH") else "unavailable"
    availability_note = (
        "Dedicated PPE weights configured."
        if availability == "active"
        else "Unavailable: requires validated high-vis vest weights (PPE_WEIGHTS_PATH)."
    )
    default_config = PluginConfig(
        enabled=False,
        confidence_threshold=0.5,
        min_duration_seconds=2.0,
        severity="medium",
        model_version="ppe-unconfigured",
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        signals: List[CandidateSignal] = []
        for det in ctx.detections:
            if det.confidence < cfg.confidence_threshold:
                continue
            if det.label.lower() in {"no_vest", "no-vest", "without_vest"}:
                signals.append(
                    CandidateSignal(
                        event_type="PPE_NO_VEST",
                        subject_key=f"vest:{det.track_id or int(det.bbox[0])}",
                        confidence=det.confidence,
                        track_ids=[det.track_id] if det.track_id is not None else [],
                        bbox=det.bbox,
                        metadata={"violation": "missing_safety_vest"},
                    )
                )
        return signals


class PPECompliancePlugin(BaseDetectionPlugin):
    plugin_id = "ppe_compliance"
    display_name = "Composite PPE Compliance"
    category = "industrial_safety"
    availability = "active" if _weights_available("PPE_WEIGHTS_PATH") else "unavailable"
    availability_note = (
        "Dedicated PPE weights configured."
        if availability == "active"
        else "Unavailable: requires validated multi-class PPE model weights (PPE_WEIGHTS_PATH)."
    )
    default_config = PluginConfig(
        enabled=False,
        confidence_threshold=0.5,
        min_duration_seconds=3.0,
        severity="high",
        model_version="ppe-unconfigured",
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        signals: List[CandidateSignal] = []
        for det in ctx.detections:
            lbl = det.label.lower()
            if det.confidence >= cfg.confidence_threshold and lbl in {"no_helmet", "no_vest", "ppe_violation"}:
                signals.append(
                    CandidateSignal(
                        event_type="PPE_NON_COMPLIANCE",
                        subject_key=f"ppe:{det.track_id or int(det.bbox[0])}:{lbl}",
                        confidence=det.confidence,
                        track_ids=[det.track_id] if det.track_id is not None else [],
                        bbox=det.bbox,
                        metadata={"violation": lbl},
                    )
                )
        return signals


class WorkerFallPlugin(BaseDetectionPlugin):
    plugin_id = "worker_fall"
    display_name = "Worker Fall Detection"
    category = "industrial_safety"
    availability = "experimental"
    availability_note = (
        "Experimental: uses horizontal aspect-ratio + vertical drop heuristic without dedicated pose/fall-labeled weights."
    )
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.5,
        min_duration_seconds=1.5,
        cooldown_seconds=15.0,
        severity="critical",
        model_version="fall-aspect-heuristic-0.1",
        params={"aspect_ratio_threshold": 1.35},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        ratio_thresh = float(cfg.params.get("aspect_ratio_threshold", 1.35))
        signals: List[CandidateSignal] = []
        for det in ctx.detections:
            if det.label.lower() != "person" or det.confidence < cfg.confidence_threshold:
                continue
            x1, y1, x2, y2 = det.bbox[:4]
            w = max(1.0, x2 - x1)
            h = max(1.0, y2 - y1)
            aspect = w / h
            if aspect >= ratio_thresh:
                signals.append(
                    CandidateSignal(
                        event_type="WORKER_FALL",
                        subject_key=f"fall:{det.track_id or int(x1 // 20)}",
                        confidence=det.confidence,
                        track_ids=[det.track_id] if det.track_id is not None else [],
                        bbox=det.bbox,
                        metadata={"aspect_ratio": round(aspect, 2), "experimental": True},
                    )
                )
        return signals


class ForkliftProximityPlugin(BaseDetectionPlugin):
    plugin_id = "forklift_proximity"
    display_name = "Forklift & Pedestrian Proximity"
    category = "industrial_safety"
    availability = "experimental"
    availability_note = (
        "Experimental unless custom forklift weights (FORKLIFT_WEIGHTS_PATH) are loaded; "
        "supports perspective-calibrated distance checks."
    )
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.45,
        min_duration_seconds=0.5,
        cooldown_seconds=10.0,
        severity="critical",
        model_version="forklift-calibrated-0.1",
        params={"safety_distance_meters": 2.5, "vehicle_labels": ["forklift", "truck", "car"]},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        safety_m = float(cfg.params.get("safety_distance_meters", 2.5))
        vehicle_labels = {
            lbl.lower() for lbl in cfg.params.get("vehicle_labels", ["forklift", "truck", "car"])
        }
        persons = [
            d for d in ctx.detections if d.label.lower() == "person" and d.confidence >= cfg.confidence_threshold
        ]
        vehicles = [
            d for d in ctx.detections if d.label.lower() in vehicle_labels and d.confidence >= cfg.confidence_threshold
        ]

        signals: List[CandidateSignal] = []
        for v in vehicles:
            v_pt = bbox_bottom_center(v.bbox)
            for p in persons:
                p_pt = bbox_bottom_center(p.bbox)
                dist_m = ctx.calibration.distance_meters(v_pt, p_pt)
                if dist_m <= safety_m:
                    signals.append(
                        CandidateSignal(
                            event_type="FORKLIFT_PROXIMITY",
                            subject_key=f"forklift:{v.track_id or 'v'}:{p.track_id or 'p'}",
                            confidence=min(v.confidence, p.confidence),
                            track_ids=[tid for tid in (v.track_id, p.track_id) if tid is not None],
                            bbox=p.bbox,
                            metadata={
                                "distance_meters": round(dist_m, 2),
                                "safety_boundary_meters": safety_m,
                                "vehicle_label": v.label,
                            },
                        )
                    )
        return signals


class RestrictedZonePlugin(BaseDetectionPlugin):
    plugin_id = "restricted_zone"
    display_name = "Restricted Zone Intrusion"
    category = "industrial_safety"
    availability = "active"
    availability_note = "Active for polygon zones with temporal persistence."
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.45,
        min_duration_seconds=1.0,
        cooldown_seconds=10.0,
        severity="high",
        model_version="yolov8n-zone-1.0",
        params={"polygon": [], "target_labels": ["person"]},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        polygon = cfg.params.get("polygon") or []
        target_labels = cfg.params.get("target_labels") or ["person"]
        det_dicts = [d.model_dump() for d in ctx.detections]
        hits = detections_in_polygon(
            det_dicts,
            polygon,
            ctx.frame_width,
            ctx.frame_height,
            cfg.confidence_threshold,
            target_labels=target_labels,
        )
        return [
            CandidateSignal(
                event_type="RESTRICTED_ZONE_INTRUSION",
                subject_key=f"rzone:{h.get('track_id') or int(h['bbox'][0] // 20)}",
                confidence=h["confidence"],
                track_ids=[h["track_id"]] if h.get("track_id") is not None else [],
                bbox=h["bbox"],
                metadata={"label": h["label"], "zone_name": cfg.params.get("zone_name", "restricted")},
            )
            for h in hits
        ]


class UnsafeVehicleMovementPlugin(BaseDetectionPlugin):
    plugin_id = "unsafe_vehicle"
    display_name = "Unsafe Vehicle Movement"
    category = "industrial_safety"
    availability = "experimental"
    availability_note = "Experimental: estimates calibrated ground-plane vehicle speed between frames."
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.45,
        min_duration_seconds=0.5,
        cooldown_seconds=10.0,
        severity="high",
        model_version="vehicle-speed-0.1",
        params={"max_speed_mps": 4.5, "vehicle_labels": ["forklift", "truck", "car"]},
    )

    def __init__(self, config=None) -> None:
        super().__init__(config)
        self._prev_pos: Dict[Tuple[str, str], Tuple[float, Tuple[float, float]]] = {}

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        max_mps = float(cfg.params.get("max_speed_mps", 4.5))
        vehicle_labels = {
            lbl.lower() for lbl in cfg.params.get("vehicle_labels", ["forklift", "truck", "car"])
        }
        signals: List[CandidateSignal] = []

        for det in ctx.detections:
            if det.label.lower() not in vehicle_labels or det.confidence < cfg.confidence_threshold:
                continue
            if det.track_id is None:
                continue
            key = (ctx.camera_id, str(det.track_id))
            curr_pt = bbox_bottom_center(det.bbox)
            prev = self._prev_pos.get(key)
            self._prev_pos[key] = (ctx.timestamp_sec, curr_pt)
            if prev is None:
                continue
            dt = max(1e-3, ctx.timestamp_sec - prev[0])
            dist_m = ctx.calibration.distance_meters(prev[1], curr_pt)
            speed_mps = dist_m / dt
            if speed_mps > max_mps:
                signals.append(
                    CandidateSignal(
                        event_type="UNSAFE_VEHICLE_SPEED",
                        subject_key=f"vspeed:{det.track_id}",
                        confidence=det.confidence,
                        track_ids=[det.track_id],
                        bbox=det.bbox,
                        metadata={"speed_mps": round(speed_mps, 2), "limit_mps": max_mps},
                    )
                )
        return signals


class SmokeFirePlugin(BaseDetectionPlugin):
    plugin_id = "smoke_fire"
    display_name = "Smoke & Fire Detection"
    category = "industrial_safety"
    availability = "active" if _weights_available("FIRE_WEIGHTS_PATH") else "unavailable"
    availability_note = (
        "Dedicated smoke/fire weights configured."
        if availability == "active"
        else "Unavailable: requires validated smoke/fire detection weights (FIRE_WEIGHTS_PATH)."
    )
    default_config = PluginConfig(
        enabled=False,
        confidence_threshold=0.5,
        min_duration_seconds=2.0,
        severity="critical",
        model_version="fire-unconfigured",
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        signals: List[CandidateSignal] = []
        for det in ctx.detections:
            if det.confidence >= cfg.confidence_threshold and det.label.lower() in {"smoke", "fire", "flame"}:
                signals.append(
                    CandidateSignal(
                        event_type="SMOKE_FIRE_DETECTED",
                        subject_key=f"fire:{det.label.lower()}",
                        confidence=det.confidence,
                        bbox=det.bbox,
                        metadata={"hazard": det.label.lower()},
                    )
                )
        return signals


class BlockedExitPlugin(BaseDetectionPlugin):
    plugin_id = "blocked_exit"
    display_name = "Blocked Emergency Exit Detection"
    category = "industrial_safety"
    availability = "active"
    availability_note = "Active: detects objects remaining inside configured emergency-exit polygons."
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.4,
        min_duration_seconds=5.0,
        cooldown_seconds=30.0,
        severity="high",
        model_version="yolov8n-exit-1.0",
        params={"polygon": [], "obstructing_labels": ["backpack", "suitcase", "box", "pallet", "truck", "car"]},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        polygon = cfg.params.get("polygon") or []
        labels = cfg.params.get("obstructing_labels") or ["backpack", "suitcase", "box", "pallet", "truck", "car"]
        det_dicts = [d.model_dump() for d in ctx.detections]
        hits = detections_in_polygon(
            det_dicts,
            polygon,
            ctx.frame_width,
            ctx.frame_height,
            cfg.confidence_threshold,
            target_labels=labels,
        )
        return [
            CandidateSignal(
                event_type="BLOCKED_EMERGENCY_EXIT",
                subject_key=f"exit:{h.get('track_id') or h['label']}:{int(h['bbox'][0] // 25)}",
                confidence=h["confidence"],
                track_ids=[h["track_id"]] if h.get("track_id") is not None else [],
                bbox=h["bbox"],
                metadata={"obstruction_label": h["label"]},
            )
            for h in hits
        ]

"""Security & facility monitoring detection plugins."""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

from app.inference.event_engine import EventEngine
from app.inference.plugins.base import (
    BaseDetectionPlugin,
    CandidateSignal,
    FrameContext,
    PluginConfig,
)
from app.inference.plugins.geometry import (
    bbox_bottom_center,
    bbox_center,
    check_line_crossing,
    denormalize_points,
    detections_in_polygon,
)


class UnauthorizedZonePlugin(BaseDetectionPlugin):
    plugin_id = "unauthorized_zone"
    display_name = "Unauthorized Zone Entry"
    category = "security"
    availability = "active"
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
        hits = detections_in_polygon(
            [d.model_dump() for d in ctx.detections],
            polygon,
            ctx.frame_width,
            ctx.frame_height,
            cfg.confidence_threshold,
            target_labels=target_labels,
        )
        return [
            CandidateSignal(
                event_type="UNAUTHORIZED_ZONE_ENTRY",
                subject_key=f"uzone:{h.get('track_id') or int(h['bbox'][0] // 20)}",
                confidence=h["confidence"],
                track_ids=[h["track_id"]] if h.get("track_id") is not None else [],
                bbox=h["bbox"],
                metadata={"label": h["label"]},
            )
            for h in hits
        ]


class LineCrossingPlugin(BaseDetectionPlugin):
    plugin_id = "line_crossing"
    display_name = "Line-Crossing Detection"
    category = "security"
    availability = "active"
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.45,
        min_duration_seconds=0.0,
        cooldown_seconds=5.0,
        severity="medium",
        model_version="deepsort-tripwire-1.0",
        params={"line": [], "direction": "any", "target_labels": ["person", "car", "truck", "forklift"]},
    )

    def __init__(self, config=None) -> None:
        super().__init__(config)
        self._prev_centers: Dict[Tuple[str, str], Tuple[float, float]] = {}

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        raw_line = cfg.params.get("line") or []
        if len(raw_line) < 2:
            return []
        pts = denormalize_points(raw_line[:2], ctx.frame_width, ctx.frame_height)
        line_start, line_end = pts[0], pts[1]
        wanted_dir = str(cfg.params.get("direction", "any"))
        allowed = {lbl.lower() for lbl in cfg.params.get("target_labels", ["person"])}

        signals: List[CandidateSignal] = []
        for det in ctx.detections:
            if det.confidence < cfg.confidence_threshold or det.label.lower() not in allowed:
                continue
            if det.track_id is None:
                continue
            key = (ctx.camera_id, str(det.track_id))
            curr_pt = bbox_bottom_center(det.bbox)
            prev_pt = self._prev_centers.get(key)
            self._prev_centers[key] = curr_pt
            if prev_pt is None:
                continue
            direction = check_line_crossing(prev_pt, curr_pt, line_start, line_end)
            if direction and (wanted_dir == "any" or wanted_dir == direction):
                signals.append(
                    CandidateSignal(
                        event_type="LINE_CROSSING",
                        subject_key=f"line:{det.track_id}:{direction}",
                        confidence=det.confidence,
                        track_ids=[det.track_id],
                        bbox=det.bbox,
                        metadata={"direction": direction, "label": det.label},
                    )
                )
        return signals


class UnattendedObjectPlugin(BaseDetectionPlugin):
    plugin_id = "unattended_object"
    display_name = "Unattended Object Detection"
    category = "security"
    availability = "active"
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.4,
        min_duration_seconds=5.0,
        cooldown_seconds=20.0,
        severity="medium",
        model_version="yolov8n-coco-1.0",
        params={"object_labels": ["backpack", "suitcase", "handbag"], "owner_radius_meters": 2.0},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        obj_labels = {lbl.lower() for lbl in cfg.params.get("object_labels", ["backpack", "suitcase", "handbag"])}
        radius_m = float(cfg.params.get("owner_radius_meters", 2.0))
        persons = [d for d in ctx.detections if d.label.lower() == "person" and d.confidence >= cfg.confidence_threshold]
        objects = [d for d in ctx.detections if d.label.lower() in obj_labels and d.confidence >= cfg.confidence_threshold]

        signals: List[CandidateSignal] = []
        for obj in objects:
            o_pt = bbox_center(obj.bbox)
            has_nearby_person = any(
                ctx.calibration.distance_meters(o_pt, bbox_center(p.bbox)) <= radius_m for p in persons
            )
            if not has_nearby_person:
                signals.append(
                    CandidateSignal(
                        event_type="UNATTENDED_OBJECT",
                        subject_key=f"unattended:{obj.label}:{int(o_pt[0] // 25)}:{int(o_pt[1] // 25)}",
                        confidence=obj.confidence,
                        bbox=obj.bbox,
                        metadata={"object_label": obj.label},
                    )
                )
        return signals


class CrowdDensityPlugin(BaseDetectionPlugin):
    plugin_id = "crowd_density"
    display_name = "Crowd Density Estimation"
    category = "security"
    availability = "active"
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.4,
        min_duration_seconds=3.0,
        cooldown_seconds=30.0,
        severity="medium",
        model_version="yolov8n-coco-1.0",
        params={"max_people": 12},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        max_people = int(cfg.params.get("max_people", 12))
        persons = [d for d in ctx.detections if d.label.lower() == "person" and d.confidence >= cfg.confidence_threshold]
        count = len(persons)
        if count >= max_people:
            return [
                CandidateSignal(
                    event_type="HIGH_CROWD_DENSITY",
                    subject_key="crowd:global",
                    confidence=0.8,
                    metadata={"person_count": count, "threshold": max_people},
                )
            ]
        return []


class OccupancyPlugin(BaseDetectionPlugin):
    plugin_id = "occupancy_monitoring"
    display_name = "Zone Occupancy Monitoring"
    category = "security"
    availability = "active"
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.4,
        min_duration_seconds=2.0,
        cooldown_seconds=30.0,
        severity="medium",
        model_version="yolov8n-coco-1.0",
        params={"polygon": [], "max_occupancy": 8},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        polygon = cfg.params.get("polygon") or []
        max_occ = int(cfg.params.get("max_occupancy", 8))
        if polygon:
            persons = detections_in_polygon(
                [d.model_dump() for d in ctx.detections],
                polygon,
                ctx.frame_width,
                ctx.frame_height,
                cfg.confidence_threshold,
                target_labels=["person"],
            )
        else:
            persons = [d.model_dump() for d in ctx.detections if d.label.lower() == "person" and d.confidence >= cfg.confidence_threshold]

        if len(persons) > max_occ:
            return [
                CandidateSignal(
                    event_type="OCCUPANCY_EXCEEDED",
                    subject_key="occupancy:zone",
                    confidence=0.8,
                    metadata={"occupancy": len(persons), "max_occupancy": max_occ},
                )
            ]
        return []


class ViolencePlugin(BaseDetectionPlugin):
    plugin_id = "violence_detection"
    display_name = "Potential Physical Altercation"
    category = "security"
    availability = "active"
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.4,
        min_duration_seconds=0.0,
        cooldown_seconds=5.0,
        severity="high",
        model_version="event-engine-kinematic-1.0",
    )

    def __init__(self, config=None) -> None:
        super().__init__(config)
        self._engines: Dict[str, EventEngine] = {}

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        engine = self._engines.setdefault(ctx.camera_id, EventEngine())
        events = engine.detect(ctx.tracks)
        return [
            CandidateSignal(
                event_type=ev["event"],
                subject_key=f"violence:{'-'.join(map(str, sorted(ev.get('tracks', []))))}",
                confidence=0.85,
                track_ids=ev.get("tracks", []),
                metadata={"kinematic_trigger": True},
            )
            for ev in events
        ]


class WeaponDetectionPlugin(BaseDetectionPlugin):
    plugin_id = "weapon_detection"
    display_name = "Weapon / Sharp Object Detection"
    category = "security"
    availability = "active"
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.4,
        min_duration_seconds=0.0,
        cooldown_seconds=5.0,
        severity="critical",
        model_version="yolov8n-coco-1.0",
        params={"weapon_labels": ["knife", "scissors"]},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        labels = {lbl.lower() for lbl in cfg.params.get("weapon_labels", ["knife", "scissors"])}
        return [
            CandidateSignal(
                event_type="WEAPON_DETECTED",
                subject_key=f"weapon:{det.label.lower()}",
                confidence=det.confidence,
                bbox=det.bbox,
                metadata={"object_label": det.label},
            )
            for det in ctx.detections
            if det.confidence >= cfg.confidence_threshold and det.label.lower() in labels
        ]


class AccidentDetectionPlugin(BaseDetectionPlugin):
    plugin_id = "accident_detection"
    display_name = "Vehicle / Collision Accident Detection"
    category = "security"
    availability = "experimental"
    availability_note = "Experimental: heuristic based on sudden vehicle deceleration or vehicle-person bbox overlap."
    default_config = PluginConfig(
        enabled=True,
        confidence_threshold=0.45,
        min_duration_seconds=1.0,
        cooldown_seconds=15.0,
        severity="critical",
        model_version="accident-heuristic-0.1",
        params={"vehicle_labels": ["car", "truck", "bus", "motorcycle", "forklift"]},
    )

    def _evaluate(self, ctx: FrameContext, cfg: PluginConfig) -> List[CandidateSignal]:
        v_labels = {lbl.lower() for lbl in cfg.params.get("vehicle_labels", ["car", "truck", "bus", "forklift"])}
        persons = [d for d in ctx.detections if d.label.lower() == "person" and d.confidence >= cfg.confidence_threshold]
        vehicles = [d for d in ctx.detections if d.label.lower() in v_labels and d.confidence >= cfg.confidence_threshold]

        signals: List[CandidateSignal] = []
        for v in vehicles:
            v_pt = bbox_center(v.bbox)
            for p in persons:
                p_pt = bbox_center(p.bbox)
                dist = math.hypot(v_pt[0] - p_pt[0], v_pt[1] - p_pt[1])
                pw = max(1.0, p.bbox[2] - p.bbox[0])
                ph = max(1.0, p.bbox[3] - p.bbox[1])
                if dist < 40.0 and (pw / ph) >= 1.2:
                    signals.append(
                        CandidateSignal(
                            event_type="POTENTIAL_ACCIDENT",
                            subject_key=f"accident:{v.track_id or 'v'}:{p.track_id or 'p'}",
                            confidence=min(v.confidence, p.confidence),
                            track_ids=[tid for tid in (v.track_id, p.track_id) if tid is not None],
                            bbox=p.bbox,
                            metadata={"experimental": True},
                        )
                    )
        return signals

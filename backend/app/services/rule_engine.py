"""Safety rule evaluation engine with schedule checks, calibrated geometry, and dry-run testing."""

from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.inference.plugins.base import (
    BaseDetectionPlugin,
    DetectionObject,
    FrameContext,
    PluginConfig,
    PluginEvent,
)
from app.inference.plugins.geometry import CameraCalibration
from app.inference.plugins.registry import DetectionPluginRegistry
from app.utils.database import list_rules_db

RULE_TYPE_TO_PLUGIN = {
    "restricted_zone": "restricted_zone",
    "unauthorized_zone": "unauthorized_zone",
    "line_crossing": "line_crossing",
    "blocked_exit": "blocked_exit",
    "forklift_proximity": "forklift_proximity",
    "ppe_helmet": "ppe_helmet",
    "ppe_vest": "ppe_vest",
    "ppe_compliance": "ppe_compliance",
    "worker_fall": "worker_fall",
    "unattended_object": "unattended_object",
    "crowd_density": "crowd_density",
    "occupancy_monitoring": "occupancy_monitoring",
    "violence_detection": "violence_detection",
}


def is_schedule_active(schedule: Optional[Dict[str, Any]], now: Optional[datetime.datetime] = None) -> bool:
    """Evaluate rule schedule (always, working_hours, after_hours, or custom hour/day window)."""
    cfg = schedule or {"mode": "always"}
    mode = str(cfg.get("mode", "always")).lower()
    if mode == "always":
        return True

    dt = now or datetime.datetime.now()
    hour = dt.hour
    weekday = dt.weekday()  # 0=Mon .. 6=Sun

    if mode == "working_hours":
        start_h = int(cfg.get("start_hour", 8))
        end_h = int(cfg.get("end_hour", 18))
        days = cfg.get("days", [0, 1, 2, 3, 4])
        if weekday not in days:
            return False
        return start_h <= hour < end_h

    if mode == "after_hours":
        start_h = int(cfg.get("start_hour", 8))
        end_h = int(cfg.get("end_hour", 18))
        days = cfg.get("days", [0, 1, 2, 3, 4])
        if weekday not in days:
            return True
        return not (start_h <= hour < end_h)

    if mode == "custom":
        days = cfg.get("days", [0, 1, 2, 3, 4, 5, 6])
        if weekday not in days:
            return False
        start_h = int(cfg.get("start_hour", 0))
        end_h = int(cfg.get("end_hour", 24))
        if start_h <= end_h:
            return start_h <= hour < end_h
        # Overnight window (e.g., 22 -> 6)
        return hour >= start_h or hour < end_h

    return True


def _build_plugin_for_rule(rule: Dict[str, Any]) -> Optional[BaseDetectionPlugin]:
    """Instantiate an isolated plugin instance parameterized by a SafetyRule record."""
    plugin_id = rule.get("plugin_id") or RULE_TYPE_TO_PLUGIN.get(rule.get("rule_type", ""), "")
    template_reg = DetectionPluginRegistry()
    template = template_reg.get(plugin_id)
    if template is None:
        return None

    geometry = rule.get("geometry") or {}
    params = dict(template.base_config.params)
    if "points" in geometry:
        params["polygon"] = geometry["points"]
    if "polygon" in geometry:
        params["polygon"] = geometry["polygon"]
    if "line" in geometry:
        params["line"] = geometry["line"]
    if "direction" in geometry:
        params["direction"] = geometry["direction"]
    if "safety_distance_meters" in geometry:
        params["safety_distance_meters"] = geometry["safety_distance_meters"]
    if rule.get("classes"):
        params["target_labels"] = rule["classes"]
        params["obstructing_labels"] = rule["classes"]
    params["zone_name"] = rule.get("name", "rule-zone")

    cfg = PluginConfig(
        enabled=bool(rule.get("enabled", True)),
        confidence_threshold=float(rule.get("confidence_threshold", 0.45)),
        min_duration_seconds=float(rule.get("min_duration_seconds", 0.0)),
        cooldown_seconds=float(rule.get("cooldown_seconds", 10.0)),
        dedup_window_seconds=float(rule.get("cooldown_seconds", 10.0)),
        severity=rule.get("severity", "high"),
        model_version=f"{template.base_config.model_version}:rule-v{rule.get('version', 1)}",
        params=params,
    )
    plugin_cls = type(template)
    return plugin_cls(config=cfg)


class RuleEvaluator:
    """Maintains per-rule stateful plugin instances and evaluates active rules per camera."""

    def __init__(self) -> None:
        # Cache keyed by (rule_id, version) -> BaseDetectionPlugin
        self._instances: Dict[Tuple[str, int], BaseDetectionPlugin] = {}

    def _get_plugin(self, rule: Dict[str, Any]) -> Optional[BaseDetectionPlugin]:
        key = (rule["id"], int(rule.get("version", 1)))
        if key not in self._instances:
            # Drop older cached versions for this rule_id
            for old_key in [k for k in self._instances if k[0] == rule["id"]]:
                self._instances.pop(old_key, None)
            instance = _build_plugin_for_rule(rule)
            if instance is None:
                return None
            self._instances[key] = instance
        return self._instances[key]

    def evaluate_camera_rules(
        self,
        camera_id: str,
        ctx: FrameContext,
        now_dt: Optional[datetime.datetime] = None,
        organization_id: Optional[str] = None,
    ) -> List[PluginEvent]:
        rules = list_rules_db(camera_id=camera_id, enabled_only=True, organization_id=organization_id)
        matched: List[PluginEvent] = []

        for rule in rules:
            if not is_schedule_active(rule.get("schedule"), now=now_dt):
                continue
            plugin = self._get_plugin(rule)
            if plugin is None:
                continue

            eval_ctx = ctx
            if rule.get("calibration"):
                eval_ctx = ctx.model_copy(update={"calibration": CameraCalibration(**rule["calibration"])})

            events = plugin.process(eval_ctx)
            for ev in events:
                ev.metadata = {
                    **ev.metadata,
                    "rule_id": rule["id"],
                    "rule_name": rule["name"],
                    "rule_version": rule["version"],
                    "recipients": rule.get("recipients", []),
                    "escalation_policy": rule.get("escalation_policy", {}),
                }
                matched.append(ev)

        return matched

    def test_rule(
        self,
        rule: Dict[str, Any],
        detections: Sequence[DetectionObject],
        *,
        frame_width: int = 640,
        frame_height: int = 480,
        simulated_duration_seconds: float = 0.0,
        simulated_dt: Optional[datetime.datetime] = None,
    ) -> Dict[str, Any]:
        """Dry-run a rule against synthetic detections without persisting alerts."""
        schedule_active = is_schedule_active(rule.get("schedule"), now=simulated_dt)
        if not schedule_active:
            return {
                "rule_id": rule["id"],
                "schedule_active": False,
                "triggered": False,
                "events": [],
                "reason": "Rule schedule is inactive at simulated time.",
            }

        plugin = _build_plugin_for_rule({**rule, "enabled": True})
        if plugin is None:
            return {
                "rule_id": rule["id"],
                "schedule_active": True,
                "triggered": False,
                "events": [],
                "reason": f"Unsupported plugin_id '{rule.get('plugin_id')}'.",
            }
        if plugin.availability == "unavailable":
            return {
                "rule_id": rule["id"],
                "schedule_active": True,
                "triggered": False,
                "events": [],
                "reason": plugin.availability_note,
            }

        cal = CameraCalibration(**(rule.get("calibration") or {}))
        base_ctx = FrameContext(
            camera_id=rule["camera_id"],
            timestamp_sec=100.0,
            frame_width=frame_width,
            frame_height=frame_height,
            detections=list(detections),
            calibration=cal,
        )

        # Step simulated frames cleanly across duration if min_duration_seconds > 0
        events: List[PluginEvent] = []
        if simulated_duration_seconds > 0:
            steps = max(2, int(simulated_duration_seconds / 1.0) + 1)
            for idx in range(steps):
                t = 100.0 + (simulated_duration_seconds * idx / (steps - 1))
                events.extend(plugin.process(base_ctx.model_copy(update={"timestamp_sec": t})))
        else:
            events = plugin.process(base_ctx)

        return {
            "rule_id": rule["id"],
            "schedule_active": True,
            "triggered": len(events) > 0,
            "events": [e.model_dump() for e in events],
        }


rule_evaluator = RuleEvaluator()

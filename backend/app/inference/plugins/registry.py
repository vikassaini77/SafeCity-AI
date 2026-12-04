"""Registry and orchestrator for all industrial safety, security, and operational CV plugins."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.inference.plugins.base import (
    BaseDetectionPlugin,
    FrameContext,
    PluginConfig,
    PluginEvent,
)
from app.inference.plugins.industrial import (
    BlockedExitPlugin,
    ForkliftProximityPlugin,
    PPECompliancePlugin,
    PPEHelmetPlugin,
    PPEVestPlugin,
    RestrictedZonePlugin,
    SmokeFirePlugin,
    UnsafeVehicleMovementPlugin,
    WorkerFallPlugin,
)
from app.inference.plugins.operational import (
    LoadingBayActivityPlugin,
    ParkingOccupancyPlugin,
    PeopleCountingPlugin,
    QueueLengthPlugin,
    TrafficFlowPlugin,
    VehicleCountingPlugin,
    ZoneUtilizationPlugin,
)
from app.inference.plugins.security import (
    AccidentDetectionPlugin,
    CrowdDensityPlugin,
    LineCrossingPlugin,
    OccupancyPlugin,
    UnattendedObjectPlugin,
    UnauthorizedZonePlugin,
    ViolencePlugin,
    WeaponDetectionPlugin,
)


class DetectionPluginRegistry:
    """Central registry managing plugin lifecycles, per-camera configuration, and execution."""

    def __init__(self, plugins: Optional[List[BaseDetectionPlugin]] = None) -> None:
        default_plugins: List[BaseDetectionPlugin] = plugins or [
            # Industrial safety
            PPEHelmetPlugin(),
            PPEVestPlugin(),
            PPECompliancePlugin(),
            WorkerFallPlugin(),
            ForkliftProximityPlugin(),
            RestrictedZonePlugin(),
            UnsafeVehicleMovementPlugin(),
            SmokeFirePlugin(),
            BlockedExitPlugin(),
            # Security & facility
            UnauthorizedZonePlugin(),
            LineCrossingPlugin(),
            UnattendedObjectPlugin(),
            CrowdDensityPlugin(),
            OccupancyPlugin(),
            ViolencePlugin(),
            WeaponDetectionPlugin(),
            AccidentDetectionPlugin(),
            # Operational intelligence
            VehicleCountingPlugin(),
            PeopleCountingPlugin(),
            QueueLengthPlugin(),
            ParkingOccupancyPlugin(),
            LoadingBayActivityPlugin(),
            ZoneUtilizationPlugin(),
            TrafficFlowPlugin(),
        ]
        self._plugins: Dict[str, BaseDetectionPlugin] = {p.plugin_id: p for p in default_plugins}

    def get(self, plugin_id: str) -> Optional[BaseDetectionPlugin]:
        return self._plugins.get(plugin_id)

    def configure_camera(self, camera_id: str, plugin_id: str, config: PluginConfig) -> bool:
        plugin = self._plugins.get(plugin_id)
        if not plugin:
            return False
        plugin.set_camera_config(camera_id, config)
        return True

    def catalog(self) -> List[Dict[str, Any]]:
        return [p.info() for p in self._plugins.values()]

    def evaluate_frame(
        self,
        ctx: FrameContext,
        plugin_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Run enabled plugins on a frame and separate security/safety events from operational metrics."""
        selected = (
            [self._plugins[pid] for pid in plugin_ids if pid in self._plugins]
            if plugin_ids is not None
            else list(self._plugins.values())
        )
        events: List[PluginEvent] = []
        metrics: List[PluginEvent] = []

        for plugin in selected:
            emitted = plugin.process(ctx)
            for item in emitted:
                if item.is_operational_metric:
                    metrics.append(item)
                else:
                    events.append(item)

        return {
            "events": events,
            "operational_metrics": metrics,
        }


detection_registry = DetectionPluginRegistry()

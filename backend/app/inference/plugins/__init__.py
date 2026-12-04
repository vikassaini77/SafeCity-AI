"""Modular CV detection plugin engine."""

from app.inference.plugins.base import (
    BaseDetectionPlugin,
    DetectionObject,
    FrameContext,
    PluginConfig,
    PluginEvent,
)
from app.inference.plugins.geometry import CameraCalibration
from app.inference.plugins.registry import DetectionPluginRegistry, detection_registry

__all__ = [
    "BaseDetectionPlugin",
    "CameraCalibration",
    "DetectionObject",
    "DetectionPluginRegistry",
    "FrameContext",
    "PluginConfig",
    "PluginEvent",
    "detection_registry",
]

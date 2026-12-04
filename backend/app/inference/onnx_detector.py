"""AGPL-free commercial ONNX Runtime object detector interface (Apache-2.0 / MIT compatible)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np


class OnnxObjectDetector:
    """
    Commercial license-safe object detector backed by ONNX Runtime (MIT/Apache-2.0 runtime).

    Use `DETECTOR_BACKEND=onnx` and `ONNX_MODEL_PATH=/path/to/rtdetr_or_yolox.onnx` to run inference
    without Ultralytics AGPL-3.0 dependencies in commercial deployments.
    """

    def __init__(
        self,
        model_path: Optional[str] = None,
        conf_threshold: float = 0.45,
        input_size: Tuple[int, int] = (640, 640),
    ) -> None:
        self.model_path = model_path or os.getenv("ONNX_MODEL_PATH", "").strip()
        self.conf_threshold = conf_threshold
        self.input_size = input_size
        self.session = None
        self.input_name: Optional[str] = None
        self.available = False
        self.availability_note = "ONNX model path not configured"

        if self.model_path and Path(self.model_path).is_file():
            try:
                import onnxruntime as ort  # type: ignore

                providers = ort.get_available_providers()
                preferred = [
                    p
                    for p in ("TensorrtExecutionProvider", "CUDAExecutionProvider", "CPUExecutionProvider")
                    if p in providers
                ] or providers
                self.session = ort.InferenceSession(self.model_path, providers=preferred)
                self.input_name = self.session.get_inputs()[0].name
                self.available = True
                self.availability_note = f"ONNX Runtime loaded ({preferred[0]})"
            except Exception as exc:
                self.availability_note = f"ONNX initialization failed: {exc}"
        elif self.model_path:
            self.availability_note = f"ONNX weights file not found: {self.model_path}"

    def preprocess(self, frame: np.ndarray) -> np.ndarray:
        """Resize BGR frame and convert to NCHW float32 [0, 1] tensor."""
        w, h = self.input_size
        resized = cv2.resize(frame, (w, h))
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        chw = np.transpose(rgb, (2, 0, 1))
        return np.expand_dims(chw, axis=0)

    def decode_detections(
        self,
        raw_boxes_scores: np.ndarray,
        frame_width: int,
        frame_height: int,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Decode standard [N, 6] detections (x1, y1, x2, y2, conf, cls_id) into pipeline format."""
        person_detections: List[Dict[str, Any]] = []
        immediate_events: List[Dict[str, Any]] = []
        if raw_boxes_scores is None or len(raw_boxes_scores) == 0:
            return person_detections, immediate_events

        w_in, h_in = self.input_size
        sx = frame_width / float(w_in)
        sy = frame_height / float(h_in)

        for row in raw_boxes_scores:
            if len(row) < 6:
                continue
            x1, y1, x2, y2, conf, cls_id = row[:6]
            if float(conf) < self.conf_threshold:
                continue
            box = np.array([x1 * sx, y1 * sy, x2 * sx, y2 * sy], dtype=np.float32)
            cid = int(cls_id)
            if cid == 0:
                person_detections.append({"bbox": box, "confidence": float(conf)})
            elif cid in {43, 76}:
                immediate_events.append({"event": "WEAPON_DETECTED", "bbox": box, "confidence": float(conf)})
            elif cid == 24:
                immediate_events.append({"event": "SUSPICIOUS_OBJECT", "bbox": box, "confidence": float(conf)})

        return person_detections, immediate_events

    def infer(self, frame: np.ndarray) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        if not self.available or self.session is None or self.input_name is None:
            return [], []
        tensor = self.preprocess(frame)
        outputs = self.session.run(None, {self.input_name: tensor})
        arr = np.asarray(outputs[0])
        if arr.ndim == 3:
            arr = arr[0]
        return self.decode_detections(arr, frame.shape[1], frame.shape[0])


def create_detector(backend: Optional[str] = None):
    """Select commercial ONNX detector (`DETECTOR_BACKEND=onnx`) or default YOLO detector."""
    mode = (backend or os.getenv("DETECTOR_BACKEND", "yolo")).strip().lower()
    if mode == "onnx":
        return OnnxObjectDetector()
    from app.inference.yolo_pose import YOLODetector

    return YOLODetector()

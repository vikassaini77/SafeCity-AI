"""Perspective-aware 2D geometry helpers for polygons, tripwires, and calibrated distances."""

from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np
from pydantic import BaseModel, Field

Point2D = Tuple[float, float]


class CameraCalibration(BaseModel):
    """
    Camera ground-plane calibration to compensate for perspective distortion.

    Either provide 4+ corresponding image->world (meters) points for homography,
    or a fallback scalar pixels_per_meter when top-down / orthographic.
    """

    pixels_per_meter: float = Field(default=50.0, gt=0.1)
    image_points: Optional[List[Tuple[float, float]]] = None
    world_points_meters: Optional[List[Tuple[float, float]]] = None

    def compute_homography(self) -> Optional[np.ndarray]:
        if (
            self.image_points
            and self.world_points_meters
            and len(self.image_points) >= 4
            and len(self.image_points) == len(self.world_points_meters)
        ):
            src = np.array(self.image_points, dtype=np.float32)
            dst = np.array(self.world_points_meters, dtype=np.float32)
            matrix, _ = cv2.findHomography(src, dst)
            return matrix
        return None

    def to_world_meters(self, point: Point2D, homography: Optional[np.ndarray] = None) -> Point2D:
        if homography is not None:
            pts = np.array([[[float(point[0]), float(point[1])]]], dtype=np.float32)
            transformed = cv2.perspectiveTransform(pts, homography)
            return (float(transformed[0][0][0]), float(transformed[0][0][1]))
        return (point[0] / self.pixels_per_meter, point[1] / self.pixels_per_meter)

    def distance_meters(self, p1: Point2D, p2: Point2D) -> float:
        h = self.compute_homography()
        w1 = self.to_world_meters(p1, homography=h)
        w2 = self.to_world_meters(p2, homography=h)
        return math.hypot(w2[0] - w1[0], w2[1] - w1[1])


def bbox_center(bbox: Sequence[float]) -> Point2D:
    x1, y1, x2, y2 = bbox[:4]
    return ((float(x1) + float(x2)) / 2.0, (float(y1) + float(y2)) / 2.0)


def bbox_bottom_center(bbox: Sequence[float]) -> Point2D:
    """Foot / ground-contact point for ground-plane zone and distance rules."""
    x1, _, x2, y2 = bbox[:4]
    return ((float(x1) + float(x2)) / 2.0, float(y2))


def bbox_iou(b1: Sequence[float], b2: Sequence[float]) -> float:
    x1 = max(float(b1[0]), float(b2[0]))
    y1 = max(float(b1[1]), float(b2[1]))
    x2 = min(float(b1[2]), float(b2[2]))
    y2 = min(float(b1[3]), float(b2[3]))
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    if inter <= 0.0:
        return 0.0
    a1 = max(0.0, float(b1[2]) - float(b1[0])) * max(0.0, float(b1[3]) - float(b1[1]))
    a2 = max(0.0, float(b2[2]) - float(b2[0])) * max(0.0, float(b2[3]) - float(b2[1]))
    union = a1 + a2 - inter
    return inter / union if union > 0.0 else 0.0


def denormalize_points(
    points: Sequence[Sequence[float]],
    frame_width: int,
    frame_height: int,
) -> List[Point2D]:
    """Convert normalized [0..1] coordinates to pixels, or pass pixel coords through."""
    result: List[Point2D] = []
    for pt in points:
        x, y = float(pt[0]), float(pt[1])
        if 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 and frame_width > 1 and frame_height > 1:
            result.append((x * frame_width, y * frame_height))
        else:
            result.append((x, y))
    return result


def point_in_polygon(point: Point2D, polygon: Sequence[Point2D]) -> bool:
    """Ray-casting point-in-polygon check."""
    if len(polygon) < 3:
        return False
    px, py = point
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        intersects = ((yi > py) != (yj > py)) and (
            px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-9) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def polygon_bbox(polygon: Sequence[Point2D]) -> Tuple[float, float, float, float]:
    xs = [p[0] for p in polygon]
    ys = [p[1] for p in polygon]
    return (min(xs), min(ys), max(xs), max(ys))


def _orientation(a: Point2D, b: Point2D, c: Point2D) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def segments_intersect(p1: Point2D, p2: Point2D, q1: Point2D, q2: Point2D) -> bool:
    """Return True if line segments (p1, p2) and (q1, q2) intersect."""
    o1 = _orientation(p1, p2, q1)
    o2 = _orientation(p1, p2, q2)
    o3 = _orientation(q1, q2, p1)
    o4 = _orientation(q1, q2, p2)
    return (o1 * o2 < 0) and (o3 * o4 < 0)


def check_line_crossing(
    prev_pt: Point2D,
    curr_pt: Point2D,
    line_start: Point2D,
    line_end: Point2D,
) -> Optional[str]:
    """Return crossing direction ('A->B' or 'B->A') if trajectory crossed the tripwire."""
    if not segments_intersect(prev_pt, curr_pt, line_start, line_end):
        return None
    side = _orientation(line_start, line_end, curr_pt)
    return "A->B" if side >= 0 else "B->A"


def detections_in_polygon(
    detections: Sequence[dict],
    polygon_raw: Sequence[Sequence[float]],
    frame_width: int,
    frame_height: int,
    min_confidence: float,
    target_labels: Optional[Sequence[str]] = None,
) -> List[dict]:
    """Filter detections whose ground-contact point lies inside the polygon."""
    polygon = denormalize_points(polygon_raw, frame_width, frame_height)
    if len(polygon) < 3:
        return []
    allowed = {lbl.lower() for lbl in target_labels} if target_labels else None
    hits = []
    for det in detections:
        if det["confidence"] < min_confidence:
            continue
        if allowed is not None and det["label"].lower() not in allowed:
            continue
        pt = bbox_bottom_center(det["bbox"])
        if point_in_polygon(pt, polygon):
            hits.append(det)
    return hits

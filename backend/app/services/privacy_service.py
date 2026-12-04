"""Privacy safeguards: face & license-plate redaction, metadata stripping, and retention cleanup."""

from __future__ import annotations

import base64
import datetime
from functools import lru_cache
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from app.config.settings import Settings, get_settings


@dataclass
class RedactionResult:
    """Output from redacting a single video frame."""

    redacted_frame: np.ndarray
    jpeg_bytes: bytes
    data_uri: str
    faces_redacted: int
    plates_redacted: int
    redaction_applied: bool


@lru_cache(maxsize=8)
def _load_cascade(filename: str) -> Optional[cv2.CascadeClassifier]:
    cascades_dir = getattr(cv2.data, "haarcascades", "")
    if not cascades_dir:
        return None
    path = os.path.join(cascades_dir, filename)
    if not os.path.isfile(path):
        return None
    clf = cv2.CascadeClassifier(path)
    return None if clf.empty() else clf


def _blur_region(frame: np.ndarray, x1: int, y1: int, x2: int, y2: int) -> None:
    h, w = frame.shape[:2]
    cx1 = max(0, min(w - 1, int(x1)))
    cy1 = max(0, min(h - 1, int(y1)))
    cx2 = max(cx1 + 1, min(w, int(x2)))
    cy2 = max(cy1 + 1, min(h, int(y2)))
    roi = frame[cy1:cy2, cx1:cx2]
    if roi.size == 0:
        return
    kw = max(15, ((cx2 - cx1) // 3) | 1)
    kh = max(15, ((cy2 - cy1) // 3) | 1)
    frame[cy1:cy2, cx1:cx2] = cv2.GaussianBlur(roi, (kw, kh), 0)


class PrivacyRedactor:
    """Redacts faces and license plates before external VLM transmission or persistence."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._frontal_face = _load_cascade("haarcascade_frontalface_default.xml")
        self._profile_face = _load_cascade("haarcascade_profileface.xml")
        self._plate_cascade = _load_cascade("haarcascade_russian_plate_number.xml")

    def redact_frame(
        self,
        frame: np.ndarray,
        person_bboxes: Optional[Sequence[Sequence[float]]] = None,
    ) -> RedactionResult:
        """
        Blur faces and license-plate regions and re-encode JPEG to strip metadata.

        When Haar face detection misses steep CCTV angles, person_bboxes head regions
        (upper 28% of each detected person box) are also blurred as a safeguard.
        """
        output = frame.copy()
        faces_count = 0
        plates_count = 0
        redaction_applied = False

        if self.settings.privacy_redaction_enabled:
            gray = cv2.cvtColor(output, cv2.COLOR_BGR2GRAY)

            if self.settings.privacy_blur_faces:
                face_boxes: List[Tuple[int, int, int, int]] = []
                for clf in (self._frontal_face, self._profile_face):
                    if clf is None:
                        continue
                    detected = clf.detectMultiScale(
                        gray,
                        scaleFactor=1.15,
                        minNeighbors=4,
                        minSize=(20, 20),
                    )
                    for x, y, w, h in detected:
                        face_boxes.append((int(x), int(y), int(x + w), int(y + h)))

                for x1, y1, x2, y2 in face_boxes:
                    _blur_region(output, x1, y1, x2, y2)
                    faces_count += 1
                    redaction_applied = True

                # Fallback upper-body head-region privacy blur for CCTV angles
                if person_bboxes:
                    for bbox in person_bboxes:
                        if len(bbox) < 4:
                            continue
                        px1, py1, px2, py2 = map(float, bbox[:4])
                        box_h = max(0.0, py2 - py1)
                        if box_h >= 24.0:
                            _blur_region(output, int(px1), int(py1), int(px2), int(py1 + box_h * 0.28))
                            faces_count += 1
                            redaction_applied = True

            if self.settings.privacy_blur_plates and self._plate_cascade is not None:
                plates = self._plate_cascade.detectMultiScale(
                    gray,
                    scaleFactor=1.1,
                    minNeighbors=3,
                    minSize=(24, 10),
                )
                for x, y, w, h in plates:
                    _blur_region(output, int(x), int(y), int(x + w), int(y + h))
                    plates_count += 1
                    redaction_applied = True

        # Re-encode as JPEG (naturally strips any EXIF/camera metadata)
        ok, buf = cv2.imencode(".jpg", output, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        if not ok:
            raise RuntimeError("Failed to JPEG-encode redacted frame.")
        jpeg_bytes = buf.tobytes()
        data_uri = f"data:image/jpeg;base64,{base64.b64encode(jpeg_bytes).decode('ascii')}"

        return RedactionResult(
            redacted_frame=output,
            jpeg_bytes=jpeg_bytes,
            data_uri=data_uri,
            faces_redacted=faces_count,
            plates_redacted=plates_count,
            redaction_applied=redaction_applied,
        )

    def save_redacted_bytes(
        self,
        jpeg_bytes: bytes,
        event_type: str,
        events_dir: Optional[str] = None,
    ) -> str:
        """Persist redacted snapshot under events/redacted/<event_type>/ and return web path."""
        base_dir = events_dir or self.settings.events_dir
        safe_type = "".join(c for c in event_type if c.isalnum() or c in {"_", "-"}) or "EVENT"
        target_dir = Path(base_dir) / "redacted" / safe_type
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S_%f")
        filename = f"{safe_type}_redacted_{stamp}.jpg"
        file_path = target_dir / filename
        file_path.write_bytes(jpeg_bytes)
        return f"/events/redacted/{safe_type}/{filename}"


def purge_expired_artifacts(
    events_dir: str = "events",
    raw_retention_hours: int = 168,
    incident_retention_days: int = 90,
) -> dict:
    """Delete expired raw and redacted media artifacts according to retention policy."""
    root = Path(events_dir)
    if not root.exists():
        return {"raw_deleted": 0, "redacted_deleted": 0}

    now = time.time()
    raw_cutoff = now - (raw_retention_hours * 3600)
    redacted_cutoff = now - (incident_retention_days * 86400)
    raw_deleted = 0
    redacted_deleted = 0

    for path in root.rglob("*"):
        if not path.is_file():
            continue
        try:
            mtime = path.stat().st_mtime
            is_redacted = "redacted" in path.parts
            cutoff = redacted_cutoff if is_redacted else raw_cutoff
            if mtime < cutoff:
                path.unlink()
                if is_redacted:
                    redacted_deleted += 1
                else:
                    raw_deleted += 1
        except OSError:
            continue

    return {"raw_deleted": raw_deleted, "redacted_deleted": redacted_deleted}

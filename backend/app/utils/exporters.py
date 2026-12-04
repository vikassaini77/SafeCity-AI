"""CSV and PDF export utilities for incident reports and verified datasets."""

from __future__ import annotations

import csv
import io
from typing import Any, Dict, List


def export_incidents_csv(incidents: List[Dict[str, Any]]) -> str:
    """Serialize incidents list to UTF-8 CSV text."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "ID",
            "Site",
            "Camera",
            "Event Type",
            "Severity",
            "Lifecycle Status",
            "Review Status",
            "Assigned To",
            "Model Version",
            "Timestamp",
            "AI Summary",
            "Resolution Notes",
        ]
    )
    for inc in incidents:
        intel_summary = ((inc.get("intelligence") or {}).get("analysis") or {}).get("incident_summary", "")
        writer.writerow(
            [
                inc.get("id", ""),
                inc.get("site_name", ""),
                inc.get("camera_id", ""),
                inc.get("type", ""),
                inc.get("severity", ""),
                inc.get("lifecycle_status", ""),
                inc.get("review_status", ""),
                inc.get("assigned_to") or "",
                inc.get("model_version", ""),
                inc.get("timestamp", ""),
                intel_summary,
                inc.get("resolution_notes") or "",
            ]
        )
    return buf.getvalue()


def _escape_pdf_text(text: str) -> str:
    ascii_safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_incident_pdf_bytes(incident: Dict[str, Any]) -> bytes:
    """Generate a self-contained PDF 1.4 investigation report for a single incident."""
    intel = incident.get("intelligence") or {}
    analysis = intel.get("analysis") or {}
    lines = [
        f"SafeCity AI - Incident Investigation Report #{incident.get('id')}",
        "=" * 64,
        f"Event Type: {incident.get('type')} | Severity: {incident.get('severity')}",
        f"Site / Camera: {incident.get('site_name')} / {incident.get('camera_id')}",
        f"Detected At: {incident.get('timestamp')}",
        f"Lifecycle Status: {incident.get('lifecycle_status')} | Review: {incident.get('review_status')}",
        f"Assigned Operator: {incident.get('assigned_to') or 'Unassigned'}",
        f"Detection Model: {incident.get('model_version')}",
        "",
        "AI Incident Summary (Decision-Support Only - Human Review Required):",
        str(analysis.get("incident_summary") or "No VLM summary generated."),
        "",
        "Uncertainty & Limitations:",
        "; ".join(analysis.get("uncertainty_notes") or ["None recorded."]),
        "",
        "Resolution Notes:",
        str(incident.get("resolution_notes") or "Pending resolution."),
    ]

    # Wrap long lines to ~88 chars
    wrapped: List[str] = []
    for raw in lines:
        if len(raw) <= 88:
            wrapped.append(raw)
        else:
            words = raw.split(" ")
            cur = ""
            for w in words:
                if len(cur) + len(w) + 1 > 88:
                    wrapped.append(cur)
                    cur = w
                else:
                    cur = f"{cur} {w}".strip()
            if cur:
                wrapped.append(cur)

    text_ops = ["BT", "/F1 10 Tf", "50 760 Td", "14 TL"]
    for idx, ln in enumerate(wrapped[:48]):
        esc = _escape_pdf_text(ln)
        if idx == 0:
            text_ops.append(f"({esc}) Tj")
        else:
            text_ops.append(f"T* ({esc}) Tj")
    text_ops.append("ET")
    stream_bytes = "\n".join(text_ops).encode("latin-1")

    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1") + stream_bytes + b"\nendstream endobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    pdf.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(pdf)

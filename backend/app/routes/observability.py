"""Prometheus-compatible /metrics endpoint and lightweight HTTP request telemetry."""

from __future__ import annotations

import threading
from collections import defaultdict
from typing import Dict, Tuple

from fastapi import APIRouter, Response

from app.services.camera_manager import camera_manager
from app.services.incident_queue import incident_queue
from app.services.providers.router import get_provider_router
from app.utils.socket_manager import manager

router = APIRouter(tags=["observability"])


class _MetricsRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.request_counts: Dict[Tuple[str, str, int], int] = defaultdict(int)
        self.duration_sum_sec: float = 0.0
        self.duration_count: int = 0

    def observe_request(self, method: str, path: str, status_code: int, duration_sec: float) -> None:
        # Normalize path ids/hashes to keep metric cardinality bounded
        parts = [p for p in path.split("/") if p][:3]
        path_group = "/" + "/".join(parts)
        with self._lock:
            self.request_counts[(method.upper(), path_group, int(status_code))] += 1
            self.duration_sum_sec += max(0.0, float(duration_sec))
            self.duration_count += 1


metrics_registry = _MetricsRegistry()


@router.get("/metrics")
def prometheus_metrics():
    """Expose SafeCity AI operational, queue, WebSocket, and AI circuit metrics in Prometheus format."""
    q_stats = incident_queue.stats()
    with camera_manager._lock:
        workers = list(camera_manager._workers.values())
    online_workers = sum(1 for w in workers if getattr(w, "status", "") == "online")
    ws_count = len(manager.active_connections)

    try:
        circuits = get_provider_router().circuit_status()
    except Exception:
        circuits = {}

    state_num = {"closed": 0, "half_open": 1, "open": 2}
    lines = [
        "# HELP safecity_http_requests_total Total HTTP requests served by route group and status",
        "# TYPE safecity_http_requests_total counter",
    ]
    with metrics_registry._lock:
        for (method, path_group, status_code), count in sorted(metrics_registry.request_counts.items()):
            lines.append(
                f'safecity_http_requests_total{{method="{method}",path="{path_group}",status="{status_code}"}} {count}'
            )
        lines.extend(
            [
                "# HELP safecity_http_request_duration_seconds_sum Cumulative HTTP request duration in seconds",
                "# TYPE safecity_http_request_duration_seconds_sum counter",
                f"safecity_http_request_duration_seconds_sum {metrics_registry.duration_sum_sec:.6f}",
                "# HELP safecity_http_request_duration_seconds_count Total timed HTTP requests",
                "# TYPE safecity_http_request_duration_seconds_count counter",
                f"safecity_http_request_duration_seconds_count {metrics_registry.duration_count}",
            ]
        )

    lines.extend(
        [
            "# HELP safecity_camera_workers_total Total active camera worker threads",
            "# TYPE safecity_camera_workers_total gauge",
            f"safecity_camera_workers_total {len(workers)}",
            "# HELP safecity_camera_workers_online Online camera workers",
            "# TYPE safecity_camera_workers_online gauge",
            f"safecity_camera_workers_online {online_workers}",
            "# HELP safecity_ws_connections_active Active authenticated WebSocket clients",
            "# TYPE safecity_ws_connections_active gauge",
            f"safecity_ws_connections_active {ws_count}",
            "# HELP safecity_incident_queue_depth Current queued incidents awaiting VLM analysis",
            "# TYPE safecity_incident_queue_depth gauge",
            f"safecity_incident_queue_depth {q_stats.get('queue_depth', 0)}",
            "# HELP safecity_incident_queue_processed_total Processed incident intelligence jobs",
            "# TYPE safecity_incident_queue_processed_total counter",
            f"safecity_incident_queue_processed_total {q_stats.get('processed', 0)}",
            "# HELP safecity_incident_queue_dropped_total Dropped jobs due to queue backpressure",
            "# TYPE safecity_incident_queue_dropped_total counter",
            f"safecity_incident_queue_dropped_total {q_stats.get('dropped_full', 0)}",
            "# HELP safecity_ai_circuit_state AI provider circuit breaker state (0=closed,1=half_open,2=open)",
            "# TYPE safecity_ai_circuit_state gauge",
        ]
    )
    for prov, snap in sorted(circuits.items()):
        val = state_num.get(snap.get("state", "closed"), 0)
        lines.append(f'safecity_ai_circuit_state{{provider="{prov}"}} {val}')

    body = "\n".join(lines) + "\n"
    return Response(content=body, media_type="text/plain; version=0.0.4; charset=utf-8")

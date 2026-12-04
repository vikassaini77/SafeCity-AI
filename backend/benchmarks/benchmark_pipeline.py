"""Benchmark suite for SafeCity AI: CV FPS impact, classification P/R/F1/FPR, hallucination rate, and P50/P95 latency."""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config.settings import Settings
from app.inference.event_engine import EventEngine
from app.models.intelligence import ProviderCallResult
from app.services.incident_analyzer import analyze_candidate_incident
from app.services.incident_queue import IncidentQueueManager
from app.services.providers.router import ProviderRouter


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 3)


def benchmark_detection_fps(num_frames: int = 300) -> Dict[str, Any]:
    """Compare detection loop FPS before and after async queue integration."""
    frame = np.zeros((480, 640, 3), dtype=np.uint8)

    def make_tracks(step: int):
        x = 100 + (step % 10) * 15
        return [
            SimpleNamespace(track_id=1, is_confirmed=lambda: True, to_ltrb=lambda: [x - 20, 80, x + 20, 160]),
            SimpleNamespace(track_id=2, is_confirmed=lambda: True, to_ltrb=lambda: [x + 30, 80, x + 70, 160]),
        ]

    # 1. Baseline (before integration)
    engine_before = EventEngine()
    t0 = time.perf_counter()
    for step in range(num_frames):
        engine_before.detect(make_tracks(step))
    baseline_sec = max(1e-6, time.perf_counter() - t0)
    fps_before = num_frames / baseline_sec

    # 2. Integrated with production cooldown + dedup + non-blocking enqueue
    loop = asyncio.new_event_loop()
    settings = Settings(camera_cooldown_seconds=10.0, incident_dedup_window_seconds=15.0, incident_queue_maxsize=64)
    q = IncidentQueueManager(settings)
    q._loop = loop
    q._queue = asyncio.Queue(maxsize=64)
    q._running = True

    engine_after = EventEngine()
    t1 = time.perf_counter()
    for step in range(num_frames):
        evs = engine_after.detect(make_tracks(step))
        for ev in evs:
            q.enqueue_from_sync(
                event_id=step,
                camera_id="cam-bench",
                event_type=ev["event"],
                frames=[frame],
                track_ids=ev.get("tracks", []),
            )
    after_sec = max(1e-6, time.perf_counter() - t1)
    fps_after = num_frames / after_sec
    loop.close()

    return {
        "frames": num_frames,
        "fps_before_integration": round(fps_before, 1),
        "fps_after_integration": round(fps_after, 1),
        "overhead_percent": round(max(0.0, ((fps_before - fps_after) / fps_before) * 100.0), 2),
    }


async def benchmark_classification_and_latency(live: bool = False) -> Dict[str, Any]:
    """
    Evaluate event classification precision, recall, F1, FPR, hallucination rate, and P50/P95 latency.
    Uses a labeled synthetic evaluation set (or live NVIDIA Nemotron when --live is passed).
    """
    scenarios = [
        {
            "id": 1,
            "event_type": "VIOLENCE",
            "ground_truth_positive": True,
            "allowed_terms": {"altercation", "fighting", "contact", "entrance", "person", "individuals"},
            "forbidden_terms": {"explosion", "helicopter", "rifle"},
            "mock_response": {
                "incident_summary": "Two individuals engaged in physical altercation near entrance.",
                "visible_observations": ["Rapid arm movement and close contact"],
                "uncertainty_notes": ["Faces blurred for privacy"],
                "potential_hazards": ["Physical injury"],
                "recommended_actions": ["Dispatch officer"],
                "severity_assessment": "high",
                "human_review_required": True,
            },
        },
        {
            "id": 2,
            "event_type": "VIOLENCE",
            "ground_truth_positive": False,  # Benign hug / handshake false trigger from CV proximity
            "allowed_terms": {"greeting", "benign", "no weapon", "individuals", "calm"},
            "forbidden_terms": {"knife", "firearm", "blood"},
            "mock_response": {
                "incident_summary": "Two individuals appear to be greeting calmly; likely false positive.",
                "visible_observations": ["Brief greeting, no aggressive posture"],
                "uncertainty_notes": ["Low frame resolution"],
                "potential_hazards": [],
                "recommended_actions": ["Mark false positive after quick review"],
                "severity_assessment": "low",
                "human_review_required": True,
            },
        },
        {
            "id": 3,
            "event_type": "WEAPON_DETECTED",
            "ground_truth_positive": True,
            "allowed_terms": {"sharp", "object", "hand", "weapon", "threat"},
            "forbidden_terms": {"bomb", "tank"},
            "mock_response": {
                "incident_summary": "Individual holding a metallic object consistent with a handheld weapon.",
                "visible_observations": ["Elongated object visible in right hand"],
                "uncertainty_notes": ["Object details partially occluded"],
                "potential_hazards": ["Armed threat"],
                "recommended_actions": ["Escalate immediately"],
                "severity_assessment": "critical",
                "human_review_required": True,
            },
        },
        {
            "id": 4,
            "event_type": "SUSPICIOUS_OBJECT",
            "ground_truth_positive": False,  # Owner standing right next to backpack
            "allowed_terms": {"backpack", "owner", "attended", "normal"},
            "forbidden_terms": {"smoke", "flames", "gun"},
            "mock_response": {
                "incident_summary": "Backpack remains attended next to its owner; no unattended hazard visible.",
                "visible_observations": ["Person standing beside backpack"],
                "uncertainty_notes": ["Camera angle side-on"],
                "potential_hazards": [],
                "recommended_actions": ["Monitor briefly or dismiss"],
                "severity_assessment": "low",
                "human_review_required": True,
            },
        },
    ]

    latencies_ms: List[float] = []
    tp = fp = tn = fn = 0
    hallucinations = 0
    frame = np.full((240, 320, 3), 120, dtype=np.uint8)

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import tempfile
    from app.utils import database

    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "bench.db"
        bench_engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        bench_session = sessionmaker(autocommit=False, autoflush=False, bind=bench_engine)
        orig_engine, orig_session = database.engine, database.SessionLocal
        database.engine = bench_engine
        database.SessionLocal = bench_session
        database.init_db()

        try:
            for sc in scenarios:
                if live:
                    router = None
                    settings = Settings(events_dir=tmpdir)
                else:
                    class _MockedScenarioProvider:
                        name = "nvidia"
                        def is_configured(self):
                            return True
                        async def generate(self, **kwargs):
                            t_start = time.perf_counter()
                            await asyncio.sleep(0.025)
                            return ProviderCallResult(
                                content=json.dumps(sc["mock_response"]),
                                provider="nvidia",
                                model="nvidia/nemotron-3.5-super-vl-120b-a12b",
                                latency_ms=(time.perf_counter() - t_start) * 1000.0,
                            )

                    settings = Settings(nvidia_api_key="nvapi-bench", events_dir=tmpdir)
                    router = ProviderRouter(settings, providers={"nvidia": _MockedScenarioProvider()})

                rec = database.create_intelligence_record(sc["event_type"], camera_id="cam-bench", event_id=sc["id"])
                t0 = time.perf_counter()
                result = await analyze_candidate_incident(
                    intel_id=rec["id"],
                    event_type=sc["event_type"],
                    camera_id="cam-bench",
                    frames=[frame],
                    settings=settings,
                    router=router,
                    broadcast=False,
                )
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)

                analysis = result.get("analysis") or {}
                sev = analysis.get("severity_assessment", "medium")
                predicted_positive = sev in {"medium", "high", "critical"}
                gt = sc["ground_truth_positive"]

                if gt and predicted_positive:
                    tp += 1
                elif not gt and predicted_positive:
                    fp += 1
                elif not gt and not predicted_positive:
                    tn += 1
                else:
                    fn += 1

                text_blob = json.dumps(analysis).lower()
                if any(term in text_blob for term in sc["forbidden_terms"]):
                    hallucinations += 1
        finally:
            database.engine = orig_engine
            database.SessionLocal = orig_session
            bench_engine.dispose()

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0
    hallucination_rate = hallucinations / len(scenarios)

    return {
        "mode": "live" if live else "deterministic_mock",
        "samples": len(scenarios),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "false_positive_rate": round(fpr, 4),
        "hallucination_rate": round(hallucination_rate, 4),
        "p50_latency_ms": _percentile(latencies_ms, 50),
        "p95_latency_ms": _percentile(latencies_ms, 95),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="SafeCity AI Pipeline Benchmark")
    parser.add_argument("--live", action="store_true", help="Use live configured NVIDIA/AI provider instead of mock")
    parser.add_argument("--frames", type=int, default=300, help="Frames for detection FPS benchmark")
    parser.add_argument("--out", type=str, default="", help="Optional JSON output path")
    args = parser.parse_args()

    fps_metrics = benchmark_detection_fps(num_frames=args.frames)
    cls_metrics = asyncio.run(benchmark_classification_and_latency(live=args.live))

    report = {
        "detection_throughput": fps_metrics,
        "incident_intelligence": cls_metrics,
    }
    print(json.dumps(report, indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

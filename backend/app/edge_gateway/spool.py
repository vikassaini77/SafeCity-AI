"""Bounded SQLite offline spool for Edge Gateway disconnected resilience."""

from __future__ import annotations

import datetime
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional


class EdgeOfflineSpool:
    """Persistent local SQLite buffer storing redacted edge incidents until cloud ACK."""

    def __init__(self, db_path: str | Path = "edge_spool.db", max_pending: int = 500) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_pending = max(10, max_pending)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS edge_pending_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    idempotency_key TEXT UNIQUE NOT NULL,
                    camera_id TEXT NOT NULL,
                    site_name TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    track_ids_json TEXT NOT NULL,
                    model_version TEXT NOT NULL,
                    redacted_jpeg_b64 TEXT,
                    redaction_applied INTEGER NOT NULL DEFAULT 1,
                    synced INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def enqueue(
        self,
        *,
        camera_id: str,
        site_name: str,
        event_type: str,
        severity: str = "high",
        timestamp: Optional[str] = None,
        track_ids: Optional[List[Any]] = None,
        model_version: str = "edge-yolo-1.0",
        redacted_jpeg_b64: Optional[str] = None,
        redaction_applied: bool = True,
        idempotency_key: Optional[str] = None,
    ) -> str:
        key = idempotency_key or f"edge-{uuid.uuid4().hex}"
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO edge_pending_events (
                    idempotency_key, camera_id, site_name, event_type, severity,
                    timestamp, track_ids_json, model_version, redacted_jpeg_b64,
                    redaction_applied, synced, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    key,
                    camera_id,
                    site_name,
                    event_type,
                    severity,
                    timestamp or now_iso,
                    json.dumps(track_ids or []),
                    model_version,
                    redacted_jpeg_b64,
                    1 if redaction_applied else 0,
                    now_iso,
                ),
            )
            # Enforce bounded spool capacity by purging synced rows first, then oldest overflow
            cur = conn.execute("SELECT COUNT(*) FROM edge_pending_events WHERE synced = 0")
            pending_count = int(cur.fetchone()[0])
            if pending_count > self.max_pending:
                overflow = pending_count - self.max_pending
                conn.execute(
                    """
                    DELETE FROM edge_pending_events
                    WHERE id IN (
                        SELECT id FROM edge_pending_events
                        WHERE synced = 0
                        ORDER BY id ASC
                        LIMIT ?
                    )
                    """,
                    (overflow,),
                )
            conn.commit()
        return key

    def pending_items(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM edge_pending_events
                WHERE synced = 0
                ORDER BY id ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            {
                "idempotency_key": r["idempotency_key"],
                "camera_id": r["camera_id"],
                "site_name": r["site_name"],
                "event_type": r["event_type"],
                "severity": r["severity"],
                "timestamp": r["timestamp"],
                "track_ids": json.loads(r["track_ids_json"] or "[]"),
                "model_version": r["model_version"],
                "redacted_jpeg_b64": r["redacted_jpeg_b64"],
                "redaction_applied": bool(r["redaction_applied"]),
            }
            for r in rows
        ]

    def mark_synced(self, idempotency_keys: List[str]) -> None:
        if not idempotency_keys:
            return
        placeholders = ",".join("?" for _ in idempotency_keys)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE edge_pending_events SET synced = 1 WHERE idempotency_key IN ({placeholders})",
                idempotency_keys,
            )
            conn.commit()

    def stats(self) -> Dict[str, int]:
        with self._connect() as conn:
            pending = int(conn.execute("SELECT COUNT(*) FROM edge_pending_events WHERE synced = 0").fetchone()[0])
            synced = int(conn.execute("SELECT COUNT(*) FROM edge_pending_events WHERE synced = 1").fetchone()[0])
        return {"pending": pending, "synced": synced}

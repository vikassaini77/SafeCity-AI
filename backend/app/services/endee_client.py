# backend/app/services/endee_client.py

import uuid
from typing import Any, Dict, List, Optional

from app.utils import database


class EndeeClient:
    def __init__(self):
        """
        Persistent, tenant-isolated Endee vector storage wrapper.
        Uses SQLite-backed persistence (`endee_vectors`) synced with in-memory cosine index.
        """
        self.storage: List[Dict[str, Any]] = []
        self._loaded_engine_id: Optional[int] = None

    def _ensure_hydrated(self) -> None:
        eng_id = id(database.engine)
        if self._loaded_engine_id == eng_id:
            return
        try:
            self.storage = database.query_endee_vectors_db()
        except Exception:
            self.storage = []
        self._loaded_engine_id = eng_id

    def clear(self, organization_id: Optional[str] = None) -> None:
        self._ensure_hydrated()
        if organization_id is None:
            self.storage.clear()
        else:
            self.storage = [r for r in self.storage if r.get("organization_id") != organization_id]
        try:
            database.clear_endee_vectors_db(organization_id=organization_id)
        except Exception:
            pass

    def insert(
        self,
        vector,
        metadata,
        text,
        organization_id: str = "org-default",
    ) -> str:
        """
        Store vector + metadata scoped strictly to organization_id (persisted in SQLite + memory).
        """
        self._ensure_hydrated()
        rec_id = str(uuid.uuid4())
        meta = {**(metadata or {}), "organization_id": organization_id}
        record = {
            "id": rec_id,
            "organization_id": organization_id,
            "vector": [float(v) for v in vector],
            "metadata": meta,
            "text": text,
        }
        self.storage.append(record)
        try:
            database.save_endee_vector_db(
                record_id=rec_id,
                organization_id=organization_id,
                vector=record["vector"],
                metadata=meta,
                text=text,
            )
        except Exception:
            pass
        return rec_id

    def search(
        self,
        query_vector,
        top_k: int = 5,
        organization_id: Optional[str] = None,
        camera_id: Optional[str] = None,
        site_name: Optional[str] = None,
        event_type: Optional[str] = None,
        severity: Optional[str] = None,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Tenant-isolated cosine similarity search with metadata & time-range filtering.
        """
        self._ensure_hydrated()

        def cosine_similarity(a, b):
            dot = sum(x * y for x, y in zip(a, b))
            norm_a = sum(x * x for x in a) ** 0.5
            norm_b = sum(x * x for x in b) ** 0.5
            return dot / (norm_a * norm_b + 1e-10)

        scored = []
        for item in self.storage:
            if organization_id is not None and item.get("organization_id", "org-default") != organization_id:
                continue
            meta = item.get("metadata") or {}
            if camera_id and meta.get("camera_id") != camera_id:
                continue
            if site_name and str(meta.get("site_name") or "").lower() != site_name.lower():
                continue
            if event_type and str(meta.get("event_type") or "").lower() != event_type.lower():
                continue
            if severity and str(meta.get("severity") or "").lower() != severity.lower():
                continue
            ts = str(meta.get("timestamp") or "")
            if start_time and ts and ts < start_time:
                continue
            if end_time and ts and ts > end_time:
                continue

            score = cosine_similarity(query_vector, item["vector"])
            scored.append((score, {**item, "score": round(float(score), 4)}))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored[:top_k]]


# Singleton
endee_client = EndeeClient()

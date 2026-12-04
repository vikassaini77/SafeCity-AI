# backend/app/services/embedding_service.py

import hashlib
import math
import os
import re
import threading
from typing import List


class EmbeddingService:
    """Lazy-loaded all-MiniLM-L6-v2 embeddings with offline deterministic fallback."""

    def __init__(self) -> None:
        self._model = None
        self._load_attempted = False
        self._lock = threading.Lock()

    def _get_model(self):
        if self._load_attempted:
            return self._model
        with self._lock:
            if self._load_attempted:
                return self._model
            self._load_attempted = True
            allow_download = os.getenv("EMBEDDING_ALLOW_DOWNLOAD", "false").lower() in {"1", "true", "yes"}
            try:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(
                    "all-MiniLM-L6-v2",
                    local_files_only=not allow_download,
                )
            except Exception as exc:
                print(f"⚠️ SentenceTransformer unavailable ({exc}); using offline deterministic 384-d fallback.")
                self._model = None
            return self._model

    @staticmethod
    def _fallback_embed(text: str, dim: int = 384) -> List[float]:
        vec = [0.0] * dim
        tokens = re.findall(r"[a-z0-9]+", (text or "").lower()) or ["empty"]
        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_text(self, text: str) -> List[float]:
        model = self._get_model()
        if model is not None:
            return model.encode(text).tolist()
        return self._fallback_embed(text)


# Singleton instance
embedding_service = EmbeddingService()

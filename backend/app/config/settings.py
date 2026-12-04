"""Centralized environment-driven configuration for SafeCity AI."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import List, Literal, Optional

from dotenv import find_dotenv, load_dotenv
from pydantic import BaseModel, Field, field_validator

load_dotenv(find_dotenv(usecwd=True))
load_dotenv()

ProviderName = Literal["nvidia", "gemini", "openai"]
AIProcessingMode = Literal["local_only", "privacy_redacted_cloud", "enterprise_private_inference"]


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return int(raw)


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return float(raw)


def _env_list(name: str, default: str = "") -> List[str]:
    raw = os.getenv(name, default)
    return [item.strip().lower() for item in raw.split(",") if item.strip()]


class Settings(BaseModel):
    """Typed runtime settings with secure secret handling and explicit fallback gates."""

    # Provider routing & explicit fallback authorization
    ai_primary_provider: ProviderName = "nvidia"
    allow_provider_fallback: bool = False
    fallback_authorized: bool = False
    fallback_providers: List[str] = Field(default_factory=list)

    # NVIDIA Nemotron configuration
    nvidia_api_key: Optional[str] = None
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    nvidia_enable_thinking: bool = False

    # Google Gemini configuration
    gemini_api_key: Optional[str] = None
    gemini_model: str = "gemini-2.5-flash"

    # OpenAI configuration
    openai_api_key: Optional[str] = None
    openai_base_url: Optional[str] = None
    openai_model: str = "gpt-4o-mini"

    # Timeout, retry & rate-limit protections
    ai_timeout_seconds: float = Field(default=30.0, gt=0.1, le=300.0)
    ai_max_retries: int = Field(default=2, ge=0, le=6)
    ai_backoff_base_seconds: float = Field(default=1.0, ge=0.05, le=30.0)
    ai_backoff_max_seconds: float = Field(default=12.0, ge=0.1, le=120.0)
    ai_max_concurrency: int = Field(default=2, ge=1, le=32)
    ai_rate_limit_rpm: int = Field(default=20, ge=1, le=600)

    # Bounded incident pipeline, deduplication & cooldowns
    incident_queue_maxsize: int = Field(default=32, ge=1, le=1000)
    incident_dedup_window_seconds: float = Field(default=15.0, ge=0.0, le=600.0)
    camera_cooldown_seconds: float = Field(default=10.0, ge=0.0, le=600.0)
    representative_frames_count: int = Field(default=3, ge=1, le=5)

    # Optional Celery / Redis integration (when compatible & configured)
    celery_broker_url: Optional[str] = None
    celery_result_backend: Optional[str] = None

    # Privacy, redaction, AI data protection & retention safeguards
    ai_processing_mode: AIProcessingMode = "privacy_redacted_cloud"
    ai_external_kill_switch: bool = False
    enterprise_inference_base_url: Optional[str] = None
    privacy_redaction_enabled: bool = True
    privacy_blur_faces: bool = True
    privacy_blur_plates: bool = True
    external_vlm_authorized: bool = True
    raw_retention_hours: int = Field(default=168, ge=1, le=8760)
    incident_retention_days: int = Field(default=90, ge=1, le=3650)
    events_dir: str = "events"

    @field_validator("ai_processing_mode", mode="before")
    @classmethod
    def _normalize_ai_mode(cls, value: str) -> str:
        norm = str(value or "privacy_redacted_cloud").strip().lower()
        if norm not in {"local_only", "privacy_redacted_cloud", "enterprise_private_inference"}:
            return "privacy_redacted_cloud"
        return norm

    @field_validator("ai_primary_provider", mode="before")
    @classmethod
    def _normalize_provider(cls, value: str) -> str:
        normalized = str(value).strip().lower()
        if normalized not in {"nvidia", "gemini", "openai"}:
            raise ValueError(f"Unsupported AI provider: {value}")
        return normalized

    @property
    def is_fallback_enabled(self) -> bool:
        """Fallback is only active when both explicitly enabled AND authorized."""
        return bool(self.allow_provider_fallback and self.fallback_authorized)

    @property
    def celery_enabled(self) -> bool:
        return bool(self.celery_broker_url)

    def has_provider_key(self, provider: str) -> bool:
        key_map = {
            "nvidia": self.nvidia_api_key,
            "gemini": self.gemini_api_key,
            "openai": self.openai_api_key,
        }
        return bool(key_map.get(provider))

    def masked_provider_summary(self) -> dict:
        """Return safe non-secret provider metadata for diagnostics and UI."""
        return {
            "primary_provider": self.ai_primary_provider,
            "fallback_enabled": self.is_fallback_enabled,
            "fallback_providers": self.fallback_providers if self.is_fallback_enabled else [],
            "external_vlm_authorized": self.external_vlm_authorized,
            "privacy_redaction_enabled": self.privacy_redaction_enabled,
            "providers": {
                "nvidia": {
                    "configured": bool(self.nvidia_api_key),
                    "model": self.nvidia_model,
                    "base_url": self.nvidia_base_url,
                },
                "gemini": {
                    "configured": bool(self.gemini_api_key),
                    "model": self.gemini_model,
                },
                "openai": {
                    "configured": bool(self.openai_api_key),
                    "model": self.openai_model,
                },
            },
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load Settings from environment variables (cached; clear cache in tests)."""
    load_dotenv(find_dotenv(usecwd=True))
    return Settings(
        ai_primary_provider=os.getenv("AI_PRIMARY_PROVIDER", "nvidia"),
        allow_provider_fallback=_env_bool("ALLOW_PROVIDER_FALLBACK", False),
        fallback_authorized=_env_bool("FALLBACK_AUTHORIZED", False),
        fallback_providers=_env_list("FALLBACK_PROVIDERS", ""),
        nvidia_api_key=os.getenv("NVIDIA_API_KEY") or None,
        nvidia_base_url=os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"),
        nvidia_model=os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
        nvidia_enable_thinking=_env_bool("NVIDIA_ENABLE_THINKING", False),
        gemini_api_key=os.getenv("GEMINI_API_KEY") or None,
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        openai_base_url=os.getenv("OPENAI_BASE_URL") or None,
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        ai_timeout_seconds=_env_float("AI_TIMEOUT_SECONDS", 30.0),
        ai_max_retries=_env_int("AI_MAX_RETRIES", 2),
        ai_backoff_base_seconds=_env_float("AI_BACKOFF_BASE_SECONDS", 1.0),
        ai_backoff_max_seconds=_env_float("AI_BACKOFF_MAX_SECONDS", 12.0),
        ai_max_concurrency=_env_int("AI_MAX_CONCURRENCY", 2),
        ai_rate_limit_rpm=_env_int("AI_RATE_LIMIT_RPM", 20),
        incident_queue_maxsize=_env_int("INCIDENT_QUEUE_MAXSIZE", 32),
        incident_dedup_window_seconds=_env_float("INCIDENT_DEDUP_WINDOW_SECONDS", 15.0),
        camera_cooldown_seconds=_env_float("CAMERA_COOLDOWN_SECONDS", 10.0),
        representative_frames_count=_env_int("REPRESENTATIVE_FRAMES_COUNT", 3),
        celery_broker_url=os.getenv("CELERY_BROKER_URL") or None,
        celery_result_backend=os.getenv("CELERY_RESULT_BACKEND") or None,
        privacy_redaction_enabled=_env_bool("PRIVACY_REDACTION_ENABLED", True),
        privacy_blur_faces=_env_bool("PRIVACY_BLUR_FACES", True),
        privacy_blur_plates=_env_bool("PRIVACY_BLUR_PLATES", True),
        external_vlm_authorized=_env_bool("EXTERNAL_VLM_AUTHORIZED", True),
        ai_processing_mode=os.getenv("AI_PROCESSING_MODE", "privacy_redacted_cloud"),
        ai_external_kill_switch=_env_bool("AI_EXTERNAL_KILL_SWITCH", False),
        enterprise_inference_base_url=os.getenv("ENTERPRISE_INFERENCE_BASE_URL") or None,
        raw_retention_hours=_env_int("RAW_RETENTION_HOURS", 168),
        incident_retention_days=_env_int("INCIDENT_RETENTION_DAYS", 90),
        events_dir=os.getenv("EVENTS_DIR", "events"),
    )

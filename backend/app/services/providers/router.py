"""Provider router with circuit breakers, TTL response cache, token/cost ledger, and JSON validation."""

from __future__ import annotations

import asyncio
import datetime
import hashlib
import json
import logging
import re
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Sequence

from pydantic import ValidationError

from app.config.settings import Settings, get_settings
from app.models.intelligence import ProviderCallResult, StructuredIncidentAnalysis
from app.services.dlp import DLPViolationError, inspect_text
from app.services.egress import EgressBlockedError, validate_outbound_url
from app.services.providers.base import (
    AsyncRateLimiter,
    BaseMultimodalProvider,
    CircuitBreaker,
    ProviderCircuitOpenError,
    ProviderConfigurationError,
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    estimate_cost_usd,
    estimate_tokens,
)
from app.services.providers.gemini_provider import GeminiProvider
from app.services.providers.nvidia_provider import NvidiaProvider
from app.services.providers.openai_provider import OpenAIProvider
from app.utils.database import (
    get_org_ai_policy_db,
    record_ai_usage_db,
    record_security_event_db,
)

ai_obs_logger = logging.getLogger("safecity.ai_observability")


def _categorize_error(exc: Exception) -> str:
    if isinstance(exc, ProviderCircuitOpenError):
        return "circuit_open"
    if isinstance(exc, ProviderTimeoutError) or isinstance(exc, asyncio.TimeoutError):
        return "timeout"
    if isinstance(exc, ProviderRateLimitError):
        return "rate_limit"
    if isinstance(exc, ProviderConfigurationError):
        return "configuration"
    if isinstance(exc, ValidationError):
        return "validation"
    msg = str(exc).lower()
    if "429" in msg or "rate" in msg:
        return "rate_limit"
    if "timeout" in msg or "timed out" in msg:
        return "timeout"
    if "api_key" in msg or "unauthorized" in msg or "401" in msg:
        return "authentication"
    return "api_error"


def extract_json_payload(raw_text: str) -> dict:
    """Extract and parse a JSON object from model output, tolerating fenced blocks."""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        raise ValueError("Empty model response; expected JSON object.")

    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        cleaned = fenced.group(1).strip()
    elif not cleaned.startswith("{"):
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1]

    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("Expected top-level JSON object.")
    return parsed


def parse_structured_analysis(raw_text: str) -> StructuredIncidentAnalysis:
    """Validate raw model output against StructuredIncidentAnalysis, stripping uncalibrated claims."""
    payload = extract_json_payload(raw_text)
    payload.pop("confidence", None)
    payload.pop("probability", None)
    payload.pop("confidence_score", None)
    payload["is_calibrated_probability"] = False
    if "human_review_required" not in payload:
        payload["human_review_required"] = True
    return StructuredIncidentAnalysis.model_validate(payload)


class ResponseCache:
    """Bounded LRU + TTL response cache scoped by tenant and prompt."""

    def __init__(self, max_entries: int = 128, ttl_seconds: float = 120.0) -> None:
        self.max_entries = max(1, max_entries)
        self.ttl_seconds = max(0.0, ttl_seconds)
        self._items: OrderedDict[str, tuple[float, ProviderCallResult]] = OrderedDict()

    @staticmethod
    def build_key(payload: Dict[str, Any]) -> str:
        raw = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def get(self, key: str) -> Optional[ProviderCallResult]:
        if self.ttl_seconds <= 0:
            return None
        entry = self._items.get(key)
        if entry is None:
            return None
        expires_at, result = entry
        if time.monotonic() > expires_at:
            self._items.pop(key, None)
            return None
        self._items.move_to_end(key)
        return result.model_copy(update={"cached": True, "latency_ms": 0.0, "attempts": 0})

    def set(self, key: str, value: ProviderCallResult) -> None:
        if self.ttl_seconds <= 0:
            return
        self._items[key] = (time.monotonic() + self.ttl_seconds, value)
        self._items.move_to_end(key)
        while len(self._items) > self.max_entries:
            self._items.popitem(last=False)

    def clear(self) -> None:
        self._items.clear()


class ProviderRouter:
    """Routes async requests to NVIDIA Nemotron with circuit breakers, caching, and cost logging."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        providers: Optional[Dict[str, BaseMultimodalProvider]] = None,
        circuit_failure_threshold: int = 3,
        circuit_recovery_seconds: float = 30.0,
        cache_ttl_seconds: float = 120.0,
    ) -> None:
        self.settings = settings or get_settings()
        self.providers: Dict[str, BaseMultimodalProvider] = providers or {
            "nvidia": NvidiaProvider(self.settings),
            "gemini": GeminiProvider(self.settings),
            "openai": OpenAIProvider(self.settings),
        }
        self._semaphore = asyncio.Semaphore(self.settings.ai_max_concurrency)
        self._rate_limiter = AsyncRateLimiter(self.settings.ai_rate_limit_rpm)
        self._breakers: Dict[str, CircuitBreaker] = {
            name: CircuitBreaker(
                failure_threshold=circuit_failure_threshold,
                recovery_timeout_seconds=circuit_recovery_seconds,
            )
            for name in ("nvidia", "gemini", "openai", *self.providers.keys())
        }
        self._cache = ResponseCache(max_entries=128, ttl_seconds=cache_ttl_seconds)

    def circuit_status(self) -> Dict[str, Dict[str, Any]]:
        return {name: br.snapshot() for name, br in self._breakers.items() if name in self.providers}

    def _candidate_chain(self, preferred_provider: Optional[str] = None) -> List[str]:
        primary = (preferred_provider or self.settings.ai_primary_provider).strip().lower()
        chain = [primary]
        if self.settings.is_fallback_enabled:
            for name in self.settings.fallback_providers:
                if name in self.providers and name not in chain:
                    chain.append(name)
        return chain

    def _finalize_metrics_and_log(
        self,
        result: ProviderCallResult,
        *,
        organization_id: str,
        operation: str,
        prompt: str,
        system_prompt: Optional[str],
        circuit_state: str,
    ) -> ProviderCallResult:
        p_tok = result.prompt_tokens or (estimate_tokens(prompt) + estimate_tokens(system_prompt))
        c_tok = result.completion_tokens or estimate_tokens(result.content)
        t_tok = result.total_tokens or (p_tok + c_tok)
        cost = result.estimated_cost_usd or (
            0.0
            if result.cached
            else estimate_cost_usd(result.provider, result.model, p_tok, c_tok)
        )
        req_model = result.requested_model or result.model
        ret_model = result.returned_model or result.model
        enriched = result.model_copy(
            update={
                "requested_model": req_model,
                "returned_model": ret_model,
                "status": "success",
                "prompt_tokens": p_tok,
                "completion_tokens": c_tok,
                "total_tokens": t_tok,
                "estimated_cost_usd": cost,
            }
        )
        log_payload = {
            "event": "ai_inference",
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "organization_id": organization_id,
            "provider": enriched.provider,
            "requested_model": req_model,
            "returned_model": ret_model,
            "request_id": enriched.request_id,
            "operation": operation,
            "latency_ms": enriched.latency_ms,
            "prompt_tokens": enriched.prompt_tokens,
            "completion_tokens": enriched.completion_tokens,
            "total_tokens": enriched.total_tokens,
            "status": "success",
            "fallback_used": enriched.fallback_used,
            "cached": enriched.cached,
            "error_category": None,
        }
        ai_obs_logger.info(json.dumps(log_payload))
        try:
            record_ai_usage_db(
                organization_id=organization_id,
                provider=enriched.provider,
                model=enriched.model,
                requested_model=req_model,
                returned_model=ret_model,
                request_id=enriched.request_id,
                operation=operation,
                prompt_tokens=enriched.prompt_tokens,
                completion_tokens=enriched.completion_tokens,
                total_tokens=enriched.total_tokens,
                estimated_cost_usd=0.0 if enriched.cached else enriched.estimated_cost_usd,
                latency_ms=enriched.latency_ms,
                cached=enriched.cached,
                circuit_state=circuit_state,
                status="success",
                fallback_used=enriched.fallback_used,
                error_category=None,
            )
        except Exception:
            pass
        return enriched

    def _configured_model_for(self, provider_name: str) -> str:
        if provider_name == "nvidia":
            return self.settings.nvidia_model
        if provider_name == "gemini":
            return self.settings.gemini_model
        if provider_name == "openai":
            return self.settings.openai_model
        return "unknown"

    def _record_failure_telemetry(
        self,
        *,
        organization_id: str,
        provider_name: str,
        operation: str,
        latency_ms: float,
        circuit_state: str,
        error_category: str,
        fallback_used: bool,
    ) -> None:
        req_model = self._configured_model_for(provider_name)
        log_payload = {
            "event": "ai_inference",
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "organization_id": organization_id,
            "provider": provider_name,
            "requested_model": req_model,
            "returned_model": None,
            "request_id": None,
            "operation": operation,
            "latency_ms": round(latency_ms, 2),
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "status": "failed",
            "fallback_used": fallback_used,
            "cached": False,
            "error_category": error_category,
        }
        ai_obs_logger.warning(json.dumps(log_payload))
        try:
            record_ai_usage_db(
                organization_id=organization_id,
                provider=provider_name,
                model=req_model,
                requested_model=req_model,
                returned_model=None,
                request_id=None,
                operation=operation,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                estimated_cost_usd=0.0,
                latency_ms=round(latency_ms, 2),
                cached=False,
                circuit_state=circuit_state,
                status="failed",
                fallback_used=fallback_used,
                error_category=error_category,
            )
        except Exception:
            pass

    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        image_urls: Optional[Sequence[str]] = None,
        preferred_provider: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
        enable_thinking: Optional[bool] = None,
        response_json: bool = False,
        organization_id: str = "org-default",
        operation: str = "generate",
        use_cache: bool = True,
    ) -> ProviderCallResult:
        """Execute an async request across primary (and authorized fallback) providers."""
        try:
            org_policy = get_org_ai_policy_db(organization_id)
        except Exception:
            org_policy = {"ai_mode": self.settings.ai_processing_mode, "ai_kill_switch": False}

        org_mode = org_policy.get("ai_mode") or "privacy_redacted_cloud"
        if "local_only" in (self.settings.ai_processing_mode, org_mode):
            effective_mode = "local_only"
        elif "enterprise_private_inference" in (self.settings.ai_processing_mode, org_mode):
            effective_mode = "enterprise_private_inference"
        else:
            effective_mode = "privacy_redacted_cloud"
        if self.settings.ai_external_kill_switch or org_policy.get("ai_kill_switch"):
            try:
                record_security_event_db(
                    organization_id=organization_id,
                    event_type="ai_blocked",
                    severity="high",
                    resource="ai_gateway",
                    blocked=True,
                    details={"reason": "emergency_kill_switch", "operation": operation},
                )
            except Exception:
                pass
            raise ProviderConfigurationError("External AI inference is disabled by emergency kill switch.")

        if effective_mode == "local_only":
            try:
                record_security_event_db(
                    organization_id=organization_id,
                    event_type="ai_blocked",
                    severity="medium",
                    resource="ai_gateway",
                    blocked=True,
                    details={"reason": "local_only_mode", "operation": operation},
                )
            except Exception:
                pass
            raise ProviderConfigurationError(
                "Organization AI policy is set to 'local_only'; external AI inference is disabled."
            )

        if image_urls and not self.settings.external_vlm_authorized:
            raise ProviderConfigurationError(
                "External VLM image transmission is not authorized (EXTERNAL_VLM_AUTHORIZED=false)."
            )

        # DLP scan & scrub on outgoing text prompts (fail-closed on credentials)
        try:
            prompt = inspect_text(
                prompt,
                channel="ai_prompt",
                organization_id=organization_id,
                fail_on_secrets=True,
                redact_pii=True,
            ).sanitized_text
            if system_prompt:
                system_prompt = inspect_text(
                    system_prompt,
                    channel="ai_system_prompt",
                    organization_id=organization_id,
                    fail_on_secrets=True,
                    redact_pii=True,
                ).sanitized_text
        except DLPViolationError as exc:
            raise ProviderConfigurationError(str(exc)) from exc

        thinking = (
            self.settings.nvidia_enable_thinking
            if enable_thinking is None
            else enable_thinking
        )
        cache_eligible = use_cache and temperature <= 0.25 and not image_urls
        cache_key = ""
        if cache_eligible:
            cache_key = self._cache.build_key(
                {
                    "org": organization_id,
                    "preferred": preferred_provider or self.settings.ai_primary_provider,
                    "sys": system_prompt or "",
                    "prompt": prompt,
                    "temp": temperature,
                    "json": response_json,
                    "thinking": thinking,
                }
            )
            cached = self._cache.get(cache_key)
            if cached is not None:
                return self._finalize_metrics_and_log(
                    cached,
                    organization_id=organization_id,
                    operation=operation,
                    prompt=prompt,
                    system_prompt=system_prompt,
                    circuit_state="closed",
                )

        chain = self._candidate_chain(preferred_provider=preferred_provider)
        errors: List[str] = []

        for idx, provider_name in enumerate(chain):
            provider = self.providers.get(provider_name)
            if provider is None:
                errors.append(f"{provider_name}: unknown provider")
                continue
            if not provider.is_configured():
                errors.append(f"{provider_name}: credentials not configured")
                self._record_failure_telemetry(
                    organization_id=organization_id,
                    provider_name=provider_name,
                    operation=operation,
                    latency_ms=0.0,
                    circuit_state="closed",
                    error_category="configuration",
                    fallback_used=idx > 0,
                )
                continue

            if provider_name == "nvidia":
                target_url = (
                    self.settings.enterprise_inference_base_url
                    if effective_mode == "enterprise_private_inference" and self.settings.enterprise_inference_base_url
                    else self.settings.nvidia_base_url
                )
                try:
                    validate_outbound_url(
                        target_url,
                        organization_id=organization_id,
                        extra_base_url=self.settings.enterprise_inference_base_url,
                        allow_http_localhost=(effective_mode == "enterprise_private_inference"),
                    )
                except EgressBlockedError as exc:
                    errors.append(f"{provider_name}: {exc}")
                    self._record_failure_telemetry(
                        organization_id=organization_id,
                        provider_name=provider_name,
                        operation=operation,
                        latency_ms=0.0,
                        circuit_state="closed",
                        error_category="egress_blocked",
                        fallback_used=idx > 0,
                    )
                    if not self.settings.is_fallback_enabled:
                        break
                    continue

            breaker = self._breakers.setdefault(provider_name, CircuitBreaker())
            if not breaker.allow_request():
                errors.append(f"{provider_name}: circuit breaker open")
                self._record_failure_telemetry(
                    organization_id=organization_id,
                    provider_name=provider_name,
                    operation=operation,
                    latency_ms=0.0,
                    circuit_state=breaker.state,
                    error_category="circuit_open",
                    fallback_used=idx > 0,
                )
                if not self.settings.is_fallback_enabled:
                    raise ProviderCircuitOpenError(
                        f"{provider_name} circuit breaker is open after repeated failures."
                    )
                continue

            attempt_start = time.perf_counter()
            try:
                await self._rate_limiter.acquire(block=True, max_wait_seconds=2.0)
                async with self._semaphore:
                    result = await provider.generate(
                        prompt=prompt,
                        system_prompt=system_prompt,
                        image_urls=image_urls,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        enable_thinking=thinking,
                        response_json=response_json,
                    )
                breaker.record_success()
                if idx > 0:
                    result.fallback_used = True
                final = self._finalize_metrics_and_log(
                    result,
                    organization_id=organization_id,
                    operation=operation,
                    prompt=prompt,
                    system_prompt=system_prompt,
                    circuit_state=breaker.state,
                )
                if cache_eligible and cache_key:
                    self._cache.set(cache_key, final)
                return final
            except (ProviderError, ValidationError, Exception) as exc:
                breaker.record_failure()
                errors.append(f"{provider_name}: {exc}")
                self._record_failure_telemetry(
                    organization_id=organization_id,
                    provider_name=provider_name,
                    operation=operation,
                    latency_ms=(time.perf_counter() - attempt_start) * 1000.0,
                    circuit_state=breaker.state,
                    error_category=_categorize_error(exc),
                    fallback_used=idx > 0,
                )
                if not self.settings.is_fallback_enabled:
                    break

        raise ProviderUnavailableError("; ".join(errors) if errors else "No configured AI provider available.")

    async def generate_structured_incident(
        self,
        prompt: str,
        system_prompt: str,
        image_urls: Optional[Sequence[str]] = None,
        preferred_provider: Optional[str] = None,
        organization_id: str = "org-default",
    ) -> tuple[StructuredIncidentAnalysis, ProviderCallResult]:
        """Call VLM/LLM and strictly validate JSON output against StructuredIncidentAnalysis."""
        result = await self.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            image_urls=image_urls,
            preferred_provider=preferred_provider,
            temperature=0.1,
            max_tokens=1500,
            response_json=True,
            organization_id=organization_id,
            operation="incident_vlm",
            use_cache=False,
        )
        analysis = parse_structured_analysis(result.content)
        return analysis, result


_default_router: Optional[ProviderRouter] = None


def get_provider_router() -> ProviderRouter:
    """Return a singleton ProviderRouter bound to cached settings."""
    global _default_router
    if _default_router is None:
        _default_router = ProviderRouter(get_settings())
    return _default_router


def reset_provider_router() -> None:
    """Reset the cached router (useful in tests after changing env vars)."""
    global _default_router
    _default_router = None

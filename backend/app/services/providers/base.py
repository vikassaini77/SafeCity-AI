"""Async multimodal provider abstractions, rate limiting, and retry utilities."""

from __future__ import annotations

import asyncio
import random
import time
from abc import ABC, abstractmethod
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional, Sequence

from app.models.intelligence import ProviderCallResult


class ProviderError(Exception):
    """Base error for AI provider failures."""


class ProviderConfigurationError(ProviderError):
    """Raised when a provider lacks required credentials or configuration."""


class ProviderTimeoutError(ProviderError):
    """Raised when a provider call exceeds the configured timeout."""


class ProviderRateLimitError(ProviderError):
    """Raised when an upstream provider or local rate limiter rejects a call."""


class ProviderUnavailableError(ProviderError):
    """Raised when primary and any authorized fallback providers fail."""


class ProviderCircuitOpenError(ProviderError):
    """Raised when a provider circuit breaker is open."""


def estimate_tokens(text: Optional[str]) -> int:
    """Estimate token count cleanly (~4 chars/token) when usage metadata is absent."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def estimate_cost_usd(provider: str, model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Compute indicative USD cost per 1M tokens for observability ledgers."""
    # Indicative rates (USD per 1M tokens: input, output)
    rates = {
        "nvidia": (0.20, 0.60),
        "gemini": (0.15, 0.60),
        "openai": (0.15, 0.60),
    }
    in_rate, out_rate = rates.get(provider.lower(), (0.20, 0.60))
    return round((prompt_tokens / 1_000_000.0) * in_rate + (completion_tokens / 1_000_000.0) * out_rate, 6)


class CircuitBreaker:
    """Per-provider circuit breaker protecting real-time pipelines from repeated upstream outages."""

    def __init__(self, failure_threshold: int = 3, recovery_timeout_seconds: float = 30.0) -> None:
        self.failure_threshold = max(1, failure_threshold)
        self.recovery_timeout_seconds = max(0.05, recovery_timeout_seconds)
        self._failures = 0
        self._state = "closed"
        self._opened_at: Optional[float] = None
        self._half_open_probe_in_flight = False

    @property
    def state(self) -> str:
        if self._state == "open" and self._opened_at is not None:
            if (time.monotonic() - self._opened_at) >= self.recovery_timeout_seconds:
                self._state = "half_open"
                self._half_open_probe_in_flight = False
        return self._state

    def allow_request(self) -> bool:
        st = self.state
        if st == "closed":
            return True
        if st == "half_open":
            if not self._half_open_probe_in_flight:
                self._half_open_probe_in_flight = True
                return True
            return False
        return False

    def record_success(self) -> None:
        self._failures = 0
        self._state = "closed"
        self._opened_at = None
        self._half_open_probe_in_flight = False

    def record_failure(self) -> None:
        self._failures += 1
        self._half_open_probe_in_flight = False
        if self._state == "half_open" or self._failures >= self.failure_threshold:
            self._state = "open"
            self._opened_at = time.monotonic()

    def reset(self) -> None:
        self.record_success()

    def snapshot(self) -> Dict[str, Any]:
        return {
            "state": self.state,
            "consecutive_failures": self._failures,
            "failure_threshold": self.failure_threshold,
            "recovery_timeout_seconds": self.recovery_timeout_seconds,
        }


class AsyncRateLimiter:
    """Sliding-window per-minute rate limiter safe for single-loop async workers."""

    def __init__(self, max_requests_per_minute: int, window_seconds: float = 60.0) -> None:
        self.max_requests = max(1, max_requests_per_minute)
        self.window_seconds = window_seconds
        self._timestamps: Deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self, block: bool = False, max_wait_seconds: float = 2.0) -> None:
        """Acquire a rate-limit slot or raise ProviderRateLimitError if exhausted."""
        deadline = time.monotonic() + max_wait_seconds
        while True:
            async with self._lock:
                now = time.monotonic()
                cutoff = now - self.window_seconds
                while self._timestamps and self._timestamps[0] <= cutoff:
                    self._timestamps.popleft()

                if len(self._timestamps) < self.max_requests:
                    self._timestamps.append(now)
                    return

                wait_for = (self._timestamps[0] + self.window_seconds) - now

            if not block or time.monotonic() + wait_for > deadline:
                raise ProviderRateLimitError(
                    f"Local AI rate limit reached ({self.max_requests} req/{int(self.window_seconds)}s)."
                )
            await asyncio.sleep(max(0.01, min(wait_for, 0.25)))


def build_multimodal_messages(
    prompt: str,
    system_prompt: Optional[str] = None,
    image_urls: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """Build OpenAI-compatible chat messages with optional multiple image URLs."""
    messages: List[Dict[str, Any]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})

    urls = [u for u in (image_urls or []) if u]
    if not urls:
        messages.append({"role": "user", "content": prompt})
    else:
        content: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
        for url in urls:
            content.append({"type": "image_url", "image_url": {"url": url}})
        messages.append({"role": "user", "content": content})
    return messages


def is_retryable_exception(exc: Exception) -> bool:
    """Determine if a provider failure should be retried with exponential backoff."""
    if isinstance(exc, (ProviderTimeoutError, ProviderRateLimitError, asyncio.TimeoutError, TimeoutError)):
        return True
    status_code = getattr(exc, "status_code", None)
    if status_code in {408, 409, 429, 500, 502, 503, 504}:
        return True
    name = type(exc).__name__.lower()
    if any(tok in name for tok in ("timeout", "ratelimit", "apiconnection", "internalserver")):
        return True
    msg = str(exc).lower()
    return any(tok in msg for tok in ("429", "rate limit", "timed out", "timeout", "temporarily unavailable", "503"))


async def run_with_retry_and_timeout(
    coro_factory: Callable[[], Any],
    timeout_seconds: float,
    max_retries: int,
    backoff_base: float,
    backoff_max: float,
    provider_name: str,
) -> Any:
    """Execute an async provider operation with per-attempt timeout and bounded exponential backoff."""
    last_exc: Optional[Exception] = None
    attempts = 0
    total_attempts = max(1, max_retries + 1)

    for attempt in range(total_attempts):
        attempts = attempt + 1
        try:
            return await asyncio.wait_for(coro_factory(), timeout=timeout_seconds)
        except asyncio.TimeoutError as exc:
            last_exc = ProviderTimeoutError(
                f"{provider_name} timed out after {timeout_seconds:.1f}s (attempt {attempts}/{total_attempts})."
            )
            last_exc.__cause__ = exc
        except ProviderError as exc:
            last_exc = exc
        except Exception as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code == 429 or "429" in str(exc) or "rate limit" in str(exc).lower():
                last_exc = ProviderRateLimitError(f"{provider_name} rate-limited: {exc}")
                last_exc.__cause__ = exc
            else:
                last_exc = exc

        if attempt >= total_attempts - 1 or not is_retryable_exception(last_exc):
            break

        delay = min(backoff_max, backoff_base * (2 ** attempt))
        jitter = random.uniform(0.0, min(0.25 * delay, 0.5))
        await asyncio.sleep(delay + jitter)

    if isinstance(last_exc, ProviderError):
        raise last_exc
    raise ProviderError(f"{provider_name} failed after {attempts} attempt(s): {last_exc}") from last_exc


class BaseMultimodalProvider(ABC):
    """Abstract async interface for NVIDIA, Gemini, and OpenAI providers."""

    name: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if credentials are available."""

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        image_urls: Optional[Sequence[str]] = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
        enable_thinking: bool = False,
        response_json: bool = False,
    ) -> ProviderCallResult:
        """Execute an asynchronous text or multimodal completion."""

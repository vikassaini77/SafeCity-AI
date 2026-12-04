"""Phase 1 tests: Settings, async providers, retries, timeouts, rate limits, fallback, and Pydantic validation."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.config.settings import Settings, get_settings
from app.models.intelligence import ProviderCallResult
from app.services.providers.base import (
    AsyncRateLimiter,
    ProviderConfigurationError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.services.providers.nvidia_provider import NvidiaProvider
from app.services.providers.router import (
    ProviderRouter,
    parse_structured_analysis,
    reset_provider_router,
)


class _FakeStream:
    def __init__(self, chunks):
        self._chunks = list(chunks)
        self._idx = 0

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._idx >= len(self._chunks):
            raise StopAsyncIteration
        item = self._chunks[self._idx]
        self._idx += 1
        return item


def _make_chunk(content=None, reasoning=None):
    delta = SimpleNamespace(content=content, reasoning_content=reasoning)
    choice = SimpleNamespace(delta=delta)
    return SimpleNamespace(choices=[choice])


def test_settings_fallback_requires_both_flags_and_masks_secrets(monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-secret-value-123")
    monkeypatch.setenv("ALLOW_PROVIDER_FALLBACK", "true")
    monkeypatch.setenv("FALLBACK_AUTHORIZED", "false")
    monkeypatch.setenv("FALLBACK_PROVIDERS", "openai,gemini")

    s = get_settings()
    assert s.is_fallback_enabled is False
    summary = json.dumps(s.masked_provider_summary())
    assert "nvapi-secret-value-123" not in summary
    assert s.masked_provider_summary()["providers"]["nvidia"]["configured"] is True

    get_settings.cache_clear()
    monkeypatch.setenv("FALLBACK_AUTHORIZED", "true")
    s2 = get_settings()
    assert s2.is_fallback_enabled is True
    assert s2.masked_provider_summary()["fallback_providers"] == ["openai", "gemini"]
    get_settings.cache_clear()
    reset_provider_router()


@pytest.mark.asyncio
async def test_nvidia_provider_async_streaming_and_multimodal_payload():
    captured_kwargs = {}

    async def fake_create(**kwargs):
        captured_kwargs.update(kwargs)
        return _FakeStream(
            [
                _make_chunk(reasoning="Analyzing posture "),
                _make_chunk(content='{"incident_summary": "Two people fighting"'),
                _make_chunk(content=', "severity_assessment": "high"}'),
            ]
        )

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))
    )
    settings = Settings(nvidia_api_key="nvapi-test", ai_max_retries=0)
    provider = NvidiaProvider(settings, client=fake_client)

    result = await provider.generate(
        prompt="Summarize incident",
        system_prompt="Safety analyst",
        image_urls=["data:image/jpeg;base64,AAAA"],
        enable_thinking=True,
    )

    assert result.provider == "nvidia"
    assert result.model == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert result.reasoning == "Analyzing posture"
    assert '"Two people fighting"' in result.content
    assert captured_kwargs["extra_body"] == {"chat_template_kwargs": {"enable_thinking": True}}
    assert captured_kwargs["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg")


@pytest.mark.asyncio
async def test_timeout_triggers_bounded_retries_and_raises():
    attempts = {"count": 0}

    async def slow_create(**kwargs):
        attempts["count"] += 1
        await asyncio.sleep(0.25)
        return _FakeStream([])

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=slow_create))
    )
    settings = Settings(
        nvidia_api_key="nvapi-test",
        ai_timeout_seconds=0.12,
        ai_max_retries=2,
        ai_backoff_base_seconds=0.05,
        ai_backoff_max_seconds=0.1,
    )
    provider = NvidiaProvider(settings, client=fake_client)

    with pytest.raises(ProviderTimeoutError):
        await provider.generate(prompt="Test timeout")

    assert attempts["count"] == 3  # 1 initial + 2 retries


@pytest.mark.asyncio
async def test_rate_limit_429_retries_then_succeeds():
    attempts = {"count": 0}

    class RateLimitErr(Exception):
        status_code = 429

    async def flaky_create(**kwargs):
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise RateLimitErr("429 Too Many Requests")
        return _FakeStream([_make_chunk(content="Recovered OK")])

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=flaky_create))
    )
    settings = Settings(
        nvidia_api_key="nvapi-test",
        ai_max_retries=2,
        ai_backoff_base_seconds=0.05,
        ai_backoff_max_seconds=0.1,
    )
    provider = NvidiaProvider(settings, client=fake_client)
    result = await provider.generate(prompt="Retry test")
    assert result.content == "Recovered OK"
    assert result.attempts == 3


@pytest.mark.asyncio
async def test_local_rate_limiter_enforces_rpm_limit():
    limiter = AsyncRateLimiter(max_requests_per_minute=2, window_seconds=60.0)
    await limiter.acquire(block=False)
    await limiter.acquire(block=False)
    with pytest.raises(ProviderRateLimitError):
        await limiter.acquire(block=False)


class _DummyProvider:
    def __init__(self, name: str, configured: bool = True, fail: bool = False, text: str = "OK"):
        self.name = name
        self._configured = configured
        self._fail = fail
        self._text = text
        self.calls = 0

    def is_configured(self) -> bool:
        return self._configured

    async def generate(self, **kwargs) -> ProviderCallResult:
        self.calls += 1
        if self._fail:
            raise ProviderTimeoutError(f"{self.name} down")
        return ProviderCallResult(
            content=self._text,
            provider=self.name,
            model=f"{self.name}-model",
            latency_ms=10.0,
        )


@pytest.mark.asyncio
async def test_router_blocks_unauthorized_fallback_and_allows_authorized_fallback():
    nvidia_down = _DummyProvider("nvidia", fail=True)
    openai_ok = _DummyProvider("openai", text="Fallback reply")

    # Fallback enabled but NOT authorized -> must fail without calling OpenAI
    s_unauth = Settings(
        ai_primary_provider="nvidia",
        allow_provider_fallback=True,
        fallback_authorized=False,
        fallback_providers=["openai"],
    )
    router_unauth = ProviderRouter(s_unauth, providers={"nvidia": nvidia_down, "openai": openai_ok})
    with pytest.raises(ProviderUnavailableError):
        await router_unauth.generate("Check")
    assert openai_ok.calls == 0

    # Both flags enabled -> authorized fallback succeeds
    s_auth = Settings(
        ai_primary_provider="nvidia",
        allow_provider_fallback=True,
        fallback_authorized=True,
        fallback_providers=["openai"],
    )
    router_auth = ProviderRouter(s_auth, providers={"nvidia": nvidia_down, "openai": openai_ok})
    res = await router_auth.generate("Check")
    assert res.provider == "openai"
    assert res.fallback_used is True
    assert openai_ok.calls == 1


@pytest.mark.asyncio
async def test_router_blocks_external_image_when_unauthorized():
    nvidia_ok = _DummyProvider("nvidia")
    settings = Settings(external_vlm_authorized=False)
    router = ProviderRouter(settings, providers={"nvidia": nvidia_ok})
    with pytest.raises(ProviderConfigurationError):
        await router.generate("Inspect", image_urls=["data:image/jpeg;base64,AAAA"])


def test_structured_analysis_validation_and_malformed_json():
    fenced = """Here is the output:
    ```json
    {
      "incident_summary": "Physical altercation near gate",
      "visible_observations": ["Two individuals grappling"],
      "uncertainty_notes": ["Low lighting obscures faces"],
      "potential_hazards": ["Risk of injury"],
      "recommended_actions": ["Dispatch security officer"],
      "severity_assessment": "HIGH",
      "confidence": 0.99,
      "human_review_required": true
    }
    ```"""
    parsed = parse_structured_analysis(fenced)
    assert parsed.severity_assessment == "high"
    assert parsed.is_calibrated_probability is False
    assert parsed.human_review_required is True
    assert not hasattr(parsed, "confidence")

    with pytest.raises(ValueError):
        parse_structured_analysis("not valid json at all")

    with pytest.raises(ValidationError):
        parse_structured_analysis('{"incident_summary": ""}')

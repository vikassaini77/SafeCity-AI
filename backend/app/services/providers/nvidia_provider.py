"""Async NVIDIA Nemotron multimodal provider using OpenAI AsyncOpenAI SDK."""

from __future__ import annotations

import time
from typing import Any, List, Optional, Sequence

from openai import AsyncOpenAI

from app.config.settings import Settings
from app.models.intelligence import ProviderCallResult
from app.services.providers.base import (
    BaseMultimodalProvider,
    ProviderConfigurationError,
    build_multimodal_messages,
    estimate_cost_usd,
    estimate_tokens,
    run_with_retry_and_timeout,
)


class NvidiaProvider(BaseMultimodalProvider):
    """NVIDIA NIM client targeting nvidia/nemotron-3.5-super-vl-120b-a12b."""

    name = "nvidia"

    def __init__(self, settings: Settings, client: Optional[AsyncOpenAI] = None) -> None:
        self.settings = settings
        self._client = client

    def is_configured(self) -> bool:
        return bool(self.settings.nvidia_api_key or self._client is not None)

    def _get_client(self) -> AsyncOpenAI:
        if self._client is not None:
            return self._client
        if not self.settings.nvidia_api_key:
            raise ProviderConfigurationError("NVIDIA_API_KEY is not configured.")
        self._client = AsyncOpenAI(
            base_url=self.settings.nvidia_base_url,
            api_key=self.settings.nvidia_api_key,
            timeout=self.settings.ai_timeout_seconds,
            max_retries=0,
        )
        return self._client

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
        client = self._get_client()
        messages = build_multimodal_messages(prompt, system_prompt=system_prompt, image_urls=image_urls)
        start = time.perf_counter()
        attempts_counter = {"count": 0}

        async def _invoke() -> Any:
            attempts_counter["count"] += 1
            stream = await client.chat.completions.create(
                model=self.settings.nvidia_model,
                messages=messages,
                temperature=temperature,
                top_p=0.95,
                max_tokens=max_tokens,
                extra_body={"chat_template_kwargs": {"enable_thinking": enable_thinking}},
                stream=True,
            )
            content_parts: List[str] = []
            reasoning_parts: List[str] = []
            stream_usage = None
            request_id = None
            returned_model = None
            async for chunk in stream:
                if not request_id and getattr(chunk, "id", None):
                    request_id = str(chunk.id)
                if not returned_model and getattr(chunk, "model", None):
                    returned_model = str(chunk.model)
                if getattr(chunk, "usage", None) is not None:
                    stream_usage = chunk.usage
                if not getattr(chunk, "choices", None):
                    continue
                delta = chunk.choices[0].delta
                reasoning = getattr(delta, "reasoning_content", None)
                if reasoning:
                    reasoning_parts.append(reasoning)
                if getattr(delta, "content", None) is not None:
                    content_parts.append(delta.content)
            return (
                "".join(content_parts).strip(),
                "".join(reasoning_parts).strip() or None,
                stream_usage,
                request_id,
                returned_model,
            )

        content, reasoning, stream_usage, request_id, returned_model = await run_with_retry_and_timeout(
            _invoke,
            timeout_seconds=self.settings.ai_timeout_seconds,
            max_retries=self.settings.ai_max_retries,
            backoff_base=self.settings.ai_backoff_base_seconds,
            backoff_max=self.settings.ai_backoff_max_seconds,
            provider_name=self.name,
        )
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)

        p_tokens = int(getattr(stream_usage, "prompt_tokens", 0) or 0)
        c_tokens = int(getattr(stream_usage, "completion_tokens", 0) or 0)
        if p_tokens == 0:
            p_tokens = estimate_tokens(prompt) + estimate_tokens(system_prompt) + (len(image_urls or []) * 256)
        if c_tokens == 0:
            c_tokens = estimate_tokens(content) + estimate_tokens(reasoning)
        t_tokens = int(getattr(stream_usage, "total_tokens", 0) or (p_tokens + c_tokens))
        cost_usd = estimate_cost_usd(self.name, self.settings.nvidia_model, p_tokens, c_tokens)

        return ProviderCallResult(
            content=content,
            reasoning=reasoning,
            provider=self.name,
            model=self.settings.nvidia_model,
            requested_model=self.settings.nvidia_model,
            returned_model=returned_model or self.settings.nvidia_model,
            request_id=request_id,
            status="success",
            latency_ms=latency_ms,
            attempts=attempts_counter["count"],
            fallback_used=False,
            prompt_tokens=p_tokens,
            completion_tokens=c_tokens,
            total_tokens=t_tokens,
            estimated_cost_usd=cost_usd,
        )

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.logging import get_logger
from app.providers.base import (
    ChatDelta,
    ChatMessage,
    ChatResult,
    LLMProvider,
    ToolCall,
    ToolChatResult,
)

logger = get_logger(__name__)


class OpenAICompatibleLLM(LLMProvider):
    """Works with llama.cpp server, Ollama /v1, DeepSeek, OpenAI and other
    OpenAI-compatible chat completion endpoints."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        temperature: float = 0.2,
        max_tokens: int = 2048,
        timeout: float = 120.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _chat_url(self) -> str:
        return f"{self.base_url}/chat/completions"

    def _models_url(self) -> str:
        return f"{self.base_url}/models"

    def _payload(
        self,
        messages: list[dict[str, Any]],
        stream: bool,
        temperature: float | None,
        max_tokens: int | None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
            "temperature": self.temperature if temperature is None else temperature,
            "max_tokens": self.max_tokens if max_tokens is None else max_tokens,
        }
        if extra:
            payload.update(extra)
        return payload

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        payload = self._payload(
            [m.as_dict() for m in messages], False, temperature, max_tokens, kwargs.get("extra")
        )
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                self._chat_url(), headers=self._headers(), json=payload
            )
            resp.raise_for_status()
            data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        usage = data.get("usage") or {}
        return ChatResult(
            content=(choice.get("message") or {}).get("content") or "",
            model=data.get("model", self.model),
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
        )

    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatDelta]:
        payload = self._payload(
            [m.as_dict() for m in messages], True, temperature, max_tokens, kwargs.get("extra")
        )
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream(
                "POST",
                self._chat_url(),
                headers=self._headers(),
                json=payload,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        yield ChatDelta(done=True, model=self.model)
                        return
                    try:
                        data = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    choice = (data.get("choices") or [{}])[0]
                    delta = (choice.get("delta") or {}).get("content") or ""
                    usage = data.get("usage") or {}
                    yield ChatDelta(
                        delta=delta,
                        done=bool(choice.get("finish_reason")),
                        prompt_tokens=usage.get("prompt_tokens", 0),
                        completion_tokens=usage.get("completion_tokens", 0),
                        model=data.get("model", self.model),
                    )

    async def chat_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> ToolChatResult:
        payload = self._payload(messages, False, temperature, max_tokens)
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                self._chat_url(), headers=self._headers(), json=payload
            )
            resp.raise_for_status()
            data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        calls: list[ToolCall] = []
        for call in message.get("tool_calls") or []:
            fn = call.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append(ToolCall(id=call.get("id", ""), name=fn.get("name", ""), arguments=args))
        usage = data.get("usage") or {}
        return ToolChatResult(
            content=message.get("content") or "",
            tool_calls=calls,
            model=data.get("model", self.model),
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
        )

    async def list_models(self) -> list[str]:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(self._models_url(), headers=self._headers())
                resp.raise_for_status()
                data = resp.json()
            return [m.get("id", "") for m in data.get("data", []) if m.get("id")]
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to list models from %s: %s", self.base_url, exc)
            return []


class OllamaLLM(OpenAICompatibleLLM):
    """Ollama exposes an OpenAI-compatible API under /v1."""

    def __init__(self, base_url: str, model: str, api_key: str = "", **kwargs: Any) -> None:
        base = base_url.rstrip("/")
        if not base.endswith("/v1"):
            base = base + "/v1"
        super().__init__(base_url=base, model=model, api_key=api_key, **kwargs)

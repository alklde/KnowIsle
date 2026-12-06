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

DEFAULT_BASE_URL = "https://api.anthropic.com"


def _image_block(block: dict[str, Any]) -> dict[str, Any] | None:
    image_url = block.get("image_url")
    url = image_url.get("url") if isinstance(image_url, dict) else image_url
    if not isinstance(url, str) or not url.startswith("data:"):
        return None
    header, _, data = url.partition(",")
    media_type = header[5:].split(";", 1)[0] or "image/png"
    if not data:
        return None
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": media_type, "data": data},
    }


def _as_blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, list):
        blocks: list[dict[str, Any]] = []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "image_url":
                converted = _image_block(block)
                if converted:
                    blocks.append(converted)
            else:
                blocks.append(block)
        return blocks
    return [{"type": "text", "text": "" if content is None else str(content)}]


def convert_messages(
    messages: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]]]:
    """Convert OpenAI-style messages into Anthropic messages + system prompt."""
    system_parts: list[str] = []
    converted: list[dict[str, Any]] = []
    tool_names: dict[str, str] = {}

    def append(role: str, blocks: list[dict[str, Any]]) -> None:
        if not blocks:
            return
        if converted and converted[-1]["role"] == role:
            converted[-1]["content"].extend(blocks)
        else:
            converted.append({"role": role, "content": blocks})

    for message in messages:
        role = message.get("role") or "user"
        content = message.get("content")
        if role == "system":
            system_parts.append("" if content is None else str(content))
            continue
        if role == "tool":
            tool_call_id = message.get("tool_call_id") or ""
            append(
                "user",
                [
                    {
                        "type": "tool_result",
                        "tool_use_id": tool_call_id,
                        "content": "" if content is None else str(content),
                    }
                ],
            )
            continue
        if role == "assistant":
            blocks: list[dict[str, Any]] = []
            if content:
                blocks.append({"type": "text", "text": str(content)})
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                arguments = function.get("arguments")
                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments or "{}")
                    except json.JSONDecodeError:
                        arguments = {}
                call_id = call.get("id") or ""
                name = function.get("name") or ""
                tool_names[call_id] = name
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": call_id,
                        "name": name,
                        "input": arguments or {},
                    }
                )
            append("assistant", blocks)
            continue
        append("user", _as_blocks(content))

    return "\n\n".join(part for part in system_parts if part), converted


class AnthropicLLM(LLMProvider):
    """Anthropic Messages API (Claude)."""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        model: str = "claude-sonnet-4-5",
        api_key: str = "",
        temperature: float = 0.2,
        max_tokens: int = 2048,
        timeout: float = 120.0,
        api_version: str = "2023-06-01",
        **_: Any,
    ) -> None:
        base = (base_url or DEFAULT_BASE_URL).rstrip("/")
        if not base.endswith("/v1"):
            base = base + "/v1"
        self.base_url = base
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.api_version = api_version

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": self.api_version,
        }
        if self.api_key:
            headers["x-api-key"] = self.api_key
        return headers

    def _payload(
        self,
        messages: list[dict[str, Any]],
        *,
        stream: bool,
        temperature: float | None,
        max_tokens: int | None,
    ) -> dict[str, Any]:
        system, converted = convert_messages(messages)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": converted,
            "max_tokens": self.max_tokens if max_tokens is None else max_tokens,
            "temperature": self.temperature if temperature is None else temperature,
            "stream": stream,
        }
        if system:
            payload["system"] = system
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
            [m.as_dict() for m in messages],
            stream=False,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        payload.update(kwargs.get("extra") or {})
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/messages", headers=self._headers(), json=payload
            )
            resp.raise_for_status()
            data = resp.json()
        text = "".join(
            block.get("text", "")
            for block in data.get("content") or []
            if block.get("type") == "text"
        )
        usage = data.get("usage") or {}
        return ChatResult(
            content=text,
            model=data.get("model", self.model),
            prompt_tokens=usage.get("input_tokens", 0),
            completion_tokens=usage.get("output_tokens", 0),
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
            [m.as_dict() for m in messages],
            stream=True,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        payload.update(kwargs.get("extra") or {})
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/messages",
                headers=self._headers(),
                json=payload,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        event = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue
                    kind = event.get("type")
                    if kind == "content_block_delta":
                        delta = event.get("delta") or {}
                        if delta.get("type") == "text_delta":
                            yield ChatDelta(
                                delta=delta.get("text") or "",
                                model=self.model,
                            )
                    elif kind == "message_delta":
                        usage = event.get("usage") or {}
                        yield ChatDelta(
                            done=True,
                            completion_tokens=usage.get("output_tokens", 0),
                            model=self.model,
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
        payload = self._payload(
            messages,
            stream=False,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        if tools:
            payload["tools"] = [
                {
                    "name": (item.get("function") or {}).get("name") or "",
                    "description": (item.get("function") or {}).get("description") or "",
                    "input_schema": (item.get("function") or {}).get("parameters")
                    or {"type": "object", "properties": {}},
                }
                for item in tools
            ]
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/messages", headers=self._headers(), json=payload
            )
            resp.raise_for_status()
            data = resp.json()
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for block in data.get("content") or []:
            if block.get("type") == "text":
                text_parts.append(block.get("text") or "")
            elif block.get("type") == "tool_use":
                calls.append(
                    ToolCall(
                        id=block.get("id") or "",
                        name=block.get("name") or "",
                        arguments=block.get("input") or {},
                    )
                )
        usage = data.get("usage") or {}
        return ToolChatResult(
            content="".join(text_parts),
            tool_calls=calls,
            model=data.get("model", self.model),
            prompt_tokens=usage.get("input_tokens", 0),
            completion_tokens=usage.get("output_tokens", 0),
        )

    async def list_models(self) -> list[str]:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(f"{self.base_url}/models", headers=self._headers())
                resp.raise_for_status()
                data = resp.json()
            return [item.get("id", "") for item in data.get("data", []) if item.get("id")]
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to list anthropic models: %s", exc)
            return []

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

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


def convert_messages(
    messages: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]]]:
    """Convert OpenAI-style messages into Gemini ``contents``."""
    system_parts: list[str] = []
    contents: list[dict[str, Any]] = []
    tool_names: dict[str, str] = {}

    def append(role: str, parts: list[dict[str, Any]]) -> None:
        if not parts:
            return
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": role, "parts": parts})

    for message in messages:
        role = message.get("role") or "user"
        content = message.get("content")
        if role == "system":
            system_parts.append("" if content is None else str(content))
            continue
        if role == "tool":
            call_id = message.get("tool_call_id") or ""
            append(
                "user",
                [
                    {
                        "functionResponse": {
                            "name": tool_names.get(call_id, "tool"),
                            "response": {"result": "" if content is None else str(content)},
                        }
                    }
                ],
            )
            continue
        if role == "assistant":
            parts: list[dict[str, Any]] = []
            if content:
                parts.append({"text": str(content)})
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
                parts.append({"functionCall": {"name": name, "args": arguments or {}}})
            append("model", parts)
            continue
        if isinstance(content, list):
            parts: list[dict[str, Any]] = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "image_url":
                    image_url = part.get("image_url")
                    url = image_url.get("url") if isinstance(image_url, dict) else image_url
                    if isinstance(url, str) and url.startswith("data:"):
                        header, _, data = url.partition(",")
                        mime_type = header[5:].split(";", 1)[0] or "image/png"
                        if data:
                            parts.append(
                                {"inlineData": {"mimeType": mime_type, "data": data}}
                            )
                elif part.get("type") == "text":
                    parts.append({"text": str(part.get("text") or "")})
                else:
                    parts.append(part)
            append("user", parts)
        else:
            append("user", [{"text": "" if content is None else str(content)}])

    return "\n\n".join(part for part in system_parts if part), contents


class GeminiLLM(LLMProvider):
    """Google Gemini generateContent API."""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        model: str = "gemini-2.5-flash",
        api_key: str = "",
        temperature: float = 0.2,
        max_tokens: int = 2048,
        timeout: float = 120.0,
        **_: Any,
    ) -> None:
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout

    def _url(self, method: str, *, alt_sse: bool = False) -> str:
        url = f"{self.base_url}/models/{self.model}:{method}"
        query = f"key={self.api_key}"
        if alt_sse:
            query += "&alt=sse"
        return f"{url}?{query}"

    def _payload(
        self,
        messages: list[dict[str, Any]],
        *,
        temperature: float | None,
        max_tokens: int | None,
    ) -> dict[str, Any]:
        system, contents = convert_messages(messages)
        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": self.temperature if temperature is None else temperature,
                "maxOutputTokens": self.max_tokens if max_tokens is None else max_tokens,
            },
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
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
            temperature=temperature,
            max_tokens=max_tokens,
        )
        payload.update(kwargs.get("extra") or {})
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(self._url("generateContent"), json=payload)
            resp.raise_for_status()
            data = resp.json()
        candidate = (data.get("candidates") or [{}])[0]
        body = candidate.get("content") or {}
        text = "".join(part.get("text", "") for part in body.get("parts") or [])
        usage = data.get("usageMetadata") or {}
        return ChatResult(
            content=text,
            model=data.get("modelVersion", self.model),
            prompt_tokens=usage.get("promptTokenCount", 0),
            completion_tokens=usage.get("candidatesTokenCount", 0),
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
            temperature=temperature,
            max_tokens=max_tokens,
        )
        payload.update(kwargs.get("extra") or {})
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream(
                "POST",
                self._url("streamGenerateContent", alt_sse=True),
                json=payload,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        data = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue
                    candidate = (data.get("candidates") or [{}])[0]
                    body = candidate.get("content") or {}
                    text = "".join(part.get("text", "") for part in body.get("parts") or [])
                    usage = data.get("usageMetadata") or {}
                    yield ChatDelta(
                        delta=text,
                        done=bool(candidate.get("finishReason")),
                        prompt_tokens=usage.get("promptTokenCount", 0),
                        completion_tokens=usage.get("candidatesTokenCount", 0),
                        model=data.get("modelVersion", self.model),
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
        payload = self._payload(messages, temperature=temperature, max_tokens=max_tokens)
        declarations = []
        for item in tools:
            function = item.get("function") or {}
            declaration: dict[str, Any] = {
                "name": function.get("name") or "",
                "description": function.get("description") or "",
            }
            parameters = function.get("parameters")
            if parameters:
                declaration["parameters"] = parameters
            declarations.append(declaration)
        if declarations:
            payload["tools"] = [{"functionDeclarations": declarations}]
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(self._url("generateContent"), json=payload)
            resp.raise_for_status()
            data = resp.json()
        candidate = (data.get("candidates") or [{}])[0]
        body = candidate.get("content") or {}
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for index, part in enumerate(body.get("parts") or []):
            if "text" in part:
                text_parts.append(part.get("text") or "")
            function_call = part.get("functionCall")
            if function_call:
                calls.append(
                    ToolCall(
                        id=f"call_{index}",
                        name=function_call.get("name") or "",
                        arguments=function_call.get("args") or {},
                    )
                )
        usage = data.get("usageMetadata") or {}
        return ToolChatResult(
            content="".join(text_parts),
            tool_calls=calls,
            model=data.get("modelVersion", self.model),
            prompt_tokens=usage.get("promptTokenCount", 0),
            completion_tokens=usage.get("candidatesTokenCount", 0),
        )

    async def list_models(self) -> list[str]:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(f"{self.base_url}/models?key={self.api_key}")
                resp.raise_for_status()
                data = resp.json()
            return [
                item.get("name", "").removeprefix("models/")
                for item in data.get("models", [])
                if item.get("name")
            ]
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to list gemini models: %s", exc)
            return []

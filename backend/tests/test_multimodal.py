from __future__ import annotations

import base64
from types import SimpleNamespace

from app.providers.base import ChatMessage
from app.providers.llm.anthropic import convert_messages as anthropic_messages
from app.providers.llm.gemini import convert_messages as gemini_messages
from app.services.chat import build_messages

IMAGE_DATA = base64.b64encode(b"png-bytes").decode()
DATA_URL = f"data:image/png;base64,{IMAGE_DATA}"


def _user_message() -> ChatMessage:
    return ChatMessage(
        role="user",
        content=[
            {"type": "text", "text": "描述这张图"},
            {"type": "image_url", "image_url": {"url": DATA_URL}},
        ],
    )


def test_chat_message_keeps_multimodal_blocks() -> None:
    payload = _user_message().as_dict()

    assert payload["role"] == "user"
    assert isinstance(payload["content"], list)
    assert payload["content"][1]["image_url"]["url"] == DATA_URL
    assert _user_message().text() == "描述这张图"


def test_anthropic_converts_image_data_url() -> None:
    _, converted = anthropic_messages([_user_message().as_dict()])

    image = converted[0]["content"][1]
    assert image["type"] == "image"
    assert image["source"] == {
        "type": "base64",
        "media_type": "image/png",
        "data": IMAGE_DATA,
    }


def test_gemini_converts_image_data_url() -> None:
    _, contents = gemini_messages([_user_message().as_dict()])

    part = contents[0]["parts"][1]
    assert part["inlineData"] == {"mimeType": "image/png", "data": IMAGE_DATA}


def test_build_messages_appends_image_blocks() -> None:
    workspace = SimpleNamespace(system_prompt=None)
    messages = build_messages(
        workspace,
        mode="chat",
        context="",
        history=[],
        question="描述这张图",
        images=[{"data_url": DATA_URL}],
    )

    content = messages[-1].content
    assert isinstance(content, list)
    assert content[0] == {"type": "text", "text": "描述这张图"}
    assert content[1]["type"] == "image_url"

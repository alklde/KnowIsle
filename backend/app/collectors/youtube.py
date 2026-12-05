from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from app.collectors.base import CollectedDocument, CollectorError
from app.collectors.net import decode_body, fetch_response
from app.core.config import settings

MAX_TEXT_CHARS = 5_000_000
_VIDEO_PATTERNS = (
    re.compile(r"(?:youtube\.com/watch\?.*v=)([\w-]{11})"),
    re.compile(r"(?:youtu\.be/)([\w-]{11})"),
    re.compile(r"(?:youtube\.com/shorts/)([\w-]{11})"),
    re.compile(r"(?:youtube\.com/embed/)([\w-]{11})"),
)


def extract_video_id(url: str) -> str:
    parsed = urlparse(url)
    if "youtube.com" in parsed.netloc:
        video_id = parse_qs(parsed.query).get("v", [""])[0]
        if video_id:
            return video_id
    for pattern in _VIDEO_PATTERNS:
        match = pattern.search(url)
        if match:
            return match.group(1)
    raise CollectorError("无法从链接中识别 YouTube 视频 ID")


def _languages(value: str | None) -> list[str]:
    if value:
        return [item.strip() for item in value.split(",") if item.strip()]
    return [item.strip() for item in settings.youtube_languages.split(",") if item.strip()]


def _transcript_text(video_id: str, languages: list[str]) -> tuple[str, str]:
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise CollectorError(
            "未安装 youtube-transcript-api，请执行 pip install youtube-transcript-api"
        ) from exc
    fetched: Any
    try:
        api = YouTubeTranscriptApi()
        if hasattr(api, "fetch"):
            fetched = api.fetch(video_id, languages=languages)
        else:  # older releases
            fetched = YouTubeTranscriptApi.get_transcript(video_id, languages=languages)
    except Exception as exc:  # noqa: BLE001 - third-party errors vary
        raise CollectorError(f"无法获取视频字幕：{exc}") from exc

    snippets: list[str] = []
    for item in fetched:
        if isinstance(item, dict):
            text = item.get("text", "")
        else:
            text = getattr(item, "text", "")
        if text:
            snippets.append(str(text).strip())
    if not snippets:
        raise CollectorError("视频没有可用的字幕文本")
    return " ".join(snippets), languages[0] if languages else "unknown"


async def collect_youtube(
    url: str,
    *,
    languages: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    allow_private: bool = False,
    validate: bool = True,
) -> CollectedDocument:
    video_id = extract_video_id(url)
    title = f"YouTube {video_id}"
    warnings: list[str] = []
    oembed = (
        "https://www.youtube.com/oembed?url="
        f"https://www.youtube.com/watch?v={video_id}&format=json"
    )
    try:
        _, content_type, body = await fetch_response(
            oembed, transport=transport, allow_private=allow_private, validate=validate
        )
        payload = json.loads(decode_body(content_type, body))
        title = payload.get("title") or title
    except (CollectorError, json.JSONDecodeError, httpx.HTTPError) as exc:
        warnings.append(f"未能获取视频标题：{exc}")

    text, language = _transcript_text(video_id, _languages(languages))
    return CollectedDocument(
        title=title,
        text=text[:MAX_TEXT_CHARS],
        source_type="youtube",
        source_uri=f"https://www.youtube.com/watch?v={video_id}",
        metadata={"video_id": video_id, "language": language},
        warnings=warnings,
    )

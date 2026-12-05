from __future__ import annotations

import sys
import types
from typing import Any

import httpx
import pytest
from app.collectors.base import CollectorError
from app.collectors.confluence import collect_confluence
from app.collectors.github import collect_github, parse_repo_url
from app.collectors.net import validate_url
from app.collectors.web import collect_web
from app.collectors.youtube import collect_youtube, extract_video_id


def test_validate_url_rejects_private_and_loopback() -> None:
    with pytest.raises(CollectorError, match="本机地址"):
        validate_url("http://localhost:8080/docs")
    with pytest.raises(CollectorError, match="内网地址"):
        validate_url("http://127.0.0.1/docs")
    with pytest.raises(CollectorError, match="内网地址"):
        validate_url("http://10.0.0.8/docs")
    with pytest.raises(CollectorError, match="http/https"):
        validate_url("file:///etc/passwd")


async def test_collect_web_extracts_text_and_crawls() -> None:
    pages = {
        "/": (
            "<html><head><title>Demo 文档</title></head><body>"
            "<article><h1>开始</h1><p>KnowAss 网页采集第一页。</p>"
            '<a href="/next">下一页</a></article></body></html>'
        ),
        "/next": (
            "<html><head><title>Next</title></head><body>"
            "<article><p>第二页内容：混合检索。</p></article></body></html>"
        ),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        body = pages.get(request.url.path)
        if body is None:
            return httpx.Response(404)
        return httpx.Response(
            200, text=body, headers={"content-type": "text/html; charset=utf-8"}
        )

    collected = await collect_web(
        "https://docs.example.com/",
        crawl=True,
        max_pages=3,
        transport=httpx.MockTransport(handler),
        allow_private=True,
        validate=False,
    )
    assert collected.title == "Demo 文档"
    assert "第一页" in collected.text
    assert "混合检索" in collected.text
    assert len(collected.metadata["pages"]) == 2


async def test_collect_github_reads_readme_and_docs() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/acme/demo":
            return httpx.Response(200, json={"default_branch": "main"})
        if path == "/repos/acme/demo/readme":
            return httpx.Response(200, text="# Demo\n\n项目简介")
        if path == "/repos/acme/demo/git/trees/main":
            return httpx.Response(
                200,
                json={
                    "tree": [
                        {"path": "docs/a.md", "type": "blob"},
                        {"path": "node_modules/x.md", "type": "blob"},
                    ]
                },
            )
        if path == "/repos/acme/demo/contents/docs/a.md":
            return httpx.Response(200, text="# A\n\n设计说明")
        return httpx.Response(404, text="not found")

    collected = await collect_github(
        "https://github.com/acme/demo",
        transport=httpx.MockTransport(handler),
        allow_private=True,
        validate=False,
    )
    assert collected.title == "acme/demo"
    assert "项目简介" in collected.text
    assert "设计说明" in collected.text
    assert collected.metadata["files"] == ["README", "docs/a.md"]


def test_parse_repo_url() -> None:
    assert parse_repo_url("https://github.com/acme/demo") == ("acme", "demo", None, "")
    assert parse_repo_url("https://github.com/acme/demo/tree/dev/docs") == (
        "acme",
        "demo",
        "dev",
        "docs",
    )
    with pytest.raises(CollectorError):
        parse_repo_url("https://example.com/acme/demo")


async def test_collect_youtube_uses_transcript_api(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeTranscriptApi:
        def fetch(self, video_id: str, languages: list[str]) -> list[Any]:
            assert video_id == "dQw4w9WgXcQ"
            assert languages[0] == "zh-Hans"
            return [
                types.SimpleNamespace(text="第一句"),
                types.SimpleNamespace(text="第二句"),
            ]

    fake_module = types.SimpleNamespace(YouTubeTranscriptApi=FakeTranscriptApi)
    monkeypatch.setitem(sys.modules, "youtube_transcript_api", fake_module)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"title": "示例视频"})

    collected = await collect_youtube(
        "https://youtu.be/dQw4w9WgXcQ",
        languages="zh-Hans,en",
        transport=httpx.MockTransport(handler),
        allow_private=True,
        validate=False,
    )
    assert collected.title == "示例视频"
    assert collected.text == "第一句 第二句"
    assert collected.metadata["language"] == "zh-Hans"


def test_extract_video_id() -> None:
    assert extract_video_id("https://www.youtube.com/watch?v=abc123XYZ09") == "abc123XYZ09"
    assert extract_video_id("https://youtu.be/abc123XYZ09?t=10") == "abc123XYZ09"
    with pytest.raises(CollectorError):
        extract_video_id("https://example.com/watch?v=abc")


async def test_collect_confluence_page() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/wiki/rest/api/content/12345"
        assert request.headers.get("authorization", "").startswith("Basic ")
        return httpx.Response(
            200,
            json={
                "title": "部署手册",
                "body": {"storage": {"value": "<p>生产环境 <b>部署</b> 步骤。</p>"}},
                "space": {"key": "OPS"},
                "version": {"number": 7},
            },
        )

    collected = await collect_confluence(
        "https://demo.atlassian.net/wiki/spaces/OPS/pages/12345/部署",
        options={"username": "me@example.com", "api_token": "token"},
        transport=httpx.MockTransport(handler),
        allow_private=True,
        validate=False,
    )
    assert collected.title == "部署手册"
    assert "部署" in collected.text
    assert collected.metadata["space"] == "OPS"
    assert collected.metadata["version"] == 7

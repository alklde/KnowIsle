from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest
from app.core.config import settings
from app.parsers import loader
from app.providers.base import SearchHit
from app.providers.rerankers.cross_encoder import CrossEncoderReranker


def test_audio_parser_uses_configured_model(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class FakeSegment:
        text = "你好"

    class FakeInfo:
        language = "zh"
        duration = 1.5

    class FakeModel:
        def __init__(self, model: str, device: str, compute_type: str) -> None:
            captured.update(model=model, device=device, compute_type=compute_type)

        def transcribe(self, path: str, **kwargs: object):
            captured["path"] = path
            captured["options"] = kwargs
            return iter([FakeSegment()]), FakeInfo()

    fake_module = types.SimpleNamespace(WhisperModel=FakeModel)
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_module)
    monkeypatch.setattr(settings, "whisper_model", "tiny")
    monkeypatch.setattr(settings, "whisper_device", "cpu")
    monkeypatch.setattr(settings, "whisper_compute_type", "int8")
    monkeypatch.setattr(settings, "whisper_language", "zh")
    loader._get_whisper_model.cache_clear()

    parsed = loader._parse_audio(Path("/tmp/sample.wav"), "sample")
    loader._get_whisper_model.cache_clear()

    assert parsed.text == "你好"
    assert parsed.metadata["language"] == "zh"
    assert captured["model"] == "tiny"
    assert captured["device"] == "cpu"
    assert captured["compute_type"] == "int8"
    assert captured["options"] == {"vad_filter": True, "language": "zh"}


async def test_cross_encoder_reranker_scores_and_orders(monkeypatch: pytest.MonkeyPatch) -> None:
    reranker = CrossEncoderReranker()
    hits = [
        SearchHit(id="a", score=1.0, payload={"document_id": "a", "text": "alpha"}),
        SearchHit(id="b", score=1.0, payload={"document_id": "b", "text": "beta"}),
    ]
    monkeypatch.setattr(reranker, "_score", lambda query, texts: [0.1, 0.9])
    ranked = await reranker.rerank("beta", hits, top_n=2)
    assert [hit.id for hit in ranked] == ["b", "a"]
    assert ranked[0].payload["rerank_score"] == 0.9


async def test_cross_encoder_reranker_falls_back_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    reranker = CrossEncoderReranker()
    hits = [
        SearchHit(id="a", score=1.0, payload={"document_id": "a", "text": "alpha"}),
        SearchHit(id="b", score=1.0, payload={"document_id": "b", "text": "beta"}),
    ]
    monkeypatch.setattr(reranker, "_score", lambda query, texts: (_ for _ in ()).throw(RuntimeError("boom")))
    ranked = await reranker.rerank("beta", hits, top_n=1)
    assert [hit.id for hit in ranked] == ["a"]

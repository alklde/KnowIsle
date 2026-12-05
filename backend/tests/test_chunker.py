from __future__ import annotations

from app.parsers.chunker import chunk_document, split_text


def test_split_text_respects_size():
    text = "段落一。" * 300
    chunks = split_text(text, chunk_size=200, overlap=30)
    assert chunks
    assert all(len(c) <= 200 for c in chunks)
    assert "".join(chunks).replace("\n", "")


def test_split_text_short_text():
    assert split_text("hello", 1000, 100) == ["hello"]


def test_chunk_document_pages():
    pages = ["第一页内容。" * 40, "第二页内容。" * 40]
    chunks = chunk_document(
        "\n\n".join(pages),
        chunk_size=200,
        chunk_overlap=20,
        pages=pages,
        base_metadata={"document_id": "d1"},
    )
    assert chunks
    pages_seen = {c.metadata.get("page") for c in chunks}
    assert pages_seen == {1, 2}
    assert all(c.metadata["document_id"] == "d1" for c in chunks)
    assert [c.index for c in chunks] == list(range(len(chunks)))

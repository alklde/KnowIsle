from __future__ import annotations

import asyncio
import csv
import io
from functools import lru_cache
from pathlib import Path

from app.core.config import settings
from app.core.logging import get_logger
from app.parsers.base import ParsedDocument

logger = get_logger(__name__)

TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".rst",
    ".log",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".conf",
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".vue",
    ".java",
    ".c",
    ".cpp",
    ".h",
    ".hpp",
    ".go",
    ".rs",
    ".rb",
    ".php",
    ".sh",
    ".sql",
    ".css",
    ".html",
    ".htm",
    ".xml",
}
HTML_EXTENSIONS = {".html", ".htm", ".xml"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".webm"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".webp"}

SUPPORTED_EXTENSIONS = (
    TEXT_EXTENSIONS
    | HTML_EXTENSIONS
    | AUDIO_EXTENSIONS
    | IMAGE_EXTENSIONS
    | {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx", ".csv"}
)


def detect_source_type(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        return "pdf"
    if suffix in {".docx", ".doc"}:
        return "docx"
    if suffix in {".xlsx", ".xlsm", ".csv"}:
        return "spreadsheet"
    if suffix == ".pptx":
        return "pptx"
    if suffix in HTML_EXTENSIONS:
        return "html"
    if suffix in AUDIO_EXTENSIONS:
        return "audio"
    if suffix in IMAGE_EXTENSIONS:
        return "image"
    if suffix in TEXT_EXTENSIONS:
        return "text"
    return "text"


def _read_text(path: Path) -> str:
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_bytes().decode("utf-8", errors="replace")


def _title_from_text(text: str, fallback: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            return stripped.lstrip("#").strip()
        if len(stripped) <= 120:
            return stripped
        break
    return fallback


def _parse_pdf(path: Path, title: str) -> ParsedDocument:
    import pdfplumber

    pages: list[str] = []
    warnings: list[str] = []
    with pdfplumber.open(str(path)) as pdf:
        pdf_title = title
        try:
            meta_title = (pdf.metadata or {}).get("Title")
            if meta_title:
                pdf_title = str(meta_title)
        except Exception:  # noqa: BLE001
            pass
        for page in pdf.pages:
            try:
                pages.append(page.extract_text() or "")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"page {len(pages) + 1} parse failed: {exc}")
                pages.append("")
    text = "\n\n".join(pages).strip()
    if not text:
        ocr_text = _ocr_pdf(path)
        if ocr_text.strip():
            text = ocr_text
            pages = [ocr_text]
            warnings.append("used OCR fallback for scanned PDF")
        else:
            warnings.append("no extractable text; the PDF may be scanned or image-only")
    return ParsedDocument(
        text=text,
        title=pdf_title or _title_from_text(text, title),
        metadata={"page_count": len(pages)},
        warnings=warnings,
        pages=pages,
    )


def _ocr_pdf(path: Path) -> str:
    try:
        import pdfplumber
        import pytesseract

        chunks: list[str] = []
        with pdfplumber.open(str(path)) as pdf:
            for page in pdf.pages[:50]:
                image = page.to_image(resolution=200).original
                chunks.append(pytesseract.image_to_string(image))
        return "\n\n".join(chunks)
    except Exception as exc:  # noqa: BLE001
        logger.info("pdf OCR unavailable: %s", exc)
        return ""


def _parse_docx(path: Path, title: str) -> ParsedDocument:
    from docx import Document

    doc = Document(str(path))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    text = "\n".join(parts)
    doc_title = title
    try:
        if doc.core_properties.title:
            doc_title = doc.core_properties.title
    except Exception:  # noqa: BLE001
        pass
    return ParsedDocument(
        text=text,
        title=doc_title or _title_from_text(text, title),
        metadata={"paragraphs": len(doc.paragraphs), "tables": len(doc.tables)},
    )


def _parse_xlsx(path: Path, title: str) -> ParsedDocument:
    from openpyxl import load_workbook

    wb = load_workbook(str(path), read_only=True, data_only=True)
    parts: list[str] = []
    sheet_names: list[str] = []
    for ws in wb.worksheets:
        sheet_names.append(ws.title)
        parts.append(f"# {ws.title}")
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) for c in row if c is not None]
            if cells:
                parts.append(" | ".join(cells))
    wb.close()
    text = "\n".join(parts)
    return ParsedDocument(
        text=text,
        title=title,
        metadata={"sheets": sheet_names},
    )


def _parse_csv(path: Path, title: str) -> ParsedDocument:
    text = _read_text(path)
    try:
        reader = csv.reader(io.StringIO(text))
        rows = [" | ".join(row) for row in reader]
        text = "\n".join(rows)
    except Exception:  # noqa: BLE001
        pass
    return ParsedDocument(text=text, title=title, metadata={"format": "csv"})


def _parse_pptx(path: Path, title: str) -> ParsedDocument:
    from pptx import Presentation

    prs = Presentation(str(path))
    parts: list[str] = []
    for idx, slide in enumerate(prs.slides, start=1):
        slide_text: list[str] = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                for para in shape.text_frame.paragraphs:
                    if para.text.strip():
                        slide_text.append(para.text)
        if slide_text:
            parts.append(f"# Slide {idx}\n" + "\n".join(slide_text))
    text = "\n\n".join(parts)
    return ParsedDocument(text=text, title=title, metadata={"slides": len(prs.slides)})


def _parse_html_text(text: str, title: str) -> ParsedDocument:
    try:
        import trafilatura

        extracted = trafilatura.extract(text) or ""
        if extracted.strip():
            return ParsedDocument(text=extracted, title=title, metadata={"format": "html"})
    except Exception:  # noqa: BLE001
        pass
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
        tag.decompose()
    page_title = title
    if soup.title and soup.title.string:
        page_title = soup.title.string.strip()
    return ParsedDocument(text=soup.get_text("\n"), title=page_title, metadata={"format": "html"})


@lru_cache(maxsize=1)
def _get_whisper_model():
    from faster_whisper import WhisperModel

    return WhisperModel(
        settings.whisper_model,
        device=settings.whisper_device,
        compute_type=settings.whisper_compute_type,
    )


def _parse_audio(path: Path, title: str) -> ParsedDocument:
    try:
        model = _get_whisper_model()
        options: dict = {"vad_filter": True}
        if settings.whisper_language:
            options["language"] = settings.whisper_language
        segments, info = model.transcribe(str(path), **options)
        text = "\n".join(seg.text for seg in segments)
        return ParsedDocument(
            text=text,
            title=title,
            metadata={
                "language": info.language,
                "duration": info.duration,
                "model": settings.whisper_model,
            },
        )
    except Exception as exc:  # noqa: BLE001
        return ParsedDocument(
            text="",
            title=title,
            warnings=[f"audio transcription unavailable: {exc}"],
        )


def _parse_image(path: Path, title: str) -> ParsedDocument:
    try:
        import pytesseract
        from PIL import Image

        text = pytesseract.image_to_string(Image.open(str(path)))
        return ParsedDocument(text=text, title=title, metadata={"format": "image"})
    except Exception as exc:  # noqa: BLE001
        return ParsedDocument(text="", title=title, warnings=[f"image OCR unavailable: {exc}"])


def _parse_sync(path: Path, filename: str) -> ParsedDocument:
    suffix = Path(filename).suffix.lower()
    stem = Path(filename).stem
    if suffix == ".pdf":
        return _parse_pdf(path, stem)
    if suffix in {".docx", ".doc"}:
        return _parse_docx(path, stem)
    if suffix in {".xlsx", ".xlsm"}:
        return _parse_xlsx(path, stem)
    if suffix == ".csv":
        return _parse_csv(path, stem)
    if suffix == ".pptx":
        return _parse_pptx(path, stem)
    if suffix in AUDIO_EXTENSIONS:
        return _parse_audio(path, stem)
    if suffix in IMAGE_EXTENSIONS:
        return _parse_image(path, stem)

    text = _read_text(path)
    if suffix in HTML_EXTENSIONS:
        return _parse_html_text(text, stem)
    return ParsedDocument(
        text=text,
        title=_title_from_text(text, stem),
        metadata={"extension": suffix},
    )


async def parse_file(path: Path, filename: str, mime: str = "") -> ParsedDocument:
    if Path(filename).suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"unsupported file type: {filename}")
    doc = await asyncio.to_thread(_parse_sync, path, filename)
    doc.metadata.setdefault("filename", filename)
    doc.metadata.setdefault("mime", mime)
    return doc


async def parse_url(url: str) -> ParsedDocument:
    import httpx

    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        resp = await client.get(url, headers={"User-Agent": "KnowAss/1.0"})
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "")
        text = resp.text
    if "html" in content_type:
        doc = _parse_html_text(text, url)
    else:
        doc = ParsedDocument(text=text, title=url, metadata={"format": content_type})
    doc.metadata["source_uri"] = url
    return doc

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import time
import uuid
from pathlib import Path

from fastapi import HTTPException, status
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import ChatUpload, User

_ALLOWED = {
    "JPEG": ("image/jpeg", ".jpg"),
    "PNG": ("image/png", ".png"),
    "WEBP": ("image/webp", ".webp"),
    "GIF": ("image/gif", ".gif"),
}
_MAX_IMAGES = 4
_SIGN_TTL_SECONDS = 7 * 24 * 3600


def _signature(upload_id: str, expires: int) -> str:
    message = f"{upload_id}:{expires}".encode()
    return hmac.new(settings.jwt_secret.encode(), message, hashlib.sha256).hexdigest()


def signed_url(upload_id: str, *, ttl: int = _SIGN_TTL_SECONDS) -> str:
    expires = int(time.time()) + ttl
    return f"/api/v1/chat/uploads/{upload_id}?exp={expires}&sig={_signature(upload_id, expires)}"


def verify_signature(upload_id: str, expires: int, signature: str) -> bool:
    if expires < int(time.time()):
        return False
    return hmac.compare_digest(_signature(upload_id, expires), signature)


async def save_chat_image(
    db: AsyncSession, *, user: User, filename: str, data: bytes
) -> ChatUpload:
    if not settings.llm_vision_enabled:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "vision is disabled; set LLM_VISION_ENABLED=true to accept images",
        )
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "empty image")
    if len(data) > settings.chat_image_max_mb * 1024 * 1024:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"image exceeds {settings.chat_image_max_mb} MB",
        )
    try:
        probe = Image.open(io.BytesIO(data))
        probe.verify()
        image_format = (probe.format or "").upper()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid image file") from exc
    if image_format not in _ALLOWED:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"unsupported image type {image_format or 'unknown'}",
        )
    mime, suffix = _ALLOWED[image_format]
    if mime not in settings.chat_image_allowed_types:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{mime} is not allowed")
    upload_id = str(uuid.uuid4())
    directory = Path(settings.chat_image_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{upload_id}{suffix}"
    path.write_bytes(data)
    upload = ChatUpload(
        id=upload_id,
        user_id=user.id,
        filename=(filename or f"image{suffix}")[:512],
        mime=mime,
        size_bytes=len(data),
        storage_path=str(path),
    )
    db.add(upload)
    await db.commit()
    await db.refresh(upload)
    return upload


def upload_payload(upload: ChatUpload) -> dict:
    return {
        "id": upload.id,
        "filename": upload.filename,
        "mime": upload.mime,
        "size_bytes": upload.size_bytes,
        "url": signed_url(upload.id),
    }


async def load_images_for_llm(
    db: AsyncSession, *, image_ids: list[str], user_id: str
) -> list[dict]:
    if not image_ids:
        return []
    if len(image_ids) > _MAX_IMAGES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, f"at most {_MAX_IMAGES} images per message"
        )
    result = await db.execute(
        select(ChatUpload).where(
            ChatUpload.id.in_(image_ids), ChatUpload.user_id == user_id
        )
    )
    uploads = {upload.id: upload for upload in result.scalars()}
    if len(uploads) != len(set(image_ids)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "image not found")
    images: list[dict] = []
    for image_id in image_ids:
        upload = uploads[image_id]
        body = Path(upload.storage_path).read_bytes()
        encoded = base64.b64encode(body).decode()
        images.append(
            {
                **upload_payload(upload),
                "data_url": f"data:{upload.mime};base64,{encoded}",
            }
        )
    return images


async def get_upload(db: AsyncSession, upload_id: str) -> ChatUpload | None:
    result = await db.execute(select(ChatUpload).where(ChatUpload.id == upload_id))
    return result.scalar_one_or_none()

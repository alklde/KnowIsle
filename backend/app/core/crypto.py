from __future__ import annotations

import base64
import hashlib
import os
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


@lru_cache
def _fernet() -> Fernet | None:
    key = settings.encryption_key.strip()
    if not key:
        key = settings.jwt_secret.strip()
        if key:
            logger.warning(
                "ENCRYPTION_KEY is empty; deriving provider-secret key from JWT_SECRET"
            )
    if not key:
        return None
    try:
        return Fernet(key.encode())
    except Exception:
        derived = base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest())
        return Fernet(derived)


def encrypt_secret(value: str) -> str:
    if not value:
        return ""
    fernet = _fernet()
    if fernet is None:
        return "plain:" + base64.urlsafe_b64encode(value.encode()).decode()
    return "enc:" + fernet.encrypt(value.encode()).decode()


def decrypt_secret(value: str) -> str:
    if not value:
        return ""
    if value.startswith("plain:"):
        return base64.urlsafe_b64decode(value[6:].encode()).decode()
    if value.startswith("enc:"):
        fernet = _fernet()
        if fernet is None:
            raise RuntimeError("ENCRYPTION_KEY is required to decrypt stored secrets")
        try:
            return fernet.decrypt(value[4:].encode()).decode()
        except InvalidToken as exc:
            raise RuntimeError("failed to decrypt secret: invalid key") from exc
    return value


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def generate_api_key() -> tuple[str, str]:
    raw = "ka_" + base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")
    return raw, sha256_hex(raw)

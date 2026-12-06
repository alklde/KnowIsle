from __future__ import annotations

import base64
import hashlib
import os
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


def _build_fernet(key: str) -> Fernet:
    """Accept either a valid Fernet key or derive one from an arbitrary secret."""
    try:
        return Fernet(key.encode())
    except Exception:  # noqa: BLE001 - a plain passphrase is accepted and hashed
        derived = base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest())
        return Fernet(derived)


@lru_cache
def _fernet() -> Fernet | None:
    key = settings.encryption_key.strip()
    if not key:
        return None
    return _build_fernet(key)


@lru_cache
def _previous_fernet() -> Fernet | None:
    key = settings.encryption_key_previous.strip()
    if not key:
        return None
    return _build_fernet(key)


def encrypt_secret(value: str) -> str:
    if not value:
        return ""
    fernet = _fernet()
    if fernet is None:
        # Config validation rejects this in every real environment. Keep the
        # explicit error instead of silently persisting a reversible value.
        raise RuntimeError("ENCRYPTION_KEY is required to encrypt provider secrets")
    return "enc:" + fernet.encrypt(value.encode()).decode()


def decrypt_secret(value: str) -> str:
    if not value:
        return ""
    if value.startswith("plain:"):
        logger.warning("decrypting legacy plain: provider secret; re-save it to encrypt")
        return base64.urlsafe_b64decode(value[6:].encode()).decode()
    if value.startswith("enc:"):
        payload = value[4:].encode()
        for fernet in (_fernet(), _previous_fernet()):
            if fernet is None:
                continue
            try:
                return fernet.decrypt(payload).decode()
            except InvalidToken:
                continue
        raise RuntimeError(
            "failed to decrypt secret: ENCRYPTION_KEY does not match "
            "(set ENCRYPTION_KEY_PREVIOUS during key rotation)"
        )
    return value


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def generate_api_key() -> tuple[str, str]:
    raw = "ka_" + base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")
    return raw, sha256_hex(raw)

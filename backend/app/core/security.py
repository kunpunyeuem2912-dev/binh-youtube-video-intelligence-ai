"""Mật khẩu, JWT, token mờ và mã hoá bí mật (AES-256-GCM)."""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings

_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
JWT_ALGORITHM = "HS256"
NONCE_BYTES = 12
TAG_BYTES = 16


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    if not password_hash:
        return False
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def new_opaque_token(nbytes: int = 48) -> str:
    return secrets.token_urlsafe(nbytes)


def create_access_token(
    *,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    role: str,
    settings: Settings,
) -> tuple[str, int]:
    ttl_seconds = settings.ACCESS_TOKEN_TTL_MINUTES * 60
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "tid": str(tenant_id),
        "role": role,
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    token = jwt.encode(claims, settings.SECRET_KEY, algorithm=JWT_ALGORITHM)
    return token, ttl_seconds


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[JWT_ALGORITHM])


def _aesgcm(settings: Settings) -> AESGCM:
    if not settings.OAUTH_TOKEN_ENC_KEY:
        raise RuntimeError("OAUTH_TOKEN_ENC_KEY chưa được cấu hình")
    key = base64.b64decode(settings.OAUTH_TOKEN_ENC_KEY)
    if len(key) != 32:
        raise RuntimeError("OAUTH_TOKEN_ENC_KEY phải là 32 byte (base64)")
    return AESGCM(key)


def encrypt_secret(plaintext: str, *, aad: str, settings: Settings) -> bytes:
    """Trả về nonce || ciphertext || tag (AAD ràng buộc tenant:user:provider)."""
    nonce = secrets.token_bytes(NONCE_BYTES)
    ciphertext = _aesgcm(settings).encrypt(nonce, plaintext.encode("utf-8"), aad.encode("utf-8"))
    return nonce + ciphertext


def decrypt_secret(blob: bytes, *, aad: str, settings: Settings) -> str:
    if len(blob) < NONCE_BYTES + TAG_BYTES:
        raise ValueError("ciphertext không hợp lệ")
    nonce, ciphertext = blob[:NONCE_BYTES], blob[NONCE_BYTES:]
    return _aesgcm(settings).decrypt(nonce, ciphertext, aad.encode("utf-8")).decode("utf-8")


RESET_PURPOSE = "password_reset"


def _password_fingerprint(password_hash: str) -> str:
    return sha256_hex(password_hash)[:16]


def create_password_reset_token(
    *, user_id: uuid.UUID, password_hash: str, settings: Settings, ttl_minutes: int = 30
) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": str(user_id),
        "purpose": RESET_PURPOSE,
        "pwf": _password_fingerprint(password_hash),
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl_minutes)).timestamp()),
    }
    return jwt.encode(claims, settings.SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_password_reset_token(token: str, settings: Settings) -> dict[str, Any]:
    claims = jwt.decode(token, settings.SECRET_KEY, algorithms=[JWT_ALGORITHM])
    if claims.get("purpose") != RESET_PURPOSE:
        raise jwt.InvalidTokenError("sai purpose")
    return claims


def reset_token_matches(claims: dict[str, Any], password_hash: str) -> bool:
    return claims.get("pwf") == _password_fingerprint(password_hash)

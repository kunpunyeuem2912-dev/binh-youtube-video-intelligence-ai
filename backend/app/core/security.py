"""Mật khẩu, JWT, token mờ và mã hoá bí mật (AES-256-GCM)."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.exceptions import InvalidTag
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


def _decode_key(key_id: str, encoded: str) -> bytes:
    try:
        key = base64.b64decode(encoded)
    except (ValueError, TypeError) as exc:
        raise RuntimeError(f"khoá mã hoá '{key_id}' không phải base64 hợp lệ") from exc
    if len(key) != 32:
        raise RuntimeError(f"khoá mã hoá '{key_id}' phải là 32 byte (base64)")
    return key


def oauth_keyring(settings: Settings) -> dict[str, bytes]:
    """Khoá mã hoá token OAuth theo key id.

    `OAUTH_TOKEN_ENC_KEYS` (JSON `{"v1": "<base64>", "v2": "<base64>"}`) cho phép xoay khoá:
    token cũ giải mã bằng khoá cũ (theo `oauth_connections.token_key_id`), token mới mã hoá
    bằng `OAUTH_TOKEN_ENC_KEY_ID`. Không cấu hình `OAUTH_TOKEN_ENC_KEYS` thì chỉ có một khoá
    `OAUTH_TOKEN_ENC_KEY` mang id `OAUTH_TOKEN_ENC_KEY_ID` (tương thích cấu hình cũ).
    """
    ring: dict[str, bytes] = {}
    raw = settings.OAUTH_TOKEN_ENC_KEYS.strip()
    if raw:
        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            raise RuntimeError("OAUTH_TOKEN_ENC_KEYS phải là JSON object id→base64") from exc
        if not isinstance(parsed, dict) or not parsed:
            raise RuntimeError("OAUTH_TOKEN_ENC_KEYS phải là JSON object id→base64")
        ring = {str(key): _decode_key(str(key), str(value)) for key, value in parsed.items()}
    if settings.OAUTH_TOKEN_ENC_KEY:
        current = settings.OAUTH_TOKEN_ENC_KEY_ID
        ring.setdefault(current, _decode_key(current, settings.OAUTH_TOKEN_ENC_KEY))
    if not ring:
        raise RuntimeError("OAUTH_TOKEN_ENC_KEY/ OAUTH_TOKEN_ENC_KEYS chưa được cấu hình")
    return ring


def _aesgcm(settings: Settings, key_id: str | None = None) -> AESGCM:
    ring = oauth_keyring(settings)
    wanted = key_id or settings.OAUTH_TOKEN_ENC_KEY_ID
    if wanted not in ring:
        raise RuntimeError(f"không có khoá mã hoá '{wanted}' trong OAUTH_TOKEN_ENC_KEYS")
    return AESGCM(ring[wanted])


def encrypt_secret(plaintext: str, *, aad: str, settings: Settings, key_id: str | None = None) -> bytes:
    """Trả về nonce || ciphertext || tag (AAD ràng buộc tenant:user:provider)."""
    nonce = secrets.token_bytes(NONCE_BYTES)
    ciphertext = _aesgcm(settings, key_id).encrypt(nonce, plaintext.encode("utf-8"), aad.encode("utf-8"))
    return nonce + ciphertext


def decrypt_secret(blob: bytes, *, aad: str, settings: Settings, key_id: str | None = None) -> str:
    """Giải mã bằng khoá của bản ghi; không khớp thì thử các khoá còn lại trong keyring.

    `key_id` lấy từ `oauth_connections.token_key_id` — nhờ vậy xoay khoá không làm mất
    token đã lưu, còn khoá đã bị xoá hẳn thì báo lỗi rõ ràng thay vì trả dữ liệu rác.
    """
    if len(blob) < NONCE_BYTES + TAG_BYTES:
        raise ValueError("ciphertext không hợp lệ")
    nonce, ciphertext = blob[:NONCE_BYTES], blob[NONCE_BYTES:]
    ring = oauth_keyring(settings)
    order = [key_id] if key_id and key_id in ring else []
    order += [settings.OAUTH_TOKEN_ENC_KEY_ID, *ring.keys()]
    tried: list[str] = []
    for candidate in dict.fromkeys(order):
        if candidate not in ring or candidate in tried:
            continue
        tried.append(candidate)
        try:
            return AESGCM(ring[candidate]).decrypt(nonce, ciphertext, aad.encode("utf-8")).decode("utf-8")
        except InvalidTag:
            continue
    raise ValueError(f"không giải mã được token: đã thử khoá {tried}, kiểm tra OAUTH_TOKEN_ENC_KEYS")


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

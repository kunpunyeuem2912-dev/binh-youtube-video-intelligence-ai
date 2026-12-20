"""Đơn vị: mật khẩu, JWT, reset token, mã hoá AES-GCM, chính sách mật khẩu."""

from __future__ import annotations

import uuid

import jwt
import pytest
from app.core.config import Settings, get_settings
from app.core.security import (
    create_access_token,
    create_password_reset_token,
    decode_access_token,
    decode_password_reset_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    reset_token_matches,
    verify_password,
)
from app.schemas.auth import RegisterRequest, validate_password_strength
from pydantic import ValidationError


def test_password_hash_roundtrip():
    hashed = hash_password("MatKhauRatManh123")
    assert hashed.startswith("$argon2")
    assert verify_password(hashed, "MatKhauRatManh123")
    assert not verify_password(hashed, "sai-mat-khau")
    assert not verify_password(None, "MatKhauRatManh123")


def test_access_token_claims_roundtrip():
    settings = get_settings()
    user_id, tenant_id = uuid.uuid4(), uuid.uuid4()
    token, expires_in = create_access_token(
        user_id=user_id, tenant_id=tenant_id, role="owner", settings=settings
    )
    claims = decode_access_token(token, settings)
    assert claims["sub"] == str(user_id)
    assert claims["tid"] == str(tenant_id)
    assert claims["role"] == "owner"
    assert expires_in == settings.ACCESS_TOKEN_TTL_MINUTES * 60


def test_expired_access_token_rejected():
    settings = Settings(SECRET_KEY="x" * 40, ACCESS_TOKEN_TTL_MINUTES=0)
    token, _ = create_access_token(
        user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), role="viewer", settings=settings
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token, settings)


def test_token_signed_with_other_key_rejected():
    settings = get_settings()
    token, _ = create_access_token(
        user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), role="viewer", settings=settings
    )
    with pytest.raises(jwt.InvalidSignatureError):
        decode_access_token(token, Settings(SECRET_KEY="y" * 40))


def test_reset_token_bound_to_current_password_hash():
    settings = get_settings()
    password_hash = hash_password("MatKhauRatManh123")
    token = create_password_reset_token(user_id=uuid.uuid4(), password_hash=password_hash, settings=settings)
    claims = decode_password_reset_token(token, settings)
    assert reset_token_matches(claims, password_hash)
    assert not reset_token_matches(claims, hash_password("MatKhauKhac123"))


def test_reset_token_wrong_purpose_rejected():
    settings = get_settings()
    token, _ = create_access_token(
        user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), role="viewer", settings=settings
    )
    with pytest.raises(jwt.InvalidTokenError):
        decode_password_reset_token(token, settings)


def test_aes_gcm_roundtrip_and_aad_binding():
    settings = get_settings()
    blob = encrypt_secret("refresh-token-gốc", aad="tenant:user:google", settings=settings)
    assert decrypt_secret(blob, aad="tenant:user:google", settings=settings) == "refresh-token-gốc"

    # Sai AAD (tenant khác) phải hỏng: không khoá nào trong keyring giải mã được.
    with pytest.raises(ValueError, match="không giải mã được"):
        decrypt_secret(blob, aad="tenant:khác:google", settings=settings)


def test_password_policy_rejects_weak_values():
    for weak in ["ngan", "123456789012", "aaaaaaaaaaaa"]:
        with pytest.raises(ValueError):
            validate_password_strength(weak)


def test_register_schema_normalises_and_validates():
    with pytest.raises(ValidationError):
        RegisterRequest(email="khong-phai-email", password="MatKhauRatManh123")
    request = RegisterRequest(email="User@Example.com", password="MatKhauRatManh123")
    assert request.locale == "vi"

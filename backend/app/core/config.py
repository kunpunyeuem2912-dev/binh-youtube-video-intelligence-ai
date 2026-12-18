"""Cấu hình ứng dụng từ biến môi trường (khớp .env.example)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PLACEHOLDER_SECRETS = {"", "change-me", "changeme", "secret", "dev"}


DEV_RLS_SIGNING_KEY = "dev-rls-signing-key-change-me-32-bytes"
MIN_RLS_KEY_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_ENV: str = "development"
    REDIS_URL: str | None = None
    RATE_LIMIT_FAIL_CLOSED: bool = False
    APP_NAME: str = "Binh YouTube Video Intelligence AI"
    APP_BASE_URL: str = "http://localhost:8000"
    FRONTEND_BASE_URL: str = "http://localhost:5173"
    SECRET_KEY: str = ""
    ACCESS_TOKEN_TTL_MINUTES: int = 15
    REFRESH_TOKEN_TTL_DAYS: int = 14
    CORS_ORIGINS: str = "http://localhost:5173"
    LOG_LEVEL: str = "INFO"
    TRUSTED_PROXY: int = 0

    DATABASE_URL: str = ""
    AUTH_DATABASE_URL: str = ""
    WORKER_DATABASE_URL: str = ""
    MIGRATION_DATABASE_URL: str = ""
    DB_POOL_SIZE: int = 10
    DB_ECHO: bool = False
    APP_DB_PASSWORD: str = ""

    RLS_SIGNING_KEY: str = ""
    RLS_CONTEXT_TTL_SECONDS: int = 900

    OAUTH_TOKEN_ENC_KEY: str = ""
    OAUTH_TOKEN_ENC_KEY_ID: str = "v1"

    EMAIL_BACKEND: str = "console"
    EMAIL_FROM: str = "no-reply@localhost"
    STORAGE_S3_BUCKET: str = ""
    STORAGE_S3_REGION: str = ""
    STORAGE_S3_ENDPOINT: str = ""
    STORAGE_S3_ACCESS_KEY: str = ""
    STORAGE_S3_SECRET_KEY: str = ""
    STORAGE_S3_SSE: str = "AES256"
    STORAGE_S3_TIMEOUT_SECONDS: int = 10

    STORAGE_BACKEND: str = "local"
    STORAGE_LOCAL_DIR: str = "./var/storage"
    MAX_UPLOAD_MB: int = 25

    RATE_LIMIT_PER_MINUTE: int = 120
    RATE_LIMIT_BURST: int = 20
    JOB_EXECUTOR: str = "worker"

    AI_PROVIDER: str = "gemini"
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL_DEFAULT: str = "gemini-2.0-flash"
    GEMINI_MODEL_VISION: str = "gemini-2.0-flash"
    AI_TIMEOUT_SECONDS: int = 45
    AI_MAX_RETRIES: int = 3
    AI_RPM_LIMIT: int = 10
    AI_MONTHLY_TOKEN_BUDGET: int = 2_000_000
    YOUTUBE_API_KEY: str = ""
    ANALYSIS_STALE_MINUTES: int = 30

    FEATURE_MOCK_MODE: bool = True
    FEATURE_CHANNEL_ANALYTICS: bool = True
    FEATURE_COMPETITOR_MODE: bool = True
    FEATURE_THUMBNAIL_VISION: bool = False

    @property
    def auth_database_url(self) -> str:
        """URL của role `app_auth`; chưa cấu hình thì dùng chung `app_rw` (chỉ cho dev/test)."""
        return self.AUTH_DATABASE_URL or self.DATABASE_URL

    @property
    def worker_database_url(self) -> str:
        """URL của role `app_worker`; chưa cấu hình thì dùng chung `app_rw` (chỉ cho dev/test)."""
        return self.WORKER_DATABASE_URL or self.DATABASE_URL

    @field_validator("TRUSTED_PROXY", mode="before")
    @classmethod
    def _empty_proxy_is_zero(cls, value: object) -> object:
        """.env.example để trống `TRUSTED_PROXY=` (nghĩa là không tin proxy) → 0."""
        if isinstance(value, str) and not value.strip():
            return 0
        return value

    @property
    def ai_provider(self) -> str:
        return (self.AI_PROVIDER or "gemini").strip().lower()

    @property
    def youtube_enabled(self) -> bool:
        """Chỉ gọi YouTube Data API khi có khoá; không có khoá thì phải chạy mock."""
        return bool(self.YOUTUBE_API_KEY.strip())

    @property
    def is_production(self) -> bool:
        return self.APP_ENV.lower() == "production"

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_MB * 1024 * 1024

    def validate_for_startup(self) -> None:
        """Fail-fast: production không được chạy với cấu hình không an toàn."""
        problems: list[str] = []
        if not self.DATABASE_URL:
            problems.append("DATABASE_URL chưa được cấu hình")
        if self.is_production:
            if len(self.SECRET_KEY) < 32 or self.SECRET_KEY in PLACEHOLDER_SECRETS:
                problems.append("SECRET_KEY phải >= 32 ký tự và không dùng giá trị mẫu")
            if any("localhost" in origin or "127.0.0.1" in origin for origin in self.cors_origins):
                problems.append("CORS_ORIGINS chứa localhost trong môi trường production")
            if not self.CORS_ORIGINS.strip():
                problems.append("CORS_ORIGINS rỗng trong môi trường production")
            if self.ai_provider == "gemini" and not self.GEMINI_API_KEY.strip():
                problems.append(
                    "AI_PROVIDER=gemini nhưng GEMINI_API_KEY rỗng: production không được chạy mock ngầm"
                )
            if self.STORAGE_BACKEND.lower() == "s3" and not self.STORAGE_S3_BUCKET.strip():
                problems.append("STORAGE_BACKEND=s3 nhưng STORAGE_S3_BUCKET rỗng")
            if self.MIGRATION_DATABASE_URL:
                problems.append(
                    "MIGRATION_DATABASE_URL phải rỗng ở API/worker: "
                    "credential migration chỉ dành cho service migrate"
                )
            if len(self.RLS_SIGNING_KEY) < MIN_RLS_KEY_LENGTH or self.RLS_SIGNING_KEY == DEV_RLS_SIGNING_KEY:
                problems.append(
                    f"RLS_SIGNING_KEY phải >= {MIN_RLS_KEY_LENGTH} ký tự và khác giá trị dev mặc định: "
                    "đây là khoá ký identity context của RLS"
                )
        if self.RLS_CONTEXT_TTL_SECONDS < 30:
            problems.append("RLS_CONTEXT_TTL_SECONDS phải >= 30 giây")
        if problems:
            raise RuntimeError("Cấu hình không hợp lệ: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()

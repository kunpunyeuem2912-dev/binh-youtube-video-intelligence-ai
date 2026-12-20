"""Cấu hình ứng dụng từ biến môi trường (khớp .env.example)."""

from __future__ import annotations

import json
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
    OAUTH_TOKEN_ENC_KEYS: str = ""

    EMAIL_BACKEND: str = "console"
    EMAIL_FROM: str = "no-reply@localhost"
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_SECURITY: str = "starttls"  # starttls | ssl | none (none chỉ dùng cho SMTP nội bộ/test)
    SMTP_TIMEOUT_SECONDS: int = 10
    STORAGE_S3_BUCKET: str = ""
    STORAGE_S3_REGION: str = ""
    STORAGE_S3_ENDPOINT: str = ""
    STORAGE_S3_ACCESS_KEY: str = ""
    STORAGE_S3_SECRET_KEY: str = ""
    STORAGE_S3_SSE: str = "AES256"
    STORAGE_S3_TIMEOUT_SECONDS: int = 10

    STORAGE_BACKEND: str = "local"
    STORAGE_LOCAL_DIR: str = "./var/storage"
    STORAGE_HEALTH_CACHE_SECONDS: int = 15

    BACKUP_ENABLED: bool = False
    BACKUP_INTERVAL_HOURS: int = 24
    BACKUP_DESTINATION: str = ""
    BACKUP_WORK_DIR: str = "./var/backups"
    BACKUP_RETENTION_DAYS: int = 14
    BACKUP_ALERT_EMAIL: str = ""
    BACKUP_S3_REGION: str = ""
    BACKUP_S3_ENDPOINT: str = ""
    BACKUP_S3_ACCESS_KEY: str = ""
    BACKUP_S3_SECRET_KEY: str = ""
    BACKUP_S3_SSE: str = "AES256"
    BACKUP_MAX_AGE_HOURS: int = 30

    # "auto" = console + mọi kênh đã cấu hình (email/webhook/slack); hoặc csv tường minh.
    ALERT_CHANNELS: str = "auto"
    ALERT_WEBHOOK_URL: str = ""
    ALERT_WEBHOOK_SECRET: str = ""
    ALERT_WEBHOOK_TIMEOUT_SECONDS: int = 10
    SLACK_WEBHOOK_URL: str = ""
    ALERT_COOLDOWN_MINUTES: int = 30

    METRICS_ENABLED: bool = True
    METRICS_TOKEN: str = ""
    # Counter/histogram HTTP sống trong bộ nhớ tiến trình: chỉ đúng khi 1 worker.
    METRICS_HTTP_SERIES: bool = True
    WEB_CONCURRENCY: int = 1

    MAINTENANCE_MODE: bool = False
    MAINTENANCE_MESSAGE: str = "Hệ thống đang bảo trì, vui lòng thử lại sau."
    RLS_MAINTENANCE_WINDOW: str = ""

    RESTORE_DRILL_ENABLED: bool = False
    RESTORE_DRILL_INTERVAL_HOURS: int = 168
    RESTORE_DRILL_WORK_DIR: str = "./var/restore-drills"
    RESTORE_DRILL_KEEP_DIRS: int = 1
    RESTORE_DRILL_ALLOW_PRODUCTION: bool = False
    # Ngưỡng cảnh báo "drill quá hạn": mặc định 240h (10 ngày) > 1 chu kỳ 168h để chịu được
    # một lần lỡ lịch mà không báo động giả.
    RESTORE_DRILL_MAX_AGE_HOURS: int = 240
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

    def alert_channels(self) -> list[str]:
        raw = (self.ALERT_CHANNELS or "").strip().lower()
        if raw in {"", "auto"}:
            channels = ["console"]
            if self.BACKUP_ALERT_EMAIL.strip():
                channels.append("email")
            if self.ALERT_WEBHOOK_URL.strip():
                channels.append("webhook")
            if self.SLACK_WEBHOOK_URL.strip():
                channels.append("slack")
            return channels
        return [name.strip() for name in raw.split(",") if name.strip()]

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
    def backup_destination_kind(self) -> str:
        """`s3` cho `s3://bucket/prefix`, `file` cho đường dẫn đĩa (kể cả `file://`)."""
        value = self.BACKUP_DESTINATION.strip()
        if value.lower().startswith("s3://"):
            return "s3"
        if value:
            return "file"
        return ""

    def oauth_key_ids(self) -> list[str]:
        """Danh sách key id trong `OAUTH_TOKEN_ENC_KEYS`; JSON hỏng trả list rỗng."""
        raw = self.OAUTH_TOKEN_ENC_KEYS.strip()
        if not raw:
            return []
        try:
            parsed = json.loads(raw)
        except ValueError:
            return []
        if not isinstance(parsed, dict):
            return []
        return [str(key) for key in parsed]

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
            if self.OAUTH_TOKEN_ENC_KEYS.strip() and not self.oauth_key_ids():
                problems.append("OAUTH_TOKEN_ENC_KEYS phải là JSON object id→base64")
            if self.OAUTH_TOKEN_ENC_KEYS.strip() and self.OAUTH_TOKEN_ENC_KEY_ID not in self.oauth_key_ids():
                problems.append(
                    "OAUTH_TOKEN_ENC_KEY_ID phải nằm trong OAUTH_TOKEN_ENC_KEYS "
                    "(khoá đang dùng để mã hoá token OAuth)"
                )
            if len(self.RLS_SIGNING_KEY) < MIN_RLS_KEY_LENGTH or self.RLS_SIGNING_KEY == DEV_RLS_SIGNING_KEY:
                problems.append(
                    f"RLS_SIGNING_KEY phải >= {MIN_RLS_KEY_LENGTH} ký tự và khác giá trị dev mặc định: "
                    "đây là khoá ký identity context của RLS"
                )
        if self.RLS_CONTEXT_TTL_SECONDS < 30:
            problems.append("RLS_CONTEXT_TTL_SECONDS phải >= 30 giây")
        if self.BACKUP_ENABLED:
            if not self.BACKUP_DESTINATION.strip():
                problems.append("BACKUP_ENABLED=true nhưng BACKUP_DESTINATION rỗng")
            if self.backup_destination_kind == "s3" and not self.BACKUP_DESTINATION.strip().split("/")[2:3]:
                problems.append("BACKUP_DESTINATION dạng s3:// phải có tên bucket")
            if self.BACKUP_RETENTION_DAYS < 1:
                problems.append("BACKUP_RETENTION_DAYS phải >= 1")
        if self.EMAIL_BACKEND.lower() == "smtp":
            if not self.SMTP_HOST.strip():
                problems.append("EMAIL_BACKEND=smtp nhưng SMTP_HOST rỗng")
            if self.SMTP_SECURITY.lower() not in {"starttls", "ssl", "none"}:
                problems.append("SMTP_SECURITY phải là starttls, ssl hoặc none")
            if self.is_production and self.SMTP_SECURITY.lower() == "none":
                problems.append(
                    "SMTP_SECURITY=none không được dùng ở production (thông tin đăng nhập đi dạng rõ)"
                )
        if self.STORAGE_HEALTH_CACHE_SECONDS < 0:
            problems.append("STORAGE_HEALTH_CACHE_SECONDS không được âm")
        explicit = (self.ALERT_CHANNELS or "").strip().lower() not in {"", "auto"}
        channels = self.alert_channels()
        unknown_channels = [name for name in channels if name not in {"console", "email", "webhook", "slack"}]
        if unknown_channels:
            problems.append(f"ALERT_CHANNELS có kênh không hỗ trợ: {unknown_channels}")
        if explicit and "email" in channels and not self.BACKUP_ALERT_EMAIL.strip():
            problems.append("ALERT_CHANNELS có email nhưng BACKUP_ALERT_EMAIL rỗng")
        if explicit and "webhook" in channels and not self.ALERT_WEBHOOK_URL.strip():
            problems.append("ALERT_CHANNELS có webhook nhưng ALERT_WEBHOOK_URL rỗng")
        if explicit and "slack" in channels and not self.SLACK_WEBHOOK_URL.strip():
            problems.append("ALERT_CHANNELS có slack nhưng SLACK_WEBHOOK_URL rỗng")
        if (
            self.is_production
            and self.ALERT_WEBHOOK_URL.strip()
            and not self.ALERT_WEBHOOK_URL.lower().startswith("https://")
        ):
            problems.append("ALERT_WEBHOOK_URL phải dùng https ở production")
        if (
            self.is_production
            and self.SLACK_WEBHOOK_URL.strip()
            and not self.SLACK_WEBHOOK_URL.lower().startswith("https://")
        ):
            problems.append("SLACK_WEBHOOK_URL phải dùng https ở production")
        if self.BACKUP_MAX_AGE_HOURS < 1:
            problems.append("BACKUP_MAX_AGE_HOURS phải >= 1")
        if self.RESTORE_DRILL_ENABLED and self.is_production and not self.RESTORE_DRILL_ALLOW_PRODUCTION:
            problems.append(
                "RESTORE_DRILL_ENABLED không được bật ở production khi chưa đặt "
                "RESTORE_DRILL_ALLOW_PRODUCTION=true"
            )
        if self.RESTORE_DRILL_ENABLED and not self.BACKUP_DESTINATION.strip():
            problems.append("RESTORE_DRILL_ENABLED=true nhưng BACKUP_DESTINATION rỗng")
        if self.RESTORE_DRILL_KEEP_DIRS < 0:
            problems.append("RESTORE_DRILL_KEEP_DIRS không được âm")
        if self.METRICS_TOKEN.strip() and len(self.METRICS_TOKEN) < 16:
            problems.append("METRICS_TOKEN phải >= 16 ký tự khi đặt")
        if self.WEB_CONCURRENCY < 1:
            problems.append("WEB_CONCURRENCY phải >= 1")
        if self.WEB_CONCURRENCY > 1 and self.METRICS_HTTP_SERIES:
            problems.append(
                f"WEB_CONCURRENCY={self.WEB_CONCURRENCY} nhưng METRICS_HTTP_SERIES=true: "
                "counter/histogram HTTP nằm trong bộ nhớ từng worker nên số liệu sẽ sai. "
                "Đặt METRICS_HTTP_SERIES=false (chấp nhận thiếu số liệu HTTP) hoặc chuyển sang "
                "prometheus_client multiprocess theo docs/adr/0001-prometheus-multiprocess.md"
            )
        if problems:
            raise RuntimeError("Cấu hình không hợp lệ: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()

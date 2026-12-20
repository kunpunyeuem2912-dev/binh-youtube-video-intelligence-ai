"""Lỗi ứng dụng chuẩn hoá theo API_SPECIFICATION.md §1.3."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppError(Exception):
    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    code: str = "INTERNAL_ERROR"
    default_message: str = "Đã có lỗi xảy ra."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.code = code or self.code
        self.status_code = status_code or self.status_code
        self.details = details or {}
        super().__init__(self.message)


class ValidationAppError(AppError):
    status_code = 422
    code = "VALIDATION_ERROR"
    default_message = "Dữ liệu gửi lên không hợp lệ."


class UnauthorizedError(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "UNAUTHORIZED"
    default_message = "Cần đăng nhập để thực hiện thao tác này."


class ForbiddenError(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "FORBIDDEN"
    default_message = "Bạn không có quyền thực hiện thao tác này."


class LockedError(AppError):
    status_code = 423
    code = "ACCOUNT_LOCKED"
    default_message = "Tài khoản tạm thời bị khoá do đăng nhập sai nhiều lần."


class NotFoundError(AppError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "NOT_FOUND"
    default_message = "Không tìm thấy tài nguyên."


class ConflictError(AppError):
    status_code = status.HTTP_409_CONFLICT
    code = "CONFLICT"
    default_message = "Dữ liệu đã tồn tại hoặc xung đột."


class RateLimitedError(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "RATE_LIMITED"
    default_message = "Bạn thao tác quá nhanh, vui lòng thử lại sau."


class QuotaExceededError(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "QUOTA_EXCEEDED"
    default_message = "Đã dùng hết quota cho phép."


class StorageUnavailableError(AppError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "STORAGE_UNAVAILABLE"
    default_message = "Không đọc được nội dung báo cáo từ kho lưu trữ."


class FeatureDisabledError(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "FEATURE_DISABLED"
    default_message = "Tính năng này đang bị tắt."


def error_body(code: str, message: str, request_id: str, details: dict[str, Any] | None = None) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "request_id": request_id,
            "details": details or {},
        }
    }


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "")
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(exc.code, exc.message, request_id, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "")
        fields = [
            {"loc": ".".join(str(part) for part in err["loc"]), "msg": err["msg"], "type": err["type"]}
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=error_body(
                "VALIDATION_ERROR", "Dữ liệu gửi lên không hợp lệ.", request_id, {"fields": fields}
            ),
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "")
        logging.getLogger("app.error").exception(
            "http.unhandled",
            extra={"request_id": request_id, "route": f"{request.method} {request.url.path}"},
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=error_body("INTERNAL_ERROR", "Đã có lỗi xảy ra.", request_id),
        )

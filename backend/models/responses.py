from __future__ import annotations

from typing import Any, Generic, TypeVar
from pydantic import BaseModel, Field

T = TypeVar("T")


class ErrorDetail(BaseModel):
    code: str
    message: str
    context: dict[str, Any] = Field(default_factory=dict)
    retryable: bool = False


class ApiResponse(BaseModel, Generic[T]):
    success: bool
    data: T | None = None
    error: ErrorDetail | None = None


def ok(data: T) -> ApiResponse[T]:
    return ApiResponse(success=True, data=data, error=None)


def fail(
    code: str,
    message: str,
    *,
    context: dict[str, Any] | None = None,
    retryable: bool = False,
) -> ApiResponse[None]:
    return ApiResponse(
        success=False,
        data=None,
        error=ErrorDetail(
            code=code,
            message=message,
            context=context or {},
            retryable=retryable,
        ),
    )


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        context: dict[str, Any] | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.context = context or {}
        self.retryable = retryable


class ValidationError(AppError):
    def __init__(self, message: str, context: dict[str, Any] | None = None) -> None:
        super().__init__("VALIDATION_ERROR", message, status_code=400, context=context)


class NotFoundError(AppError):
    def __init__(self, message: str, context: dict[str, Any] | None = None) -> None:
        super().__init__("NOT_FOUND", message, status_code=404, context=context)


class StorageError(AppError):
    def __init__(self, message: str, context: dict[str, Any] | None = None) -> None:
        super().__init__(
            "STORAGE_ERROR",
            message,
            status_code=500,
            context=context,
            retryable=True,
        )
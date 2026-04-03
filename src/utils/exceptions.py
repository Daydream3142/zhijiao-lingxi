"""Custom exceptions and FastAPI exception handlers."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


# ── Custom Exceptions ────────────────────────────────────────────


class AppException(Exception):
    """Base application exception."""

    def __init__(self, code: int = 500, message: str = "Internal server error") -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class NotFoundError(AppException):
    """Resource not found."""

    def __init__(self, message: str = "Resource not found") -> None:
        super().__init__(code=404, message=message)


class AuthenticationError(AppException):
    """Authentication failed."""

    def __init__(self, message: str = "Authentication failed") -> None:
        super().__init__(code=401, message=message)


class AuthorizationError(AppException):
    """Permission denied."""

    def __init__(self, message: str = "Permission denied") -> None:
        super().__init__(code=403, message=message)


class ValidationError(AppException):
    """Business validation error."""

    def __init__(self, message: str = "Validation error") -> None:
        super().__init__(code=422, message=message)


# ── Exception Handlers ──────────────────────────────────────────


def register_exception_handlers(app: FastAPI) -> None:
    """Register custom exception handlers on the FastAPI app."""

    @app.exception_handler(AppException)
    async def app_exception_handler(_request: Request, exc: AppException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.code,
            content={"code": exc.code, "message": exc.message, "data": None},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={"code": 500, "message": "Internal server error", "data": None},
        )

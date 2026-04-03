"""Unified API response models."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel


class BaseResponse(BaseModel):
    """Standard API response envelope."""

    code: int = 200
    message: str = "success"
    data: Any = None


class ErrorResponse(BaseModel):
    """Error response schema (for OpenAPI docs)."""

    code: int
    message: str
    detail: Optional[str] = None

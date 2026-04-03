"""FastAPI dependency injection helpers."""

from __future__ import annotations

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.mysql import get_async_session
from src.models.user import UserInfo
from src.services.auth_service import decode_access_token, get_user_info
from src.utils.exceptions import AuthenticationError

_bearer_scheme = HTTPBearer()
_bearer_scheme_optional = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_async_session),
) -> UserInfo:
    """Extract and verify JWT from Authorization header, return UserInfo."""
    payload = decode_access_token(credentials.credentials)
    user_id: str | None = payload.get("sub")
    if user_id is None:
        raise AuthenticationError("Token 中缺少用户标识")
    return await get_user_info(session, user_id)


async def get_current_user_optional(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme_optional),
    session: AsyncSession = Depends(get_async_session),
) -> UserInfo | None:
    """Like get_current_user but returns None if no Bearer token is present."""
    if credentials is None:
        return None
    payload = decode_access_token(credentials.credentials)
    user_id: str | None = payload.get("sub")
    if user_id is None:
        return None
    return await get_user_info(session, user_id)

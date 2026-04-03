"""Authentication API routes: register, login, profile."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.dependencies import get_current_user
from src.db.mysql import get_async_session
from src.models.response import BaseResponse
from src.models.user import UserCreate, UserInfo, UserLogin
from src.services import auth_service
from src.utils.logger import get_logger

router = APIRouter(prefix="/auth", tags=["auth"])
logger = get_logger(__name__)


@router.post("/register", response_model=BaseResponse)
async def register(
    data: UserCreate,
    session: AsyncSession = Depends(get_async_session),
) -> BaseResponse:
    """Register a new user account."""
    result = await auth_service.register(session, data)
    return BaseResponse(data=result.model_dump())


@router.post("/login", response_model=BaseResponse)
async def login(
    data: UserLogin,
    session: AsyncSession = Depends(get_async_session),
    background_tasks: BackgroundTasks = BackgroundTasks(),
) -> BaseResponse:
    """Authenticate and obtain JWT token."""
    result = await auth_service.login(session, data.phone, data.password)

    # Trigger incremental resource scan in background (last 7 days)
    background_tasks.add_task(_login_scan, result.user_id)

    return BaseResponse(data=result.model_dump())


async def _login_scan(user_id: str) -> None:
    """Background: scan resource directories for new files after login."""
    try:
        from src.services.resource_scanner import ResourceScanner

        scanner = ResourceScanner()
        result = await scanner.scan_and_index(since_hours=168)  # 7 days
        if result["new"] > 0:
            logger.info("Login scan found %d new resources for user %s", result["new"], user_id)
    except Exception as e:
        logger.error("Login scan failed: %s", e)


@router.get("/profile", response_model=BaseResponse)
async def profile(
    current_user: UserInfo = Depends(get_current_user),
) -> BaseResponse:
    """Get current user profile (requires Bearer token)."""
    return BaseResponse(data=current_user.model_dump())

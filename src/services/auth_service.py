"""Authentication service: register, login, JWT generation/verification."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config.settings import get_settings
from src.db.mysql import TeacherExtended, User
from src.models.user import TeacherProfile, TokenResponse, UserCreate, UserInfo, UserType
from src.utils.exceptions import AuthenticationError, NotFoundError, ValidationError


def _hash_password(password: str) -> str:
    """Hash a plaintext password with bcrypt."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _verify_password(plain: str, hashed: str) -> bool:
    """Check a plaintext password against a bcrypt hash."""
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))


def create_access_token(user_id: str, user_type: str) -> str:
    """Create a signed JWT access token."""
    settings = get_settings()
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_access_token_expire_minutes)
    payload = {
        "sub": user_id,
        "type": user_type,
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict:
    """Decode and verify a JWT. Raises AuthenticationError on failure."""
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except JWTError as exc:
        raise AuthenticationError(f"Invalid token: {exc}") from exc
    return payload


async def register(session: AsyncSession, data: UserCreate) -> TokenResponse:
    """Register a new user. Returns token response."""
    # Check duplicate by phone
    existing = await session.execute(select(User).where(User.phone == data.phone))
    if existing.scalar_one_or_none() is not None:
        raise ValidationError("该账号已注册")

    user_id = uuid.uuid4().hex[:32]
    hashed = _hash_password(data.password)

    # Step 1: insert users row
    user = User(
        user_id=user_id,
        phone=data.phone,
        user_password=hashed,
        user_type=data.user_type.value,
    )
    session.add(user)
    await session.flush()  # FK now visible within this transaction

    # Step 2: insert teacher_extended (user_id FK satisfied)
    if data.user_type == UserType.TEACHER:
        teacher_id = f"TCH{uuid.uuid4().hex[:6].upper()}"
        teacher = TeacherExtended(
            teacher_id=teacher_id,
            user_id=user_id,
            teacher_name=data.name,
        )
        session.add(teacher)

    # Step 3: commit both in one transaction
    await session.commit()

    token = create_access_token(user_id, data.user_type.value)
    return TokenResponse(user_id=user_id, token=token, user_type=data.user_type)


async def login(session: AsyncSession, phone: str, password: str) -> TokenResponse:
    """Authenticate user and return token."""
    result = await session.execute(select(User).where(User.phone == phone))
    user = result.scalar_one_or_none()

    if user is None or not _verify_password(password, user.user_password):
        raise AuthenticationError("账号或密码错误")

    if not user.is_active:
        raise AuthenticationError("账号已被禁用")

    token = create_access_token(user.user_id, user.user_type)
    return TokenResponse(
        user_id=user.user_id,
        token=token,
        user_type=UserType(user.user_type),
    )


async def get_user_info(session: AsyncSession, user_id: str) -> UserInfo:
    """Load user profile information."""
    result = await session.execute(select(User).where(User.user_id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise NotFoundError("用户不存在")

    info = UserInfo(
        user_id=user.user_id,
        name=user.user_id,  # default to user_id, overwritten below for teachers
        user_type=UserType(user.user_type),
        is_active=user.is_active,
        created_at=user.created_at,
    )

    # Enrich with teacher details
    if user.user_type == UserType.TEACHER.value:
        t_result = await session.execute(
            select(TeacherExtended).where(TeacherExtended.user_id == user_id)
        )
        teacher = t_result.scalar_one_or_none()
        if teacher:
            info.name = teacher.teacher_name
            info.teacher_id = teacher.teacher_id
            info.teaching_style = teacher.teaching_style
            info.experience_years = teacher.experience_years
            if teacher.expertise_areas:
                try:
                    info.expertise_areas = json.loads(teacher.expertise_areas)
                except (json.JSONDecodeError, TypeError):
                    info.expertise_areas = []

    return info


async def get_teacher_profile(session: AsyncSession, user_id: str) -> TeacherProfile:
    """Load TeacherProfile for agent use. Raises NotFoundError if not a teacher."""
    result = await session.execute(
        select(TeacherExtended).where(TeacherExtended.user_id == user_id)
    )
    teacher = result.scalar_one_or_none()
    if teacher is None:
        raise NotFoundError("教师信息不存在")

    expertise: list[str] = []
    if teacher.expertise_areas:
        try:
            expertise = json.loads(teacher.expertise_areas)
        except (json.JSONDecodeError, TypeError):
            expertise = []

    return TeacherProfile(
        teacher_id=teacher.teacher_id,
        user_id=teacher.user_id,
        name=teacher.teacher_name,
        description=teacher.description or "",
        teaching_style=teacher.teaching_style or "",
        experience_years=teacher.experience_years or 0,
        expertise_areas=expertise,
    )

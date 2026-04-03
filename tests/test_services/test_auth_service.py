"""Unit tests for auth_service: password hashing, JWT, register, login, get_user_info."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.models.user import UserCreate, UserType
from src.services.auth_service import (
    _hash_password,
    _verify_password,
    create_access_token,
    decode_access_token,
    get_teacher_profile,
    get_user_info,
    login,
    register,
)
from src.utils.exceptions import AuthenticationError, NotFoundError, ValidationError


# ── Password hashing ─────────────────────────────────────────


class TestPasswordHashing:
    """Test bcrypt password hashing and verification."""

    def test_hash_and_verify(self) -> None:
        """Hashed password can be verified."""
        hashed = _hash_password("mypassword")
        assert _verify_password("mypassword", hashed) is True

    def test_wrong_password(self) -> None:
        """Wrong password fails verification."""
        hashed = _hash_password("correct")
        assert _verify_password("wrong", hashed) is False

    def test_hash_is_different_each_time(self) -> None:
        """Each hash uses a unique salt."""
        h1 = _hash_password("same")
        h2 = _hash_password("same")
        assert h1 != h2


# ── JWT ──────────────────────────────────────────────────────


class TestJWT:
    """Test JWT creation and decoding."""

    def test_create_and_decode(self) -> None:
        """Token can be created and decoded."""
        token = create_access_token("user123", "teacher")
        payload = decode_access_token(token)
        assert payload["sub"] == "user123"
        assert payload["type"] == "teacher"

    def test_decode_invalid_token(self) -> None:
        """Invalid token raises AuthenticationError."""
        with pytest.raises(AuthenticationError):
            decode_access_token("invalid.token.here")

    def test_decode_tampered_token(self) -> None:
        """Tampered token raises AuthenticationError."""
        token = create_access_token("user123", "teacher")
        # Tamper with the payload
        tampered = token[:-5] + "XXXXX"
        with pytest.raises(AuthenticationError):
            decode_access_token(tampered)


# ── Register ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_register_teacher_success() -> None:
    """Successful teacher registration returns TokenResponse."""
    mock_session = AsyncMock()
    mock_session.add = MagicMock()  # add() is sync
    # No existing user
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_session.execute.return_value = mock_result
    mock_session.flush = AsyncMock()
    mock_session.commit = AsyncMock()

    data = UserCreate(phone="13800138000", password="pass123", name="张老师", user_type=UserType.TEACHER)
    result = await register(mock_session, data)

    assert result.user_id is not None
    assert result.token is not None
    assert result.user_type == UserType.TEACHER
    # Should have called add twice (User + TeacherExtended)
    assert mock_session.add.call_count == 2


@pytest.mark.asyncio
async def test_register_student_success() -> None:
    """Successful student registration (no TeacherExtended)."""
    mock_session = AsyncMock()
    mock_session.add = MagicMock()  # add() is sync
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_session.execute.return_value = mock_result
    mock_session.flush = AsyncMock()
    mock_session.commit = AsyncMock()

    data = UserCreate(phone="13900139000", password="pass123", name="李同学", user_type=UserType.STUDENT)
    result = await register(mock_session, data)

    assert result.user_type == UserType.STUDENT
    # Should only call add once (User only, no TeacherExtended)
    assert mock_session.add.call_count == 1


@pytest.mark.asyncio
async def test_register_duplicate_phone() -> None:
    """Duplicate phone raises ValidationError."""
    mock_session = AsyncMock()
    mock_result = MagicMock()
    existing_user = MagicMock()
    mock_result.scalar_one_or_none.return_value = existing_user
    mock_session.execute.return_value = mock_result

    data = UserCreate(phone="13800138000", password="pass123", name="重复", user_type=UserType.TEACHER)
    with pytest.raises(ValidationError, match="已注册"):
        await register(mock_session, data)


# ── Login ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_login_success() -> None:
    """Successful login returns TokenResponse."""
    hashed = _hash_password("correctpass")
    mock_user = MagicMock()
    mock_user.user_id = "USR001"
    mock_user.user_password = hashed
    mock_user.user_type = "teacher"
    mock_user.is_active = True

    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_user
    mock_session.execute.return_value = mock_result

    result = await login(mock_session, "13800138000", "correctpass")
    assert result.user_id == "USR001"
    assert result.token is not None


@pytest.mark.asyncio
async def test_login_wrong_password() -> None:
    """Wrong password raises AuthenticationError."""
    hashed = _hash_password("correctpass")
    mock_user = MagicMock()
    mock_user.user_password = hashed
    mock_user.is_active = True

    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_user
    mock_session.execute.return_value = mock_result

    with pytest.raises(AuthenticationError, match="密码错误"):
        await login(mock_session, "13800138000", "wrongpass")


@pytest.mark.asyncio
async def test_login_user_not_found() -> None:
    """Non-existent phone raises AuthenticationError."""
    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_session.execute.return_value = mock_result

    with pytest.raises(AuthenticationError, match="密码错误"):
        await login(mock_session, "00000000000", "whatever")


@pytest.mark.asyncio
async def test_login_inactive_user() -> None:
    """Inactive user raises AuthenticationError."""
    hashed = _hash_password("correctpass")
    mock_user = MagicMock()
    mock_user.user_id = "USR001"
    mock_user.user_password = hashed
    mock_user.user_type = "teacher"
    mock_user.is_active = False

    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_user
    mock_session.execute.return_value = mock_result

    with pytest.raises(AuthenticationError, match="禁用"):
        await login(mock_session, "13800138000", "correctpass")


# ── get_user_info ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_get_user_info_teacher() -> None:
    """get_user_info enriches teacher with TeacherExtended data."""
    mock_user = MagicMock()
    mock_user.user_id = "USR001"
    mock_user.user_type = "teacher"
    mock_user.is_active = True
    mock_user.created_at = None

    mock_teacher = MagicMock()
    mock_teacher.teacher_name = "张明远"
    mock_teacher.teacher_id = "TCH001"
    mock_teacher.teaching_style = "互动式"
    mock_teacher.experience_years = 10
    mock_teacher.expertise_areas = json.dumps(["工程伦理", "项目管理"])

    mock_session = AsyncMock()

    # First call: User query; Second call: TeacherExtended query
    user_result = MagicMock()
    user_result.scalar_one_or_none.return_value = mock_user
    teacher_result = MagicMock()
    teacher_result.scalar_one_or_none.return_value = mock_teacher
    mock_session.execute.side_effect = [user_result, teacher_result]

    info = await get_user_info(mock_session, "USR001")
    assert info.name == "张明远"
    assert info.teacher_id == "TCH001"
    assert info.teaching_style == "互动式"
    assert info.expertise_areas == ["工程伦理", "项目管理"]


@pytest.mark.asyncio
async def test_get_user_info_student() -> None:
    """get_user_info for student returns basic info without teacher enrichment."""
    mock_user = MagicMock()
    mock_user.user_id = "USR_S001"
    mock_user.user_type = "student"
    mock_user.is_active = True
    mock_user.created_at = None

    mock_session = AsyncMock()
    user_result = MagicMock()
    user_result.scalar_one_or_none.return_value = mock_user
    mock_session.execute.return_value = user_result

    info = await get_user_info(mock_session, "USR_S001")
    assert info.user_type == UserType.STUDENT
    assert info.teacher_id is None


@pytest.mark.asyncio
async def test_get_user_info_not_found() -> None:
    """Non-existent user raises NotFoundError."""
    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_session.execute.return_value = mock_result

    with pytest.raises(NotFoundError, match="用户不存在"):
        await get_user_info(mock_session, "NONEXISTENT")


@pytest.mark.asyncio
async def test_get_user_info_teacher_bad_expertise_json() -> None:
    """Teacher with invalid expertise_areas JSON defaults to empty list."""
    mock_user = MagicMock()
    mock_user.user_id = "USR001"
    mock_user.user_type = "teacher"
    mock_user.is_active = True
    mock_user.created_at = None

    mock_teacher = MagicMock()
    mock_teacher.teacher_name = "张老师"
    mock_teacher.teacher_id = "TCH001"
    mock_teacher.teaching_style = None
    mock_teacher.experience_years = None
    mock_teacher.expertise_areas = "not valid json"

    mock_session = AsyncMock()
    user_result = MagicMock()
    user_result.scalar_one_or_none.return_value = mock_user
    teacher_result = MagicMock()
    teacher_result.scalar_one_or_none.return_value = mock_teacher
    mock_session.execute.side_effect = [user_result, teacher_result]

    info = await get_user_info(mock_session, "USR001")
    assert info.expertise_areas == []


# ── get_teacher_profile ──────────────────────────────────────


@pytest.mark.asyncio
async def test_get_teacher_profile_success() -> None:
    """get_teacher_profile returns TeacherProfile."""
    mock_teacher = MagicMock()
    mock_teacher.teacher_id = "TCH001"
    mock_teacher.user_id = "USR001"
    mock_teacher.teacher_name = "张明远"
    mock_teacher.description = "资深教授"
    mock_teacher.teaching_style = "互动式"
    mock_teacher.experience_years = 10
    mock_teacher.expertise_areas = json.dumps(["工程伦理"])

    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_teacher
    mock_session.execute.return_value = mock_result

    profile = await get_teacher_profile(mock_session, "USR001")
    assert profile.teacher_id == "TCH001"
    assert profile.name == "张明远"
    assert profile.expertise_areas == ["工程伦理"]


@pytest.mark.asyncio
async def test_get_teacher_profile_not_found() -> None:
    """Non-existent teacher raises NotFoundError."""
    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_session.execute.return_value = mock_result

    with pytest.raises(NotFoundError, match="教师信息不存在"):
        await get_teacher_profile(mock_session, "NONEXISTENT")

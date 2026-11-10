from collections.abc import AsyncIterator, Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from datainsight.core.async_database import create_async_database_engine, create_session_factory
from datainsight.core.config import get_settings
from datainsight.core.security import decode_access_token
from datainsight.models import Permission, Role, RolePermission, User, UserRole

_bearer = HTTPBearer(auto_error=False)
_engine = create_async_database_engine(get_settings())
_session_factory = create_session_factory(_engine)


def session_factory() -> object:
    """Shared async session factory for background workers."""
    return _session_factory


async def close_database() -> None:
    await _engine.dispose()


async def get_db() -> AsyncIterator[AsyncSession]:
    async with _session_factory() as session:
        yield session


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),  # noqa: B008
    session: AsyncSession = Depends(get_db),  # noqa: B008
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="AUTHENTICATION_REQUIRED"
        )
    try:
        claims = decode_access_token(credentials.credentials, get_settings())
        user_id = int(claims["sub"])
    except (ValueError, KeyError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="AUTHENTICATION_REQUIRED"
        ) from None
    result = await session.execute(
        select(User)
        .where(User.id == user_id)
        .options(
            selectinload(User.roles)
            .selectinload(UserRole.role)
            .selectinload(Role.permissions)
            .selectinload(RolePermission.permission)
        )
    )
    user = result.scalar_one_or_none()
    if user is None or user.status != 1:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="AUTHENTICATION_REQUIRED"
        )
    return user


def require_permission(code: str) -> Callable[..., object]:
    async def dependency(
        user: User = Depends(get_current_user),  # noqa: B008
        session: AsyncSession = Depends(get_db),  # noqa: B008
    ) -> User:
        permission_exists = exists(
            select(Permission.id)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .join(Role, Role.id == RolePermission.role_id)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user.id, Permission.code == code)
        )
        if not await session.scalar(select(permission_exists)):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="FORBIDDEN")
        return user

    return dependency

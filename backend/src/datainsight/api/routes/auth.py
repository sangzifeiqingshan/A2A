from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from datainsight.api.dependencies import get_current_user, get_db
from datainsight.core.config import get_settings
from datainsight.core.security import create_access_token, verify_password
from datainsight.models import Role, RolePermission, User, UserRole
from datainsight.schemas.auth import CurrentUserResponse, LoginRequest, LoginResponse, RoleInfo

_DUMMY_PASSWORD_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$N8XJzZn/J1gx4Io9qYknnA$"
    "UCvp7Cd7NXFQU7nklTNPT4g3OlREp/dZsBwbFp5FgY8"
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),  # noqa: B008
) -> LoginResponse:
    result = await session.execute(
        select(User)
        .where(User.username == payload.username)
        .options(
            selectinload(User.roles)
            .selectinload(UserRole.role)
            .selectinload(Role.permissions)
            .selectinload(RolePermission.permission)
        )
    )
    user = result.scalar_one_or_none()
    password_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    password_valid = verify_password(payload.password, password_hash)
    if user is None or user.status != 1 or not password_valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="AUTHENTICATION_REQUIRED"
        )
    settings = get_settings()
    return LoginResponse(
        correlation_id=request.state.correlation_id,
        access_token=create_access_token(user.id, settings),
        expires_in=settings.jwt_access_token_minutes * 60,
    )


@router.get("/me", response_model=CurrentUserResponse)
async def me(request: Request, user: User = Depends(get_current_user)) -> CurrentUserResponse:  # noqa: B008
    roles = [
        RoleInfo(
            name=assignment.role.name,
            permissions=sorted(
                permission.permission.code for permission in assignment.role.permissions
            ),
        )
        for assignment in user.roles
    ]
    return CurrentUserResponse(
        correlation_id=request.state.correlation_id,
        id=user.id,
        username=user.username,
        status=user.status,
        roles=roles,
    )

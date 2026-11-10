from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from datainsight.api.dependencies import get_db, require_permission
from datainsight.models import Role, User, UserRole
from datainsight.schemas.users import (
    RoleCreateRequest,
    RoleListResponse,
    RoleResponse,
    RoleUpdateRequest,
    RoleUserListResponse,
    RoleUserSummary,
)
from datainsight.services.role_management import delete_role
from datainsight.services.user_management import audit

router = APIRouter(prefix="/api/v1/roles", tags=["roles"])


async def role_admin(user: User = Depends(require_permission("role:manage"))) -> User:  # noqa: B008
    return user


def response(role: Role) -> RoleResponse:
    return RoleResponse(id=role.id, code=role.code, name=role.name)


@router.get("", response_model=RoleListResponse)
async def list_roles(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    keyword: str | None = None,
    session: AsyncSession = Depends(get_db),  # noqa: B008
    _admin: User = Depends(role_admin),  # noqa: B008
) -> RoleListResponse:  # noqa: B008
    query = select(Role).order_by(Role.id)
    count = select(func.count()).select_from(Role)
    if keyword:
        condition = or_(Role.code.ilike(f"%{keyword}%"), Role.name.ilike(f"%{keyword}%"))
        query, count = query.where(condition), count.where(condition)
    total = int(await session.scalar(count) or 0)
    roles = (await session.scalars(query.offset((page - 1) * page_size).limit(page_size))).all()
    return RoleListResponse(
        items=[response(r) for r in roles], page=page, page_size=page_size, total=total
    )


@router.get("/{role_id}", response_model=RoleResponse)
async def get_role(
    role_id: int,
    session: AsyncSession = Depends(get_db),  # noqa: B008
    _admin: User = Depends(role_admin),  # noqa: B008
) -> RoleResponse:  # noqa: B008
    role = await session.get(Role, role_id)
    if role is None:
        raise HTTPException(404, "NOT_FOUND")
    return response(role)


@router.post("", response_model=RoleResponse, status_code=201)
async def create_role(
    payload: RoleCreateRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),  # noqa: B008
    admin: User = Depends(role_admin),  # noqa: B008
) -> RoleResponse:  # noqa: B008
    role = Role(code=payload.code, name=payload.name)
    session.add(role)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "ROLE_CONFLICT") from None
    audit(
        session,
        admin.id,
        "role.create",
        role.id,
        {
            "result": "success",
            "correlation_id": request.state.correlation_id,
            "after": {"code": role.code, "name": role.name},
        },
        "role",
    )
    await session.commit()
    await session.refresh(role)
    return response(role)


@router.patch("/{role_id}", response_model=RoleResponse)
async def update_role(
    role_id: int,
    payload: RoleUpdateRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),  # noqa: B008
    admin: User = Depends(role_admin),  # noqa: B008
) -> RoleResponse:  # noqa: B008
    role = await session.get(Role, role_id, with_for_update=True)
    if role is None:
        raise HTTPException(404, "NOT_FOUND")
    before = role.name
    role.name = payload.name
    audit(
        session,
        admin.id,
        "role.update",
        role.id,
        {
            "result": "success",
            "correlation_id": request.state.correlation_id,
            "before": {"name": before},
            "after": {"name": role.name},
        },
        "role",
    )
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "ROLE_CONFLICT") from None
    return response(role)


@router.delete("/{role_id}", status_code=204)
async def remove_role(
    role_id: int,
    request: Request,
    session: AsyncSession = Depends(get_db),  # noqa: B008
    admin: User = Depends(role_admin),  # noqa: B008
) -> None:  # noqa: B008
    role = await session.get(Role, role_id)
    if role is None:
        raise HTTPException(404, "NOT_FOUND")
    reason = await delete_role(session, admin, role, request.state.correlation_id)
    if reason == "NOT_FOUND":
        raise HTTPException(404, "NOT_FOUND")
    if reason in {"BUILTIN_ROLE", "ROLE_REFERENCED"}:
        raise HTTPException(409, reason)


@router.get("/{role_id}/users", response_model=RoleUserListResponse)
async def role_users(
    role_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_db),  # noqa: B008
    _admin: User = Depends(role_admin),  # noqa: B008
) -> RoleUserListResponse:  # noqa: B008
    if await session.get(Role, role_id) is None:
        raise HTTPException(404, "NOT_FOUND")
    count = select(func.count()).select_from(UserRole).where(UserRole.role_id == role_id)
    total = int(await session.scalar(count) or 0)
    query = (
        select(User)
        .join(UserRole)
        .where(UserRole.role_id == role_id)
        .order_by(User.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    users = (await session.scalars(query)).all()
    return RoleUserListResponse(
        items=[RoleUserSummary(id=u.id, username=u.username, status=u.status) for u in users],
        page=page,
        page_size=page_size,
        total=total,
    )

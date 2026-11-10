from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from datainsight.api.dependencies import get_db, require_permission
from datainsight.core.security import hash_password
from datainsight.models import Role, User, UserRole
from datainsight.schemas.users import (
    RoleAssignmentRequest,
    RoleResponse,
    UserCreateRequest,
    UserDetail,
    UserListResponse,
    UserSummary,
    UserUpdateRequest,
)
from datainsight.services.user_management import (
    admin_set_lock,
    audit,
    is_admin,
    load_user,
    replace_roles,
)

router = APIRouter(prefix="/api/v1/users", tags=["users"])


def summary(user: User) -> UserSummary:
    return UserSummary(
        id=user.id,
        username=user.username,
        status=user.status,
        created_at=user.created_at,
        updated_at=user.updated_at,
        roles=sorted({a.role.code for a in user.roles}),
    )


async def admin_user(user: User = Depends(require_permission("user:manage"))) -> User:  # noqa: B008
    return user


@router.get("", response_model=UserListResponse)
async def list_users(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    keyword: str | None = None,
    user_status: int | None = Query(None, alias="status", ge=0, le=1),
    role_code: str | None = None,
    session: AsyncSession = Depends(get_db),  # noqa: B008
    _admin: User = Depends(admin_user),  # noqa: B008
) -> UserListResponse:
    query = (
        select(User).options(selectinload(User.roles).selectinload(UserRole.role)).order_by(User.id)
    )
    count_query = select(func.count(func.distinct(User.id))).select_from(User)
    if keyword:
        condition = User.username.ilike(f"%{keyword}%")
        query = query.where(condition)
        count_query = count_query.where(condition)
    if user_status is not None:
        query = query.where(User.status == user_status)
        count_query = count_query.where(User.status == user_status)
    if role_code:
        condition = User.id.in_(select(UserRole.user_id).join(Role).where(Role.code == role_code))
        query = query.where(condition)
        count_query = count_query.where(condition)
    total = int(await session.scalar(count_query) or 0)
    users = (
        (await session.execute(query.offset((page - 1) * page_size).limit(page_size)))
        .scalars()
        .unique()
        .all()
    )
    return UserListResponse(
        items=[summary(u) for u in users], page=page, page_size=page_size, total=total
    )


@router.get("/{user_id}", response_model=UserDetail)
async def get_user(
    user_id: int,
    session: AsyncSession = Depends(get_db),  # noqa: B008
    _admin: User = Depends(admin_user),  # noqa: B008
) -> UserDetail:
    user = await load_user(session, user_id)
    if user is None:
        raise HTTPException(404, "NOT_FOUND")
    return UserDetail(**summary(user).model_dump())


@router.post("", response_model=UserDetail, status_code=201)
async def create_user(
    payload: UserCreateRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),  # noqa: B008
    admin: User = Depends(admin_user),  # noqa: B008
) -> UserDetail:
    user = User(username=payload.username, password_hash=hash_password(payload.password), status=1)
    session.add(user)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "USERNAME_CONFLICT") from None
    audit(
        session,
        admin.id,
        "user.create",
        user.id,
        {
            "result": "success",
            "correlation_id": request.state.correlation_id,
            "after": {"username": user.username, "status": user.status},
        },
    )
    await session.commit()
    await session.refresh(user)
    return UserDetail(
        id=user.id,
        username=user.username,
        status=user.status,
        created_at=user.created_at,
        updated_at=user.updated_at,
        roles=[],
    )


@router.patch("/{user_id}", response_model=UserDetail)
async def update_user(
    user_id: int,
    payload: UserUpdateRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),  # noqa: B008
    admin: User = Depends(admin_user),  # noqa: B008
) -> UserDetail:
    user = await load_user(session, user_id, lock=True)
    if user is None:
        raise HTTPException(404, "NOT_FOUND")
    before_username = user.username
    if payload.username is not None:
        user.username = payload.username
    audit(
        session,
        admin.id,
        "user.update",
        user.id,
        {
            "result": "success",
            "correlation_id": request.state.correlation_id,
            "before": {"username": before_username},
            "after": {"username": user.username},
        },
    )
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "USERNAME_CONFLICT") from None
    refreshed = await load_user(session, user_id)
    assert refreshed is not None
    return UserDetail(**summary(refreshed).model_dump())


async def set_status(
    user_id: int, enabled: bool, request: Request, session: AsyncSession, admin: User
) -> UserDetail:
    async with admin_set_lock(session):
        user = await load_user(session, user_id, lock=True)
        if user is None:
            raise HTTPException(404, "NOT_FOUND")
        if not enabled and user.id == admin.id:
            raise HTTPException(409, "SELF_DISABLE_FORBIDDEN")
        if not enabled and is_admin(user):
            from datainsight.services.user_management import active_admin_count

            if await active_admin_count(session) <= 1:
                raise HTTPException(409, "LAST_ADMIN_FORBIDDEN")
        before = user.status
        user.status = 1 if enabled else 0
        audit(
            session,
            admin.id,
            "user.enable" if enabled else "user.disable",
            user.id,
            {
                "result": "success",
                "correlation_id": request.state.correlation_id,
                "before": {"status": before},
                "after": {"status": user.status},
            },
        )
        await session.commit()
        refreshed = await load_user(session, user_id)
        assert refreshed is not None
        return UserDetail(**summary(refreshed).model_dump())


@router.patch("/{user_id}/enable", response_model=UserDetail)
async def enable_user(
    user_id: int,
    request: Request,
    session: AsyncSession = Depends(get_db),  # noqa: B008
    admin: User = Depends(admin_user),  # noqa: B008
) -> UserDetail:
    return await set_status(user_id, True, request, session, admin)


@router.patch("/{user_id}/disable", response_model=UserDetail)
async def disable_user(
    user_id: int,
    request: Request,
    session: AsyncSession = Depends(get_db),  # noqa: B008
    admin: User = Depends(admin_user),  # noqa: B008
) -> UserDetail:
    return await set_status(user_id, False, request, session, admin)


@router.get("/{user_id}/roles", response_model=list[RoleResponse])
async def get_roles(
    user_id: int,
    session: AsyncSession = Depends(get_db),  # noqa: B008
    _admin: User = Depends(admin_user),  # noqa: B008
) -> list[RoleResponse]:
    user = await load_user(session, user_id)
    if user is None:
        raise HTTPException(404, "NOT_FOUND")
    return [RoleResponse(id=a.role.id, code=a.role.code, name=a.role.name) for a in user.roles]


@router.put("/{user_id}/roles", response_model=list[RoleResponse])
async def put_roles(
    user_id: int,
    payload: RoleAssignmentRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),  # noqa: B008
    admin: User = Depends(admin_user),  # noqa: B008
) -> list[RoleResponse]:
    async with admin_set_lock(session):
        target = await load_user(session, user_id, lock=True)
        if target is None:
            raise HTTPException(404, "NOT_FOUND")
        try:
            await replace_roles(
                session, admin, target, payload.role_codes, request.state.correlation_id
            )
        except LookupError:
            await session.rollback()
            raise HTTPException(404, "ROLE_NOT_FOUND") from None
        except (ValueError, PermissionError) as exc:
            await session.rollback()
            raise HTTPException(409, str(exc)) from None
        await session.commit()
        return [
            RoleResponse(id=r.id, code=r.code, name=r.name)
            for r in (
                await session.scalars(select(Role).where(Role.code.in_(set(payload.role_codes))))
            ).all()
        ]

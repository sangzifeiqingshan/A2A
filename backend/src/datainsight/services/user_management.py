from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from datainsight.models import AuditLog, Role, User, UserRole


def audit(
    session: AsyncSession,
    actor: int,
    action: str,
    target: int,
    metadata: dict[str, Any],
    resource_type: str = "user",
) -> None:
    session.add(
        AuditLog(
            user_id=actor,
            action=action,
            resource_type=resource_type,
            resource_id=str(target),
            metadata_json=metadata,
        )
    )


@asynccontextmanager
async def admin_set_lock(session: AsyncSession) -> AsyncIterator[None]:
    acquired = await session.scalar(text("SELECT GET_LOCK('datainsight-user-admins', 10)"))
    await session.commit()
    if acquired != 1:
        raise TimeoutError("administrator set is busy")
    try:
        yield
    finally:
        if session.in_transaction():
            await session.rollback()
        await session.execute(text("SELECT RELEASE_LOCK('datainsight-user-admins')"))
        await session.commit()


async def load_user(session: AsyncSession, user_id: int, lock: bool = False) -> User | None:
    query = (
        select(User)
        .where(User.id == user_id)
        .options(selectinload(User.roles).selectinload(UserRole.role))
    )
    if lock:
        query = query.with_for_update()
    return (await session.execute(query)).scalar_one_or_none()


async def active_admin_count(session: AsyncSession) -> int:
    return int(
        await session.scalar(
            select(func.count(func.distinct(User.id)))
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.code == "admin", User.status == 1)
        )
        or 0
    )


async def role_codes(session: AsyncSession, user: User) -> list[str]:
    return sorted({assignment.role.code for assignment in user.roles})


def is_admin(user: User) -> bool:
    return any(assignment.role.code == "admin" for assignment in user.roles)


async def replace_roles(
    session: AsyncSession, actor: User, target: User, codes: list[str], correlation_id: str
) -> None:
    requested = set(codes)
    if len(requested) != len(codes):
        raise ValueError("duplicate role codes")
    roles = (
        list((await session.scalars(select(Role).where(Role.code.in_(requested)))).all())
        if requested
        else []
    )
    if len(roles) != len(requested):
        raise LookupError("role not found")
    target_admin = is_admin(target)
    requested_admin = "admin" in requested
    if requested_admin and not is_admin(actor):
        raise PermissionError("only an administrator can assign the admin role")
    if (
        actor.id != target.id
        and not requested_admin
        and target_admin
        and await active_admin_count(session) <= 1
    ):
        raise PermissionError("last active administrator cannot lose admin role")
    if actor.id == target.id and (not requested_admin or target.status != 1):
        raise PermissionError("administrator cannot remove own active admin role")
    if target_admin and not requested_admin and await active_admin_count(session) <= 1:
        raise PermissionError("last active administrator cannot lose admin role")
    await session.execute(delete(UserRole).where(UserRole.user_id == target.id))
    for role in roles:
        session.add(UserRole(user_id=target.id, role_id=role.id))
    audit(
        session,
        actor.id,
        "user.roles.replace",
        target.id,
        {
            "result": "success",
            "correlation_id": correlation_id,
            "before": {"role_codes": sorted({assignment.role.code for assignment in target.roles})},
            "after": {"role_codes": sorted(requested)},
        },
    )

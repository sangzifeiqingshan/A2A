from __future__ import annotations

from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from datainsight.models import Role, RolePermission, User, UserRole
from datainsight.services.user_management import admin_set_lock, audit

BUILTIN_ROLE_CODES = frozenset({"admin", "analyst", "manager"})


async def role_is_referenced(session: AsyncSession, role_id: int) -> bool:
    return bool(
        await session.scalar(
            select(
                exists().where(UserRole.role_id == role_id)
                | exists().where(RolePermission.role_id == role_id)
            )
        )
    )


async def delete_role(
    session: AsyncSession, actor: User, role: Role, correlation_id: str
) -> str | None:
    async with admin_set_lock(session):
        locked = await session.scalar(select(Role).where(Role.id == role.id).with_for_update())
        if locked is None:
            return "NOT_FOUND"
        if locked.code in BUILTIN_ROLE_CODES:
            audit(
                session,
                actor.id,
                "role.delete",
                locked.id,
                {
                    "result": "rejected",
                    "reason": "BUILTIN_ROLE",
                    "correlation_id": correlation_id,
                    "before": {"code": locked.code, "name": locked.name},
                },
                "role",
            )
            await session.commit()
            return "BUILTIN_ROLE"
        if await role_is_referenced(session, locked.id):
            audit(
                session,
                actor.id,
                "role.delete",
                locked.id,
                {
                    "result": "rejected",
                    "reason": "ROLE_REFERENCED",
                    "correlation_id": correlation_id,
                    "before": {"code": locked.code, "name": locked.name},
                },
                "role",
            )
            await session.commit()
            return "ROLE_REFERENCED"
        try:
            await session.delete(locked)
            audit(
                session,
                actor.id,
                "role.delete",
                locked.id,
                {
                    "result": "success",
                    "correlation_id": correlation_id,
                    "before": {"code": locked.code, "name": locked.name},
                },
                "role",
            )
            await session.commit()
        except IntegrityError:
            await session.rollback()
            audit(
                session,
                actor.id,
                "role.delete",
                role.id,
                {
                    "result": "rejected",
                    "reason": "ROLE_REFERENCED",
                    "correlation_id": correlation_id,
                    "before": {"code": locked.code, "name": locked.name},
                },
                "role",
            )
            await session.commit()
            return "ROLE_REFERENCED"
        return None

"""Read-side helpers for platform audit records."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from datainsight.models import AuditLog


async def recent_events(
    db: AsyncSession, user_id: int, page: int, page_size: int
) -> tuple[list[AuditLog], int]:
    conditions = (AuditLog.user_id == user_id,)
    total = int(await db.scalar(select(func.count()).select_from(AuditLog).where(*conditions)) or 0)
    records = (
        await db.scalars(
            select(AuditLog)
            .where(*conditions)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return list(records), total

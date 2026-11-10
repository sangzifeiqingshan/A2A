"""Audit trail for the current operator; never exposes other users' records."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from datainsight.api.dependencies import get_db, require_permission
from datainsight.models import User
from datainsight.repositories.audit import recent_events
from datainsight.schemas.audit import AuditEvent, AuditEventList

router = APIRouter(prefix="/api/v1", tags=["audit"])


@router.get("/audit-logs", response_model=AuditEventList)
async def list_audit_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),  # noqa: B008
    user: User = Depends(require_permission("audit:read")),  # noqa: B008
) -> AuditEventList:
    records, total = await recent_events(db, user.id, page, page_size)
    return AuditEventList(
        items=[
            AuditEvent(
                id=str(record.id),
                action=record.action,
                resource_type=record.resource_type,
                resource_id=record.resource_id,
                metadata=record.metadata_json or {},
                created_at=record.created_at,
            )
            for record in records
        ],
        total=total,
        page=page,
        page_size=page_size,
    )

"""Audit visibility integration test: read-side only, wrapped in a rolled-back transaction."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datainsight.core.async_database import create_async_database_engine
from datainsight.core.config import Settings
from datainsight.models import AuditLog, User
from datainsight.repositories.audit import recent_events

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_recent_events_returns_only_the_operators_own_records() -> None:
    engine = create_async_database_engine(Settings())
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            session = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                users = list((await session.scalars(select(User).order_by(User.id).limit(2))).all())
                assert users, "seeded platform must contain at least one user"
                actor = users[0]
                other = users[1] if len(users) > 1 else None
                session.add(
                    AuditLog(
                        user_id=actor.id,
                        action="analysis.complete",
                        resource_type="task",
                        resource_id="audit-test-task",
                        metadata_json={"mode": "MULTI_AGENT_LLM_MODE", "agents": 3},
                    )
                )
                if other is not None:
                    session.add(
                        AuditLog(
                            user_id=other.id,
                            action="analysis.complete",
                            resource_type="task",
                            resource_id="other-user-task",
                            metadata_json={},
                        )
                    )
                await session.flush()

                records, total = await recent_events(session, actor.id, 1, 10)
                ids = [record.resource_id for record in records]
                assert "audit-test-task" in ids
                assert "other-user-task" not in ids
                assert total >= 1
                first: dict[str, Any] = records[0].metadata_json
                assert records[0].resource_id == "audit-test-task"
                assert first["mode"] == "MULTI_AGENT_LLM_MODE"
            finally:
                await session.close()
                await transaction.rollback()
    finally:
        await engine.dispose()

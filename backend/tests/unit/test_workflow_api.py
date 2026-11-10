"""Offline API persistence/authorization tests; pipeline and identity are explicit test doubles."""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import httpx
import pytest
from fastapi import Header, HTTPException
from sqlalchemy import BigInteger, Integer, MetaData, select
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from datainsight.api.dependencies import get_current_user, get_db
from datainsight.main import app
from datainsight.models import AgentTask, Base, Permission, Role, RolePermission, User, UserRole
from datainsight.services import analysis_workflow


@pytest.fixture
async def workflow_client(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[httpx.AsyncClient, async_sessionmaker[Any]]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'workflow.sqlite'}")
    # Dialect-adapt a metadata copy for an isolated offline store. Production models
    # and Alembic/MySQL schema are unchanged; this does not prove MySQL integration.
    metadata = MetaData()
    for table in Base.metadata.sorted_tables:
        cloned = table.to_metadata(metadata)
        for column in cloned.columns:
            column.server_default = None
            if isinstance(column.type, (BigInteger, TINYINT)):
                column.type = Integer()
    async with engine.begin() as connection:
        await connection.run_sync(metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    timestamp = datetime(2026, 1, 1)
    async with factory() as db:
        db.add_all(
            [
                User(
                    id=i,
                    username=f"test-user-{i}",
                    password_hash="test-only",
                    status=1,
                    created_at=timestamp,
                    updated_at=timestamp,
                )
                for i in (1, 2, 3)
            ]
        )
        db.add(Role(id=1, code="analyst", name="测试", created_at=timestamp))
        codes = ["session:read", "session:write", "task:read", "report:read"]
        db.add_all(Permission(id=i, code=code, description=code) for i, code in enumerate(codes, 1))
        await db.flush()
        db.add_all(UserRole(user_id=i, role_id=1) for i in (1, 2))
        db.add_all(RolePermission(role_id=1, permission_id=i) for i in range(1, 5))
        await db.commit()

    async def database() -> AsyncIterator[Any]:
        async with factory() as db:
            yield db

    async def identity(x_test_user: int | None = Header(None)) -> User:
        if x_test_user is None:
            raise HTTPException(401, "AUTHENTICATION_REQUIRED")
        async with factory() as db:
            user = await db.get(User, x_test_user)
            if user is None:
                raise HTTPException(401, "AUTHENTICATION_REQUIRED")
            return user

    async def pipeline(
        _question: str, _correlation_id: str, _history: Any = None
    ) -> dict[str, object]:
        return {
            "summary": "离线测试结果，非真实模型或数据库调用",
            "columns": ["category", "revenue"],
            "rows": [["测试类别", 123]],
            "charts": [],
            "findings": ["仅用于持久化测试"],
            "provenance": {"mode": "explicit-test-double"},
            "steps": [],
        }

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = identity
    monkeypatch.setattr(analysis_workflow, "run_analysis", pipeline)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://offline.test"
        ) as client:
            yield client, factory
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


async def test_session_analysis_history_and_report_are_durable(workflow_client: Any) -> None:
    client, factory = workflow_client
    headers = {"X-Test-User": "1", "X-Idempotency-Key": "durable-question"}
    created = await client.post("/api/v1/sessions", json={}, headers=headers)
    assert created.status_code == 201
    sid = created.json()["id"]
    result = await client.post(
        f"/api/v1/sessions/{sid}/messages", json={"content": "销售额如何？"}, headers=headers
    )
    assert result.status_code == 200
    data = result.json()
    assert data["status"] == "completed"
    assert data["report"]["content"]["rows"] == [["测试类别", 123]]
    # Fresh HTTP requests and DB sessions load persisted results, not in-memory returns.
    report = await client.get(f"/api/v1/reports/{data['report']['id']}", headers=headers)
    assert report.status_code == 200 and report.json() == data["report"]
    task = await client.get(f"/api/v1/tasks/{data['task_id']}", headers=headers)
    assert task.json()["status"] == "completed"
    messages = await client.get(f"/api/v1/sessions/{sid}/messages", headers=headers)
    assert [m["role"] for m in messages.json()["items"]] == ["user", "assistant"]
    listed = await client.get("/api/v1/sessions", headers=headers)
    assert listed.json()["items"][0]["title"] == "销售额如何？"
    retried = await client.post(
        f"/api/v1/sessions/{sid}/messages", json={"content": "销售额如何？"}, headers=headers
    )
    assert retried.json()["task_id"] == data["task_id"]
    assert (await client.get(f"/api/v1/sessions/{sid}/messages", headers=headers)).json()[
        "total"
    ] == 2
    conflict = await client.post(
        f"/api/v1/sessions/{sid}/messages", json={"content": "不同问题"}, headers=headers
    )
    assert conflict.status_code == 409
    async with factory() as db:
        task_row = await db.scalar(select(AgentTask).where(AgentTask.id == data["task_id"]))
        assert task_row.status == "completed"


async def test_workflow_owner_and_permission_boundaries(workflow_client: Any) -> None:
    client, _factory = workflow_client
    one = {"X-Test-User": "1"}
    two = {"X-Test-User": "2"}
    assert (await client.get("/api/v1/sessions")).status_code == 401
    assert (await client.get("/api/v1/sessions", headers={"X-Test-User": "3"})).status_code == 403
    sid = (await client.post("/api/v1/sessions", json={}, headers=one)).json()["id"]
    assert (await client.get(f"/api/v1/sessions/{sid}/messages", headers=two)).status_code == 404
    assert (
        await client.post(
            f"/api/v1/sessions/{sid}/messages", json={"content": "越权问题"}, headers=two
        )
    ).status_code == 404
    data = (
        await client.post(
            f"/api/v1/sessions/{sid}/messages", json={"content": "销售额"}, headers=one
        )
    ).json()
    assert (await client.get(f"/api/v1/tasks/{data['task_id']}", headers=two)).status_code == 404
    assert (
        await client.get(f"/api/v1/reports/{data['report']['id']}", headers=two)
    ).status_code == 404
    assert (await client.get("/api/v1/sessions", headers=two)).json()["items"] == []


async def test_analysis_failure_is_durable_and_sanitized(
    workflow_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _factory = workflow_client

    async def failure(
        _question: str, _correlation_id: str, _history: Any = None
    ) -> dict[str, object]:
        raise RuntimeError("sensitive-test-only-secret must not leave the pipeline")

    monkeypatch.setattr(analysis_workflow, "run_analysis", failure)
    headers = {"X-Test-User": "1"}
    sid = (await client.post("/api/v1/sessions", json={}, headers=headers)).json()["id"]
    response = await client.post(
        f"/api/v1/sessions/{sid}/messages", json={"content": "触发失败"}, headers=headers
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "failed" and data["error_code"] == "ANALYSIS_FAILED"
    assert data["report"] is None and "sensitive-test-only-secret" not in response.text
    assert (await client.get(f"/api/v1/tasks/{data['task_id']}", headers=headers)).json()[
        "status"
    ] == "failed"


async def test_message_validation_and_timeout(
    workflow_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    client, _factory = workflow_client
    headers = {"X-Test-User": "1"}
    sid = (await client.post("/api/v1/sessions", json={}, headers=headers)).json()["id"]
    path = f"/api/v1/sessions/{sid}/messages"
    assert (await client.post(path, json={"content": "  "}, headers=headers)).status_code == 422
    assert (
        await client.post(path, json={"content": "x", "user_id": 2}, headers=headers)
    ).status_code == 422

    async def too_slow(
        _question: str, _correlation_id: str, _history: Any = None
    ) -> dict[str, object]:
        await asyncio.sleep(1)
        return {}

    monkeypatch.setattr(analysis_workflow, "run_analysis", too_slow)
    monkeypatch.setattr(analysis_workflow, "ANALYSIS_TIMEOUT_SECONDS", 0.01)
    response = await client.post(path, json={"content": "超时测试"}, headers=headers)
    assert response.json()["error_code"] == "ANALYSIS_TIMEOUT"

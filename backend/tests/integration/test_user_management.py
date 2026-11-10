from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable, Iterator
from typing import Any, TypedDict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from datainsight.core.config import Settings, get_settings
from datainsight.core.database import create_database_engine
from datainsight.main import app

pytestmark = pytest.mark.integration


class AdminData(TypedDict):
    headers: dict[str, str]
    engine: Engine
    user_id: int


@pytest.fixture
def admin_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, AdminData]]:
    get_settings.cache_clear()
    engine = create_database_engine(Settings())
    suffix = uuid.uuid4().hex
    username = f"step07-admin-{suffix}"
    password = "step07-admin-password"
    user_id: int | None = None
    role_id: int | None = None
    try:
        with engine.begin() as conn:
            user_id = conn.execute(
                text("INSERT INTO users (username,password_hash,status) VALUES (:u,:p,1)"),
                {"u": username, "p": "$argon2id$v=19$m=65536,t=3,p=4$invalid"},
            ).lastrowid
            assert isinstance(user_id, int)
            role_id = conn.execute(text("SELECT id FROM roles WHERE code='admin'")).scalar_one()
            assert isinstance(role_id, int)
            conn.execute(
                text("INSERT INTO user_roles (user_id,role_id) VALUES (:u,:r)"),
                {"u": user_id, "r": role_id},
            )
        from datainsight.core.security import hash_password

        with engine.begin() as conn:
            conn.execute(
                text("UPDATE users SET password_hash=:p WHERE id=:id"),
                {"p": hash_password(password), "id": user_id},
            )
        with TestClient(app) as client:
            login = client.post(
                "/api/v1/auth/login", json={"username": username, "password": password}
            )
            assert login.status_code == 200
            yield (
                client,
                {
                    "headers": {"Authorization": f"Bearer {login.json()['access_token']}"},
                    "engine": engine,
                    "user_id": user_id,
                },
            )
    finally:
        with engine.begin() as conn:
            if user_id:
                conn.execute(
                    text("DELETE FROM audit_logs WHERE user_id=:id OR resource_id=:rid"),
                    {"id": user_id, "rid": str(user_id)},
                )
                conn.execute(text("DELETE FROM user_roles WHERE user_id=:id"), {"id": user_id})
                conn.execute(text("DELETE FROM users WHERE id=:id"), {"id": user_id})
        engine.dispose()
        get_settings.cache_clear()


def test_user_crud_roles_and_sensitive_fields(admin_client: tuple[TestClient, AdminData]) -> None:
    client, data = admin_client
    headers = data["headers"]
    created = client.post(
        "/api/v1/users",
        json={"username": f"managed-{uuid.uuid4().hex}", "password": "managed-password-12"},
        headers=headers,
    )
    assert created.status_code == 201
    user = created.json()
    assert "password_hash" not in created.text
    user_id = user["id"]
    listed = client.get("/api/v1/users?page=1&page_size=10", headers=headers)
    assert listed.status_code == 200 and listed.json()["total"] >= 2
    assert (
        client.patch(
            f"/api/v1/users/{user_id}",
            json={"username": f"renamed-{uuid.uuid4().hex}"},
            headers=headers,
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/api/v1/users/{user_id}/roles", json={"role_codes": ["analyst"]}, headers=headers
        ).status_code
        == 200
    )
    roles = client.get(f"/api/v1/users/{user_id}/roles", headers=headers)
    assert roles.status_code == 200 and roles.json()[0]["code"] == "analyst"
    assert client.patch(f"/api/v1/users/{user_id}/disable", headers=headers).status_code == 200
    assert client.patch(f"/api/v1/users/{user_id}/enable", headers=headers).status_code == 200
    with data["engine"].begin() as conn:
        conn.execute(text("DELETE FROM audit_logs WHERE resource_id=:id"), {"id": str(user_id)})
        conn.execute(text("DELETE FROM user_roles WHERE user_id=:id"), {"id": user_id})
        conn.execute(text("DELETE FROM users WHERE id=:id"), {"id": user_id})


def test_user_management_requires_permission() -> None:
    with TestClient(app) as client:
        assert client.get("/api/v1/users").status_code == 401


def test_role_management_crud_and_protection(
    admin_client: tuple[TestClient, AdminData], record_property: Callable[[str, object], None]
) -> None:
    client, data = admin_client
    headers = data["headers"]
    engine = data["engine"]
    code = f"step07_{uuid.uuid4().hex[:20]}"
    name = f"role-{uuid.uuid4().hex[:20]}"
    role_id = user_id = None
    audit_role_id = None
    try:
        created = client.post("/api/v1/roles", json={"code": code, "name": name}, headers=headers)
        assert created.status_code == 201
        role = created.json()
        role_id = audit_role_id = role["id"]
        assert role["code"] == code and "created_at" not in role
        assert client.get(f"/api/v1/roles/{role_id}", headers=headers).json() == role
        listed = client.get(f"/api/v1/roles?keyword={code}&page=1&page_size=10", headers=headers)
        assert listed.status_code == 200
        assert listed.json()["total"] == 1
        assert client.get("/api/v1/roles?page=0", headers=headers).status_code == 422
        assert client.get("/api/v1/roles?page_size=101", headers=headers).status_code == 422
        assert (
            client.post(
                "/api/v1/roles", json={"code": code, "name": "duplicate-code"}, headers=headers
            ).status_code
            == 409
        )
        assert (
            client.post(
                "/api/v1/roles", json={"code": code + "x", "name": name}, headers=headers
            ).status_code
            == 409
        )
        with engine.connect() as conn:
            existing_name: str = conn.execute(
                text("SELECT name FROM roles WHERE code='analyst'")
            ).scalar_one()
        assert isinstance(existing_name, str)
        assert (
            client.patch(
                f"/api/v1/roles/{role_id}", json={"name": existing_name}, headers=headers
            ).status_code
            == 409
        )

        renamed = f"renamed-{uuid.uuid4().hex[:20]}"
        updated = client.patch(f"/api/v1/roles/{role_id}", json={"name": renamed}, headers=headers)
        assert updated.status_code == 200 and updated.json()["name"] == renamed
        assert (
            client.patch(
                f"/api/v1/roles/{role_id}",
                json={"name": renamed, "code": "changed"},
                headers=headers,
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/roles", json={"code": "INVALID CODE", "name": "bad"}, headers=headers
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/roles", json={"code": "valid_code", "name": "   "}, headers=headers
            ).status_code
            == 422
        )
        assert (
            client.patch(
                f"/api/v1/roles/{role_id}", json={"name": "   "}, headers=headers
            ).status_code
            == 422
        )

        with engine.begin() as conn:
            from datainsight.core.security import hash_password

            test_password = "role-test-password-123"
            user_id = conn.execute(
                text("INSERT INTO users (username,password_hash,status) VALUES (:u,:p,1)"),
                {
                    "u": f"step08-role-user-{uuid.uuid4().hex}",
                    "p": hash_password(test_password),
                },
            ).lastrowid
            analyst_id: int = conn.execute(
                text("SELECT id FROM roles WHERE code='analyst'")
            ).scalar_one()
            assert isinstance(analyst_id, int)
            conn.execute(
                text("INSERT INTO user_roles (user_id,role_id) VALUES (:u,:r)"),
                {"u": user_id, "r": role_id},
            )
            conn.execute(
                text("INSERT INTO user_roles (user_id,role_id) VALUES (:u,:r)"),
                {"u": user_id, "r": analyst_id},
            )
            test_username: str = conn.execute(
                text("SELECT username FROM users WHERE id=:u"), {"u": user_id}
            ).scalar_one()
        assert isinstance(test_username, str)
        login = client.post(
            "/api/v1/auth/login", json={"username": test_username, "password": test_password}
        )
        assert login.status_code == 200
        analyst_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        assert client.get("/api/v1/roles", headers=analyst_headers).status_code == 403
        users = client.get(f"/api/v1/roles/{role_id}/users", headers=headers)
        assert users.status_code == 200 and users.json()["total"] == 1
        assert "password_hash" not in users.text and "token" not in users.text.lower()

        def referenced_state() -> dict[str, Any]:
            with engine.connect() as conn:
                return {
                    "role": dict(
                        conn.execute(text("SELECT * FROM roles WHERE id=:r"), {"r": role_id})
                        .mappings()
                        .one()
                    ),
                    "user": dict(
                        conn.execute(text("SELECT * FROM users WHERE id=:u"), {"u": user_id})
                        .mappings()
                        .one()
                    ),
                    "links": [
                        tuple(row)
                        for row in conn.execute(
                            text(
                                "SELECT user_id,role_id FROM user_roles "
                                "WHERE user_id=:u OR role_id=:r ORDER BY user_id,role_id"
                            ),
                            {"u": user_id, "r": role_id},
                        )
                    ],
                }

        before = referenced_state()
        assert before["role"]["id"] == role_id
        assert before["role"]["code"] == code and before["role"]["name"] == renamed
        assert before["user"]["id"] == user_id
        assert before["user"]["username"] == test_username
        assert (user_id, role_id) in before["links"]
        delete_path = f"/api/v1/roles/{role_id}"
        rejected = client.delete(delete_path, headers=headers)
        assert rejected.status_code == 409
        after = referenced_state()
        assert after == before
        record_property(
            "referenced_role_check",
            json.dumps(
                {
                    "role_id": role_id,
                    "user_id": user_id,
                    "path": delete_path,
                    "status": rejected.status_code,
                    "before": {
                        **before,
                        "user": {k: v for k, v in before["user"].items() if k != "password_hash"},
                    },
                    "after": {
                        **after,
                        "user": {k: v for k, v in after["user"].items() if k != "password_hash"},
                    },
                },
                default=str,
            ),
        )

        with engine.begin() as conn:
            conn.execute(text("DELETE FROM user_roles WHERE user_id=:u"), {"u": user_id})
            conn.execute(text("DELETE FROM users WHERE id=:u"), {"u": user_id})
        user_id = None

        with engine.begin() as conn:
            permission_id: int = conn.execute(
                text("SELECT id FROM permissions WHERE code='role:manage'")
            ).scalar_one()
            assert isinstance(permission_id, int)
            conn.execute(
                text("INSERT INTO role_permissions (role_id,permission_id) VALUES (:r,:p)"),
                {"r": role_id, "p": permission_id},
            )
        assert client.delete(f"/api/v1/roles/{role_id}", headers=headers).status_code == 409
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM role_permissions WHERE role_id=:r"), {"r": role_id})
            audits = conn.execute(
                text(
                    "SELECT action,metadata FROM audit_logs "
                    "WHERE resource_type='role' AND resource_id=:r"
                ),
                {"r": str(role_id)},
            ).all()
            assert {row[0] for row in audits} >= {"role.create", "role.update", "role.delete"}

        deleted = client.delete(f"/api/v1/roles/{role_id}", headers=headers)
        assert deleted.status_code == 204
        role_id = None
        with engine.connect() as conn:
            audit_rows = conn.execute(
                text(
                    "SELECT user_id,action,metadata FROM audit_logs "
                    "WHERE resource_type='role' AND resource_id=:r"
                ),
                {"r": str(audit_role_id)},
            ).all()
        assert {row.action for row in audit_rows} >= {"role.create", "role.update", "role.delete"}
        assert all(row.user_id == data["user_id"] for row in audit_rows)
        audit_metadata = [
            json.loads(row.metadata) if isinstance(row.metadata, str) else row.metadata
            for row in audit_rows
        ]
        assert all(item.get("correlation_id") for item in audit_metadata)
        delete_metadata = [
            item
            for item, row in zip(audit_metadata, audit_rows, strict=True)
            if row.action == "role.delete"
        ]
        assert any(item.get("reason") == "ROLE_REFERENCED" for item in delete_metadata)
        assert any(item.get("result") == "success" for item in delete_metadata)
        assert all(
            item.get("before") == {"code": code, "name": renamed} for item in delete_metadata
        )
    finally:
        with engine.begin() as conn:
            if user_id:
                conn.execute(text("DELETE FROM user_roles WHERE user_id=:u"), {"u": user_id})
                conn.execute(text("DELETE FROM users WHERE id=:u"), {"u": user_id})
            if role_id:
                conn.execute(text("DELETE FROM role_permissions WHERE role_id=:r"), {"r": role_id})
                conn.execute(text("DELETE FROM user_roles WHERE role_id=:r"), {"r": role_id})
                conn.execute(
                    text("DELETE FROM audit_logs WHERE resource_type='role' AND resource_id=:r"),
                    {"r": str(role_id)},
                )
                conn.execute(text("DELETE FROM roles WHERE id=:r"), {"r": role_id})
            if audit_role_id:
                conn.execute(
                    text("DELETE FROM audit_logs WHERE resource_type='role' AND resource_id=:r"),
                    {"r": str(audit_role_id)},
                )


def test_role_routes_require_role_manage() -> None:
    with TestClient(app) as client:
        assert client.get("/api/v1/roles").status_code == 401


def test_role_delete_serializes_with_user_role_assignment(
    admin_client: tuple[TestClient, AdminData],
) -> None:
    client, data = admin_client
    headers = data["headers"]
    engine = data["engine"]
    code = f"step08_race_{uuid.uuid4().hex[:18]}"
    created = client.post(
        "/api/v1/roles", json={"code": code, "name": f"race-{code}"}, headers=headers
    )
    assert created.status_code == 201
    role_id = created.json()["id"]
    audit_role_id = role_id
    user_id = None
    try:
        with engine.begin() as conn:
            user_id = conn.execute(
                text("INSERT INTO users (username,password_hash,status) VALUES (:u,:p,1)"),
                {
                    "u": f"step08-race-user-{uuid.uuid4().hex}",
                    "p": "$argon2id$v=19$m=65536,t=3,p=4$invalid",
                },
            ).lastrowid

        async def exercise_lock_race() -> str | None:
            from datainsight.core.async_database import (
                create_async_database_engine,
                create_session_factory,
            )
            from datainsight.core.config import get_settings
            from datainsight.models import Role, User, UserRole
            from datainsight.services.role_management import delete_role
            from datainsight.services.user_management import admin_set_lock

            async_engine = create_async_database_engine(get_settings())
            factory = create_session_factory(async_engine)
            lock_acquired = asyncio.Event()
            allow_release = asyncio.Event()

            async def assign_role() -> None:
                async with factory() as session:
                    async with admin_set_lock(session):
                        session.add(UserRole(user_id=user_id, role_id=role_id))
                        await session.commit()
                        lock_acquired.set()
                        await allow_release.wait()

            async def delete_after_assignment() -> str | None:
                await lock_acquired.wait()
                async with factory() as session:
                    actor = await session.get(User, data["user_id"])
                    role = await session.get(Role, role_id)
                    assert actor is not None and role is not None
                    return await delete_role(session, actor, role, "step08-race")

            assign_task = asyncio.create_task(assign_role())
            delete_task = asyncio.create_task(delete_after_assignment())
            await lock_acquired.wait()
            await asyncio.sleep(0.05)
            allow_release.set()
            await assign_task
            result = await delete_task
            await async_engine.dispose()
            return result

        assert asyncio.run(exercise_lock_race()) == "ROLE_REFERENCED"
        with engine.connect() as conn:
            remaining = conn.execute(
                text("SELECT id FROM roles WHERE id=:r"), {"r": role_id}
            ).scalar_one_or_none()
            assigned = conn.execute(
                text("SELECT 1 FROM user_roles WHERE user_id=:u AND role_id=:r"),
                {"u": user_id, "r": role_id},
            ).scalar_one_or_none()
        assert remaining == role_id and assigned == 1
    finally:
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM audit_logs WHERE resource_type='role' AND resource_id=:r"),
                {"r": str(audit_role_id)},
            )
            if user_id:
                conn.execute(text("DELETE FROM user_roles WHERE user_id=:u"), {"u": user_id})
                conn.execute(text("DELETE FROM users WHERE id=:u"), {"u": user_id})
            conn.execute(text("DELETE FROM user_roles WHERE role_id=:r"), {"r": role_id})
            conn.execute(text("DELETE FROM role_permissions WHERE role_id=:r"), {"r": role_id})
            conn.execute(text("DELETE FROM roles WHERE id=:r"), {"r": role_id})

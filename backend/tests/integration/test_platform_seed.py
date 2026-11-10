from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import uuid4

import httpx
import pytest
from fastapi import Depends, FastAPI, Request, Response
from sqlalchemy import bindparam, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.middleware.base import RequestResponseEndpoint

from datainsight.api.dependencies import get_db, require_permission
from datainsight.api.routes.auth import router as auth_router
from datainsight.core.async_database import create_async_database_engine
from datainsight.core.config import Settings, get_settings
from datainsight.core.security import verify_password
from datainsight.models import Permission, Role, RolePermission, User, UserRole
from datainsight.services.platform_seed import (
    DEFAULT_PERMISSIONS,
    DEFAULT_ROLES,
    SEED_LOCK_NAME,
    platform_status,
    seed_platform,
)

pytestmark = pytest.mark.integration


def _test_app() -> FastAPI:
    app = FastAPI()

    @app.middleware("http")
    async def attach_correlation_id(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request.state.correlation_id = request.headers.get("X-Correlation-ID", "seed-test")
        return await call_next(request)

    app.include_router(auth_router)

    @app.get("/seed-test/admin")
    async def admin_only(
        _user: User = Depends(require_permission("user:manage")),  # noqa: B008
    ) -> dict[str, bool]:
        return {"ok": True}

    return app


@pytest.mark.asyncio
async def test_seed_first_repeat_status_login_and_rollback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET_KEY", "integration-seed-secret-longer-than-32")
    monkeypatch.setenv("JWT_ISSUER", "seed-integration-issuer")
    monkeypatch.setenv("JWT_AUDIENCE", "seed-integration-audience")
    get_settings.cache_clear()
    engine = create_async_database_engine(Settings())
    username = f"step06-integration-admin-{uuid4().hex}"
    app = _test_app()
    active_session: AsyncSession | None = None

    async def override_db() -> AsyncIterator[AsyncSession]:
        assert active_session is not None
        yield active_session

    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            role_ids: list[int] = list(
                (
                    await connection.execute(
                        text("SELECT id FROM roles WHERE code IN :codes").bindparams(
                            bindparam("codes", expanding=True)
                        ),
                        {"codes": list(DEFAULT_ROLES)},
                    )
                ).scalars()
            )
            permission_ids: list[int] = list(
                (
                    await connection.execute(
                        text("SELECT id FROM permissions WHERE code IN :codes").bindparams(
                            bindparam("codes", expanding=True)
                        ),
                        {"codes": list(DEFAULT_PERMISSIONS)},
                    )
                ).scalars()
            )
            assert all(isinstance(role_id, int) for role_id in role_ids)
            assert all(isinstance(permission_id, int) for permission_id in permission_ids)
            if role_ids:
                await connection.execute(
                    text("DELETE FROM user_roles WHERE role_id IN :ids").bindparams(
                        bindparam("ids", expanding=True)
                    ),
                    {"ids": role_ids},
                )
            if role_ids or permission_ids:
                predicates = []
                params: dict[str, object] = {}
                if role_ids:
                    predicates.append("role_id IN :role_ids")
                    params["role_ids"] = role_ids
                if permission_ids:
                    predicates.append("permission_id IN :permission_ids")
                    params["permission_ids"] = permission_ids
                await connection.execute(
                    text(
                        "DELETE FROM role_permissions WHERE " + " OR ".join(predicates)
                    ).bindparams(*[bindparam(key, expanding=True) for key in params]),
                    params,
                )
            if role_ids:
                await connection.execute(
                    text("DELETE FROM roles WHERE id IN :ids").bindparams(
                        bindparam("ids", expanding=True)
                    ),
                    {"ids": role_ids},
                )
            if permission_ids:
                await connection.execute(
                    text("DELETE FROM permissions WHERE id IN :ids").bindparams(
                        bindparam("ids", expanding=True)
                    ),
                    {"ids": permission_ids},
                )

            app.dependency_overrides[get_db] = override_db
            async with AsyncSession(
                bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
            ) as session:
                active_session = session
                before_status = await platform_status(session, username)
                assert before_status["complete"] is False
                first = await seed_platform(session, username, "integration-admin-password")
                await session.flush()
                assert first.created_roles == len(DEFAULT_ROLES)
                assert first.created_permissions == len(DEFAULT_PERMISSIONS)
                assert first.created_users == 1
                assert first.created_user_roles == 1

                user = (
                    await session.execute(select(User).where(User.username == username))
                ).scalar_one()
                original_hash = user.password_hash
                assert original_hash.startswith("$argon2id$")
                assert user.status == 1
                assert verify_password("integration-admin-password", original_hash)

                counts_before_status = (
                    await session.scalar(select(func.count()).select_from(Role)),
                    await session.scalar(select(func.count()).select_from(Permission)),
                    await session.scalar(select(func.count()).select_from(User)),
                )
                complete_status = await platform_status(session, username)
                counts_after_status = (
                    await session.scalar(select(func.count()).select_from(Role)),
                    await session.scalar(select(func.count()).select_from(Permission)),
                    await session.scalar(select(func.count()).select_from(User)),
                )
                assert complete_status["complete"] is True
                assert not complete_status["missing_role_permissions"]
                assert counts_before_status == counts_after_status

                second = await seed_platform(session, username, "different-password-must-not-reset")
                await session.flush()
                assert second.created_roles == 0
                assert second.created_permissions == 0
                assert second.created_users == 0
                assert second.created_user_roles == 0
                refreshed_user = (
                    await session.execute(select(User).where(User.username == username))
                ).scalar_one()
                assert refreshed_user.password_hash == original_hash
                manual_permission = Permission(code="manual:extra", description="Manual grant")
                session.add(manual_permission)
                await session.flush()
                analyst_role = (
                    await session.execute(select(Role).where(Role.code == "analyst"))
                ).scalar_one()
                manual_grant = RolePermission(
                    role_id=analyst_role.id, permission_id=manual_permission.id
                )
                session.add(manual_grant)
                await session.flush()
                third = await seed_platform(session, username, "different-password-must-not-reset")
                assert third.created_role_permissions == 0
                assert (
                    await session.scalar(
                        select(RolePermission.role_id).where(
                            RolePermission.role_id == analyst_role.id,
                            RolePermission.permission_id == manual_permission.id,
                        )
                    )
                    == analyst_role.id
                )
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://test"
                ) as client:
                    login = await client.post(
                        "/api/v1/auth/login",
                        json={"username": username, "password": "integration-admin-password"},
                    )
                    assert login.status_code == 200
                    token = login.json()["access_token"]
                    headers = {"Authorization": f"Bearer {token}"}
                    me = await client.get("/api/v1/auth/me", headers=headers)
                    assert me.status_code == 200
                    assert [role["name"] for role in me.json()["roles"]] == [DEFAULT_ROLES["admin"]]
                    assert set(me.json()["roles"][0]["permissions"]) == set(DEFAULT_PERMISSIONS)
                    assert (
                        await client.get("/seed-test/admin", headers=headers)
                    ).status_code == 200
                active_session = None

            await transaction.rollback()
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_mysql_named_lock_serializes_initializers() -> None:
    engine = create_async_database_engine(Settings())
    try:
        async with engine.connect() as first, engine.connect() as second:
            first_lock = await first.scalar(
                text("SELECT GET_LOCK(:lock_name, 1)"), {"lock_name": SEED_LOCK_NAME}
            )
            await first.commit()
            assert first_lock == 1

            second_lock = await second.scalar(
                text("SELECT GET_LOCK(:lock_name, 0)"), {"lock_name": SEED_LOCK_NAME}
            )
            await second.commit()
            assert second_lock == 0

            await first.execute(
                text("SELECT RELEASE_LOCK(:lock_name)"), {"lock_name": SEED_LOCK_NAME}
            )
            await first.commit()
            retry_lock = await second.scalar(
                text("SELECT GET_LOCK(:lock_name, 1)"), {"lock_name": SEED_LOCK_NAME}
            )
            await second.commit()
            assert retry_lock == 1
            await second.execute(
                text("SELECT RELEASE_LOCK(:lock_name)"), {"lock_name": SEED_LOCK_NAME}
            )
            await second.commit()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_status_needs_no_admin_password_and_seed_requires_config(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from datainsight.cli.init_platform import _run

    monkeypatch.setenv("INITIAL_ADMIN_USERNAME", "")
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "")
    get_settings.cache_clear()
    assert await _run("status") == 0
    assert '"admin_exists": false' in capsys.readouterr().out
    assert await _run("seed") == 1
    error_output = capsys.readouterr().err
    assert "INITIAL_ADMIN_USERNAME" in error_output
    assert "INITIAL_ADMIN_PASSWORD" not in error_output
    assert "password_hash" not in error_output
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_seed_conflicts_do_not_elevate_existing_user(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = create_async_database_engine(Settings())
    username = f"step06-conflict-user-{uuid4().hex}"
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            async with AsyncSession(
                bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
            ) as session:
                session.add(User(username=username, password_hash="$argon2id$existing", status=1))
                await session.flush()
                status = await platform_status(session, username)
                conflicts = status["conflicts"]
                assert isinstance(conflicts, list)
                assert all(isinstance(conflict, str) for conflict in conflicts)
                assert "configured-admin-username-belongs-to-non-admin" in conflicts
                assert status["complete"] is False
                with pytest.raises(ValueError, match="non-admin"):
                    async with session.begin_nested():
                        await seed_platform(session, username, "integration-admin-password")
                user = (
                    await session.execute(select(User).where(User.username == username))
                ).scalar_one()
                assert (
                    await session.scalar(
                        select(UserRole.role_id).where(UserRole.user_id == user.id)
                    )
                    is None
                )
            await transaction.rollback()
    finally:
        await engine.dispose()

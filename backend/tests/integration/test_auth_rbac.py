import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import TypedDict

import jwt
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from datainsight.api.dependencies import get_current_user, require_permission
from datainsight.core.config import Settings, get_settings
from datainsight.core.database import create_database_engine
from datainsight.core.security import hash_password
from datainsight.main import app
from datainsight.models import User

pytestmark = pytest.mark.integration


class AuthDataset(TypedDict):
    username: str
    user_id: int
    role_ids: list[int]
    permission_codes: list[str]
    engine: Engine


@pytest.fixture
def auth_dataset(monkeypatch: pytest.MonkeyPatch) -> Iterator[AuthDataset]:
    monkeypatch.setenv("JWT_SECRET_KEY", "integration-secret-longer-than-32-characters")
    monkeypatch.setenv("JWT_ISSUER", "integration-issuer")
    monkeypatch.setenv("JWT_AUDIENCE", "integration-audience")
    get_settings.cache_clear()

    suffix = uuid.uuid4().hex
    username = f"auth-{suffix}"
    role_ids: list[int] = []
    permission_ids: list[int] = []
    user_id = 0
    engine = create_database_engine(Settings())
    password_hash = hash_password("integration-password")
    try:
        with engine.begin() as conn:
            user_id = conn.execute(
                text(
                    "INSERT INTO users (username,password_hash,status) "
                    "VALUES (:username,:password_hash,1)"
                ),
                {"username": username, "password_hash": password_hash},
            ).lastrowid
            for role_name in (f"role-a-{suffix}", f"role-b-{suffix}"):
                role_id = conn.execute(
                    text("INSERT INTO roles (code,name) VALUES (:code,:name)"),
                    {"code": role_name, "name": role_name},
                ).lastrowid
                role_ids.append(int(role_id))
                conn.execute(
                    text("INSERT INTO user_roles (user_id,role_id) VALUES (:uid,:rid)"),
                    {"uid": user_id, "rid": role_id},
                )
            codes = ("auth_test_permission", f"read-a-{suffix}", f"read-b-{suffix}")
            for code in codes:
                permission_id = conn.execute(
                    text("INSERT INTO permissions (code,description) VALUES (:code,'test')"),
                    {"code": code},
                ).lastrowid
                permission_ids.append(int(permission_id))
            for role_id, permission_id in (
                (role_ids[0], permission_ids[0]),
                (role_ids[0], permission_ids[1]),
                (role_ids[1], permission_ids[0]),
                (role_ids[1], permission_ids[2]),
            ):
                conn.execute(
                    text("INSERT INTO role_permissions (role_id,permission_id) VALUES (:rid,:pid)"),
                    {"rid": role_id, "pid": permission_id},
                )
        yield {
            "username": username,
            "user_id": int(user_id),
            "role_ids": role_ids,
            "permission_codes": list(codes),
            "engine": engine,
        }
    finally:
        with engine.begin() as conn:
            if user_id:
                conn.execute(text("DELETE FROM users WHERE id=:id"), {"id": user_id})
            if role_ids:
                for role_id in role_ids:
                    conn.execute(
                        text("DELETE FROM role_permissions WHERE role_id=:id"), {"id": role_id}
                    )
                    conn.execute(text("DELETE FROM roles WHERE id=:id"), {"id": role_id})
            for permission_id in permission_ids:
                conn.execute(text("DELETE FROM permissions WHERE id=:id"), {"id": permission_id})
        engine.dispose()
        get_settings.cache_clear()


@app.get("/auth-test/protected")
async def protected(
    _user: User = Depends(require_permission("auth_test_permission")),  # noqa: B008
) -> dict[str, bool]:
    return {"ok": True}


@app.get("/auth-test/other-protected")
async def other_protected(
    _user: User = Depends(require_permission("not-granted")),  # noqa: B008
) -> dict[str, bool]:
    return {"ok": True}


@app.get("/auth-test/identity")
async def auth_test_identity(
    user: User = Depends(get_current_user),  # noqa: B008
) -> dict[str, object]:
    return {"id": user.id, "username": user.username}


@pytest.mark.integration
def test_login_me_rbac_and_revocation(auth_dataset: AuthDataset) -> None:
    username = str(auth_dataset["username"])
    engine = auth_dataset["engine"]
    permission_codes = list(auth_dataset["permission_codes"])
    with TestClient(app) as client:
        missing = client.get("/api/v1/auth/me")
        assert missing.status_code == 401
        assert set(missing.json()) == {
            "code",
            "message",
            "request_id",
            "correlation_id",
            "details",
        }
        assert missing.json()["code"] == "AUTHENTICATION_REQUIRED"

        failed = client.post("/api/v1/auth/login", json={"username": username, "password": "wrong"})
        absent = client.post(
            "/api/v1/auth/login", json={"username": f"missing-{username}", "password": "wrong"}
        )
        assert failed.status_code == absent.status_code == 401
        assert failed.json()["code"] == absent.json()["code"] == "AUTHENTICATION_REQUIRED"
        assert failed.json()["message"] == absent.json()["message"]

        logged_in = client.post(
            "/api/v1/auth/login",
            json={"username": username, "password": "integration-password"},
            headers={"X-Correlation-ID": "integration-correlation"},
        )
        assert logged_in.status_code == 200
        assert logged_in.json()["contract_version"] == "v1"
        assert logged_in.json()["correlation_id"] == "integration-correlation"
        token = logged_in.json()["access_token"]
        assert "password_hash" not in logged_in.text
        headers = {"Authorization": f"Bearer {token}"}
        expired_token = jwt.encode(
            {
                "sub": str(auth_dataset["user_id"]),
                "iat": datetime.now(UTC) - timedelta(minutes=2),
                "exp": datetime.now(UTC) - timedelta(minutes=1),
                "iss": "integration-issuer",
                "aud": "integration-audience",
                "typ": "access",
            },
            "integration-secret-longer-than-32-characters",
            algorithm="HS256",
        )
        assert (
            client.get(
                "/api/v1/auth/me", headers={"Authorization": f"Bearer {expired_token}"}
            ).status_code
            == 401
        )

        current = client.get(
            "/api/v1/auth/me",
            headers={**headers, "X-Correlation-ID": "me-correlation"},
        )
        assert current.status_code == 200
        data = current.json()
        assert data["contract_version"] == "v1"
        assert data["correlation_id"] == "me-correlation"
        assert data["username"] == username
        assert "password_hash" not in data
        all_permissions = {code for role in data["roles"] for code in role["permissions"]}
        assert all_permissions == set(permission_codes)
        spoofed = client.get("/auth-test/identity?user_id=999999&role=admin", headers=headers)
        assert spoofed.json() == {"id": auth_dataset["user_id"], "username": username}
        assert client.get("/auth-test/protected", headers=headers).status_code == 200
        assert client.get("/auth-test/other-protected", headers=headers).status_code == 403

        user_id = int(auth_dataset["user_id"])
        with engine.begin() as conn:
            conn.execute(text("UPDATE users SET status=0 WHERE id=:id"), {"id": user_id})
        assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
        with engine.begin() as conn:
            conn.execute(text("UPDATE users SET status=1 WHERE id=:id"), {"id": user_id})
            conn.execute(text("DELETE FROM users WHERE id=:id"), {"id": user_id})
        assert client.get("/api/v1/auth/me", headers=headers).status_code == 401

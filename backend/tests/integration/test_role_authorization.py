from collections.abc import Iterator, Sequence
from datetime import datetime
from typing import TypedDict
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, Row, text

from datainsight.core.config import Settings
from datainsight.core.database import create_database_engine
from datainsight.core.security import hash_password
from datainsight.main import app

pytestmark = pytest.mark.integration


class AuthorizationData(TypedDict):
    engine: Engine
    user_id: int
    role_id: int
    candidate_code: str
    headers: dict[str, str]


type AuthorizationSnapshot = tuple[
    Sequence[Row[tuple[int, str, str, datetime]]],
    Sequence[Row[tuple[int, int]]],
    Sequence[Row[tuple[int, int]]],
    Sequence[Row[tuple[int]]],
]


@pytest.fixture
def role_authorization_client() -> Iterator[tuple[TestClient, AuthorizationData]]:
    engine = create_database_engine(Settings())
    suffix = uuid4().hex
    username = f"step08-auth-{suffix}"
    password = "role-auth-test-password-123"
    code = f"auth_{suffix}"
    candidate_code = f"create_{suffix}"
    user_id = role_id = None
    try:
        with engine.begin() as conn:
            user_id = conn.execute(
                text("INSERT INTO users (username,password_hash,status) VALUES (:u,:p,1)"),
                {"u": username, "p": hash_password(password)},
            ).lastrowid
            role_id = conn.execute(
                text("INSERT INTO roles (code,name) VALUES (:c,:n)"),
                {"c": code, "n": f"authorization-{suffix}"},
            ).lastrowid
        assert isinstance(user_id, int)
        assert isinstance(role_id, int)
        with TestClient(app) as client:
            login = client.post(
                "/api/v1/auth/login", json={"username": username, "password": password}
            )
            assert login.status_code == 200
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
            me = client.get("/api/v1/auth/me", headers=headers)
            assert me.status_code == 200
            with engine.connect() as conn:
                assert (
                    conn.execute(
                        text("SELECT COUNT(*) FROM user_roles WHERE user_id=:u"), {"u": user_id}
                    ).scalar_one()
                    == 0
                )
            yield (
                client,
                {
                    "engine": engine,
                    "user_id": user_id,
                    "role_id": role_id,
                    "candidate_code": candidate_code,
                    "headers": headers,
                },
            )
    finally:
        with engine.begin() as conn:
            if user_id:
                conn.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": user_id})
                conn.execute(text("DELETE FROM user_roles WHERE user_id=:u"), {"u": user_id})
                conn.execute(text("DELETE FROM users WHERE id=:u"), {"u": user_id})
            if role_id:
                conn.execute(text("DELETE FROM roles WHERE id=:r"), {"r": role_id})
            conn.execute(text("DELETE FROM roles WHERE code=:c"), {"c": candidate_code})
        engine.dispose()


def authorization_snapshot(data: AuthorizationData) -> AuthorizationSnapshot:
    with data["engine"].connect() as conn:
        roles: Sequence[Row[tuple[int, str, str, datetime]]] = conn.execute(
            text("SELECT id,code,name,created_at FROM roles WHERE id=:r OR code=:c ORDER BY id"),
            {"r": data["role_id"], "c": data["candidate_code"]},
        ).all()
        user_links: Sequence[Row[tuple[int, int]]] = conn.execute(
            text("SELECT user_id,role_id FROM user_roles WHERE role_id=:r OR user_id=:u"),
            {"r": data["role_id"], "u": data["user_id"]},
        ).all()
        permissions: Sequence[Row[tuple[int, int]]] = conn.execute(
            text("SELECT role_id,permission_id FROM role_permissions WHERE role_id=:r"),
            {"r": data["role_id"]},
        ).all()
        audits: Sequence[Row[tuple[int]]] = conn.execute(
            text("SELECT id FROM audit_logs WHERE user_id=:u"), {"u": data["user_id"]}
        ).all()
        return roles, user_links, permissions, audits


@pytest.mark.parametrize("authenticated,status", [(False, 401), (True, 403)], ids=["401", "403"])
@pytest.mark.parametrize(
    "method,path,payload",
    [
        ("GET", "/api/v1/roles", None),
        ("GET", "/api/v1/roles/{role_id}", None),
        ("POST", "/api/v1/roles", "create"),
        ("PATCH", "/api/v1/roles/{role_id}", "update"),
        ("DELETE", "/api/v1/roles/{role_id}", None),
        ("GET", "/api/v1/roles/{role_id}/users", None),
    ],
    ids=["list", "detail", "create", "update", "delete", "users"],
)
def test_each_role_route_rejects_unauthorized_requests(
    role_authorization_client: tuple[TestClient, AuthorizationData],
    authenticated: bool,
    status: int,
    method: str,
    path: str,
    payload: str | None,
) -> None:
    client, data = role_authorization_client
    before = authorization_snapshot(data)
    body = None
    if payload == "create":
        body = {"code": data["candidate_code"], "name": data["candidate_code"]}
    elif payload == "update":
        body = {"name": f"renamed-{data['candidate_code']}"}
    response = client.request(
        method,
        path.format(role_id=data["role_id"]),
        json=body,
        headers=data["headers"] if authenticated else {},
    )
    assert response.status_code == status
    assert response.json()["code"] == ("FORBIDDEN" if authenticated else "AUTHENTICATION_REQUIRED")
    assert authorization_snapshot(data) == before

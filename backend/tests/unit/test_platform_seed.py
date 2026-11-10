from datainsight.services.platform_seed import (
    DEFAULT_PERMISSIONS,
    DEFAULT_ROLES,
    ROLE_PERMISSIONS,
    validate_admin_credentials,
)


def test_seed_definitions_cover_documented_roles_and_permission_domains() -> None:
    assert DEFAULT_ROLES == {
        "admin": "管理员",
        "analyst": "经营分析师",
        "manager": "管理者",
    }
    assert {
        "user:manage",
        "role:manage",
        "permission:manage",
        "agent:manage",
        "task:read",
        "report:read",
        "dashboard:read",
        "session:read",
        "session:write",
    } <= DEFAULT_PERMISSIONS.keys()
    assert ROLE_PERMISSIONS["admin"] == DEFAULT_PERMISSIONS.keys()
    assert ROLE_PERMISSIONS["analyst"] <= DEFAULT_PERMISSIONS.keys()
    assert ROLE_PERMISSIONS["manager"] <= DEFAULT_PERMISSIONS.keys()


def test_initial_admin_credentials_require_safe_lengths() -> None:
    validate_admin_credentials("platform-admin", "long-enough-password")
    for username, password in (
        ("", "long-enough-password"),
        ("   ", "long-enough-password"),
        ("a" * 65, "long-enough-password"),
        ("platform-admin", "short"),
        ("platform-admin", "p" * 257),
    ):
        try:
            validate_admin_credentials(username, password)
        except ValueError:
            continue
        raise AssertionError("invalid initial admin credentials were accepted")

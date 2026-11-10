from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datainsight.core.security import hash_password
from datainsight.models import Permission, Role, RolePermission, User, UserRole

DEFAULT_ROLES = {
    "admin": "管理员",
    "analyst": "经营分析师",
    "manager": "管理者",
}
SEED_LOCK_NAME = "datainsight-platform-seed"
DEFAULT_PERMISSIONS = {
    "auth:me": "Read current user identity",
    "user:manage": "Manage platform users",
    "role:manage": "Manage platform roles",
    "permission:manage": "Manage platform permissions",
    "agent:manage": "Manage agent configuration",
    "audit:read": "Read platform audit records",
    "task:read": "Read analysis tasks",
    "report:read": "Read reports",
    "dashboard:read": "Read dashboards",
    "session:read": "Read sessions",
    "session:write": "Create and update sessions",
}
ROLE_PERMISSIONS = {
    "admin": frozenset(DEFAULT_PERMISSIONS),
    "analyst": frozenset(
        {
            "auth:me",
            "session:read",
            "session:write",
            "task:read",
            "report:read",
            "dashboard:read",
        }
    ),
    "manager": frozenset({"auth:me", "task:read", "report:read", "dashboard:read"}),
}


def validate_admin_credentials(username: str, password: str) -> None:
    if not username or not username.strip() or len(username) > 64:
        raise ValueError("INITIAL_ADMIN_USERNAME must contain 1 to 64 non-blank characters")
    if not 12 <= len(password) <= 256:
        raise ValueError("INITIAL_ADMIN_PASSWORD must be between 12 and 256 characters")


@dataclass
class SeedReport:
    created_roles: int = 0
    created_permissions: int = 0
    created_role_permissions: int = 0
    created_users: int = 0
    created_user_roles: int = 0
    skipped: int = 0
    conflicts: list[str] = field(default_factory=list)


async def seed_platform(session: AsyncSession, username: str, password: str) -> SeedReport:
    validate_admin_credentials(username, password)
    report = SeedReport()
    roles: dict[str, Role] = {}
    for code, name in DEFAULT_ROLES.items():
        role = (await session.execute(select(Role).where(Role.code == code))).scalar_one_or_none()
        if role is None:
            named_role = (
                await session.execute(select(Role).where(Role.name == name))
            ).scalar_one_or_none()
            if named_role is not None:
                report.conflicts.append(f"role:{code}:name-already-used")
                roles[code] = named_role
                continue
            role = Role(code=code, name=name)
            session.add(role)
            await session.flush()
            report.created_roles += 1
        elif role.name != name:
            report.conflicts.append(f"role:{code}:name-mismatch")
        else:
            report.skipped += 1
        roles[code] = role

    permissions: dict[str, Permission] = {}
    for code, description in DEFAULT_PERMISSIONS.items():
        permission = (
            await session.execute(select(Permission).where(Permission.code == code))
        ).scalar_one_or_none()
        if permission is None:
            permission = Permission(code=code, description=description)
            session.add(permission)
            await session.flush()
            report.created_permissions += 1
        elif permission.description != description:
            report.conflicts.append(f"permission:{code}:description-mismatch")
        else:
            report.skipped += 1
        permissions[code] = permission

    for role_code, permission_codes in ROLE_PERMISSIONS.items():
        for permission_code in permission_codes:
            exists = await session.scalar(
                select(RolePermission.role_id).where(
                    RolePermission.role_id == roles[role_code].id,
                    RolePermission.permission_id == permissions[permission_code].id,
                )
            )
            if exists is None:
                session.add(
                    RolePermission(
                        role_id=roles[role_code].id, permission_id=permissions[permission_code].id
                    )
                )
                report.created_role_permissions += 1
            else:
                report.skipped += 1

    user = (
        await session.execute(select(User).where(User.username == username))
    ).scalar_one_or_none()
    if user is None:
        user = User(username=username, password_hash=hash_password(password), status=1)
        session.add(user)
        await session.flush()
        report.created_users += 1
    else:
        if user.status != 1:
            raise ValueError("configured admin user exists but is disabled")
        existing_admin_role = await session.scalar(
            select(UserRole.user_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(UserRole.user_id == user.id, Role.code == "admin")
        )
        if existing_admin_role is None:
            raise ValueError("admin username is already used by a non-admin user")
        report.skipped += 1
    admin_role = roles["admin"]
    assignment = await session.scalar(
        select(UserRole.user_id).where(
            UserRole.user_id == user.id, UserRole.role_id == admin_role.id
        )
    )
    if assignment is None:
        session.add(UserRole(user_id=user.id, role_id=admin_role.id))
        report.created_user_roles += 1
    else:
        existing_admin_role = await session.scalar(
            select(UserRole.user_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(UserRole.user_id == user.id, Role.code == "admin")
        )
        if existing_admin_role is None:
            raise ValueError("admin username is already used by a non-admin user")
        report.skipped += 1
    if report.conflicts:
        raise ValueError("seed conflicts: " + ", ".join(report.conflicts))
    return report


async def platform_status(session: AsyncSession, username: str) -> dict[str, object]:
    role_rows = (await session.execute(select(Role.code, Role.name))).all()
    roles = {code: name for code, name in role_rows}
    permission_rows = (await session.execute(select(Permission.code, Permission.description))).all()
    permissions = {code: description for code, description in permission_rows}
    conflicts = [
        f"role:{code}:name-mismatch"
        for code, name in DEFAULT_ROLES.items()
        if code in roles and roles[code] != name
    ]
    conflicts.extend(
        f"permission:{code}:description-mismatch"
        for code, description in DEFAULT_PERMISSIONS.items()
        if code in permissions and permissions[code] != description
    )
    for code, name in DEFAULT_ROLES.items():
        if code not in roles:
            same_name = await session.scalar(select(Role.code).where(Role.name == name))
            if same_name is not None:
                conflicts.append(f"role:{code}:name-used-by:{same_name}")
    role_ids = {
        code: row_id for row_id, code in (await session.execute(select(Role.id, Role.code))).all()
    }
    permission_ids = {
        code: row_id
        for row_id, code in (await session.execute(select(Permission.id, Permission.code))).all()
    }
    missing_role_permissions: list[str] = []
    for role_code, permission_codes in ROLE_PERMISSIONS.items():
        if role_code not in role_ids:
            continue
        assigned_ids = set(
            (
                await session.scalars(
                    select(RolePermission.permission_id).where(
                        RolePermission.role_id == role_ids[role_code]
                    )
                )
            ).all()
        )
        for permission_code in permission_codes:
            if (
                permission_code in permission_ids
                and permission_ids[permission_code] not in assigned_ids
            ):
                missing_role_permissions.append(f"{role_code}:{permission_code}")
    user = (
        await session.execute(select(User).where(User.username == username))
    ).scalar_one_or_none()
    admin = await session.scalar(
        select(UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id == (user.id if user else -1), Role.code == "admin")
    )
    if user is not None and admin is None:
        conflicts.append("configured-admin-username-belongs-to-non-admin")
    if user is not None and user.status != 1:
        conflicts.append("configured-admin-is-disabled")
    return {
        "roles": sorted(set(DEFAULT_ROLES) & roles.keys()),
        "missing_roles": sorted(set(DEFAULT_ROLES) - roles.keys()),
        "permissions": sorted(set(DEFAULT_PERMISSIONS) & permissions.keys()),
        "missing_permissions": sorted(set(DEFAULT_PERMISSIONS) - permissions.keys()),
        "missing_role_permissions": sorted(missing_role_permissions),
        "conflicts": sorted(conflicts),
        "admin_exists": user is not None,
        "admin_has_role": admin is not None,
        "admin_enabled": user is not None and user.status == 1,
        "complete": (
            set(DEFAULT_ROLES) <= roles.keys()
            and set(DEFAULT_PERMISSIONS) <= permissions.keys()
            and not missing_role_permissions
            and not conflicts
            and admin is not None
            and user is not None
            and user.status == 1
        ),
    }

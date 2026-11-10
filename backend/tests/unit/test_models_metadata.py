from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import CheckConstraint, UniqueConstraint

from datainsight.models import Base

EXPECTED_TABLES = {
    "users",
    "roles",
    "permissions",
    "user_roles",
    "role_permissions",
    "sessions",
    "messages",
    "agent_tasks",
    "task_steps",
    "step_dependencies",
    "task_events",
    "reports",
    "dashboards",
    "audit_logs",
}


def test_platform_metadata_contains_expected_tables() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES
    assert Base.metadata.tables["users"].c.username.unique
    assert any(
        isinstance(constraint, UniqueConstraint)
        and {column.name for column in constraint.columns} == {"idempotency_key"}
        for constraint in Base.metadata.tables["agent_tasks"].constraints
    )


def test_step_dependency_has_self_reference_check() -> None:
    checks = Base.metadata.tables["step_dependencies"].constraints
    assert any(
        isinstance(c, CheckConstraint) and "step_id <> depends_on_step_id" in str(c.sqltext)
        for c in checks
    )


def test_alembic_head_matches_initial_migration() -> None:
    backend_root = Path(__file__).parents[2]
    script = ScriptDirectory.from_config(Config(str(backend_root / "alembic.ini")))
    assert script.get_current_head() == "7a4c2f1d9e10"
    assert (backend_root / "alembic" / "versions" / "7a4c2f1d9e10_add_role_code.py").is_file()

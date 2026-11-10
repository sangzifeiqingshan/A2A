import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

from datainsight.core.config import Settings
from datainsight.core.database import create_database_engine


@pytest.mark.integration
def test_platform_schema_revision_and_tables() -> None:
    engine = create_database_engine(Settings())
    expected = {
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
        "alembic_version",
    }
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "7a4c2f1d9e10"
            )
            tables: set[str] = set(conn.execute(text("SHOW TABLES")).scalars())
            assert all(isinstance(table, str) for table in tables)
            assert tables == expected
    finally:
        engine.dispose()


@pytest.mark.integration
def test_platform_unique_and_dependency_checks_rollback() -> None:
    engine = create_database_engine(Settings())
    session_id = str(uuid.uuid4())
    task_id = str(uuid.uuid4())
    step_id = str(uuid.uuid4())
    username = f"it-{uuid.uuid4().hex}"
    try:
        with engine.connect() as conn:
            transaction = conn.begin()
            conn.execute(
                text("INSERT INTO users (username,password_hash,status) VALUES (:u,'x',1)"),
                {"u": username},
            )
            user_id: int = conn.execute(text("SELECT LAST_INSERT_ID()")).scalar_one()
            assert isinstance(user_id, int)
            with conn.begin_nested():
                with pytest.raises(IntegrityError):
                    conn.execute(
                        text("INSERT INTO users (username,password_hash,status) VALUES (:u,'x',1)"),
                        {"u": username},
                    )
            conn.execute(
                text("INSERT INTO sessions (id,user_id,expires_at) VALUES (:id,:uid,NOW(6))"),
                {"id": session_id, "uid": user_id},
            )
            conn.execute(
                text(
                    "INSERT INTO agent_tasks "
                    "(id,session_id,created_by,status,question,idempotency_key) "
                    "VALUES (:id,:sid,:uid,'submitted',JSON_OBJECT(),:key)"
                ),
                {
                    "id": task_id,
                    "sid": session_id,
                    "uid": user_id,
                    "key": f"key-{uuid.uuid4().hex}",
                },
            )
            conn.execute(
                text(
                    "INSERT INTO task_steps (id,task_id,agent_name,status) "
                    "VALUES (:id,:tid,'test','submitted')"
                ),
                {"id": step_id, "tid": task_id},
            )
            nested = conn.begin_nested()
            with pytest.raises((IntegrityError, OperationalError), match="different_steps|3819"):
                conn.execute(
                    text(
                        "INSERT INTO step_dependencies (step_id,depends_on_step_id) "
                        "VALUES (:id,:id)"
                    ),
                    {"id": step_id},
                )
            nested.rollback()
            transaction.rollback()
    finally:
        engine.dispose()
